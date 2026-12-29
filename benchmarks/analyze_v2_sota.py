from __future__ import annotations

import argparse
import json
import sys
import re
from pathlib import Path
from typing import Any

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "benchmarks") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "benchmarks"))

import analyze_asr_results as ar

NEMOTRON_LOCALE_TAG_RE = re.compile(r"<(?:zh-CN|ja-JP|ko-KR|[a-z]{2}-[A-Z]{2})>\s*$")

LANG_ORDER: tuple[str, ...] = ("zh", "ja", "ko")
LANG_TITLES: dict[str, str] = {
    "zh": "Mandarin (ZH, n=120)",
    "ja": "Japanese (JA, n=120)",
    "ko": "Korean (KO, n=120)",
}
SNR_ORDER: tuple[int | None, ...] = (None, 20, 10, 5, 0, -5)
SNR_LABELS: dict[int | None, str] = {
    None: "Clean",
    20: "+20",
    10: "+10",
    5: "+5",
    0: "0",
    -5: "-5",
}

MODEL_META: dict[str, dict[str, str]] = {
    "sensevoice_small_int8": {
        "label": "SenseVoiceSmall-int8 (v1, CPU)",
        "color": "#64748B",
        "marker": "o",
        "ls": "--",
    },
    "faster_whisper_large_v3_turbo": {
        "label": "Whisper large-v3-turbo (v1, GPU)",
        "color": "#0F172A",
        "marker": "^",
        "ls": "-",
    },
    "qwen3_asr_0.6b": {
        "label": "Qwen3-ASR 0.6B (v2)",
        "color": "#0072B2",
        "marker": "s",
        "ls": "-",
    },
    "qwen3_asr_1.7b": {
        "label": "Qwen3-ASR 1.7B (v2)",
        "color": "#009E73",
        "marker": "D",
        "ls": "-",
    },
    "nemotron_streaming_cjk": {
        "label": "Nemotron 3.5 Streaming 0.6B (v2)",
        "color": "#D55E00",
        "marker": "P",
        "ls": "-.",
    },
    "firered_asr_aed_l": {
        "label": "FireRedASR-AED-L (v2, ZH)",
        "color": "#CC79A7",
        "marker": "v",
        "ls": "-",
    },
    "parakeet_tdt_ctc_0.6b_ja": {
        "label": "Parakeet-TDT-CTC 0.6B (v2, JA)",
        "color": "#E69F00",
        "marker": "X",
        "ls": "-",
    },
}


def plot_comparison(summary_rows: list[dict[str, Any]], out_path: Path) -> None:
    plt = ar._configure_matplotlib()

    lookup: dict[tuple[str, str, int | None], dict[str, Any]] = {}
    present_models: list[str] = []
    for row in summary_rows:
        if row["language"] in LANG_ORDER:
            lookup[(row["language"], row["model"], row["snr_db"])] = row
            if row["model"] not in present_models:
                present_models.append(row["model"])

    ordered_models = [m for m in MODEL_META if m in present_models]
    for m in present_models:
        if m not in ordered_models:
            ordered_models.append(m)

    fig, axes = plt.subplots(1, 3, figsize=(14.6, 5.1), sharey=True)
    x_vals = np.arange(len(SNR_ORDER))
    x_labels = [SNR_LABELS[s] for s in SNR_ORDER]
    max_cer = 0.0

    for ax, lang in zip(axes, LANG_ORDER, strict=True):
        for model in ordered_models:
            meta = MODEL_META.get(
                model,
                {"label": model, "color": "#334155", "marker": "o", "ls": "-"},
            )
            ys: list[float] = []
            lo_ys: list[float] = []
            hi_ys: list[float] = []
            valid_x: list[int] = []
            for i, snr in enumerate(SNR_ORDER):
                cell = lookup.get((lang, model, snr))
                if cell and cell["corpus_cer"] is not None:
                    val = cell["corpus_cer"] * 100.0
                    lo, hi = cell["corpus_cer_ci95"]
                    valid_x.append(i)
                    ys.append(val)
                    lo_ys.append(lo * 100.0)
                    hi_ys.append(hi * 100.0)
                    max_cer = max(max_cer, hi * 100.0)
            if not valid_x:
                continue
            ax.plot(
                valid_x,
                ys,
                label=meta["label"],
                color=meta["color"],
                marker=meta["marker"],
                linestyle=meta["ls"],
                linewidth=2.1,
                markersize=5.8,
            )
            ax.fill_between(valid_x, lo_ys, hi_ys, color=meta["color"], alpha=0.10, linewidth=0)

        ax.set_title(LANG_TITLES[lang], pad=10, color="#0F172A")
        ax.set_xticks(x_vals)
        ax.set_xticklabels(x_labels)
        ax.set_xlabel("Active-Speech SNR (dB vs MUSAN Music)", labelpad=6, color="#334155")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    axes[0].set_ylabel("Corpus CER (%, lower is better)", color="#334155")
    axes[0].set_ylim(0, min(105.0, max(35.0, max_cer * 1.12)))

    handles_seen: dict[str, Any] = {}
    for ax in axes:
        hs, ls = ax.get_legend_handles_labels()
        for h, l in zip(hs, ls, strict=True):
            handles_seen.setdefault(l, h)

    fig.legend(
        list(handles_seen.values()),
        list(handles_seen.keys()),
        loc="upper center",
        bbox_to_anchor=(0.5, 1.03),
        ncol=min(4, max(1, len(handles_seen))),
        fontsize=8.6,
        framealpha=0.96,
    )
    fig.suptitle(
        "PinyinStream CJK ASR Benchmark: v1 Baselines vs 2026 SOTA GPU Contenders",
        y=1.12,
        fontsize=12.6,
        fontweight="bold",
        color="#0F172A",
    )
    fig.text(
        0.5,
        -0.03,
        "Google FLEURS test (360 paired utts, seed=20261229) + OpenSLR-17 MUSAN 8 instrumental tracks; OpenCC t2s for ZH; 95% bootstrap CIs (10,000 resamples).",
        ha="center",
        fontsize=8.4,
        color="#64748B",
    )
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze v2 SOTA GPU ASR models against v1.")
    parser.add_argument(
        "--v1-results",
        type=Path,
        default=REPO_ROOT / "docs" / "benchmarks" / "results" / "asr_results.jsonl.gz",
    )
    parser.add_argument(
        "--v2-results",
        type=Path,
        default=REPO_ROOT / "docs" / "benchmarks" / "results" / "v2_gpu_models.jsonl.gz",
    )
    parser.add_argument(
        "--v2-env",
        type=Path,
        default=REPO_ROOT / "docs" / "benchmarks" / "results" / "v2_gpu_environment.json",
    )
    parser.add_argument(
        "--summary-out",
        type=Path,
        default=REPO_ROOT / "docs" / "benchmarks" / "results" / "v2_gpu_summary.json",
    )
    parser.add_argument(
        "--chart-out",
        type=Path,
        default=REPO_ROOT / "docs" / "benchmarks" / "assets" / "v2_sota_model_comparison.png",
    )
    args = parser.parse_args()

    v1_rows = [
        r
        for r in ar.load_jsonl(args.v1_results)
        if r.get("audio_filter") == "none"
        and r.get("vad_mode") == "reference"
        and r.get("model") in ("sensevoice_small_int8", "faster_whisper_large_v3_turbo")
    ]
    v2_rows = ar.load_jsonl(args.v2_results)
    for row in v2_rows:
        if row.get("model") == "nemotron_streaming_cjk" and row.get("hypothesis_text"):
            row["hypothesis_text"] = NEMOTRON_LOCALE_TAG_RE.sub("", str(row["hypothesis_text"])).strip()
    enriched = ar.enrich_rows(v1_rows + v2_rows)

    grouped: dict[tuple[str, str, int | None], list[dict[str, Any]]] = {}
    for row in enriched:
        key = (str(row["language"]), str(row["model"]), row["snr_db"])
        grouped.setdefault(key, []).append(row)

    v2_models = sorted({str(r["model"]) for r in v2_rows})
    summary_rows: list[dict[str, Any]] = []
    for (lang, model, snr), g_rows in sorted(
        grouped.items(),
        key=lambda kv: (kv[0][0], kv[0][1], -999 if kv[0][2] is None else -kv[0][2]),
    ):
        stats = ar.summarize_group(g_rows, seed=42)
        summary_rows.append(
            {
                "language": lang,
                "model": model,
                "snr_db": snr,
                "snr_label": "Clean" if snr is None else f"{snr:+d} dB",
                **stats,
            }
        )

    paired_vs_turbo: list[dict[str, Any]] = []
    paired_vs_sv: list[dict[str, Any]] = []
    for model in v2_models:
        for lang in LANG_ORDER:
            for snr in SNR_ORDER:
                cand = grouped.get((lang, model, snr), [])
                if not cand:
                    continue
                base_turbo = grouped.get((lang, "faster_whisper_large_v3_turbo", snr), [])
                if base_turbo:
                    d = ar.paired_bootstrap_cer_delta(base_turbo, cand, n_resamples=10_000, seed=42)
                    paired_vs_turbo.append(
                        {"model": model, "language": lang, "snr_db": snr, **d}
                    )
                base_sv = grouped.get((lang, "sensevoice_small_int8", snr), [])
                if base_sv:
                    d = ar.paired_bootstrap_cer_delta(base_sv, cand, n_resamples=10_000, seed=42)
                    paired_vs_sv.append(
                        {"model": model, "language": lang, "snr_db": snr, **d}
                    )

    env_meta = json.loads(args.v2_env.read_text(encoding="utf-8")) if args.v2_env.exists() else None
    payload = {
        "schema_version": "2.0",
        "v1_rows_included": len(v1_rows),
        "v2_rows_included": len(v2_rows),
        "v2_models": v2_models,
        "v2_compute_usd": env_meta.get("total_estimated_usd") if env_meta else None,
        "bootstrap_config": {"n_resamples": 10_000, "seed": 42, "pairing_unit": "utterance_id"},
        "summary_rows": summary_rows,
        "paired_vs_whisper_large_v3_turbo": paired_vs_turbo,
        "paired_vs_sensevoice_small_int8": paired_vs_sv,
    }
    args.summary_out.parent.mkdir(parents=True, exist_ok=True)
    args.summary_out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    plot_comparison(summary_rows, args.chart_out)
    print(
        f"[analyze_v2] Wrote {args.summary_out} ({len(summary_rows)} cells) and {args.chart_out}.",
        flush=True,
    )


if __name__ == "__main__":
    main()
