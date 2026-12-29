from __future__ import annotations

import json
import platform
import subprocess
import sys
import time
import unicodedata
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
SIDECAR_ROOT = REPO_ROOT / "asr-sidecar"
if str(SIDECAR_ROOT) not in sys.path:
    sys.path.insert(0, str(SIDECAR_ROOT))

from asr_sidecar.dictionary import CedictDictionary, fallback_cedict_keys  # noqa: E402
from asr_sidecar.evals import (  # noqa: E402
    AnalyzerMode,
    NlpCaseResult,
    NlpEvalSuite,
    NlpTestCase,
    _evaluate_nlp_case,
    _find_target_span,
    _load_ja_dictionary,
    _load_ko_dictionary,
    _load_zh_dictionary,
    _normalize_reading,
    collect_environment_provenance,
    paired_bootstrap_ci,
)
from asr_sidecar.japanese import JapaneseDictionary, fallback_japanese_keys  # noqa: E402
from asr_sidecar.korean import KoreanDictionary, fallback_korean_keys  # noqa: E402
from asr_sidecar.languages import LanguageCode  # noqa: E402

CellName = Literal[
    "legacy_fallback_only",
    "legacy_real_dict",
    "modern_fallback_only",
    "modern_real_dict",
]

SUITE_PATH = SIDECAR_ROOT / "evals" / "heldout_nlp_suite.json"
MODELS_ROOT = SIDECAR_ROOT / "models"
OUTPUT_PATH = REPO_ROOT / "docs" / "benchmarks" / "results" / "nlp_ablation.json"

LATENCY_WARMUP_PASSES = 2
LATENCY_TIMED_PASSES = 20
BOOTSTRAP_RESAMPLES = 10_000
BOOTSTRAP_SEED = 42


def _strip_pinyin_tones(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return " ".join(stripped.split())


def _bootstrap_percentile_ci(
    values: list[float],
    percentile: float,
    n_resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    observed = float(np.percentile(arr, percentile))
    rng = np.random.default_rng(seed)
    n = arr.shape[0]
    batch_size = 1000
    samples: list[np.ndarray] = []
    remaining = n_resamples
    while remaining > 0:
        cur = min(batch_size, remaining)
        idx = rng.integers(0, n, size=(cur, n))
        samples.append(np.percentile(arr[idx], percentile, axis=1))
        remaining -= cur
    boot = np.concatenate(samples)
    return {
        "estimate_ms": round(observed, 4),
        "ci95_low_ms": round(float(np.quantile(boot, 0.025)), 4),
        "ci95_high_ms": round(float(np.quantile(boot, 0.975)), 4),
    }


def _assert_zero_fallback_contamination(suite: NlpEvalSuite) -> dict[str, Any]:
    fallback_sets: dict[LanguageCode, frozenset[str]] = {
        "zh": fallback_cedict_keys(),
        "ja": fallback_japanese_keys(),
        "ko": fallback_korean_keys(),
    }
    overlaps: dict[str, list[dict[str, Any]]] = {"zh": [], "ja": [], "ko": []}
    for case in suite.cases:
        fb = fallback_sets[case.language]
        hit_surface = case.target_surface in fb
        hit_lemmas = [lemma for lemma in case.expected_lemmas if lemma in fb]
        if hit_surface or hit_lemmas:
            overlaps[case.language].append(
                {
                    "case_id": case.id,
                    "target_surface": case.target_surface,
                    "hit_surface": hit_surface,
                    "hit_lemmas": hit_lemmas,
                }
            )
    overlap_counts = {lang: len(items) for lang, items in overlaps.items()}
    total_overlap = sum(overlap_counts.values())
    if total_overlap != 0:
        raise AssertionError(
            f"Contamination detected! overlap_count={total_overlap}, details={overlaps}"
        )
    return {
        "fallback_dict_sizes": {lang: len(keys) for lang, keys in fallback_sets.items()},
        "overlap_count_by_language": overlap_counts,
        "total_overlap_count": total_overlap,
        "asserted_zero_overlap": True,
    }


def _build_cell_dictionaries(
    analyzer_mode: AnalyzerMode,
    use_real_dict: bool,
) -> dict[LanguageCode, CedictDictionary | JapaneseDictionary | KoreanDictionary]:
    missing_dir = REPO_ROOT / "__nonexistent_fallback_only_dir__"
    if use_real_dict:
        zh = _load_zh_dictionary(MODELS_ROOT, auto_download=False, disable_fallback=True)
        ja = _load_ja_dictionary(
            MODELS_ROOT,
            auto_download=False,
            disable_fallback=True,
            analyzer_mode=analyzer_mode,
        )
        ko = _load_ko_dictionary(
            MODELS_ROOT,
            auto_download=False,
            disable_fallback=True,
            analyzer_mode=analyzer_mode,
        )
    else:
        zh = CedictDictionary(
            cedict_path=missing_dir / "cedict_ts.u8",
            auto_download=False,
            disable_fallback=False,
        )
        ja = JapaneseDictionary(
            models_root=missing_dir,
            auto_download=False,
            disable_fallback=False,
            analyzer_mode=analyzer_mode,
        )
        ko = KoreanDictionary(
            models_root=missing_dir,
            auto_download=False,
            disable_fallback=False,
            analyzer_mode=analyzer_mode,
        )
    return {"zh": zh, "ja": ja, "ko": ko}


def _classify_failure(case: NlpTestCase, result: NlpCaseResult) -> tuple[str, str]:
    if not result.lemma_correct and not result.reading_correct:
        if not result.actual_reading:
            return (
                "oov_dictionary_miss",
                f"Target {case.target_surface!r} absent from dictionary or unsegmented "
                f"(actual_lemmas={result.actual_lemmas}).",
            )
        return (
            "segmentation_or_deinflection_miss",
            f"Span/lemma mismatch: expected lemmas={case.expected_lemmas} "
            f"readings={case.expected_readings}, got lemmas={result.actual_lemmas} "
            f"reading={result.actual_reading!r}.",
        )
    if not result.reading_correct and result.lemma_correct:
        if case.language == "zh" and any(
            _strip_pinyin_tones(r) == _strip_pinyin_tones(result.actual_reading)
            for r in case.expected_readings
        ):
            return (
                "tone_convention_mismatch",
                f"Same syllable base but tone differs: expected {case.expected_readings}, "
                f"got {result.actual_reading!r}.",
            )
        if case.language == "ko":
            return (
                "phonological_romanization_mismatch",
                f"Korean RR phonology rule mismatch: expected {case.expected_readings}, "
                f"got {result.actual_reading!r}.",
            )
        return (
            "reading_or_span_mismatch",
            f"Lemma matched ({result.actual_lemmas}) but reading/span differed: "
            f"expected {case.expected_readings}, got {result.actual_reading!r}.",
        )
    if not result.lemma_correct and result.reading_correct:
        return (
            "lemma_normalization_miss",
            f"Reading matched ({result.actual_reading!r}) but lemma {result.actual_lemmas} "
            f"missed expected {case.expected_lemmas}.",
        )
    if not result.definition_hit:
        if not result.actual_definitions:
            return (
                "missing_dictionary_entry",
                f"Lemma resolved ({result.actual_lemmas}) but no glosses found in dictionary.",
            )
        return (
            "gloss_keyword_mismatch",
            f"Dictionary glosses {result.actual_definitions} lacked expected keywords "
            f"{case.expected_def_keywords}.",
        )
    return ("none", "")


def _summarize_cell_results(
    results: list[NlpCaseResult],
    dicts: dict[LanguageCode, CedictDictionary | JapaneseDictionary | KoreanDictionary],
) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    for lang in cast(tuple[LanguageCode, ...], ("zh", "ja", "ko")):
        subset = [r for r in results if r.language == lang]
        n = len(subset)
        summary[lang] = {
            "backend_name": dicts[lang].backend_name,
            "dictionary_ready": dicts[lang].is_ready,
            "dictionary_entries": dicts[lang].entry_count,
            "total_cases": n,
            "reading_match_rate": round(sum(r.reading_correct for r in subset) / n, 4),
            "lemma_hit_rate": round(sum(r.lemma_correct for r in subset) / n, 4),
            "gloss_keyword_coverage": round(sum(r.definition_hit for r in subset) / n, 4),
            "exact_all3_rate": round(
                sum(r.reading_correct and r.lemma_correct and r.definition_hit for r in subset)
                / n,
                4,
            ),
        }
    total = len(results)
    summary["overall"] = {
        "total_cases": total,
        "reading_match_rate": round(sum(r.reading_correct for r in results) / total, 4),
        "lemma_hit_rate": round(sum(r.lemma_correct for r in results) / total, 4),
        "gloss_keyword_coverage": round(sum(r.definition_hit for r in results) / total, 4),
        "exact_all3_rate": round(
            sum(r.reading_correct and r.lemma_correct and r.definition_hit for r in results)
            / total,
            4,
        ),
    }
    return summary


def _run_calibrated_latency(
    suite: NlpEvalSuite,
    dicts: dict[LanguageCode, CedictDictionary | JapaneseDictionary | KoreanDictionary],
    cell_seed: int,
) -> dict[str, Any]:
    cases = list(suite.cases)
    for _ in range(LATENCY_WARMUP_PASSES):
        for case in cases:
            dicts[case.language].segment_and_lookup(case.sentence)

    rng = np.random.default_rng(cell_seed)
    by_lang: dict[str, list[float]] = {"zh": [], "ja": [], "ko": [], "overall": []}

    for _ in range(LATENCY_TIMED_PASSES):
        order = rng.permutation(len(cases))
        for idx in order:
            case = cases[int(idx)]
            dictionary = dicts[case.language]
            t0 = time.perf_counter()
            dictionary.segment_and_lookup(case.sentence)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            by_lang[case.language].append(dt_ms)
            by_lang["overall"].append(dt_ms)

    latency_report: dict[str, Any] = {
        "warmup_passes": LATENCY_WARMUP_PASSES,
        "timed_passes": LATENCY_TIMED_PASSES,
        "total_lookups": len(by_lang["overall"]),
        "bootstrap_resamples": BOOTSTRAP_RESAMPLES,
        "by_language": {},
    }
    for key in ("zh", "ja", "ko", "overall"):
        vals = by_lang[key]
        latency_report["by_language"][key] = {
            "samples": len(vals),
            "mean_ms": round(float(np.mean(vals)), 4),
            "p50": _bootstrap_percentile_ci(vals, 50.0, seed=BOOTSTRAP_SEED + 1),
            "p95": _bootstrap_percentile_ci(vals, 95.0, seed=BOOTSTRAP_SEED + 2),
            "p99": _bootstrap_percentile_ci(vals, 99.0, seed=BOOTSTRAP_SEED + 3),
        }
    return latency_report


def _compute_factorial_effects(
    cell_results: dict[CellName, list[NlpCaseResult]],
) -> dict[str, Any]:
    metrics = (
        ("reading_match_rate", lambda r: 1.0 if r.reading_correct else 0.0),
        ("lemma_hit_rate", lambda r: 1.0 if r.lemma_correct else 0.0),
        ("gloss_keyword_coverage", lambda r: 1.0 if r.definition_hit else 0.0),
    )

    out: dict[str, Any] = {}
    for scope in ("zh", "ja", "ko", "overall"):
        scope_out: dict[str, Any] = {}
        for metric_name, extractor in metrics:
            vectors: dict[CellName, list[float]] = {}
            for cell_name in cast(
                tuple[CellName, ...],
                (
                    "legacy_fallback_only",
                    "legacy_real_dict",
                    "modern_fallback_only",
                    "modern_real_dict",
                ),
            ):
                rows = (
                    cell_results[cell_name]
                    if scope == "overall"
                    else [r for r in cell_results[cell_name] if r.language == scope]
                )
                vectors[cell_name] = [extractor(r) for r in rows]

            c00 = vectors["legacy_fallback_only"]
            c01 = vectors["legacy_real_dict"]
            c10 = vectors["modern_fallback_only"]
            c11 = vectors["modern_real_dict"]

            def _ci_dict(deltas: list[float]) -> dict[str, float]:
                mean_d, lo, hi = paired_bootstrap_ci(
                    deltas,
                    n_resamples=BOOTSTRAP_RESAMPLES,
                    seed=BOOTSTRAP_SEED,
                )
                return {
                    "delta": mean_d,
                    "ci95_low": lo,
                    "ci95_high": hi,
                    "delta_pp": round(mean_d * 100.0, 2),
                    "ci95_low_pp": round(lo * 100.0, 2),
                    "ci95_high_pp": round(hi * 100.0, 2),
                }

            analyzer_real = [b - a for a, b in zip(c01, c11, strict=True)]
            analyzer_fb = [b - a for a, b in zip(c00, c10, strict=True)]
            analyzer_marginal = [
                0.5 * (ar + af) for ar, af in zip(analyzer_real, analyzer_fb, strict=True)
            ]
            dict_modern = [b - a for a, b in zip(c10, c11, strict=True)]
            dict_legacy = [b - a for a, b in zip(c00, c01, strict=True)]
            dict_marginal = [
                0.5 * (dm + dl) for dm, dl in zip(dict_modern, dict_legacy, strict=True)
            ]
            interaction = [
                dm - dl for dm, dl in zip(dict_modern, dict_legacy, strict=True)
            ]
            combined = [b - a for a, b in zip(c00, c11, strict=True)]

            scope_out[metric_name] = {
                "analyzer_given_real_dict": _ci_dict(analyzer_real),
                "analyzer_given_fallback": _ci_dict(analyzer_fb),
                "analyzer_marginal_main_effect": _ci_dict(analyzer_marginal),
                "dictionary_given_modern": _ci_dict(dict_modern),
                "dictionary_given_legacy": _ci_dict(dict_legacy),
                "dictionary_marginal_main_effect": _ci_dict(dict_marginal),
                "interaction_synergy": _ci_dict(interaction),
                "combined_total_gain": _ci_dict(combined),
            }
        out[scope] = scope_out
    return out


def _run_mandarin_client_vs_server_audit(
    zh_cases: list[NlpTestCase],
    server_results: list[NlpCaseResult],
) -> dict[str, Any]:
    payload = [
        {
            "id": case.id,
            "sentence": case.sentence,
            "target_surface": case.target_surface,
            "occurrence": case.occurrence,
        }
        for case in zh_cases
    ]

    node_script = r"""
const fs = require("fs");
const path = require("path");
const { pinyin } = require("pinyin-pro");

const pkg = JSON.parse(
  fs.readFileSync(path.join(process.cwd(), "node_modules", "pinyin-pro", "package.json"), "utf8")
);
const items = JSON.parse(fs.readFileSync(0, "utf8"));
const out = items.map((item) => {
  const tokens = pinyin(item.sentence, {
    type: "all",
    toneType: "symbol",
    nonZh: "consecutive"
  });
  let cursor = 0;
  let start = -1;
  for (let i = 0; i <= item.occurrence; i += 1) {
    start = item.sentence.indexOf(item.target_surface, cursor);
    cursor = start + 1;
  }
  const end = start + item.target_surface.length;
  let pos = 0;
  const targetPinyins = [];
  for (const tok of tokens) {
    const tokStart = pos;
    const tokEnd = pos + tok.origin.length;
    pos = tokEnd;
    if (tokEnd <= start || tokStart >= end) continue;
    if (tok.isZh && tok.pinyin) {
      targetPinyins.push(tok.pinyin);
    }
  }
  return {
    id: item.id,
    client_reading: targetPinyins.join(" ")
  };
});
console.log(JSON.stringify({
  node_version: process.version,
  pinyin_pro_version: pkg.version,
  results: out
}));
"""
    proc = subprocess.run(
        ["node", "-e", node_script],
        cwd=str(REPO_ROOT),
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        check=True,
    )
    node_data = json.loads(proc.stdout)
    client_by_id = {row["id"]: str(row["client_reading"]) for row in node_data["results"]}
    server_by_id = {r.case_id: r for r in server_results if r.language == "zh"}

    exact_agree = 0
    toneless_agree = 0
    client_correct_flags: list[float] = []
    server_correct_flags: list[float] = []
    divergences: list[dict[str, Any]] = []
    div_types: Counter[str] = Counter()

    for case in zh_cases:
        client_raw = client_by_id[case.id]
        server_res = server_by_id[case.id]
        server_raw = server_res.actual_reading

        client_norm = _normalize_reading(client_raw, "zh")
        server_norm = _normalize_reading(server_raw, "zh")
        expected_norms = {_normalize_reading(r, "zh") for r in case.expected_readings}

        c_ok = client_norm in expected_norms
        s_ok = server_res.reading_correct
        client_correct_flags.append(1.0 if c_ok else 0.0)
        server_correct_flags.append(1.0 if s_ok else 0.0)

        same_exact = client_norm == server_norm
        same_toneless = _strip_pinyin_tones(client_norm) == _strip_pinyin_tones(server_norm)
        if same_exact:
            exact_agree += 1
        if same_toneless:
            toneless_agree += 1

        if not same_exact:
            if not server_norm:
                div_type = "server_oov_missing"
            elif len(server_norm.split()) != len(client_norm.split()):
                div_type = "server_maxmatch_span_overlap"
            elif same_toneless:
                div_type = "tone_difference_same_syllables"
            else:
                div_type = "polyphone_syllable_divergence"
            div_types[div_type] += 1
            divergences.append(
                {
                    "case_id": case.id,
                    "category": case.category,
                    "sentence": case.sentence,
                    "target_surface": case.target_surface,
                    "expected_readings": list(case.expected_readings),
                    "client_pinyin_pro": client_raw,
                    "server_cedict": server_raw,
                    "client_matches_ground_truth": c_ok,
                    "server_matches_ground_truth": s_ok,
                    "divergence_type": div_type,
                }
            )

    n = len(zh_cases)
    delta_mean, delta_lo, delta_hi = paired_bootstrap_ci(
        [c - s for c, s in zip(client_correct_flags, server_correct_flags, strict=True)],
        n_resamples=BOOTSTRAP_RESAMPLES,
        seed=BOOTSTRAP_SEED,
    )
    return {
        "node_version": node_data["node_version"],
        "pinyin_pro_version": node_data["pinyin_pro_version"],
        "total_cases": n,
        "exact_agreement_count": exact_agree,
        "exact_agreement_rate": round(exact_agree / n, 4),
        "toneless_agreement_count": toneless_agree,
        "toneless_agreement_rate": round(toneless_agree / n, 4),
        "client_reading_match_rate": round(sum(client_correct_flags) / n, 4),
        "server_reading_match_rate": round(sum(server_correct_flags) / n, 4),
        "client_minus_server_accuracy": {
            "delta": delta_mean,
            "ci95_low": delta_lo,
            "ci95_high": delta_hi,
            "delta_pp": round(delta_mean * 100.0, 2),
        },
        "divergence_counts_by_type": dict(div_types),
        "divergences": divergences,
    }


def main() -> None:
    suite = NlpEvalSuite.model_validate_json(SUITE_PATH.read_text(encoding="utf-8"))
    lang_counts = Counter(c.language for c in suite.cases)
    assert lang_counts["zh"] == 50 and lang_counts["ja"] == 50 and lang_counts["ko"] == 50, (
        f"Expected 50/50/50 cases, got {dict(lang_counts)}"
    )
    for case in suite.cases:
        _find_target_span(case.sentence, case.target_surface, case.occurrence)

    contamination = _assert_zero_fallback_contamination(suite)
    print(
        f"[heldout-nlp] Verified ZERO fallback contamination across {len(suite.cases)} cases "
        f"(fallback sizes: {contamination['fallback_dict_sizes']}).",
        flush=True,
    )

    cell_specs: list[tuple[CellName, AnalyzerMode, bool]] = [
        ("legacy_fallback_only", "legacy", False),
        ("legacy_real_dict", "legacy", True),
        ("modern_fallback_only", "modern", False),
        ("modern_real_dict", "modern", True),
    ]

    cell_reports: dict[str, Any] = {}
    cell_results: dict[CellName, list[NlpCaseResult]] = {}

    for cell_idx, (cell_name, analyzer_mode, use_real_dict) in enumerate(cell_specs):
        print(
            f"[heldout-nlp] Running cell {cell_name} "
            f"(analyzer={analyzer_mode}, real_dict={use_real_dict})...",
            flush=True,
        )
        dicts = _build_cell_dictionaries(analyzer_mode=analyzer_mode, use_real_dict=use_real_dict)

        results: list[NlpCaseResult] = []
        for case in suite.cases:
            t0 = time.perf_counter()
            segments = dicts[case.language].segment_and_lookup(case.sentence)
            dt_ms = (time.perf_counter() - t0) * 1000.0
            results.append(_evaluate_nlp_case(case, segments, dt_ms, in_fallback=False))

        cell_results[cell_name] = results
        summary = _summarize_cell_results(results, dicts)
        latency = _run_calibrated_latency(suite, dicts, cell_seed=BOOTSTRAP_SEED + 100 * cell_idx)

        cell_reports[cell_name] = {
            "analyzer_mode": analyzer_mode,
            "dictionary_source": "real_dict_no_fallback" if use_real_dict else "fallback_only",
            "disable_fallback": use_real_dict,
            "by_language": summary,
            "calibrated_latency": latency,
        }
        ov = summary["overall"]
        lat_ov = latency["by_language"]["overall"]
        print(
            f"  -> overall: read={ov['reading_match_rate']*100:.1f}%, "
            f"lemma={ov['lemma_hit_rate']*100:.1f}%, "
            f"gloss={ov['gloss_keyword_coverage']*100:.1f}% | "
            f"p50={lat_ov['p50']['estimate_ms']:.3f}ms, "
            f"p95={lat_ov['p95']['estimate_ms']:.3f}ms, "
            f"p99={lat_ov['p99']['estimate_ms']:.3f}ms",
            flush=True,
        )

    factorial_effects = _compute_factorial_effects(cell_results)

    case_by_id = {c.id: c for c in suite.cases}
    modern_real_failures: list[dict[str, Any]] = []
    root_cause_counts: Counter[str] = Counter()
    for res in cell_results["modern_real_dict"]:
        if res.reading_correct and res.lemma_correct and res.definition_hit:
            continue
        case = case_by_id[res.case_id]
        bucket, diagnosis = _classify_failure(case, res)
        root_cause_counts[f"{res.language}:{bucket}"] += 1
        modern_real_failures.append(
            {
                "case_id": res.case_id,
                "language": res.language,
                "category": res.category,
                "sentence": res.sentence,
                "target_surface": res.target_surface,
                "expected_readings": res.expected_readings,
                "actual_reading": res.actual_reading,
                "reading_correct": res.reading_correct,
                "expected_lemmas": res.expected_lemmas,
                "actual_lemmas": res.actual_lemmas,
                "lemma_correct": res.lemma_correct,
                "expected_def_keywords": case.expected_def_keywords,
                "actual_definitions": res.actual_definitions,
                "definition_hit": res.definition_hit,
                "root_cause_bucket": bucket,
                "diagnosis": diagnosis,
            }
        )

    legacy_only_rescued: list[dict[str, Any]] = []
    for leg, mod in zip(
        cell_results["legacy_real_dict"], cell_results["modern_real_dict"], strict=True
    ):
        leg_ok = leg.reading_correct and leg.lemma_correct and leg.definition_hit
        mod_ok = mod.reading_correct and mod.lemma_correct and mod.definition_hit
        if (not leg_ok) and mod_ok:
            legacy_only_rescued.append(
                {
                    "case_id": mod.case_id,
                    "language": mod.language,
                    "category": mod.category,
                    "target_surface": mod.target_surface,
                    "legacy_reading": leg.actual_reading,
                    "modern_reading": mod.actual_reading,
                    "legacy_lemmas": leg.actual_lemmas,
                    "modern_lemmas": mod.actual_lemmas,
                }
            )

    zh_cases = [c for c in suite.cases if c.language == "zh"]
    client_vs_server = _run_mandarin_client_vs_server_audit(
        zh_cases, cell_results["modern_real_dict"]
    )
    print(
        f"[heldout-nlp] Mandarin client (pinyin-pro) vs server (CC-CEDICT): "
        f"exact_agree={client_vs_server['exact_agreement_count']}/50 "
        f"({client_vs_server['exact_agreement_rate']*100:.1f}%), "
        f"client_acc={client_vs_server['client_reading_match_rate']*100:.1f}%, "
        f"server_acc={client_vs_server['server_reading_match_rate']*100:.1f}%",
        flush=True,
    )

    provenance = collect_environment_provenance(models_root=MODELS_ROOT, repo_root=REPO_ROOT)
    report = {
        "benchmark": "heldout_nlp_2x2_factorial",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "suite_path": "asr-sidecar/evals/heldout_nlp_suite.json",
        "suite_name": suite.suite_name,
        "total_cases": len(suite.cases),
        "cases_per_language": dict(lang_counts),
        "contamination_check": contamination,
        "provenance": {
            **provenance.model_dump(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "node_version": client_vs_server["node_version"],
            "pinyin_pro_version": client_vs_server["pinyin_pro_version"],
        },
        "factorial_cells": cell_reports,
        "factorial_effects": factorial_effects,
        "failure_taxonomy": {
            "modern_real_dict_total_failures": len(modern_real_failures),
            "root_cause_counts": dict(sorted(root_cause_counts.items())),
            "modern_real_dict_failures": modern_real_failures,
            "rescued_by_modern_analyzer_count": len(legacy_only_rescued),
            "rescued_by_modern_analyzer_samples": legacy_only_rescued[:20],
        },
        "mandarin_client_vs_server_audit": client_vs_server,
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[heldout-nlp] Wrote {OUTPUT_PATH}", flush=True)


if __name__ == "__main__":
    main()
