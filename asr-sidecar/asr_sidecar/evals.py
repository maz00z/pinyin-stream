from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import time
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

import numpy as np
import sherpa_onnx  # type: ignore[import-untyped]
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .audio import TARGET_SAMPLE_RATE
from .dictionary import CedictDictionary, fallback_cedict_keys
from .japanese import JapaneseDictionary, contains_kanji, fallback_japanese_keys
from .korean import KoreanDictionary, fallback_korean_keys
from .languages import LanguageCode
from .media import ffmpeg_source_label, resolve_ffmpeg_binary
from .protocol import DictSegment
from .transcriber import (
    EngineChoice,
    Transcriber,
    WhisperCudaTranscriber,
    create_transcriber,
)

ASR_LATENCY_GATE_RTF = 0.25

AnalyzerMode = Literal["modern", "legacy"]
EvalAudioFilterMode = Literal["none", "bandpass", "dynaudnorm", "speech"]
AsrClipStatus = Literal["ok", "decode_failed"]
AsrErrorType = Literal["exact", "substitution", "deletion", "insertion", "mixed", "decode_failed"]
AsrConditionTag = Literal[
    "clean_dialogue",
    "ost_background",
    "fast_overlap",
    "whisper",
    "slang_neologism",
]

EVAL_AUDIO_FILTER_ARGS: dict[EvalAudioFilterMode, list[str]] = {
    "none": [],
    "bandpass": ["-af", "highpass=f=80,lowpass=f=7600"],
    "dynaudnorm": ["-af", "dynaudnorm=f=150:g=15:p=0.9"],
    "speech": ["-af", "highpass=f=80,lowpass=f=7600,dynaudnorm=f=150:g=15:p=0.9"],
}

_SPACED_WER_LANGUAGES: frozenset[str] = frozenset({"ko", "en"})
_PROVENANCE_LIBRARIES: tuple[str, ...] = (
    "numpy",
    "pydantic",
    "sherpa-onnx",
    "fugashi",
    "unidic-lite",
    "kiwipiepy",
    "pykakasi",
    "faster-whisper",
)
_LEGACY_SUMMARY_FIELD_MAP: dict[str, str] = {
    "reading_accuracy": "reading_match_rate",
    "lemma_recall": "lemma_hit_rate",
    "definition_hit_rate": "gloss_keyword_coverage",
}
_sherpa: Any = sherpa_onnx


def _empty_str_list() -> list[str]:
    return []


def _empty_str_dict() -> dict[str, str]:
    return {}


def _empty_case_results() -> list[NlpCaseResult]:
    return []


def _empty_asr_results() -> list[AsrClipResult]:
    return []


def _empty_asr_summaries() -> list[AsrSummaryRow]:
    return []


class EnvironmentProvenance(BaseModel):
    model_config = ConfigDict(strict=True)

    git_sha: str
    python_version: str
    os_platform: str
    cpu_count: int = Field(ge=0)
    library_versions: dict[str, str] = Field(default_factory=_empty_str_dict)
    artifact_sha256: dict[str, str] = Field(default_factory=_empty_str_dict)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _resolve_git_sha(repo_root: Path | None) -> str:
    cwd = repo_root if repo_root is not None else Path(__file__).resolve().parent.parent.parent
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode == 0:
            sha = proc.stdout.strip()
            if sha:
                return sha
    except Exception:
        pass
    return "unknown"


def collect_environment_provenance(
    models_root: Path | None = None,
    repo_root: Path | None = None,
) -> EnvironmentProvenance:
    lib_versions: dict[str, str] = {}
    for pkg in _PROVENANCE_LIBRARIES:
        try:
            lib_versions[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            continue

    artifact_hashes: dict[str, str] = {}
    if models_root is not None and models_root.exists():
        candidate_files: list[tuple[str, Path]] = [
            ("cedict_ts.u8", models_root / "cedict_ts.u8"),
            ("JMdict_e.gz", models_root / "JMdict_e.gz"),
            ("jmdict_index.json", models_root / "jmdict_index.json"),
            ("kengdic.tsv", models_root / "kengdic.tsv"),
            ("silero_vad.onnx", models_root / "silero_vad.onnx"),
        ]
        for label, file_path in candidate_files:
            if file_path.is_file():
                artifact_hashes[label] = _sha256_file(file_path)
        for onnx_file in sorted(models_root.glob("**/model*.onnx")):
            if onnx_file.is_file():
                rel = onnx_file.relative_to(models_root).as_posix()
                artifact_hashes[rel] = _sha256_file(onnx_file)

    return EnvironmentProvenance(
        git_sha=_resolve_git_sha(repo_root),
        python_version=platform.python_version(),
        os_platform=platform.platform(),
        cpu_count=os.cpu_count() or 0,
        library_versions=lib_versions,
        artifact_sha256=artifact_hashes,
    )


def paired_bootstrap_ci(
    deltas: Sequence[float],
    n_resamples: int = 10_000,
    seed: int = 42,
    alpha: float = 0.05,
) -> tuple[float, float, float]:
    if not deltas:
        raise ValueError("deltas must be non-empty")
    if n_resamples < 1:
        raise ValueError("n_resamples must be >= 1")
    if not (0.0 < alpha < 1.0):
        raise ValueError("alpha must be in (0, 1)")

    arr = np.asarray(deltas, dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise ValueError("deltas must contain only finite numbers")

    n = arr.shape[0]
    observed_mean = float(np.mean(arr))
    rng = np.random.default_rng(seed)
    indices = rng.integers(0, n, size=(n_resamples, n))
    resample_means = np.mean(arr[indices], axis=1)
    ci_low = float(np.quantile(resample_means, alpha / 2.0))
    ci_high = float(np.quantile(resample_means, 1.0 - alpha / 2.0))
    return round(observed_mean, 6), round(ci_low, 6), round(ci_high, 6)


class NlpTestCase(BaseModel):
    id: str = Field(min_length=1)
    language: LanguageCode
    category: str = Field(min_length=1)
    sentence: str = Field(min_length=1)
    target_surface: str = Field(min_length=1)
    expected_readings: list[str] = Field(min_length=1)
    expected_lemmas: list[str] = Field(min_length=1)
    expected_def_keywords: list[str] = Field(default_factory=_empty_str_list)
    occurrence: int = Field(default=0, ge=0)


class NlpEvalSuite(BaseModel):
    suite_name: str = Field(min_length=1)
    description: str = ""
    cases: list[NlpTestCase] = Field(min_length=1)


class NlpCaseResult(BaseModel):
    model_config = ConfigDict(strict=True)

    case_id: str
    language: LanguageCode
    category: str
    sentence: str
    target_surface: str
    expected_readings: list[str]
    actual_reading: str
    reading_correct: bool
    expected_lemmas: list[str]
    actual_lemmas: list[str]
    lemma_correct: bool
    definition_hit: bool
    actual_definitions: list[str]
    latency_ms: float = Field(ge=0.0)
    in_fallback: bool = False


class LanguageNlpSummary(BaseModel):
    model_config = ConfigDict(strict=True)

    language: LanguageCode
    backend_name: str
    dictionary_ready: bool
    dictionary_entries: int = Field(ge=0)
    total_cases: int = Field(ge=0)
    reading_match_rate: float = Field(ge=0.0, le=1.0)
    lemma_hit_rate: float = Field(ge=0.0, le=1.0)
    gloss_keyword_coverage: float = Field(ge=0.0, le=1.0)
    fallback_overlap_count: int = Field(default=0, ge=0)
    p50_ms: float = Field(ge=0.0)
    p99_ms: float = Field(ge=0.0)
    failure_samples: list[NlpCaseResult] = Field(default_factory=_empty_case_results)

    @model_validator(mode="before")
    @classmethod
    def _accept_legacy_metric_names(cls, data: Any) -> Any:
        if not isinstance(data, Mapping):
            return data
        updated = dict(cast(Mapping[str, Any], data))
        for old_name, new_name in _LEGACY_SUMMARY_FIELD_MAP.items():
            if new_name not in updated and old_name in updated:
                updated[new_name] = updated.pop(old_name)
        return updated

    def model_copy(
        self,
        *,
        update: Mapping[str, Any] | None = None,
        deep: bool = False,
    ) -> LanguageNlpSummary:
        if update is not None:
            remapped: dict[str, Any] = {}
            for key, val in update.items():
                remapped[_LEGACY_SUMMARY_FIELD_MAP.get(key, key)] = val
            return super().model_copy(update=remapped, deep=deep)
        return super().model_copy(update=None, deep=deep)

    @property
    def reading_accuracy(self) -> float:
        return self.reading_match_rate

    @property
    def lemma_recall(self) -> float:
        return self.lemma_hit_rate

    @property
    def definition_hit_rate(self) -> float:
        return self.gloss_keyword_coverage


class NlpEvalReport(BaseModel):
    model_config = ConfigDict(strict=True)

    version_tag: str
    generated_at: str
    suite_path: str
    total_cases: int = Field(ge=0)
    disable_fallback: bool = False
    analyzer_mode: AnalyzerMode = "modern"
    provenance: EnvironmentProvenance | None = None
    languages: dict[LanguageCode, LanguageNlpSummary]
    results: list[NlpCaseResult] = Field(default_factory=_empty_case_results)


class AsrManifestClip(BaseModel):
    id: str = Field(min_length=1)
    language: LanguageCode
    audio_path: str = Field(min_length=1)
    reference_text: str = Field(min_length=1)
    condition_tag: AsrConditionTag


class AsrManifest(BaseModel):
    clips: list[AsrManifestClip] = Field(min_length=1)

    @model_validator(mode="after")
    def _reject_duplicate_clip_ids(self) -> AsrManifest:
        seen: set[str] = set()
        for clip in self.clips:
            if clip.id in seen:
                raise ValueError(f"Duplicate clip.id in ASR manifest: {clip.id!r}")
            seen.add(clip.id)
        return self


class AsrClipResult(BaseModel):
    model_config = ConfigDict(strict=True)

    clip_id: str
    language: LanguageCode
    condition_tag: AsrConditionTag
    engine: str
    audio_filter: str
    status: AsrClipStatus = "ok"
    error_message: str = ""
    cer: float | None = Field(default=None, ge=0.0)
    wer: float | None = Field(default=None, ge=0.0)
    wer_applicable: bool = False
    ref_char_count: int = Field(default=0, ge=0)
    edit_distance: int = Field(default=0, ge=0)
    substitutions: int = Field(default=0, ge=0)
    deletions: int = Field(default=0, ge=0)
    insertions: int = Field(default=0, ge=0)
    substitution_rate: float = Field(default=0.0, ge=0.0)
    deletion_rate: float = Field(default=0.0, ge=0.0)
    insertion_rate: float = Field(default=0.0, ge=0.0)
    inference_rtf: float | None = Field(default=None, ge=0.0)
    pipeline_rtf: float | None = Field(default=None, ge=0.0)
    rtf: float | None = Field(default=None, ge=0.0)
    decode_filter_ms: float = Field(default=0.0, ge=0.0)
    vad_ms: float = Field(default=0.0, ge=0.0)
    inference_ms: float = Field(default=0.0, ge=0.0)
    pipeline_ms: float = Field(default=0.0, ge=0.0)
    decode_ms: float = Field(default=0.0, ge=0.0)
    audio_sec: float = Field(default=0.0, ge=0.0)
    error_type: AsrErrorType
    passes_latency_gate: bool


class AsrSummaryRow(BaseModel):
    model_config = ConfigDict(strict=True)

    engine: str
    audio_filter: str
    language: LanguageCode
    clip_count: int = Field(ge=0)
    valid_clip_count: int = Field(ge=0)
    failed_decode_count: int = Field(ge=0)
    corpus_cer: float | None = Field(default=None, ge=0.0)
    macro_cer: float | None = Field(default=None, ge=0.0)
    mean_cer: float | None = Field(default=None, ge=0.0)
    substitution_rate: float | None = Field(default=None, ge=0.0)
    deletion_rate: float | None = Field(default=None, ge=0.0)
    insertion_rate: float | None = Field(default=None, ge=0.0)
    wer_applicable: bool = False
    mean_wer: float | None = Field(default=None, ge=0.0)
    mean_inference_rtf: float | None = Field(default=None, ge=0.0)
    p95_inference_rtf: float | None = Field(default=None, ge=0.0)
    mean_pipeline_rtf: float | None = Field(default=None, ge=0.0)
    p95_pipeline_rtf: float | None = Field(default=None, ge=0.0)
    mean_rtf: float | None = Field(default=None, ge=0.0)
    p95_rtf: float | None = Field(default=None, ge=0.0)
    latency_gate_pass_rate: float = Field(ge=0.0, le=1.0)
    passes_latency_gate: bool
    passed: bool


class AsrEvalReport(BaseModel):
    model_config = ConfigDict(strict=True)

    version_tag: str
    generated_at: str
    manifest_clip_count: int = Field(ge=0)
    latency_gate_rtf: float = ASR_LATENCY_GATE_RTF
    engines: list[str]
    audio_filters: list[str]
    whisper_model: str = "large-v3-turbo"
    compute_type: str = "int8_float16"
    use_vad: bool = False
    passed: bool = True
    provenance: EnvironmentProvenance | None = None
    summaries: list[AsrSummaryRow] = Field(default_factory=_empty_asr_summaries)
    results: list[AsrClipResult] = Field(default_factory=_empty_asr_results)


def _is_ignored_punct_or_symbol(ch: str) -> bool:
    category = unicodedata.category(ch)
    return category[0] in ("P", "S", "C")


def _normalize_for_cer(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    chars: list[str] = []
    for ch in normalized:
        if ch.isspace() or _is_ignored_punct_or_symbol(ch):
            continue
        chars.append(ch.lower())
    return "".join(chars)


def _tokenize_for_wer(text: str) -> list[str]:
    normalized = unicodedata.normalize("NFKC", text)
    buf: list[str] = []
    for ch in normalized:
        if _is_ignored_punct_or_symbol(ch):
            buf.append(" ")
        else:
            buf.append(ch.lower())
    return "".join(buf).split()


def _levenshtein_ops(
    reference: Sequence[str],
    hypothesis: Sequence[str],
) -> tuple[int, int, int, int]:
    m = len(reference)
    n = len(hypothesis)
    dp: list[list[int]] = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        dp[i][0] = i
    for j in range(1, n + 1):
        dp[0][j] = j

    for i in range(1, m + 1):
        ref_item = reference[i - 1]
        row = dp[i]
        prev_row = dp[i - 1]
        for j in range(1, n + 1):
            cost = 0 if ref_item == hypothesis[j - 1] else 1
            sub_cost = prev_row[j - 1] + cost
            del_cost = prev_row[j] + 1
            ins_cost = row[j - 1] + 1
            row[j] = min(sub_cost, del_cost, ins_cost)

    subs = 0
    dels = 0
    ins = 0
    i = m
    j = n
    while i > 0 or j > 0:
        if (
            i > 0
            and j > 0
            and reference[i - 1] == hypothesis[j - 1]
            and dp[i][j] == dp[i - 1][j - 1]
        ):
            i -= 1
            j -= 1
        elif i > 0 and j > 0 and dp[i][j] == dp[i - 1][j - 1] + 1:
            subs += 1
            i -= 1
            j -= 1
        elif i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            dels += 1
            i -= 1
        else:
            ins += 1
            j -= 1

    return dp[m][n], subs, dels, ins


def compute_cer_details(reference: str, hypothesis: str) -> tuple[float, int, int, int, int, int]:
    ref = _normalize_for_cer(reference)
    hyp = _normalize_for_cer(hypothesis)
    if not ref:
        cer = 0.0 if not hyp else 1.0
        return cer, len(hyp), 0, 0, 0, len(hyp)
    dist, subs, dels, ins = _levenshtein_ops(ref, hyp)
    return round(dist / len(ref), 6), dist, len(ref), subs, dels, ins


def compute_cer(reference: str, hypothesis: str) -> float:
    cer, _, _, _, _, _ = compute_cer_details(reference, hypothesis)
    return cer


def compute_wer(reference: str, hypothesis: str) -> float:
    ref_tokens = _tokenize_for_wer(reference)
    hyp_tokens = _tokenize_for_wer(hypothesis)
    if not ref_tokens:
        return 0.0 if not hyp_tokens else 1.0
    dist, _, _, _ = _levenshtein_ops(ref_tokens, hyp_tokens)
    return round(dist / len(ref_tokens), 6)


def is_wer_applicable(language: str) -> bool:
    return language in _SPACED_WER_LANGUAGES


def classify_asr_error(reference: str, hypothesis: str) -> AsrErrorType:
    ref = _normalize_for_cer(reference)
    hyp = _normalize_for_cer(hypothesis)
    _, subs, dels, ins = _levenshtein_ops(ref, hyp)
    if subs == 0 and dels == 0 and ins == 0:
        return "exact"
    if subs > 0 and dels == 0 and ins == 0:
        return "substitution"
    if dels > 0 and subs == 0 and ins == 0:
        return "deletion"
    if ins > 0 and subs == 0 and dels == 0:
        return "insertion"
    return "mixed"


def _katakana_to_hiragana(text: str) -> str:
    out: list[str] = []
    for ch in text:
        cp = ord(ch)
        if 0x30A1 <= cp <= 0x30F6:
            out.append(chr(cp - 0x60))
        else:
            out.append(ch)
    return "".join(out)


def _normalize_reading(reading: str, language: LanguageCode) -> str:
    if language == "zh":
        return " ".join(reading.strip().lower().split())
    if language == "ja":
        compact = "".join(reading.split())
        return _katakana_to_hiragana(compact).lower()
    compact = "".join(reading.replace("-", "").split())
    return compact.lower()


def _segment_reading(segment: DictSegment, language: LanguageCode) -> str:
    if language == "zh":
        return segment.reading or segment.pinyin
    if language == "ja":
        if segment.reading:
            return segment.reading
        if not contains_kanji(segment.text):
            return _katakana_to_hiragana(segment.text)
        return ""
    return segment.romanization or segment.reading or segment.pinyin


def _segment_lemma(segment: DictSegment, language: LanguageCode) -> str:
    if segment.lemma:
        return segment.lemma
    if language == "zh" and segment.simplified:
        return segment.simplified
    return segment.text


def _find_target_span(sentence: str, target_surface: str, occurrence: int = 0) -> tuple[int, int]:
    start = -1
    cursor = 0
    for _ in range(occurrence + 1):
        start = sentence.find(target_surface, cursor)
        if start == -1:
            raise ValueError(
                f"target_surface {target_surface!r} (occurrence={occurrence}) "
                f"not found in sentence {sentence!r}"
            )
        cursor = start + 1
    return start, start + len(target_surface)


def _case_overlaps_fallback(case: NlpTestCase, fallback_keys: frozenset[str]) -> bool:
    if case.target_surface in fallback_keys:
        return True
    return any(lemma in fallback_keys for lemma in case.expected_lemmas)


def _evaluate_nlp_case(
    case: NlpTestCase,
    segments: list[DictSegment],
    latency_ms: float,
    in_fallback: bool = False,
) -> NlpCaseResult:
    target_start, target_end = _find_target_span(
        case.sentence,
        case.target_surface,
        case.occurrence,
    )
    overlapping = [
        seg for seg in segments if seg.start_idx < target_end and seg.end_idx > target_start
    ]
    contained = [
        seg for seg in overlapping if seg.start_idx >= target_start and seg.end_idx <= target_end
    ]
    clean_span = (
        bool(contained)
        and len(contained) == len(overlapping)
        and contained[0].start_idx == target_start
        and contained[-1].end_idx == target_end
    )

    reading_segments = contained if clean_span else overlapping
    reading_parts = [_segment_reading(seg, case.language) for seg in reading_segments]
    if case.language == "zh":
        actual_reading = " ".join(part for part in reading_parts if part)
    else:
        actual_reading = "".join(reading_parts)

    expected_norm = {_normalize_reading(r, case.language) for r in case.expected_readings}
    actual_norm = _normalize_reading(actual_reading, case.language)
    reading_correct = clean_span and (actual_norm in expected_norm)

    eval_segments = contained if contained else overlapping
    actual_lemmas = [_segment_lemma(seg, case.language) for seg in eval_segments]

    expected_lemma_set = set(case.expected_lemmas)
    matched_segments = [
        seg for seg in contained if _segment_lemma(seg, case.language) in expected_lemma_set
    ]
    lemma_correct = bool(matched_segments)

    matched_defs: list[str] = []
    for seg in matched_segments:
        for d in seg.definitions:
            if d not in matched_defs:
                matched_defs.append(d)

    if not matched_defs:
        fallback_defs: list[str] = []
        for seg in eval_segments:
            for d in seg.definitions:
                if d not in fallback_defs:
                    fallback_defs.append(d)
        actual_definitions = fallback_defs[:4]
        definition_hit = False
    else:
        actual_definitions = matched_defs[:4]
        if case.expected_def_keywords:
            joined = " ".join(matched_defs).lower()
            definition_hit = any(kw.lower() in joined for kw in case.expected_def_keywords)
        else:
            definition_hit = True

    return NlpCaseResult(
        case_id=case.id,
        language=case.language,
        category=case.category,
        sentence=case.sentence,
        target_surface=case.target_surface,
        expected_readings=list(case.expected_readings),
        actual_reading=actual_reading,
        reading_correct=reading_correct,
        expected_lemmas=list(case.expected_lemmas),
        actual_lemmas=actual_lemmas,
        lemma_correct=lemma_correct,
        definition_hit=definition_hit,
        actual_definitions=actual_definitions,
        latency_ms=round(latency_ms, 4),
        in_fallback=in_fallback,
    )


def _load_zh_dictionary(
    models_root: Path,
    auto_download: bool,
    disable_fallback: bool = False,
) -> CedictDictionary:
    cedict_path = models_root / "cedict_ts.u8"
    dictionary = CedictDictionary(
        cedict_path=cedict_path,
        auto_download=auto_download,
        disable_fallback=disable_fallback,
    )
    if cedict_path.exists():
        dictionary.load_from_file(cedict_path)
    return dictionary


def _is_jmdict_v2_index(path: Path) -> bool:
    try:
        with path.open("r", encoding="utf-8") as fh:
            head = fh.read(64)
        return '"_version": 2' in head or '"_version":2' in head
    except OSError:
        return False


def _load_ja_dictionary(
    models_root: Path,
    auto_download: bool,
    disable_fallback: bool = False,
    analyzer_mode: AnalyzerMode = "modern",
) -> JapaneseDictionary:
    dictionary = JapaneseDictionary(
        models_root=models_root,
        auto_download=auto_download,
        disable_fallback=disable_fallback,
        analyzer_mode=analyzer_mode,
    )
    index_path = models_root / "jmdict_index.json"
    gz_path = models_root / "JMdict_e.gz"
    if index_path.exists() and (_is_jmdict_v2_index(index_path) or not gz_path.exists()):
        dictionary.load_from_index_json(index_path)
    elif gz_path.exists():
        dictionary.load_from_gz(gz_path, write_cache=True)
    return dictionary


def _load_ko_dictionary(
    models_root: Path,
    auto_download: bool,
    disable_fallback: bool = False,
    analyzer_mode: AnalyzerMode = "modern",
) -> KoreanDictionary:
    dictionary = KoreanDictionary(
        models_root=models_root,
        auto_download=auto_download,
        disable_fallback=disable_fallback,
        analyzer_mode=analyzer_mode,
    )
    tsv_path = models_root / "kengdic.tsv"
    if tsv_path.exists():
        dictionary.load_from_file(tsv_path)
    return dictionary


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    return round(float(np.percentile(np.asarray(values, dtype=np.float64), pct)), 4)


def run_nlp_eval(
    models_root: Path,
    suite_path: Path,
    version_tag: str,
    auto_download: bool = False,
    disable_fallback: bool = False,
    analyzer_mode: AnalyzerMode = "modern",
) -> NlpEvalReport:
    suite = NlpEvalSuite.model_validate_json(suite_path.read_text(encoding="utf-8"))

    zh_dict = _load_zh_dictionary(
        models_root,
        auto_download=auto_download,
        disable_fallback=disable_fallback,
    )
    ja_dict = _load_ja_dictionary(
        models_root,
        auto_download=auto_download,
        disable_fallback=disable_fallback,
        analyzer_mode=analyzer_mode,
    )
    ko_dict = _load_ko_dictionary(
        models_root,
        auto_download=auto_download,
        disable_fallback=disable_fallback,
        analyzer_mode=analyzer_mode,
    )

    zh_dict.segment_and_lookup("你好")
    ja_dict.segment_and_lookup("今日は食べなかった")
    ko_dict.segment_and_lookup("친구가 먹었어요")

    dictionaries: dict[LanguageCode, CedictDictionary | JapaneseDictionary | KoreanDictionary] = {
        "zh": zh_dict,
        "ja": ja_dict,
        "ko": ko_dict,
    }
    fallback_key_sets: dict[LanguageCode, frozenset[str]] = {
        "zh": fallback_cedict_keys(),
        "ja": fallback_japanese_keys(),
        "ko": fallback_korean_keys(),
    }

    results: list[NlpCaseResult] = []
    by_lang: dict[LanguageCode, list[NlpCaseResult]] = {"zh": [], "ja": [], "ko": []}

    for case in suite.cases:
        dictionary = dictionaries[case.language]
        in_fallback = _case_overlaps_fallback(case, fallback_key_sets[case.language])
        t0 = time.perf_counter()
        segments = dictionary.segment_and_lookup(case.sentence)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        case_result = _evaluate_nlp_case(case, segments, latency_ms, in_fallback=in_fallback)
        results.append(case_result)
        by_lang[case.language].append(case_result)

    summaries: dict[LanguageCode, LanguageNlpSummary] = {}
    for lang in cast(tuple[LanguageCode, ...], ("zh", "ja", "ko")):
        lang_results = by_lang[lang]
        dictionary = dictionaries[lang]
        backend_name = dictionary.backend_name
        total = len(lang_results)
        if total == 0:
            reading_rate = 0.0
            lemma_rate = 0.0
            gloss_rate = 0.0
            latencies: list[float] = []
            overlap_count = 0
        else:
            reading_rate = round(sum(1 for r in lang_results if r.reading_correct) / total, 4)
            lemma_rate = round(sum(1 for r in lang_results if r.lemma_correct) / total, 4)
            gloss_rate = round(sum(1 for r in lang_results if r.definition_hit) / total, 4)
            latencies = [r.latency_ms for r in lang_results]
            overlap_count = sum(1 for r in lang_results if r.in_fallback)

        failures = [
            r
            for r in lang_results
            if not (r.reading_correct and r.lemma_correct and r.definition_hit)
        ]
        summaries[lang] = LanguageNlpSummary(
            language=lang,
            backend_name=backend_name,
            dictionary_ready=dictionary.is_ready,
            dictionary_entries=dictionary.entry_count,
            total_cases=total,
            reading_match_rate=reading_rate,
            lemma_hit_rate=lemma_rate,
            gloss_keyword_coverage=gloss_rate,
            fallback_overlap_count=overlap_count,
            p50_ms=_percentile(latencies, 50.0),
            p99_ms=_percentile(latencies, 99.0),
            failure_samples=failures[:15],
        )

    return NlpEvalReport(
        version_tag=version_tag,
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        suite_path=str(suite_path),
        total_cases=len(results),
        disable_fallback=disable_fallback,
        analyzer_mode=analyzer_mode,
        provenance=collect_environment_provenance(models_root=models_root),
        languages=summaries,
        results=results,
    )


def _decode_local_audio_ffmpeg(
    audio_path: Path,
    audio_filter: EvalAudioFilterMode = "none",
) -> NDArray[np.float32]:
    ffmpeg_bin = resolve_ffmpeg_binary()
    if ffmpeg_bin == "ffmpeg" and ffmpeg_source_label() == "missing":
        raise RuntimeError("ffmpeg not found on PATH or via imageio-ffmpeg")

    if audio_filter not in EVAL_AUDIO_FILTER_ARGS:
        raise ValueError(f"Unsupported audio filter: {audio_filter!r}")

    cmd: list[str] = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(audio_path),
        "-vn",
        *EVAL_AUDIO_FILTER_ARGS[audio_filter],
    ]

    cmd.extend(
        [
            "-ac",
            "1",
            "-ar",
            str(TARGET_SAMPLE_RATE),
            "-f",
            "s16le",
            "pipe:1",
        ]
    )

    proc = subprocess.run(cmd, capture_output=True, timeout=60, check=False)
    if proc.returncode != 0 and not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(err or f"ffmpeg exited with code {proc.returncode}")

    usable = (len(proc.stdout) // 2) * 2
    if usable == 0:
        return np.empty(0, dtype=np.float32)
    return np.frombuffer(proc.stdout[:usable], dtype=np.int16).astype(np.float32) / 32768.0


def _apply_eval_vad(
    samples: NDArray[np.float32],
    models_root: Path,
) -> NDArray[np.float32]:
    vad_path = models_root / "silero_vad.onnx"
    if not vad_path.is_file():
        raise FileNotFoundError(f"Silero VAD model not found at {vad_path}")
    vad_config: Any = _sherpa.VadModelConfig()
    vad_config.silero_vad.model = str(vad_path)
    vad_config.silero_vad.threshold = 0.5
    vad_config.silero_vad.min_silence_duration = 0.25
    vad_config.silero_vad.min_speech_duration = 0.1
    vad_config.sample_rate = TARGET_SAMPLE_RATE
    vad: Any = _sherpa.VoiceActivityDetector(vad_config, buffer_size_in_seconds=60.0)
    window = 512
    for offset in range(0, samples.size, window):
        vad.accept_waveform(samples[offset : offset + window].tolist())
    vad.flush()
    chunks: list[NDArray[np.float32]] = []
    while not vad.empty():
        seg = vad.front
        chunks.append(np.asarray(seg.samples, dtype=np.float32))
        vad.pop()
    if not chunks:
        return samples
    return np.concatenate(chunks)


def _resolve_eval_filter(raw: str) -> EvalAudioFilterMode:
    if raw == "none":
        return "none"
    if raw == "bandpass":
        return "bandpass"
    if raw == "dynaudnorm":
        return "dynaudnorm"
    if raw == "speech":
        return "speech"
    raise ValueError(f"Unsupported audio filter: {raw!r}")


def _build_eval_transcriber(
    engine_name: str,
    models_root: Path,
    whisper_model: str,
    compute_type: str,
) -> Transcriber:
    if engine_name == "whisper-cuda" and compute_type != "int8_float16":
        return WhisperCudaTranscriber(
            model_size=whisper_model,
            device="cuda",
            compute_type=compute_type,
            language="zh",
        )
    engine_choice = cast(EngineChoice, engine_name)
    _, transcriber = create_transcriber(
        engine=engine_choice,
        models_root=models_root,
        whisper_model=whisper_model,
        language="zh",
    )
    return transcriber


def run_asr_eval(
    models_root: Path,
    manifest_path: Path,
    engines: list[str],
    audio_filters: Sequence[str] | None = None,
    version_tag: str = "dev",
    audio_filter: EvalAudioFilterMode = "none",
    whisper_model: str = "large-v3-turbo",
    compute_type: str = "int8_float16",
    use_vad: bool = False,
) -> AsrEvalReport:
    manifest = AsrManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    manifest_dir = manifest_path.parent
    raw_filters: Sequence[str] = [audio_filter] if audio_filters is None else audio_filters
    resolved_filters: list[EvalAudioFilterMode] = [
        _resolve_eval_filter(item) for item in raw_filters
    ]

    transcribers: dict[str, Transcriber] = {
        engine_name: _build_eval_transcriber(
            engine_name=engine_name,
            models_root=models_root,
            whisper_model=whisper_model,
            compute_type=compute_type,
        )
        for engine_name in engines
    }

    pcm_cache: dict[
        tuple[str, EvalAudioFilterMode],
        tuple[NDArray[np.float32] | None, float, str],
    ] = {}
    results: list[AsrClipResult] = []

    for active_filter in resolved_filters:
        for clip in manifest.clips:
            raw_path = Path(clip.audio_path)
            resolved_path = raw_path if raw_path.is_absolute() else (manifest_dir / raw_path)
            cache_key = (clip.id, active_filter)
            cached = pcm_cache.get(cache_key)
            if cached is None:
                t_dec = time.perf_counter()
                try:
                    decoded = _decode_local_audio_ffmpeg(resolved_path, audio_filter=active_filter)
                    decode_filter_ms = (time.perf_counter() - t_dec) * 1000.0
                    if decoded.size == 0:
                        cached = (None, decode_filter_ms, "empty audio decode (0 samples)")
                    else:
                        cached = (decoded, decode_filter_ms, "")
                except Exception as exc:
                    decode_filter_ms = (time.perf_counter() - t_dec) * 1000.0
                    cached = (None, decode_filter_ms, str(exc) or "audio decode failed")
                pcm_cache[cache_key] = cached

            samples, decode_filter_ms, decode_err = cached
            wer_ok = is_wer_applicable(clip.language)

            if samples is None or samples.size == 0:
                ref_norm_len = len(_normalize_for_cer(clip.reference_text))
                for engine_name in engines:
                    results.append(
                        AsrClipResult(
                            clip_id=clip.id,
                            language=clip.language,
                            condition_tag=clip.condition_tag,
                            engine=engine_name,
                            audio_filter=active_filter,
                            status="decode_failed",
                            error_message=decode_err or "empty audio decode (0 samples)",
                            cer=None,
                            wer=None,
                            wer_applicable=wer_ok,
                            ref_char_count=ref_norm_len,
                            edit_distance=0,
                            substitutions=0,
                            deletions=0,
                            insertions=0,
                            substitution_rate=0.0,
                            deletion_rate=0.0,
                            insertion_rate=0.0,
                            inference_rtf=None,
                            pipeline_rtf=None,
                            rtf=None,
                            decode_filter_ms=round(decode_filter_ms, 2),
                            vad_ms=0.0,
                            inference_ms=0.0,
                            pipeline_ms=round(decode_filter_ms, 2),
                            decode_ms=0.0,
                            audio_sec=0.0,
                            error_type="decode_failed",
                            passes_latency_gate=False,
                        )
                    )
                continue

            audio_sec = float(samples.size) / float(TARGET_SAMPLE_RATE)
            vad_ms = 0.0
            eval_samples = samples
            if use_vad:
                t_vad = time.perf_counter()
                eval_samples = _apply_eval_vad(samples, models_root)
                vad_ms = (time.perf_counter() - t_vad) * 1000.0

            for engine_name in engines:
                transcriber = transcribers[engine_name]
                t0 = time.perf_counter()
                out = transcriber.transcribe(eval_samples, language=clip.language)
                inference_ms = (time.perf_counter() - t0) * 1000.0
                pipeline_ms = decode_filter_ms + vad_ms + inference_ms
                inference_rtf = (inference_ms / 1000.0) / audio_sec
                pipeline_rtf = (pipeline_ms / 1000.0) / audio_sec

                cer, dist, ref_len, subs, dels, ins = compute_cer_details(
                    clip.reference_text,
                    out.text,
                )
                sub_rate = round(subs / ref_len, 6) if ref_len > 0 else 0.0
                del_rate = round(dels / ref_len, 6) if ref_len > 0 else 0.0
                ins_rate = round(ins / ref_len, 6) if ref_len > 0 else 0.0
                wer_val = compute_wer(clip.reference_text, out.text) if wer_ok else None
                err_type = classify_asr_error(clip.reference_text, out.text)

                results.append(
                    AsrClipResult(
                        clip_id=clip.id,
                        language=clip.language,
                        condition_tag=clip.condition_tag,
                        engine=engine_name,
                        audio_filter=active_filter,
                        status="ok",
                        error_message="",
                        cer=cer,
                        wer=wer_val,
                        wer_applicable=wer_ok,
                        ref_char_count=ref_len,
                        edit_distance=dist,
                        substitutions=subs,
                        deletions=dels,
                        insertions=ins,
                        substitution_rate=sub_rate,
                        deletion_rate=del_rate,
                        insertion_rate=ins_rate,
                        inference_rtf=round(inference_rtf, 4),
                        pipeline_rtf=round(pipeline_rtf, 4),
                        rtf=round(inference_rtf, 4),
                        decode_filter_ms=round(decode_filter_ms, 2),
                        vad_ms=round(vad_ms, 2),
                        inference_ms=round(inference_ms, 2),
                        pipeline_ms=round(pipeline_ms, 2),
                        decode_ms=round(inference_ms, 2),
                        audio_sec=round(audio_sec, 3),
                        error_type=err_type,
                        passes_latency_gate=pipeline_rtf < ASR_LATENCY_GATE_RTF,
                    )
                )

    summaries: list[AsrSummaryRow] = []
    for engine_name in engines:
        for active_filter in resolved_filters:
            for lang in cast(tuple[LanguageCode, ...], ("zh", "ja", "ko")):
                subset = [
                    r
                    for r in results
                    if r.engine == engine_name
                    and r.audio_filter == active_filter
                    and r.language == lang
                ]
                if not subset:
                    continue
                total_count = len(subset)
                valid = [r for r in subset if r.status == "ok"]
                failed_count = total_count - len(valid)
                wer_ok = is_wer_applicable(lang)

                if valid:
                    valid_count = len(valid)
                    total_ref_chars = sum(r.ref_char_count for r in valid)
                    total_edits = sum(r.edit_distance for r in valid)
                    total_subs = sum(r.substitutions for r in valid)
                    total_dels = sum(r.deletions for r in valid)
                    total_ins = sum(r.insertions for r in valid)

                    corpus_cer = (
                        round(total_edits / total_ref_chars, 6)
                        if total_ref_chars > 0
                        else 0.0
                    )
                    macro_cer = round(
                        sum(r.cer for r in valid if r.cer is not None) / valid_count,
                        6,
                    )
                    sub_rate = (
                        round(total_subs / total_ref_chars, 6)
                        if total_ref_chars > 0
                        else 0.0
                    )
                    del_rate = (
                        round(total_dels / total_ref_chars, 6)
                        if total_ref_chars > 0
                        else 0.0
                    )
                    ins_rate = (
                        round(total_ins / total_ref_chars, 6)
                        if total_ref_chars > 0
                        else 0.0
                    )

                    wer_vals = [r.wer for r in valid if r.wer is not None]
                    mean_wer: float | None = (
                        round(sum(wer_vals) / len(wer_vals), 6)
                        if wer_ok and wer_vals
                        else None
                    )

                    inf_rtfs = [r.inference_rtf for r in valid if r.inference_rtf is not None]
                    pipe_rtfs = [r.pipeline_rtf for r in valid if r.pipeline_rtf is not None]
                    mean_inf_rtf: float | None = round(sum(inf_rtfs) / len(inf_rtfs), 4)
                    p95_inf_rtf: float | None = _percentile(inf_rtfs, 95.0)
                    mean_pipe_rtf: float | None = round(sum(pipe_rtfs) / len(pipe_rtfs), 4)
                    p95_pipe_val = _percentile(pipe_rtfs, 95.0)
                    p95_pipe_rtf: float | None = p95_pipe_val
                    pass_rate = round(
                        sum(1 for r in subset if r.passes_latency_gate) / total_count,
                        4,
                    )
                    row_passed = failed_count == 0 and p95_pipe_val < ASR_LATENCY_GATE_RTF
                else:
                    valid_count = 0
                    corpus_cer = None
                    macro_cer = None
                    sub_rate = None
                    del_rate = None
                    ins_rate = None
                    mean_wer = None
                    mean_inf_rtf = None
                    p95_inf_rtf = None
                    mean_pipe_rtf = None
                    p95_pipe_rtf = None
                    pass_rate = 0.0
                    row_passed = False

                summaries.append(
                    AsrSummaryRow(
                        engine=engine_name,
                        audio_filter=active_filter,
                        language=lang,
                        clip_count=total_count,
                        valid_clip_count=valid_count,
                        failed_decode_count=failed_count,
                        corpus_cer=corpus_cer,
                        macro_cer=macro_cer,
                        mean_cer=macro_cer,
                        substitution_rate=sub_rate,
                        deletion_rate=del_rate,
                        insertion_rate=ins_rate,
                        wer_applicable=wer_ok,
                        mean_wer=mean_wer,
                        mean_inference_rtf=mean_inf_rtf,
                        p95_inference_rtf=p95_inf_rtf,
                        mean_pipeline_rtf=mean_pipe_rtf,
                        p95_pipeline_rtf=p95_pipe_rtf,
                        mean_rtf=mean_inf_rtf,
                        p95_rtf=p95_inf_rtf,
                        latency_gate_pass_rate=pass_rate,
                        passes_latency_gate=row_passed,
                        passed=row_passed,
                    )
                )

    overall_passed = bool(summaries) and all(row.passed for row in summaries)
    return AsrEvalReport(
        version_tag=version_tag,
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        manifest_clip_count=len(manifest.clips),
        latency_gate_rtf=ASR_LATENCY_GATE_RTF,
        engines=list(engines),
        audio_filters=[str(item) for item in resolved_filters],
        whisper_model=whisper_model,
        compute_type=compute_type,
        use_vad=use_vad,
        passed=overall_passed,
        provenance=collect_environment_provenance(models_root=models_root),
        summaries=summaries,
        results=results,
    )


def _fmt_pct(value: float) -> str:
    return f"{value * 100.0:.1f}%"


def _fmt_opt_pct(value: float | None) -> str:
    return "n/a" if value is None else _fmt_pct(value)


def _fmt_opt_rtf(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.4f}"


def _fmt_pct_delta(before: float, after: float) -> str:
    delta_pp = (after - before) * 100.0
    sign = "+" if delta_pp >= 0.0 else ""
    return f"{_fmt_pct(before)} -> {_fmt_pct(after)} ({sign}{delta_pp:.1f} pp)"


def _fmt_ms_delta(before: float, after: float) -> str:
    delta_ms = after - before
    sign = "+" if delta_ms >= 0.0 else ""
    return f"{before:.3f} ms -> {after:.3f} ms ({sign}{delta_ms:.3f} ms)"


def format_eval_markdown(
    report: NlpEvalReport,
    baseline: NlpEvalReport | None = None,
) -> str:
    lines: list[str] = []
    if baseline is None:
        lines.append(f"# CJK NLP Benchmark Scorecard (`{report.version_tag}`)")
        lines.append("")
        lines.append(f"- **Generated:** `{report.generated_at}`")
        lines.append(f"- **Analyzer Mode:** `{report.analyzer_mode}`")
        lines.append(f"- **Fallback Overlay Disabled:** `{report.disable_fallback}`")
        lines.append(f"- **Total Cases:** `{report.total_cases}`")
        lines.append("")
        lines.append(
            "| Language | Backend | Dict Entries | Cases | Fallback Overlap | "
            "Reading Match | Lemma Hit | Gloss Coverage | p50 (ms) | p99 (ms) |"
        )
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for lang in cast(tuple[LanguageCode, ...], ("zh", "ja", "ko")):
            s = report.languages.get(lang)
            if s is None:
                continue
            lines.append(
                f"| `{lang}` | `{s.backend_name}` | {s.dictionary_entries:,} | {s.total_cases} | "
                f"{s.fallback_overlap_count}/{s.total_cases} | "
                f"{_fmt_pct(s.reading_match_rate)} | {_fmt_pct(s.lemma_hit_rate)} | "
                f"{_fmt_pct(s.gloss_keyword_coverage)} | {s.p50_ms:.3f} | {s.p99_ms:.3f} |"
            )

        if report.total_cases > 0:
            all_reading = sum(1 for r in report.results if r.reading_correct) / report.total_cases
            all_lemma = sum(1 for r in report.results if r.lemma_correct) / report.total_cases
            all_def = sum(1 for r in report.results if r.definition_hit) / report.total_cases
            all_overlap = sum(1 for r in report.results if r.in_fallback)
            all_lat = [r.latency_ms for r in report.results]
            lines.append(
                f"| **Overall** | — | — | **{report.total_cases}** | "
                f"**{all_overlap}/{report.total_cases}** | "
                f"**{_fmt_pct(all_reading)}** | **{_fmt_pct(all_lemma)}** | "
                f"**{_fmt_pct(all_def)}** | **{_percentile(all_lat, 50.0):.3f}** | "
                f"**{_percentile(all_lat, 99.0):.3f}** |"
            )
    else:
        lines.append(
            f"# CJK NLP Benchmark Delta (`{baseline.version_tag}` -> `{report.version_tag}`)"
        )
        lines.append("")
        lines.append(f"- **Baseline:** `{baseline.version_tag}` ({baseline.generated_at})")
        lines.append(f"- **Candidate:** `{report.version_tag}` ({report.generated_at})")
        lines.append(f"- **Total Cases:** `{report.total_cases}`")
        lines.append("")
        lines.append(
            "| Language | Backend (Before -> After) | Reading Match | "
            "Lemma Hit | Gloss Coverage | p50 (ms) | p99 (ms) |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for lang in cast(tuple[LanguageCode, ...], ("zh", "ja", "ko")):
            before = baseline.languages.get(lang)
            after = report.languages.get(lang)
            if before is None or after is None:
                continue
            lines.append(
                f"| `{lang}` | `{before.backend_name}` -> `{after.backend_name}` | "
                f"{_fmt_pct_delta(before.reading_match_rate, after.reading_match_rate)} | "
                f"{_fmt_pct_delta(before.lemma_hit_rate, after.lemma_hit_rate)} | "
                f"{_fmt_pct_delta(before.gloss_keyword_coverage, after.gloss_keyword_coverage)} | "
                f"{_fmt_ms_delta(before.p50_ms, after.p50_ms)} | "
                f"{_fmt_ms_delta(before.p99_ms, after.p99_ms)} |"
            )

        if baseline.total_cases > 0 and report.total_cases > 0:
            b_read = sum(1 for r in baseline.results if r.reading_correct) / baseline.total_cases
            a_read = sum(1 for r in report.results if r.reading_correct) / report.total_cases
            b_lem = sum(1 for r in baseline.results if r.lemma_correct) / baseline.total_cases
            a_lem = sum(1 for r in report.results if r.lemma_correct) / report.total_cases
            b_def = sum(1 for r in baseline.results if r.definition_hit) / baseline.total_cases
            a_def = sum(1 for r in report.results if r.definition_hit) / report.total_cases
            b_p50 = _percentile([r.latency_ms for r in baseline.results], 50.0)
            a_p50 = _percentile([r.latency_ms for r in report.results], 50.0)
            b_p99 = _percentile([r.latency_ms for r in baseline.results], 99.0)
            a_p99 = _percentile([r.latency_ms for r in report.results], 99.0)
            lines.append(
                f"| **Overall** | — | **{_fmt_pct_delta(b_read, a_read)}** | "
                f"**{_fmt_pct_delta(b_lem, a_lem)}** | "
                f"**{_fmt_pct_delta(b_def, a_def)}** | "
                f"**{_fmt_ms_delta(b_p50, a_p50)}** | **{_fmt_ms_delta(b_p99, a_p99)}** |"
            )

    lines.append("")
    lines.append("## Diagnostic Failure Samples")
    lines.append("")
    any_failures = False
    for lang in cast(tuple[LanguageCode, ...], ("zh", "ja", "ko")):
        summary = report.languages.get(lang)
        if summary is None or not summary.failure_samples:
            continue
        any_failures = True
        lines.append(f"### `{lang}` (`{summary.backend_name}`)")
        lines.append("")
        lines.append(
            "| Case | Category | Target | Expected Reading -> Actual | "
            "Expected Lemma -> Actual | Gloss Hit |"
        )
        lines.append("| --- | --- | --- | --- | --- | :---: |")
        for fail in summary.failure_samples:
            exp_r = " / ".join(fail.expected_readings)
            exp_l = " / ".join(fail.expected_lemmas)
            act_l = ", ".join(fail.actual_lemmas) if fail.actual_lemmas else "—"
            act_r = fail.actual_reading or "—"
            r_mark = "OK" if fail.reading_correct else "MISS"
            l_mark = "OK" if fail.lemma_correct else "MISS"
            d_mark = "OK" if fail.definition_hit else "MISS"
            lines.append(
                f"| `{fail.case_id}` | `{fail.category}` | `{fail.target_surface}` | "
                f"`{exp_r}` -> `{act_r}` ({r_mark}) | "
                f"`{exp_l}` -> `{act_l}` ({l_mark}) | {d_mark} |"
            )
        lines.append("")

    if not any_failures:
        lines.append("All regression cases passed.")
        lines.append("")

    return "\n".join(lines)


def format_asr_eval_markdown(report: AsrEvalReport) -> str:
    lines: list[str] = [
        f"# ASR Benchmark Scorecard (`{report.version_tag}`)",
        "",
        f"- **Generated:** `{report.generated_at}`",
        f"- **Clips Evaluated:** `{report.manifest_clip_count}`",
        (
            f"- **Latency Gate:** `Pipeline p95 RTF < {report.latency_gate_rtf:.2f}`"
            " & `0 decode failures`"
        ),
        f"- **Overall Gate:** `{'PASS' if report.passed else 'FAIL'}`",
        "",
        "| Engine | Filter | Lang | Valid/Total | Corpus CER | Macro CER | "
        "Sub/Del/Ins | Mean WER | Inf p95 RTF | Pipe p95 RTF | Gate |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for row in report.summaries:
        gate = "PASS" if row.passed else "FAIL"
        sdi = (
            f"{_fmt_opt_pct(row.substitution_rate)} / "
            f"{_fmt_opt_pct(row.deletion_rate)} / "
            f"{_fmt_opt_pct(row.insertion_rate)}"
        )
        lines.append(
            f"| `{row.engine}` | `{row.audio_filter}` | `{row.language}` | "
            f"{row.valid_clip_count}/{row.clip_count} | "
            f"{_fmt_opt_pct(row.corpus_cer)} | {_fmt_opt_pct(row.macro_cer)} | "
            f"{sdi} | {_fmt_opt_pct(row.mean_wer)} | "
            f"{_fmt_opt_rtf(row.p95_inference_rtf)} | {_fmt_opt_rtf(row.p95_pipeline_rtf)} | "
            f"{gate} |"
        )
    lines.append("")
    return "\n".join(lines)


def load_nlp_eval_report(path: Path) -> NlpEvalReport:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return NlpEvalReport.model_validate(raw)
