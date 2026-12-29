from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
LOOKAHEAD_JSON = REPO_ROOT / "docs" / "benchmarks" / "results" / "lookahead_results.json"
NLP_JSON = REPO_ROOT / "docs" / "benchmarks" / "results" / "nlp_ablation.json"
ASSETS_DIR = REPO_ROOT / "docs" / "benchmarks" / "assets"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 10,
        "axes.titlesize": 11.5,
        "axes.titleweight": "bold",
        "axes.labelsize": 10,
        "axes.edgecolor": "#CBD5E1",
        "axes.linewidth": 0.9,
        "xtick.color": "#1E293B",
        "ytick.color": "#1E293B",
        "text.color": "#0F172A",
        "figure.facecolor": "white",
        "axes.facecolor": "#F8FAFC",
        "grid.color": "#E2E8F0",
        "grid.linestyle": "--",
        "grid.linewidth": 0.7,
    }
)


def plot_lookahead_deadlines(data: dict[str, Any], out_path: Path) -> None:
    horizons = ["15s", "30s", "60s", "120s"]
    x = np.arange(len(horizons))

    hit_rates = [
        data["horizons"][h]["continuous_cold_start"]["caption_deadline_hit_rate_pct"]
        for h in horizons
    ]
    ttfc = [
        data["horizons"][h]["continuous_cold_start"]["time_to_first_usable_caption_sec"]
        for h in horizons
    ]
    pipe_rtf = [
        data["horizons"][h]["continuous_cold_start"]["end_to_end_pipeline_rtf"]
        for h in horizons
    ]
    overlap_amp = [
        data["horizons"][h]["continuous_cold_start"]["overlap_amplification_ratio"]
        for h in horizons
    ]
    chunks = [
        data["horizons"][h]["continuous_cold_start"]["chunk_count"]
        for h in horizons
    ]

    wasted_pct = [
        data["horizons"][h]["mid_video_seek_stress"]["wasted_speculative_audio_pct"]
        for h in horizons
    ]
    cold_p50 = [
        data["horizons"][h]["mid_video_seek_stress"]["cold_seek_recovery_p50_sec"]
        for h in horizons
    ]
    cold_p95 = [
        data["horizons"][h]["mid_video_seek_stress"]["cold_seek_recovery_p95_sec"]
        for h in horizons
    ]
    warm_p50_ms = [
        data["horizons"][h]["mid_video_seek_stress"]["warm_cache_seek_latency_p50_ms"]
        for h in horizons
    ]

    hw = data["hardware_and_config"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.0, 6.0), dpi=300)
    fig.subplots_adjust(wspace=0.36, top=0.80, bottom=0.17, left=0.07, right=0.93)

    bars1 = ax1.bar(
        x,
        hit_rates,
        width=0.52,
        color="#2563EB",
        alpha=0.86,
        edgecolor="#1D4ED8",
        linewidth=1.0,
        label="Caption Deadline Hit Rate (%)",
        zorder=2,
    )
    ax1.set_title("A. Continuous Cold-Start Playback (0s → 300s)", pad=10)
    ax1.set_xlabel("Lookahead Horizon")
    ax1.set_ylabel("Caption Deadline Hit Rate (%)", color="#1D4ED8", fontweight="bold")
    ax1.set_xticks(x, horizons)
    y1_min = max(0.0, min(hit_rates) - 16.0)
    ax1.set_ylim(y1_min, 108.5)
    ax1.grid(axis="y", zorder=0)

    for rect, hr, t0, n_ch in zip(bars1, hit_rates, ttfc, chunks, strict=True):
        ax1.text(
            rect.get_x() + rect.get_width() / 2.0,
            hr + 0.7,
            f"{hr:.1f}%\n(TTFC {t0:.2f}s)",
            ha="center",
            va="bottom",
            fontsize=8.2,
            fontweight="bold",
            color="#1E3A8A",
        )
        ax1.text(
            rect.get_x() + rect.get_width() / 2.0,
            y1_min + 1.0,
            f"{n_ch} chunks",
            ha="center",
            va="bottom",
            fontsize=8.2,
            color="white",
            fontweight="bold",
            zorder=4,
        )

    ax1_r = ax1.twinx()
    ax1_r.plot(
        x,
        pipe_rtf,
        color="#D97706",
        marker="o",
        linewidth=2.4,
        markersize=7.2,
        label="End-to-End Pipeline RTF",
        zorder=5,
    )
    ax1_r.set_ylabel(
        "End-to-End Pipeline RTF (lower = faster)",
        color="#B45309",
        fontweight="bold",
    )
    ax1_r.set_ylim(0.0, 0.165)
    ax1_r.spines["top"].set_visible(False)

    rtf_bbox = {
        "boxstyle": "round,pad=0.22",
        "facecolor": "#FFFBEB",
        "edgecolor": "#F59E0B",
        "alpha": 0.96,
    }
    for xi, rtf_val, amp in zip(x, pipe_rtf, overlap_amp, strict=True):
        y_off = 12 if xi != 0 else 11
        ax1_r.annotate(
            f"RTF {rtf_val:.3f}\n({amp:.2f}× audio)",
            (xi, rtf_val),
            textcoords="offset points",
            xytext=(0, y_off),
            ha="center",
            fontsize=7.7,
            color="#92400E",
            fontweight="bold",
            bbox=rtf_bbox,
            zorder=6,
        )

    h1, l1 = ax1.get_legend_handles_labels()
    h1r, l1r = ax1_r.get_legend_handles_labels()
    ax1.legend(
        h1 + h1r,
        l1 + l1r,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.0),
        ncol=2,
        fontsize=8.0,
        framealpha=0.96,
    )

    bars2 = ax2.bar(
        x,
        wasted_pct,
        width=0.52,
        color="#DC2626",
        alpha=0.80,
        edgecolor="#B91C1C",
        linewidth=1.0,
        label="Wasted Speculative Audio (%)",
        zorder=2,
    )
    ax2.set_title("B. Mid-Video Seek Stress (5 Uncached + 2 Warm Jumps)", pad=10)
    ax2.set_xlabel("Lookahead Horizon")
    ax2.set_ylabel("Wasted Speculative Audio (%)", color="#B91C1C", fontweight="bold")
    ax2.set_xticks(x, horizons)
    ax2.set_ylim(0.0, 118.0)
    ax2.grid(axis="y", zorder=0)

    for rect, wp in zip(bars2, wasted_pct, strict=True):
        ax2.text(
            rect.get_x() + rect.get_width() / 2.0,
            wp + 2.0,
            f"{wp:.1f}%",
            ha="center",
            va="bottom",
            fontsize=8.6,
            fontweight="bold",
            color="#991B1B",
        )

    ax2_r = ax2.twinx()
    ax2_r.plot(
        x,
        cold_p50,
        color="#0F766E",
        marker="s",
        linewidth=2.3,
        markersize=6.8,
        label="Cold Seek Recovery p50 (s)",
        zorder=5,
    )
    ax2_r.plot(
        x,
        cold_p95,
        color="#0D9488",
        marker="^",
        linestyle="--",
        linewidth=1.9,
        markersize=6.8,
        label="Cold Seek Recovery p95 (s)",
        zorder=5,
    )
    ax2_r.set_ylabel("Cold Seek Recovery Time (s)", color="#0F766E", fontweight="bold")
    ax2_r.set_ylim(0.0, 3.15)
    ax2_r.spines["top"].set_visible(False)

    p50_bbox = {
        "boxstyle": "round,pad=0.18",
        "facecolor": "white",
        "edgecolor": "#0F766E",
        "alpha": 0.94,
    }
    p95_bbox = {
        "boxstyle": "round,pad=0.18",
        "facecolor": "#F0FDFA",
        "edgecolor": "#0D9488",
        "alpha": 0.94,
    }
    for xi, p50_v, p95_v in zip(x, cold_p50, cold_p95, strict=True):
        ax2_r.annotate(
            f"p50 {p50_v:.2f}s",
            (xi, p50_v),
            textcoords="offset points",
            xytext=(0, -18),
            ha="center",
            fontsize=7.6,
            color="#115E59",
            fontweight="bold",
            bbox=p50_bbox,
            zorder=6,
        )
        p95_xytext = (34, -3) if xi == 0 else (0, 10)
        ax2_r.annotate(
            f"p95 {p95_v:.2f}s",
            (xi, p95_v),
            textcoords="offset points",
            xytext=p95_xytext,
            ha="center",
            fontsize=7.6,
            color="#0F766E",
            fontweight="bold",
            bbox=p95_bbox,
            zorder=6,
        )

    h2, l2 = ax2.get_legend_handles_labels()
    h2r, l2r = ax2_r.get_legend_handles_labels()
    ax2.legend(
        h2 + h2r,
        l2 + l2r,
        loc="upper left",
        fontsize=8.0,
        framealpha=0.96,
    )

    warm_med = float(np.median(warm_p50_ms))
    fig.suptitle(
        "PinyinStream Consumer-Hardware Lookahead Horizon Trade-Off "
        f"({hw['cpu_model']}, {hw['asr_num_threads']} CPU Threads)",
        fontsize=12.8,
        fontweight="bold",
        y=0.95,
    )
    footer = (
        f"Real pipeline: ffmpeg + Silero VAD + {hw['asr_model']} on google/fleurs cmn_hans_cn "
        f"test audio (speech ratio {data['audio_timeline']['speech_ratio']:.0%}).\n"
        f"Warm-cache seek latency: {warm_med:.4f} ms median | "
        f"Peak process RSS: {hw['peak_process_rss_mb']:.1f} MB."
    )
    fig.text(0.5, 0.025, footer, ha="center", fontsize=8.6, color="#475569")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def plot_nlp_factorial(data: dict[str, Any], out_path: Path) -> None:
    scopes = ["zh", "ja", "ko", "overall"]
    scope_labels = [
        "Mandarin\n(ZH, n=50)",
        "Japanese\n(JA, n=50)",
        "Korean\n(KO, n=50)",
        "Overall\n(N=150)",
    ]
    cells = [
        ("legacy_fallback_only", "Legacy + Fallback", "#94A3B8"),
        ("legacy_real_dict", "Legacy + Real Dict", "#F59E0B"),
        ("modern_fallback_only", "Modern + Fallback", "#38BDF8"),
        ("modern_real_dict", "Modern + Real Dict", "#16A34A"),
    ]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14.4, 6.2), dpi=300)
    fig.subplots_adjust(wspace=0.24, top=0.79, bottom=0.18, left=0.06, right=0.97)

    x = np.arange(len(scopes))
    width = 0.19
    for idx, (cell_key, cell_label, color) in enumerate(cells):
        vals = [
            data["factorial_cells"][cell_key]["by_language"][s]["gloss_keyword_coverage"] * 100.0
            for s in scopes
        ]
        offsets = x + (idx - 1.5) * width
        bars = ax1.bar(
            offsets,
            vals,
            width=width * 0.92,
            color=color,
            edgecolor="#1E293B",
            linewidth=0.6,
            label=cell_label,
            zorder=3,
        )
        for rect, val in zip(bars, vals, strict=True):
            label_y = val + 1.5 if val > 0.0 else 1.5
            ax1.text(
                rect.get_x() + rect.get_width() / 2.0,
                label_y,
                f"{val:.0f}%",
                ha="center",
                va="bottom",
                fontsize=7.7,
                fontweight="bold",
                color="#0F172A",
            )

    ax1.set_title("A. 2×2 Factorial Gloss Coverage (0% Fallback Overlap)", pad=10)
    ax1.set_ylabel("Gloss Keyword Coverage (%)", fontweight="bold")
    ax1.set_xticks(x, scope_labels)
    ax1.set_ylim(0.0, 118.0)
    ax1.grid(axis="y", zorder=0)
    ax1.legend(loc="upper center", ncol=2, fontsize=8.1, framealpha=0.96)

    effect_specs = [
        ("dictionary_given_legacy", "Dict Gain (Real − Fallback | Legacy)", "#F59E0B"),
        ("analyzer_given_real_dict", "Analyzer Gain (Modern − Legacy | Real)", "#2563EB"),
        ("combined_total_gain", "Combined Gain (Modern+Real − Legacy+FB)", "#16A34A"),
    ]
    w2 = 0.24
    for idx, (eff_key, eff_label, color) in enumerate(effect_specs):
        means: list[float] = []
        err_lo: list[float] = []
        err_hi: list[float] = []
        for s in scopes:
            eff = data["factorial_effects"][s]["gloss_keyword_coverage"][eff_key]
            m = float(eff["delta_pp"])
            lo = float(eff["ci95_low_pp"])
            hi = float(eff["ci95_high_pp"])
            means.append(m)
            err_lo.append(max(0.0, m - lo))
            err_hi.append(max(0.0, hi - m))

        offsets = x + (idx - 1.0) * w2
        bars = ax2.bar(
            offsets,
            means,
            width=w2 * 0.90,
            color=color,
            alpha=0.88,
            edgecolor="#1E293B",
            linewidth=0.6,
            yerr=[err_lo, err_hi],
            capsize=3.5,
            error_kw={"elinewidth": 1.15, "ecolor": "#0F172A"},
            label=eff_label,
            zorder=3,
        )
        for rect, m, ehi in zip(bars, means, err_hi, strict=True):
            ax2.text(
                rect.get_x() + rect.get_width() / 2.0,
                m + ehi + 1.8,
                f"+{m:.0f}" if m > 0 else f"{m:.0f}",
                ha="center",
                va="bottom",
                fontsize=7.9,
                fontweight="bold",
                color="#0F172A",
            )

    ax2.axhline(0.0, color="#475569", linewidth=0.9, zorder=2)
    ax2.set_title("B. Causal Decomposition on Gloss Coverage (95% Bootstrap CI)", pad=10)
    ax2.set_ylabel("Effect Size (percentage points, pp)", fontweight="bold")
    ax2.set_xticks(x, scope_labels)
    ax2.set_ylim(-6.0, 126.0)
    ax2.grid(axis="y", zorder=0)
    ax2.legend(loc="upper center", ncol=1, fontsize=8.0, framealpha=0.96)

    mod_lat = (
        data["factorial_cells"]["modern_real_dict"]["calibrated_latency"]["by_language"]["overall"]
    )
    audit = data["mandarin_client_vs_server_audit"]
    fig.suptitle(
        "Uncontaminated 2×2 Factorial CJK NLP Ablation (N = 150 Held-Out Sentences)",
        fontsize=12.8,
        fontweight="bold",
        y=0.95,
    )
    footer = (
        "10,000-resample paired bootstrap 95% CIs (seed=42). "
        "ZH uses cedict-maxmatch in both analyzer modes (0 pp analyzer delta).\n"
        f"Modern+Real calibrated latency (3,000 lookups): "
        f"p50={mod_lat['p50']['estimate_ms']:.2f} ms, p95={mod_lat['p95']['estimate_ms']:.2f} ms, "
        f"p99={mod_lat['p99']['estimate_ms']:.2f} ms | "
        f"ZH pinyin-pro vs CC-CEDICT exact agreement: {audit['exact_agreement_rate']*100:.0f}%."
    )
    fig.text(0.5, 0.025, footer, ha="center", fontsize=8.5, color="#475569")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=300)
    plt.close(fig)


def main() -> None:
    lookahead_data = json.loads(LOOKAHEAD_JSON.read_text(encoding="utf-8"))
    nlp_data = json.loads(NLP_JSON.read_text(encoding="utf-8"))

    out_lookahead = ASSETS_DIR / "lookahead_deadlines.png"
    out_nlp = ASSETS_DIR / "nlp_factorial.png"

    plot_lookahead_deadlines(lookahead_data, out_lookahead)
    print(f"[plot] Wrote {out_lookahead}", flush=True)

    plot_nlp_factorial(nlp_data, out_nlp)
    print(f"[plot] Wrote {out_nlp}", flush=True)


if __name__ == "__main__":
    main()
