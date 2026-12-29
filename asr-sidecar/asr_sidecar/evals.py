from __future__ import annotations

import json
import subprocess
import time
import unicodedata
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field

from .audio import TARGET_SAMPLE_RATE
from .dictionary import CedictDictionary
from .japanese import JapaneseDictionary, contains_kanji
from .korean import KoreanDictionary
from .languages import LanguageCode
from .media import (
    AUDIO_FILTER_ARGS,
    AudioFilterMode,
    ffmpeg_source_label,
    resolve_ffmpeg_binary,
)
from .protocol import DictSegment
from .transcriber import EngineChoice, Transcriber, create_transcriber

ASR_LATENCY_GATE_RTF = 0.25

AsrErrorType = Literal["exact", "substitution", "deletion", "insertion", "mixed"]
AsrConditionTag = Literal[
    "clean_dialogue",
    "ost_background",
    "fast_overlap",
    "whisper",
    "slang_neologism",
]


def _empty_str_list() -> list[str]:
    return []


def _empty_case_results() -> list[NlpCaseResult]:
    return []


def _empty_asr_results() -> list[AsrClipResult]:
    return []


def _empty_asr_summaries() -> list[AsrSummaryRow]:
    return []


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


class LanguageNlpSummary(BaseModel):
    model_config = ConfigDict(strict=True)

    language: LanguageCode
    backend_name: str
    dictionary_ready: bool
    dictionary_entries: int = Field(ge=0)
    total_cases: int = Field(ge=0)
    reading_accuracy: float = Field(ge=0.0, le=1.0)
    lemma_recall: float = Field(ge=0.0, le=1.0)
    definition_hit_rate: float = Field(ge=0.0, le=1.0)
    p50_ms: float = Field(ge=0.0)
    p99_ms: float = Field(ge=0.0)
    failure_samples: list[NlpCaseResult] = Field(default_factory=_empty_case_results)


class NlpEvalReport(BaseModel):
    model_config = ConfigDict(strict=True)

    version_tag: str
    generated_at: str
    suite_path: str
    total_cases: int = Field(ge=0)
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


class AsrClipResult(BaseModel):
    model_config = ConfigDict(strict=True)

    clip_id: str
    language: LanguageCode
    condition_tag: AsrConditionTag
    engine: str
    audio_filter: str
    cer: float = Field(ge=0.0)
    wer: float = Field(ge=0.0)
    rtf: float = Field(ge=0.0)
    decode_ms: float = Field(ge=0.0)
    audio_sec: float = Field(ge=0.0)
    error_type: AsrErrorType
    passes_latency_gate: bool


class AsrSummaryRow(BaseModel):
    model_config = ConfigDict(strict=True)

    engine: str
    audio_filter: str
    language: LanguageCode
    clip_count: int = Field(ge=0)
    mean_cer: float = Field(ge=0.0)
    mean_wer: float = Field(ge=0.0)
    mean_rtf: float = Field(ge=0.0)
    p95_rtf: float = Field(ge=0.0)
    latency_gate_pass_rate: float = Field(ge=0.0, le=1.0)
    passes_latency_gate: bool


class AsrEvalReport(BaseModel):
    model_config = ConfigDict(strict=True)

    version_tag: str
    generated_at: str
    manifest_clip_count: int = Field(ge=0)
    latency_gate_rtf: float = ASR_LATENCY_GATE_RTF
    engines: list[str]
    audio_filters: list[str]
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


def compute_cer(reference: str, hypothesis: str) -> float:
    ref = _normalize_for_cer(reference)
    hyp = _normalize_for_cer(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    dist, _, _, _ = _levenshtein_ops(ref, hyp)
    return round(dist / len(ref), 6)


def compute_wer(reference: str, hypothesis: str) -> float:
    ref_tokens = _tokenize_for_wer(reference)
    hyp_tokens = _tokenize_for_wer(hypothesis)
    if not ref_tokens:
        return 0.0 if not hyp_tokens else 1.0
    dist, _, _, _ = _levenshtein_ops(ref_tokens, hyp_tokens)
    return round(dist / len(ref_tokens), 6)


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


def _evaluate_nlp_case(
    case: NlpTestCase,
    segments: list[DictSegment],
    latency_ms: float,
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
    )


def _load_zh_dictionary(models_root: Path, auto_download: bool) -> CedictDictionary:
    cedict_path = models_root / "cedict_ts.u8"
    dictionary = CedictDictionary(cedict_path=cedict_path, auto_download=auto_download)
    if cedict_path.exists():
        dictionary.load_from_file(cedict_path)
    return dictionary


def _load_ja_dictionary(models_root: Path, auto_download: bool) -> JapaneseDictionary:
    dictionary = JapaneseDictionary(models_root=models_root, auto_download=auto_download)
    index_path = models_root / "jmdict_index.json"
    gz_path = models_root / "JMdict_e.gz"
    if index_path.exists():
        dictionary.load_from_index_json(index_path)
    elif gz_path.exists():
        dictionary.load_from_gz(gz_path, write_cache=True)
    return dictionary


def _load_ko_dictionary(models_root: Path, auto_download: bool) -> KoreanDictionary:
    dictionary = KoreanDictionary(models_root=models_root, auto_download=auto_download)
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
) -> NlpEvalReport:
    suite = NlpEvalSuite.model_validate_json(suite_path.read_text(encoding="utf-8"))

    zh_dict = _load_zh_dictionary(models_root, auto_download=auto_download)
    ja_dict = _load_ja_dictionary(models_root, auto_download=auto_download)
    ko_dict = _load_ko_dictionary(models_root, auto_download=auto_download)

    zh_dict.segment_and_lookup("你好")
    ja_dict.segment_and_lookup("今日は食べなかった")
    ko_dict.segment_and_lookup("친구가 먹었어요")

    dictionaries: dict[LanguageCode, CedictDictionary | JapaneseDictionary | KoreanDictionary] = {
        "zh": zh_dict,
        "ja": ja_dict,
        "ko": ko_dict,
    }

    results: list[NlpCaseResult] = []
    by_lang: dict[LanguageCode, list[NlpCaseResult]] = {"zh": [], "ja": [], "ko": []}

    for case in suite.cases:
        dictionary = dictionaries[case.language]
        t0 = time.perf_counter()
        segments = dictionary.segment_and_lookup(case.sentence)
        latency_ms = (time.perf_counter() - t0) * 1000.0
        case_result = _evaluate_nlp_case(case, segments, latency_ms)
        results.append(case_result)
        by_lang[case.language].append(case_result)

    summaries: dict[LanguageCode, LanguageNlpSummary] = {}
    for lang in cast(tuple[LanguageCode, ...], ("zh", "ja", "ko")):
        lang_results = by_lang[lang]
        dictionary = dictionaries[lang]
        backend_name = dictionary.backend_name
        total = len(lang_results)
        if total == 0:
            reading_acc = 0.0
            lemma_rec = 0.0
            def_hit = 0.0
            latencies: list[float] = []
        else:
            reading_acc = round(sum(1 for r in lang_results if r.reading_correct) / total, 4)
            lemma_rec = round(sum(1 for r in lang_results if r.lemma_correct) / total, 4)
            def_hit = round(sum(1 for r in lang_results if r.definition_hit) / total, 4)
            latencies = [r.latency_ms for r in lang_results]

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
            reading_accuracy=reading_acc,
            lemma_recall=lemma_rec,
            definition_hit_rate=def_hit,
            p50_ms=_percentile(latencies, 50.0),
            p99_ms=_percentile(latencies, 99.0),
            failure_samples=failures[:15],
        )

    return NlpEvalReport(
        version_tag=version_tag,
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        suite_path=str(suite_path),
        total_cases=len(results),
        languages=summaries,
        results=results,
    )


def _decode_local_audio_ffmpeg(
    audio_path: Path,
    audio_filter: AudioFilterMode = "none",
) -> NDArray[np.float32]:
    ffmpeg_bin = resolve_ffmpeg_binary()
    if ffmpeg_bin == "ffmpeg" and ffmpeg_source_label() == "missing":
        raise RuntimeError("ffmpeg not found on PATH or via imageio-ffmpeg")

    if audio_filter not in AUDIO_FILTER_ARGS:
        raise ValueError(f"Unsupported audio filter: {audio_filter!r}")

    cmd: list[str] = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(audio_path),
        "-vn",
        *AUDIO_FILTER_ARGS[audio_filter],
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


def run_asr_eval(
    models_root: Path,
    manifest_path: Path,
    engines: list[str],
    audio_filters: Sequence[str] | None = None,
    version_tag: str = "dev",
    audio_filter: AudioFilterMode = "none",
) -> AsrEvalReport:
    manifest = AsrManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    manifest_dir = manifest_path.parent
    raw_filters: Sequence[str] = [audio_filter] if audio_filters is None else audio_filters
    resolved_filters: list[AudioFilterMode] = []
    for item in raw_filters:
        if item == "none":
            resolved_filters.append("none")
        elif item == "speech":
            resolved_filters.append("speech")
        else:
            raise ValueError(f"Unsupported audio filter: {item!r}")

    transcribers: dict[str, Transcriber] = {}
    for engine_name in engines:
        engine_choice = cast(EngineChoice, engine_name)
        _, transcriber = create_transcriber(
            engine=engine_choice,
            models_root=models_root,
            language="zh",
        )
        transcribers[engine_name] = transcriber

    pcm_cache: dict[tuple[str, AudioFilterMode], NDArray[np.float32]] = {}
    results: list[AsrClipResult] = []

    for active_filter in resolved_filters:
        for clip in manifest.clips:
            raw_path = Path(clip.audio_path)
            resolved_path = raw_path if raw_path.is_absolute() else (manifest_dir / raw_path)
            cache_key = (clip.id, active_filter)
            samples = pcm_cache.get(cache_key)
            if samples is None:
                samples = _decode_local_audio_ffmpeg(resolved_path, audio_filter=active_filter)
                pcm_cache[cache_key] = samples

            audio_sec = float(samples.size) / float(TARGET_SAMPLE_RATE)
            for engine_name in engines:
                transcriber = transcribers[engine_name]
                t0 = time.perf_counter()
                out = transcriber.transcribe(samples, language=clip.language)
                decode_ms = (time.perf_counter() - t0) * 1000.0
                rtf = (decode_ms / 1000.0) / audio_sec if audio_sec > 0.0 else 0.0
                cer = compute_cer(clip.reference_text, out.text)
                wer = compute_wer(clip.reference_text, out.text)
                err_type = classify_asr_error(clip.reference_text, out.text)
                results.append(
                    AsrClipResult(
                        clip_id=clip.id,
                        language=clip.language,
                        condition_tag=clip.condition_tag,
                        engine=engine_name,
                        audio_filter=active_filter,
                        cer=cer,
                        wer=wer,
                        rtf=round(rtf, 4),
                        decode_ms=round(decode_ms, 2),
                        audio_sec=round(audio_sec, 3),
                        error_type=err_type,
                        passes_latency_gate=rtf < ASR_LATENCY_GATE_RTF,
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
                count = len(subset)
                mean_cer = round(sum(r.cer for r in subset) / count, 4)
                mean_wer = round(sum(r.wer for r in subset) / count, 4)
                rtfs = [r.rtf for r in subset]
                mean_rtf = round(sum(rtfs) / count, 4)
                p95_rtf = _percentile(rtfs, 95.0)
                pass_rate = round(sum(1 for r in subset if r.passes_latency_gate) / count, 4)
                summaries.append(
                    AsrSummaryRow(
                        engine=engine_name,
                        audio_filter=active_filter,
                        language=lang,
                        clip_count=count,
                        mean_cer=mean_cer,
                        mean_wer=mean_wer,
                        mean_rtf=mean_rtf,
                        p95_rtf=p95_rtf,
                        latency_gate_pass_rate=pass_rate,
                        passes_latency_gate=p95_rtf < ASR_LATENCY_GATE_RTF,
                    )
                )

    return AsrEvalReport(
        version_tag=version_tag,
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        manifest_clip_count=len(manifest.clips),
        latency_gate_rtf=ASR_LATENCY_GATE_RTF,
        engines=list(engines),
        audio_filters=[str(item) for item in resolved_filters],
        summaries=summaries,
        results=results,
    )


def _fmt_pct(value: float) -> str:
    return f"{value * 100.0:.1f}%"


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
        lines.append(f"- **Total Cases:** `{report.total_cases}`")
        lines.append("")
        lines.append(
            "| Language | Backend | Dict Entries | Cases | Reading Acc | "
            "Lemma Recall | Def Hit Rate | p50 (ms) | p99 (ms) |"
        )
        lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for lang in cast(tuple[LanguageCode, ...], ("zh", "ja", "ko")):
            s = report.languages.get(lang)
            if s is None:
                continue
            lines.append(
                f"| `{lang}` | `{s.backend_name}` | {s.dictionary_entries:,} | {s.total_cases} | "
                f"{_fmt_pct(s.reading_accuracy)} | {_fmt_pct(s.lemma_recall)} | "
                f"{_fmt_pct(s.definition_hit_rate)} | {s.p50_ms:.3f} | {s.p99_ms:.3f} |"
            )

        if report.total_cases > 0:
            all_reading = sum(1 for r in report.results if r.reading_correct) / report.total_cases
            all_lemma = sum(1 for r in report.results if r.lemma_correct) / report.total_cases
            all_def = sum(1 for r in report.results if r.definition_hit) / report.total_cases
            all_lat = [r.latency_ms for r in report.results]
            lines.append(
                f"| **Overall** | — | — | **{report.total_cases}** | "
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
            "| Language | Backend (Before -> After) | Reading Acc | "
            "Lemma Recall | Def Hit Rate | p99 (ms) |"
        )
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for lang in cast(tuple[LanguageCode, ...], ("zh", "ja", "ko")):
            before = baseline.languages.get(lang)
            after = report.languages.get(lang)
            if before is None or after is None:
                continue
            lines.append(
                f"| `{lang}` | `{before.backend_name}` -> `{after.backend_name}` | "
                f"{_fmt_pct_delta(before.reading_accuracy, after.reading_accuracy)} | "
                f"{_fmt_pct_delta(before.lemma_recall, after.lemma_recall)} | "
                f"{_fmt_pct_delta(before.definition_hit_rate, after.definition_hit_rate)} | "
                f"{_fmt_ms_delta(before.p99_ms, after.p99_ms)} |"
            )

        if baseline.total_cases > 0 and report.total_cases > 0:
            b_read = sum(1 for r in baseline.results if r.reading_correct) / baseline.total_cases
            a_read = sum(1 for r in report.results if r.reading_correct) / report.total_cases
            b_lem = sum(1 for r in baseline.results if r.lemma_correct) / baseline.total_cases
            a_lem = sum(1 for r in report.results if r.lemma_correct) / report.total_cases
            b_def = sum(1 for r in baseline.results if r.definition_hit) / baseline.total_cases
            a_def = sum(1 for r in report.results if r.definition_hit) / report.total_cases
            b_p99 = _percentile([r.latency_ms for r in baseline.results], 99.0)
            a_p99 = _percentile([r.latency_ms for r in report.results], 99.0)
            lines.append(
                f"| **Overall** | — | **{_fmt_pct_delta(b_read, a_read)}** | "
                f"**{_fmt_pct_delta(b_lem, a_lem)}** | "
                f"**{_fmt_pct_delta(b_def, a_def)}** | **{_fmt_ms_delta(b_p99, a_p99)}** |"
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
            "Expected Lemma -> Actual | Def Hit |"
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
        lines.append("All benchmark cases passed.")
        lines.append("")

    return "\n".join(lines)


def format_asr_eval_markdown(report: AsrEvalReport) -> str:
    lines: list[str] = [
        f"# ASR Benchmark Scorecard (`{report.version_tag}`)",
        "",
        f"- **Generated:** `{report.generated_at}`",
        f"- **Clips Evaluated:** `{report.manifest_clip_count}`",
        f"- **Latency Gate:** `RTF < {report.latency_gate_rtf:.2f}`",
        "",
        "| Engine | Filter | Lang | Clips | Mean CER | Mean WER | Mean RTF | p95 RTF | Gate |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for row in report.summaries:
        gate = "PASS" if row.passes_latency_gate else "FAIL"
        lines.append(
            f"| `{row.engine}` | `{row.audio_filter}` | `{row.language}` | {row.clip_count} | "
            f"{_fmt_pct(row.mean_cer)} | {_fmt_pct(row.mean_wer)} | "
            f"{row.mean_rtf:.4f} | {row.p95_rtf:.4f} | {gate} |"
        )
    lines.append("")
    return "\n".join(lines)


def load_nlp_eval_report(path: Path) -> NlpEvalReport:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return NlpEvalReport.model_validate(raw)
