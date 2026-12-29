from __future__ import annotations

import gzip
import io
import json
import time
import unicodedata
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray
from pydantic import ValidationError

import asr_sidecar.evals as evals_module
from asr_sidecar.audio import TARGET_SAMPLE_RATE
from asr_sidecar.dictionary import CedictDictionary
from asr_sidecar.evals import (
    EVAL_AUDIO_FILTER_ARGS,
    AsrManifest,
    collect_environment_provenance,
    format_asr_eval_markdown,
    format_eval_markdown,
    load_nlp_eval_report,
    paired_bootstrap_ci,
    run_asr_eval,
    run_nlp_eval,
)
from asr_sidecar.japanese import (
    JapaneseDictionary,
    parse_jmdict_xml,
    parse_jmdict_xml_entries,
)
from asr_sidecar.korean import KoreanDictionary, romanize_korean
from asr_sidecar.languages import LanguageCode
from asr_sidecar.models import ModelPaths
from asr_sidecar.transcriber import TranscribeResult


class _FakeTranscriber:
    def __init__(self, responses: dict[LanguageCode, str], delay_sec: float = 0.0) -> None:
        self._responses = responses
        self._delay_sec = delay_sec

    @property
    def name(self) -> str:
        return "fake-asr"

    def transcribe(
        self,
        samples: NDArray[np.float32],
        initial_prompt: str = "",
        language: LanguageCode = "zh",
    ) -> TranscribeResult:
        _ = (samples, initial_prompt)
        if self._delay_sec > 0.0:
            time.sleep(self._delay_sec)
        return TranscribeResult(text=self._responses[language], tokens=[], timestamps=[])


def _dummy_model_paths(models_root: Path) -> ModelPaths:
    return ModelPaths(
        sensevoice_model=models_root / "sv.onnx",
        sensevoice_tokens=models_root / "tokens.txt",
        silero_vad=models_root / "silero_vad.onnx",
        model_name="fake-asr",
    )


def test_asr_manifest_rejects_duplicate_clip_ids(tmp_path: Path) -> None:
    payload = {
        "clips": [
            {
                "id": "dup_01",
                "language": "zh",
                "audio_path": "a.wav",
                "reference_text": "你好",
                "condition_tag": "clean_dialogue",
            },
            {
                "id": "dup_01",
                "language": "zh",
                "audio_path": "b.wav",
                "reference_text": "谢谢",
                "condition_tag": "clean_dialogue",
            },
        ]
    }
    with pytest.raises(ValidationError, match="Duplicate clip.id"):
        AsrManifest.model_validate(payload)

    manifest_path = tmp_path / "dup_manifest.json"
    manifest_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate clip.id"):
        run_asr_eval(
            models_root=tmp_path / "models",
            manifest_path=manifest_path,
            engines=["sensevoice"],
        )


def test_asr_eval_rejects_empty_and_errored_decodes_and_fails_gate(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest_payload = {
        "clips": [
            {
                "id": "ok_clip",
                "language": "zh",
                "audio_path": "ok.wav",
                "reference_text": "你好世界",
                "condition_tag": "clean_dialogue",
            },
            {
                "id": "empty_clip",
                "language": "zh",
                "audio_path": "empty.wav",
                "reference_text": "今天很好",
                "condition_tag": "clean_dialogue",
            },
            {
                "id": "err_clip",
                "language": "zh",
                "audio_path": "missing.wav",
                "reference_text": "谢谢大家",
                "condition_tag": "ost_background",
            },
        ]
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest_payload, ensure_ascii=False), encoding="utf-8")

    def _fake_decode(audio_path: Path, audio_filter: str = "none") -> NDArray[np.float32]:
        _ = audio_filter
        if audio_path.name == "ok.wav":
            return np.ones(TARGET_SAMPLE_RATE * 2, dtype=np.float32) * 0.1
        if audio_path.name == "empty.wav":
            return np.empty(0, dtype=np.float32)
        raise RuntimeError("corrupt media header")

    fake_transcriber = _FakeTranscriber({"zh": "你好世界", "ja": "", "ko": ""})

    def _fake_create(**_kwargs: object) -> tuple[ModelPaths, _FakeTranscriber]:
        return _dummy_model_paths(tmp_path), fake_transcriber

    monkeypatch.setattr(evals_module, "_decode_local_audio_ffmpeg", _fake_decode)
    monkeypatch.setattr(evals_module, "create_transcriber", _fake_create)

    report = run_asr_eval(
        models_root=tmp_path / "models",
        manifest_path=manifest_path,
        engines=["sensevoice"],
        audio_filters=["none"],
        version_tag="test-decode-fail",
    )

    assert report.passed is False
    by_id = {r.clip_id: r for r in report.results}

    assert by_id["ok_clip"].status == "ok"
    assert by_id["ok_clip"].inference_rtf is not None
    assert by_id["ok_clip"].pipeline_rtf is not None

    for failed_id in ("empty_clip", "err_clip"):
        failed = by_id[failed_id]
        assert failed.status == "decode_failed"
        assert failed.error_type == "decode_failed"
        assert failed.inference_rtf is None
        assert failed.pipeline_rtf is None
        assert failed.rtf is None
        assert failed.cer is None
        assert failed.passes_latency_gate is False

    assert len(report.summaries) == 1
    summary = report.summaries[0]
    assert summary.clip_count == 3
    assert summary.valid_clip_count == 1
    assert summary.failed_decode_count == 2
    assert summary.passes_latency_gate is False
    assert summary.passed is False
    assert summary.mean_inference_rtf == by_id["ok_clip"].inference_rtf
    assert summary.p95_inference_rtf == by_id["ok_clip"].inference_rtf

    md = format_asr_eval_markdown(report)
    assert "Overall Gate:** `FAIL`" in md
    assert "1/3" in md


def test_asr_eval_corpus_vs_macro_cer_error_taxonomy_wer_and_rtfs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manifest_payload = {
        "clips": [
            {
                "id": "zh_short",
                "language": "zh",
                "audio_path": "zh_short.wav",
                "reference_text": "你好",
                "condition_tag": "clean_dialogue",
            },
            {
                "id": "zh_long",
                "language": "zh",
                "audio_path": "zh_long.wav",
                "reference_text": "今天天气真的很好",
                "condition_tag": "clean_dialogue",
            },
            {
                "id": "ja_01",
                "language": "ja",
                "audio_path": "ja_01.wav",
                "reference_text": "ありがとう",
                "condition_tag": "clean_dialogue",
            },
            {
                "id": "ko_01",
                "language": "ko",
                "audio_path": "ko_01.wav",
                "reference_text": "오늘 날씨가 정말 좋아요",
                "condition_tag": "clean_dialogue",
            },
        ]
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest_payload, ensure_ascii=False), encoding="utf-8")

    hyps_by_len: dict[int, str] = {
        2: "你坏",
        8: "今天天气真很好吧",
    }

    class _PerClipTranscriber:
        @property
        def name(self) -> str:
            return "per-clip-fake"

        def transcribe(
            self,
            samples: NDArray[np.float32],
            initial_prompt: str = "",
            language: LanguageCode = "zh",
        ) -> TranscribeResult:
            _ = initial_prompt
            time.sleep(0.01)
            if language == "zh":
                marker = int(round(float(samples[0]) * 10.0))
                return TranscribeResult(text=hyps_by_len[marker], tokens=[], timestamps=[])
            if language == "ja":
                return TranscribeResult(text="ありがとう", tokens=[], timestamps=[])
            return TranscribeResult(text="오늘 날씨가 매우 좋아요", tokens=[], timestamps=[])

    def _fake_decode(audio_path: Path, audio_filter: str = "none") -> NDArray[np.float32]:
        _ = audio_filter
        time.sleep(0.015)
        buf = np.ones(TARGET_SAMPLE_RATE * 2, dtype=np.float32) * 0.1
        if audio_path.name == "zh_short.wav":
            buf[0] = 0.2
        elif audio_path.name == "zh_long.wav":
            buf[0] = 0.8
        return buf

    def _fake_create_per_clip(**_kwargs: object) -> tuple[ModelPaths, _PerClipTranscriber]:
        return _dummy_model_paths(tmp_path), _PerClipTranscriber()

    monkeypatch.setattr(evals_module, "_decode_local_audio_ffmpeg", _fake_decode)
    monkeypatch.setattr(evals_module, "create_transcriber", _fake_create_per_clip)

    report = run_asr_eval(
        models_root=tmp_path / "models",
        manifest_path=manifest_path,
        engines=["sensevoice"],
        audio_filters=["none"],
        version_tag="test-metrics",
    )

    by_id = {r.clip_id: r for r in report.results}
    assert by_id["zh_short"].wer_applicable is False
    assert by_id["zh_short"].wer is None
    assert by_id["ja_01"].wer_applicable is False
    assert by_id["ja_01"].wer is None
    assert by_id["ko_01"].wer_applicable is True
    assert by_id["ko_01"].wer == pytest.approx(0.25)

    for res in report.results:
        assert res.inference_rtf is not None
        assert res.pipeline_rtf is not None
        assert res.pipeline_rtf > res.inference_rtf
        assert res.pipeline_ms > res.inference_ms

    by_lang = {s.language: s for s in report.summaries}
    zh_sum = by_lang["zh"]
    assert zh_sum.corpus_cer == pytest.approx(0.3)
    assert zh_sum.macro_cer == pytest.approx(0.375)
    assert zh_sum.corpus_cer != zh_sum.macro_cer
    assert zh_sum.substitution_rate == pytest.approx(0.1)
    assert zh_sum.deletion_rate == pytest.approx(0.1)
    assert zh_sum.insertion_rate == pytest.approx(0.1)
    assert zh_sum.wer_applicable is False
    assert zh_sum.mean_wer is None

    assert by_lang["ja"].wer_applicable is False
    assert by_lang["ja"].mean_wer is None
    assert by_lang["ko"].wer_applicable is True
    assert by_lang["ko"].mean_wer == pytest.approx(0.25)


def test_asr_eval_four_way_filters_model_forwarding_and_vad(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert EVAL_AUDIO_FILTER_ARGS["none"] == []
    assert EVAL_AUDIO_FILTER_ARGS["bandpass"] == ["-af", "highpass=f=80,lowpass=f=7600"]
    assert EVAL_AUDIO_FILTER_ARGS["dynaudnorm"] == ["-af", "dynaudnorm=f=150:g=15:p=0.9"]
    assert EVAL_AUDIO_FILTER_ARGS["speech"] == [
        "-af",
        "highpass=f=80,lowpass=f=7600,dynaudnorm=f=150:g=15:p=0.9",
    ]

    manifest_payload = {
        "clips": [
            {
                "id": "c1",
                "language": "zh",
                "audio_path": "c1.wav",
                "reference_text": "你好",
                "condition_tag": "ost_background",
            }
        ]
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest_payload, ensure_ascii=False), encoding="utf-8")

    seen_filters: list[str] = []
    seen_whisper_args: list[tuple[str, str]] = []
    vad_called: list[int] = []

    def _fake_decode(audio_path: Path, audio_filter: str = "none") -> NDArray[np.float32]:
        _ = audio_path
        seen_filters.append(audio_filter)
        return np.ones(TARGET_SAMPLE_RATE, dtype=np.float32) * 0.1

    def _fake_vad(samples: NDArray[np.float32], models_root: Path) -> NDArray[np.float32]:
        _ = models_root
        vad_called.append(samples.size)
        return samples

    class _FakeWhisperCuda:
        def __init__(
            self,
            model_size: str,
            device: str,
            compute_type: str,
            language: LanguageCode,
        ) -> None:
            _ = (device, language)
            seen_whisper_args.append((model_size, compute_type))

        @property
        def name(self) -> str:
            return "fake-whisper"

        def transcribe(
            self,
            samples: NDArray[np.float32],
            initial_prompt: str = "",
            language: LanguageCode = "zh",
        ) -> TranscribeResult:
            _ = (samples, initial_prompt, language)
            return TranscribeResult(text="你好", tokens=[], timestamps=[])

    monkeypatch.setattr(evals_module, "_decode_local_audio_ffmpeg", _fake_decode)
    monkeypatch.setattr(evals_module, "_apply_eval_vad", _fake_vad)
    monkeypatch.setattr(evals_module, "WhisperCudaTranscriber", _FakeWhisperCuda)

    report = run_asr_eval(
        models_root=tmp_path / "models",
        manifest_path=manifest_path,
        engines=["whisper-cuda"],
        audio_filters=["none", "bandpass", "dynaudnorm", "speech"],
        whisper_model="small",
        compute_type="float16",
        use_vad=True,
        version_tag="test-4way",
    )

    assert seen_filters == ["none", "bandpass", "dynaudnorm", "speech"]
    assert seen_whisper_args == [("small", "float16")]
    assert len(vad_called) == 4
    assert report.whisper_model == "small"
    assert report.compute_type == "float16"
    assert report.use_vad is True
    assert report.audio_filters == ["none", "bandpass", "dynaudnorm", "speech"]


def test_paired_bootstrap_ci_determinism_and_provenance(tmp_path: Path) -> None:
    deltas = [0.05, 0.12, -0.02, 0.08, 0.15, 0.03, 0.10, 0.07, -0.01, 0.09]
    first = paired_bootstrap_ci(deltas, n_resamples=10_000, seed=42)
    second = paired_bootstrap_ci(deltas, n_resamples=10_000, seed=42)
    assert first == second

    mean, ci_low, ci_high = first
    assert mean == pytest.approx(sum(deltas) / len(deltas), abs=1e-6)
    assert ci_low <= mean <= ci_high
    assert ci_low > 0.0

    with pytest.raises(ValueError):
        paired_bootstrap_ci([])
    with pytest.raises(ValueError):
        paired_bootstrap_ci([float("nan")])
    with pytest.raises(ValueError):
        paired_bootstrap_ci([0.1], alpha=1.0)

    models_dir = tmp_path / "models"
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "cedict_ts.u8").write_text("你好 你好 [ni3 hao3] /hello/\n", encoding="utf-8")
    (models_dir / "kengdic.tsv").write_text(
        "id\tsurface\thanja\tgloss\n1\t안녕\t\thi\n",
        encoding="utf-8",
    )

    prov = collect_environment_provenance(models_root=models_dir)
    assert prov.python_version != ""
    assert prov.os_platform != ""
    assert prov.cpu_count >= 1
    assert "numpy" in prov.library_versions
    assert "pydantic" in prov.library_versions
    assert "cedict_ts.u8" in prov.artifact_sha256
    assert "kengdic.tsv" in prov.artifact_sha256
    assert len(prov.artifact_sha256["cedict_ts.u8"]) == 64


def test_real_dictionaries_beat_fallback_and_support_disable_fallback(tmp_path: Path) -> None:
    zh_dict = CedictDictionary(cedict_path=tmp_path / "cedict_ts.u8", auto_download=False)
    zh_dict.load_from_lines(["朋友 朋友 [peng2 you3] /real cedict companion/"])
    segs = zh_dict.segment_and_lookup("朋友")
    assert segs[0].definitions == ["real cedict companion"]
    assert segs[0].pinyin == "péng yǒu"

    zh_no_fb = CedictDictionary(
        cedict_path=tmp_path / "cedict_ts.u8",
        auto_download=False,
        disable_fallback=True,
    )
    assert zh_no_fb.entry_count == 0
    assert zh_no_fb.has_fallback is False
    zh_no_fb.load_from_lines(["朋友 朋友 [peng2 you3] /real cedict companion/"])
    assert zh_no_fb.entry_count == 1
    assert zh_no_fb.segment_and_lookup("手冲")[0].definitions == []

    ja_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<JMdict>
  <entry>
    <k_ele><keb>\xe9\xa3\x9f\xe3\x81\xb9\xe3\x82\x8b</keb></k_ele>
    <r_ele><reb>\xe3\x81\x9f\xe3\x81\xb9\xe3\x82\x8b</reb></r_ele>
    <sense><pos>Ichidan verb</pos><gloss>real jmdict eat gloss</gloss></sense>
  </entry>
</JMdict>
"""
    gz_path = tmp_path / "JMdict_e.gz"
    with gzip.open(gz_path, "wb") as fh:
        fh.write(ja_xml)

    ja_dict = JapaneseDictionary(models_root=tmp_path, auto_download=False)
    ja_dict.load_from_gz(gz_path, write_cache=True)
    ja_seg = ja_dict.segment_and_lookup("食べる")[0]
    assert ja_seg.definitions == ["real jmdict eat gloss"]

    ja_no_fb = JapaneseDictionary(
        models_root=tmp_path,
        auto_download=False,
        disable_fallback=True,
    )
    assert ja_no_fb.entry_count == 0
    assert ja_no_fb.has_fallback is False
    ja_no_fb.load_from_gz(gz_path, write_cache=False)
    assert ja_no_fb.segment_and_lookup("食べる")[0].definitions == ["real jmdict eat gloss"]
    assert ja_no_fb.segment_and_lookup("友達")[0].definitions == []

    ko_lines = ["id\tsurface\thanja\tgloss", "1\t친구\t\treal kengdic friend"]
    ko_dict = KoreanDictionary(models_root=tmp_path, auto_download=False)
    ko_dict.load_from_lines(ko_lines)
    assert ko_dict.segment_and_lookup("친구")[0].definitions == ["real kengdic friend"]

    ko_no_fb = KoreanDictionary(
        models_root=tmp_path,
        auto_download=False,
        disable_fallback=True,
    )
    assert ko_no_fb.entry_count == 0
    assert ko_no_fb.has_fallback is False
    ko_no_fb.load_from_lines(ko_lines)
    assert ko_no_fb.entry_count == 1
    assert ko_no_fb.segment_and_lookup("학교")[0].definitions == []


def test_jmdict_re_restr_stagk_stagr_and_pos_disambiguation(tmp_path: Path) -> None:
    xml_bytes = """<?xml version="1.0" encoding="UTF-8"?>
<JMdict>
  <entry>
    <k_ele><keb>大人</keb></k_ele>
    <k_ele><keb>大人物</keb></k_ele>
    <r_ele>
      <reb>おとな</reb>
      <re_restr>大人</re_restr>
    </r_ele>
    <r_ele>
      <reb>だいじんぶつ</reb>
      <re_restr>大人物</re_restr>
    </r_ele>
    <sense>
      <stagk>大人</stagk>
      <pos>noun (common) (futsuumeishi)</pos>
      <gloss>adult</gloss>
    </sense>
    <sense>
      <stagk>大人物</stagk>
      <pos>noun (common) (futsuumeishi)</pos>
      <gloss>important figure</gloss>
    </sense>
  </entry>
  <entry>
    <k_ele><keb>上手</keb></k_ele>
    <r_ele><reb>うわて</reb></r_ele>
    <r_ele><reb>じょうず</reb></r_ele>
    <sense>
      <stagr>うわて</stagr>
      <pos>noun (common) (futsuumeishi)</pos>
      <gloss>upper part</gloss>
    </sense>
    <sense>
      <stagr>じょうず</stagr>
      <pos>adjectival nouns or quasi-adjectives (keiyodoshi)</pos>
      <gloss>skillful</gloss>
    </sense>
  </entry>
</JMdict>
""".encode()

    single = parse_jmdict_xml(io.BytesIO(xml_bytes))
    assert single["大人"].reading == "おとな"
    assert single["大人"].definitions == ("adult",)
    assert single["大人物"].reading == "だいじんぶつ"
    assert single["大人物"].definitions == ("important figure",)

    multi = parse_jmdict_xml_entries(io.BytesIO(xml_bytes))
    jouzu_entries = multi["上手"]
    assert len(jouzu_entries) == 2
    by_reading = {entry.reading: entry for entry in jouzu_entries}
    assert by_reading["うわて"].definitions == ("upper part",)
    assert by_reading["じょうず"].definitions == ("skillful",)

    gz_path = tmp_path / "JMdict_e.gz"
    with gzip.open(gz_path, "wb") as fh:
        fh.write(xml_bytes)

    ja_dict = JapaneseDictionary(models_root=tmp_path, auto_download=False, disable_fallback=True)
    ja_dict.load_from_gz(gz_path, write_cache=True)

    reloaded = JapaneseDictionary(models_root=tmp_path, auto_download=False, disable_fallback=True)
    reloaded.load_from_index_json()

    segs = reloaded.segment_and_lookup("彼は料理がとても上手ですね。")
    jouzu_seg = next(seg for seg in segs if seg.text == "上手")
    assert jouzu_seg.reading == "じょうず"
    assert "skillful" in jouzu_seg.definitions
    assert "upper part" not in jouzu_seg.definitions


def test_korean_phonology_nasalization_palatalization_aspiration_and_nfc() -> None:
    assert romanize_korean("국물") == "gungmul"
    assert romanize_korean("학년") == "hangnyeon"
    assert romanize_korean("국민") == "gungmin"
    assert romanize_korean("있는") == "inneun"
    assert romanize_korean("밥물") == "bammul"

    assert romanize_korean("같이") == "gachi"
    assert romanize_korean("굳이") == "guji"

    assert romanize_korean("좋다") == "jota"
    assert romanize_korean("축하") == "chuka"
    assert romanize_korean("많다") == "manta"

    assert romanize_korean("한국어") == "hangugeo"
    assert romanize_korean("먹었어요") == "meogeosseoyo"
    assert romanize_korean("괜찮아요") == "gwaenchanayo"
    assert romanize_korean("몰랐어요") == "mollasseoyo"
    assert romanize_korean("신라") == "silla"
    assert romanize_korean("설날") == "seollal"
    assert romanize_korean("빨라요") == "ppallayo"

    assert romanize_korean(unicodedata.normalize("NFD", "국물")) == "gungmul"
    assert romanize_korean(unicodedata.normalize("NFD", "같이")) == "gachi"
    assert romanize_korean(unicodedata.normalize("NFD", "좋다")) == "jota"


def test_nlp_eval_factorial_ablation_and_metric_schema(tmp_path: Path) -> None:
    suite_payload = {
        "suite_name": "factorial-mini-suite",
        "cases": [
            {
                "id": "zh_1",
                "language": "zh",
                "category": "drama",
                "sentence": "你好朋友。",
                "target_surface": "朋友",
                "expected_readings": ["péng you"],
                "expected_lemmas": ["朋友"],
                "expected_def_keywords": ["friend"],
            },
            {
                "id": "ja_1",
                "language": "ja",
                "category": "conjugation",
                "sentence": "何も食べさせられなかった。",
                "target_surface": "食べさせられなかった",
                "expected_readings": ["たべさせられなかった"],
                "expected_lemmas": ["食べる"],
                "expected_def_keywords": ["eat"],
            },
            {
                "id": "ko_1",
                "language": "ko",
                "category": "irregular",
                "sentence": "한강을 걸었어요.",
                "target_surface": "걸었어요",
                "expected_readings": ["georeosseoyo"],
                "expected_lemmas": ["걷다"],
                "expected_def_keywords": ["walk"],
            },
        ],
    }
    suite_path = tmp_path / "suite.json"
    suite_path.write_text(json.dumps(suite_payload, ensure_ascii=False), encoding="utf-8")

    modern_fb = run_nlp_eval(
        models_root=tmp_path / "empty_models",
        suite_path=suite_path,
        version_tag="modern-fb",
        disable_fallback=False,
        analyzer_mode="modern",
    )
    assert modern_fb.disable_fallback is False
    assert modern_fb.analyzer_mode == "modern"
    assert modern_fb.provenance is not None
    assert modern_fb.languages["ja"].fallback_overlap_count == 1
    assert modern_fb.languages["ko"].fallback_overlap_count == 1
    assert modern_fb.languages["ja"].reading_match_rate == 1.0
    assert modern_fb.languages["ja"].lemma_hit_rate == 1.0
    assert modern_fb.languages["ja"].gloss_keyword_coverage == 1.0

    legacy_no_fb = run_nlp_eval(
        models_root=tmp_path / "empty_models",
        suite_path=suite_path,
        version_tag="legacy-nofb",
        disable_fallback=True,
        analyzer_mode="legacy",
    )
    assert legacy_no_fb.disable_fallback is True
    assert legacy_no_fb.analyzer_mode == "legacy"
    assert legacy_no_fb.languages["ja"].backend_name == "pykakasi+jmdict-maxmatch"
    assert legacy_no_fb.languages["ko"].backend_name == "regex-stemmer+kengdic"
    assert legacy_no_fb.languages["ja"].dictionary_entries == 0
    assert legacy_no_fb.languages["ko"].dictionary_entries == 0
    assert legacy_no_fb.languages["ja"].gloss_keyword_coverage == 0.0

    dumped_json = modern_fb.model_dump_json()
    assert '"reading_match_rate"' in dumped_json
    assert '"lemma_hit_rate"' in dumped_json
    assert '"gloss_keyword_coverage"' in dumped_json
    assert '"fallback_overlap_count"' in dumped_json

    md = format_eval_markdown(modern_fb, baseline=legacy_no_fb)
    assert "Reading Match" in md
    assert "Lemma Hit" in md
    assert "Gloss Coverage" in md

    legacy_v30_path = (
        Path(__file__).resolve().parent.parent.parent
        / "docs"
        / "benchmarks"
        / "v3.0.0_baseline.json"
    )
    if legacy_v30_path.exists():
        loaded = load_nlp_eval_report(legacy_v30_path)
        assert loaded.languages["zh"].reading_match_rate == pytest.approx(0.95)
