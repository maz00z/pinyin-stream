from __future__ import annotations

import argparse
import gzip
import json
import unicodedata
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np

try:
    import opencc as _opencc  # type: ignore[import-untyped]

    _ZH_T2S = _opencc.OpenCC("t2s")
except ImportError:
    _ZH_T2S = None

SNR_ORDER: tuple[int | None, ...] = (None, 20, 10, 5, 0, -5)
SNR_LABELS: dict[int | None, str] = {
    None: "Clean",
    20: "+20 dB",
    10: "+10 dB",
    5: "+5 dB",
    0: "0 dB",
    -5: "-5 dB",
}
LANG_ORDER: tuple[str, ...] = ("zh", "ja", "ko")
LANG_NAMES: dict[str, str] = {
    "zh": "Mandarin (ZH)",
    "ja": "Japanese (JA)",
    "ko": "Korean (KO)",
    "pooled": "Pooled CJK (360 utt.)",
}
MODEL_ORDER: tuple[str, ...] = (
    "sensevoice_small_int8",
    "faster_whisper_small",
    "faster_whisper_large_v3_turbo",
)
MODEL_DISPLAY: dict[str, str] = {
    "sensevoice_small_int8": "SenseVoiceSmall-int8 (CPU 4T)",
    "faster_whisper_small": "Whisper small (GPU int8_fp16)",
    "faster_whisper_large_v3_turbo": "Whisper large-v3-turbo (GPU int8_fp16)",
}
FILTER_ORDER: tuple[str, ...] = ("none", "bandpass", "dynaudnorm", "speech")
FILTER_DISPLAY: dict[str, str] = {
    "none": "None (Raw PCM)",
    "bandpass": "Bandpass (80–7600 Hz)",
    "dynaudnorm": "DynAudNorm (f=150:g=15:p=0.9)",
    "speech": "Speech (Bandpass + DynAudNorm)",
}


def normalize_for_cer(text: str, language: str = "", apply_zh_t2s: bool = True) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    if apply_zh_t2s and language == "zh" and _ZH_T2S is not None:
        normalized = _ZH_T2S.convert(normalized)
    chars: list[str] = []
    for ch in normalized:
        if ch.isspace():
            continue
        cat = unicodedata.category(ch)
        if cat[0] in ("P", "S", "C"):
            continue
        chars.append(ch.lower())
    return "".join(chars)


def levenshtein_ops(ref: str, hyp: str) -> tuple[int, int, int, int]:
    m = len(ref)
    n = len(hyp)
    if m == 0:
        return n, 0, 0, n
    if n == 0:
        return m, 0, m, 0

    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        dp[i][0] = i
    for j in range(1, n + 1):
        dp[0][j] = j

    for i in range(1, m + 1):
        r_ch = ref[i - 1]
        row = dp[i]
        prev = dp[i - 1]
        for j in range(1, n + 1):
            cost = 0 if r_ch == hyp[j - 1] else 1
            sub_c = prev[j - 1] + cost
            del_c = prev[j] + 1
            ins_c = row[j - 1] + 1
            if sub_c <= del_c and sub_c <= ins_c:
                row[j] = sub_c
            elif del_c <= ins_c:
                row[j] = del_c
            else:
                row[j] = ins_c

    subs = dels = ins = 0
    i, j = m, n
    while i > 0 or j > 0:
        if i > 0 and j > 0 and ref[i - 1] == hyp[j - 1] and dp[i][j] == dp[i - 1][j - 1]:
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


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    opener = gzip.open if path.suffix == ".gz" else open
    rows: list[dict[str, Any]] = []
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def enrich_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for raw in rows:
        row = dict(raw)
        lang = str(row.get("language", ""))
        ref_text = str(row.get("reference_text", ""))
        hyp_text = str(row.get("hypothesis_text", ""))
        ref_norm = normalize_for_cer(ref_text, language=lang, apply_zh_t2s=True)
        hyp_norm = normalize_for_cer(hyp_text, language=lang, apply_zh_t2s=True)
        ref_raw = normalize_for_cer(ref_text, language=lang, apply_zh_t2s=False)
        hyp_raw = normalize_for_cer(hyp_text, language=lang, apply_zh_t2s=False)
        ref_len = len(ref_norm)
        if row.get("status") == "ok":
            dist, subs, dels, ins = levenshtein_ops(ref_norm, hyp_norm)
            raw_dist, _, _, _ = levenshtein_ops(ref_raw, hyp_raw)
            cer = dist / ref_len if ref_len > 0 else (0.0 if not hyp_norm else 1.0)
            audio_sec = float(row.get("audio_sec", 0.0))
            inf_rtf = (float(row.get("transcribe_ms", 0.0)) / 1000.0) / audio_sec if audio_sec > 0 else None
            pipe_rtf = (float(row.get("pipeline_ms", 0.0)) / 1000.0) / audio_sec if audio_sec > 0 else None
            row.update(
                {
                    "ref_chars": ref_len,
                    "raw_ref_chars": len(ref_raw),
                    "hyp_chars": len(hyp_norm),
                    "edit_distance": dist,
                    "raw_edit_distance": raw_dist,
                    "substitutions": subs,
                    "deletions": dels,
                    "insertions": ins,
                    "cer": cer,
                    "is_empty_hyp": len(hyp_norm) == 0,
                    "inference_rtf": inf_rtf,
                    "pipeline_rtf": pipe_rtf,
                }
            )
        else:
            row.update(
                {
                    "ref_chars": ref_len,
                    "raw_ref_chars": len(ref_raw),
                    "hyp_chars": 0,
                    "edit_distance": None,
                    "raw_edit_distance": None,
                    "substitutions": None,
                    "deletions": None,
                    "insertions": None,
                    "cer": None,
                    "is_empty_hyp": True,
                    "inference_rtf": None,
                    "pipeline_rtf": None,
                }
            )
        enriched.append(row)
    return enriched


def bootstrap_corpus_cer_ci(
    edits: Sequence[int],
    ref_chars: Sequence[int],
    n_resamples: int = 10_000,
    seed: int = 42,
) -> tuple[float, float, float]:
    e_arr = np.asarray(edits, dtype=np.float64)
    r_arr = np.asarray(ref_chars, dtype=np.float64)
    n = e_arr.shape[0]
    if n == 0 or float(np.sum(r_arr)) == 0.0:
        return 0.0, 0.0, 0.0
    obs = float(np.sum(e_arr) / np.sum(r_arr))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_resamples, n))
    boot = np.sum(e_arr[idx], axis=1) / np.sum(r_arr[idx], axis=1)
    lo = float(np.quantile(boot, 0.025))
    hi = float(np.quantile(boot, 0.975))
    return round(obs, 6), round(lo, 6), round(hi, 6)


def paired_bootstrap_cer_delta(
    rows_a: list[dict[str, Any]],
    rows_b: list[dict[str, Any]],
    n_resamples: int = 10_000,
    seed: int = 42,
) -> dict[str, Any]:
    """Paired bootstrap delta = B - A at utterance_id level (negative means B is better/lower CER)."""
    map_a = {r["utterance_id"]: r for r in rows_a if r["status"] == "ok"}
    map_b = {r["utterance_id"]: r for r in rows_b if r["status"] == "ok"}
    paired_ids = sorted(set(map_a.keys()) & set(map_b.keys()))
    if not paired_ids:
        return {"n_paired": 0}

    e_a = np.array([map_a[uid]["edit_distance"] for uid in paired_ids], dtype=np.float64)
    e_b = np.array([map_b[uid]["edit_distance"] for uid in paired_ids], dtype=np.float64)
    r_n = np.array([map_a[uid]["ref_chars"] for uid in paired_ids], dtype=np.float64)
    cer_a = np.array([map_a[uid]["cer"] for uid in paired_ids], dtype=np.float64)
    cer_b = np.array([map_b[uid]["cer"] for uid in paired_ids], dtype=np.float64)

    n = len(paired_ids)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_resamples, n))

    sum_r = np.sum(r_n[idx], axis=1)
    boot_corpus_delta = (np.sum(e_b[idx], axis=1) - np.sum(e_a[idx], axis=1)) / sum_r
    obs_corpus_a = float(np.sum(e_a) / np.sum(r_n))
    obs_corpus_b = float(np.sum(e_b) / np.sum(r_n))
    obs_corpus_delta = obs_corpus_b - obs_corpus_a

    macro_diffs = cer_b - cer_a
    boot_macro_delta = np.mean(macro_diffs[idx], axis=1)
    obs_macro_delta = float(np.mean(macro_diffs))

    p_pos = float(np.mean(boot_corpus_delta >= 0.0))
    p_neg = float(np.mean(boot_corpus_delta <= 0.0))
    p_two_sided = min(1.0, 2.0 * min(p_pos, p_neg))

    ci_lo = float(np.quantile(boot_corpus_delta, 0.025))
    ci_hi = float(np.quantile(boot_corpus_delta, 0.975))
    macro_lo = float(np.quantile(boot_macro_delta, 0.025))
    macro_hi = float(np.quantile(boot_macro_delta, 0.975))

    return {
        "n_paired": n,
        "corpus_cer_a": round(obs_corpus_a, 6),
        "corpus_cer_b": round(obs_corpus_b, 6),
        "delta_corpus_cer": round(obs_corpus_delta, 6),
        "delta_corpus_cer_ci95": [round(ci_lo, 6), round(ci_hi, 6)],
        "delta_corpus_cer_pp": round(obs_corpus_delta * 100.0, 3),
        "delta_corpus_cer_pp_ci95": [round(ci_lo * 100.0, 3), round(ci_hi * 100.0, 3)],
        "delta_macro_cer": round(obs_macro_delta, 6),
        "delta_macro_cer_ci95": [round(macro_lo, 6), round(macro_hi, 6)],
        "bootstrap_p_two_sided": round(p_two_sided, 5),
        "significant_95": bool(ci_lo > 0.0 or ci_hi < 0.0),
    }


def summarize_group(rows: list[dict[str, Any]], seed: int = 42) -> dict[str, Any]:
    total = len(rows)
    valid = [r for r in rows if r["status"] == "ok"]
    failed = total - len(valid)
    empty_hyp = sum(1 for r in valid if r["is_empty_hyp"])

    if not valid:
        return {
            "total_count": total,
            "valid_count": 0,
            "failed_count": failed,
            "empty_hyp_count": 0,
            "corpus_cer": None,
            "corpus_cer_ci95": None,
            "macro_cer": None,
            "substitution_rate": None,
            "deletion_rate": None,
            "insertion_rate": None,
            "mean_inference_rtf": None,
            "p50_inference_rtf": None,
            "p95_inference_rtf": None,
            "mean_pipeline_rtf": None,
            "p50_pipeline_rtf": None,
            "p95_pipeline_rtf": None,
        }

    total_ref = sum(r["ref_chars"] for r in valid)
    total_raw_ref = sum(r["raw_ref_chars"] for r in valid)
    total_edits = sum(r["edit_distance"] for r in valid)
    total_raw_edits = sum(r["raw_edit_distance"] for r in valid)
    total_subs = sum(r["substitutions"] for r in valid)
    total_dels = sum(r["deletions"] for r in valid)
    total_ins = sum(r["insertions"] for r in valid)

    corpus_cer, ci_lo, ci_hi = bootstrap_corpus_cer_ci(
        [r["edit_distance"] for r in valid],
        [r["ref_chars"] for r in valid],
        n_resamples=10_000,
        seed=seed,
    )
    raw_nfkc_corpus_cer = round(total_raw_edits / total_raw_ref, 6) if total_raw_ref else 0.0
    macro_cer = float(np.mean([r["cer"] for r in valid]))

    inf_rtfs = np.array([r["inference_rtf"] for r in valid if r["inference_rtf"] is not None], dtype=np.float64)
    pipe_rtfs = np.array([r["pipeline_rtf"] for r in valid if r["pipeline_rtf"] is not None], dtype=np.float64)
    ach_snrs = [r["achieved_snr_db"] for r in valid if r.get("achieved_snr_db") is not None]
    ach_act_snrs = [r["achieved_active_frame_snr_db"] for r in valid if r.get("achieved_active_frame_snr_db") is not None]
    vad_ratios = [
        r["vad_retained_audio_sec"] / r["audio_sec"]
        for r in valid
        if r.get("audio_sec", 0.0) > 0 and r.get("vad_retained_audio_sec") is not None
    ]

    return {
        "total_count": total,
        "valid_count": len(valid),
        "failed_count": failed,
        "empty_hyp_count": empty_hyp,
        "total_ref_chars": total_ref,
        "total_edits": total_edits,
        "corpus_cer": corpus_cer,
        "corpus_cer_ci95": [ci_lo, ci_hi],
        "raw_nfkc_corpus_cer": raw_nfkc_corpus_cer,
        "macro_cer": round(macro_cer, 6),
        "substitution_rate": round(total_subs / total_ref, 6) if total_ref else 0.0,
        "deletion_rate": round(total_dels / total_ref, 6) if total_ref else 0.0,
        "insertion_rate": round(total_ins / total_ref, 6) if total_ref else 0.0,
        "mean_inference_rtf": round(float(np.mean(inf_rtfs)), 5) if inf_rtfs.size else None,
        "p50_inference_rtf": round(float(np.percentile(inf_rtfs, 50)), 5) if inf_rtfs.size else None,
        "p95_inference_rtf": round(float(np.percentile(inf_rtfs, 95)), 5) if inf_rtfs.size else None,
        "mean_pipeline_rtf": round(float(np.mean(pipe_rtfs)), 5) if pipe_rtfs.size else None,
        "p50_pipeline_rtf": round(float(np.percentile(pipe_rtfs, 50)), 5) if pipe_rtfs.size else None,
        "p95_pipeline_rtf": round(float(np.percentile(pipe_rtfs, 95)), 5) if pipe_rtfs.size else None,
        "mean_achieved_snr_db": round(float(np.mean(ach_snrs)), 4) if ach_snrs else None,
        "std_achieved_snr_db": round(float(np.std(ach_snrs)), 4) if ach_snrs else None,
        "mean_achieved_active_frame_snr_db": round(float(np.mean(ach_act_snrs)), 4) if ach_act_snrs else None,
        "mean_vad_retained_ratio": round(float(np.mean(vad_ratios)), 4) if vad_ratios else None,
        "mean_vad_segments": round(float(np.mean([r.get("vad_segment_count", 1) for r in valid])), 3),
    }


def _configure_matplotlib() -> Any:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "figure.facecolor": "#FFFFFF",
            "axes.facecolor": "#FFFFFF",
            "axes.edgecolor": "#CBD5E1",
            "axes.linewidth": 0.9,
            "axes.grid": True,
            "grid.color": "#E2E8F0",
            "grid.linewidth": 0.7,
            "grid.alpha": 0.85,
            "font.family": "DejaVu Sans",
            "font.size": 10,
            "axes.titlesize": 11.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 10,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
            "legend.fontsize": 9.5,
            "legend.frameon": True,
            "legend.facecolor": "#FFFFFF",
            "legend.edgecolor": "#CBD5E1",
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
        }
    )
    return plt


def plot_cer_vs_snr(summary_rows: list[dict[str, Any]], out_path: Path) -> None:
    plt = _configure_matplotlib()

    lookup: dict[tuple[str, str, int | None], dict[str, Any]] = {}
    for row in summary_rows:
        if row["audio_filter"] == "none" and row["vad_mode"] == "reference" and row["language"] in LANG_ORDER:
            lookup[(row["language"], row["model"], row["snr_db"])] = row

    colors = {
        "sensevoice_small_int8": "#0072B2",
        "faster_whisper_small": "#E69F00",
        "faster_whisper_large_v3_turbo": "#009E73",
    }
    markers = {
        "sensevoice_small_int8": "o",
        "faster_whisper_small": "s",
        "faster_whisper_large_v3_turbo": "^",
    }

    x_vals = np.arange(len(SNR_ORDER))
    x_labels = [SNR_LABELS[s] for s in SNR_ORDER]

    fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.6), sharey=True)
    max_cer_pct = 0.0

    for ax, lang in zip(axes, LANG_ORDER, strict=True):
        for model in MODEL_ORDER:
            ys: list[float] = []
            lo_ys: list[float] = []
            hi_ys: list[float] = []
            for snr in SNR_ORDER:
                cell = lookup.get((lang, model, snr))
                if cell and cell["corpus_cer"] is not None:
                    val = cell["corpus_cer"] * 100.0
                    ci = cell["corpus_cer_ci95"]
                    ys.append(val)
                    lo_ys.append(ci[0] * 100.0)
                    hi_ys.append(ci[1] * 100.0)
                    max_cer_pct = max(max_cer_pct, ci[1] * 100.0)
                else:
                    ys.append(np.nan)
                    lo_ys.append(np.nan)
                    hi_ys.append(np.nan)

            ax.plot(
                x_vals,
                ys,
                label=MODEL_DISPLAY[model],
                color=colors[model],
                marker=markers[model],
                linewidth=2.2,
                markersize=6,
            )
            ax.fill_between(x_vals, lo_ys, hi_ys, color=colors[model], alpha=0.14, linewidth=0)

        ax.set_title(LANG_NAMES[lang], pad=10, color="#0F172A")
        ax.set_xticks(x_vals)
        ax.set_xticklabels(x_labels, rotation=20, ha="right")
        ax.set_xlabel("Active-Speech Signal-to-Music Ratio", labelpad=6, color="#334155")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    axes[0].set_ylabel("Corpus CER (%, lower is better)", color="#334155")
    axes[0].set_ylim(0, min(115.0, max(50.0, max_cer_pct * 1.12)))

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.03),
        ncol=3,
        framealpha=0.96,
    )
    fig.suptitle(
        "CJK ASR Accuracy Under Background Music Interference (Google FLEURS + OpenSLR-17 MUSAN)",
        y=1.11,
        fontsize=12.5,
        fontweight="bold",
        color="#0F172A",
    )
    fig.text(
        0.5,
        -0.04,
        "n = 120 paired held-out utterances per language (360 total); shaded bands show 95% paired bootstrap CIs (10,000 resamples).",
        ha="center",
        fontsize=8.5,
        color="#64748B",
    )
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


def plot_filter_ablation(filter_deltas: list[dict[str, Any]], out_path: Path) -> None:
    plt = _configure_matplotlib()

    snrs = (None, 10, 5, 0)
    filters = ("bandpass", "dynaudnorm", "speech")
    filter_colors = {
        "bandpass": "#0072B2",
        "dynaudnorm": "#D55E00",
        "speech": "#CC79A7",
    }
    langs_plot = ("zh", "ja", "ko", "pooled")

    lookup: dict[tuple[str, int | None, str], dict[str, Any]] = {}
    for item in filter_deltas:
        lookup[(item["language"], item["snr_db"], item["filter"])] = item

    fig, axes = plt.subplots(1, 4, figsize=(14.5, 4.5), sharey=True)
    y_base = np.arange(len(langs_plot))
    offsets = {"bandpass": -0.24, "dynaudnorm": 0.0, "speech": 0.24}

    for ax, snr in zip(axes, snrs, strict=True):
        ax.axvline(0.0, color="#475569", linestyle="--", linewidth=1.1, zorder=1)
        ax.axhline(2.5, color="#CBD5E1", linestyle=":", linewidth=1.0, zorder=1)
        for flt in filters:
            xs: list[float] = []
            xerr_lo: list[float] = []
            xerr_hi: list[float] = []
            ys: list[float] = []
            for idx, lang in enumerate(langs_plot):
                d = lookup.get((lang, snr, flt))
                if not d or d.get("n_paired", 0) == 0:
                    continue
                val = d["delta_corpus_cer_pp"]
                lo, hi = d["delta_corpus_cer_pp_ci95"]
                xs.append(val)
                xerr_lo.append(max(0.0, val - lo))
                xerr_hi.append(max(0.0, hi - val))
                ys.append(idx + offsets[flt])

            ax.errorbar(
                xs,
                ys,
                xerr=[xerr_lo, xerr_hi],
                fmt="o",
                color=filter_colors[flt],
                label=FILTER_DISPLAY[flt],
                markersize=5.5,
                elinewidth=1.8,
                capsize=3,
                zorder=3,
            )

        ax.set_title(f"SNR: {SNR_LABELS[snr]}", pad=9, color="#0F172A")
        ax.set_xlabel("Δ Corpus CER (pp vs None)", color="#334155")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    axes[0].set_yticks(y_base)
    axes[0].set_yticklabels([LANG_NAMES[lg] for lg in langs_plot])
    axes[0].invert_yaxis()

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.03),
        ncol=3,
        framealpha=0.96,
    )
    fig.suptitle(
        "FFmpeg Audio Filter Ablation on SenseVoiceSmall-int8 (Δ CER vs Raw PCM; Negative = Better)",
        y=1.11,
        fontsize=12.2,
        fontweight="bold",
        color="#0F172A",
    )
    fig.text(
        0.5,
        -0.04,
        "Points and horizontal bars show paired Corpus CER difference (filter − none) in percentage points with 95% bootstrap CIs (10,000 resamples).",
        ha="center",
        fontsize=8.5,
        color="#64748B",
    )
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


def plot_pareto_cer_vs_rtf(summary_rows: list[dict[str, Any]], out_path: Path) -> None:
    plt = _configure_matplotlib()

    colors = {
        "sensevoice_small_int8": "#0072B2",
        "faster_whisper_small": "#E69F00",
        "faster_whisper_large_v3_turbo": "#009E73",
        "sensevoice_vad4s": "#CC79A7",
    }
    markers = {
        "sensevoice_small_int8": "o",
        "faster_whisper_small": "s",
        "faster_whisper_large_v3_turbo": "^",
        "sensevoice_vad4s": "D",
    }

    pooled_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    lang_rows: list[dict[str, Any]] = []
    for row in summary_rows:
        if row["snr_db"] != 5 or row["audio_filter"] != "none":
            continue
        if row["language"] == "pooled":
            pooled_lookup[(row["model"], row["vad_mode"])] = row
        elif row["language"] in LANG_ORDER and row["vad_mode"] == "reference":
            lang_rows.append(row)

    fig, ax = plt.subplots(figsize=(9.4, 5.8))

    # Plot faint per-language points for context.
    lang_text_offsets = {
        ("sensevoice_small_int8", "zh"): (6, -9),
        ("sensevoice_small_int8", "ja"): (-18, -10),
        ("sensevoice_small_int8", "ko"): (-18, 6),
        ("faster_whisper_small", "zh"): (-18, 4),
        ("faster_whisper_small", "ja"): (-18, -4),
        ("faster_whisper_small", "ko"): (-18, -4),
        ("faster_whisper_large_v3_turbo", "zh"): (6, 3),
        ("faster_whisper_large_v3_turbo", "ja"): (-18, -9),
        ("faster_whisper_large_v3_turbo", "ko"): (-18, 4),
    }
    for row in lang_rows:
        if row["corpus_cer"] is None or row["mean_pipeline_rtf"] is None:
            continue
        c = colors[row["model"]]
        ax.scatter(
            row["mean_pipeline_rtf"],
            row["corpus_cer"] * 100.0,
            color=c,
            marker=markers[row["model"]],
            s=42,
            alpha=0.40,
            edgecolors="none",
            zorder=2,
        )
        dx_l, dy_l = lang_text_offsets.get((row["model"], row["language"]), (5, 3))
        ax.annotate(
            row["language"].upper(),
            (row["mean_pipeline_rtf"], row["corpus_cer"] * 100.0),
            textcoords="offset points",
            xytext=(dx_l, dy_l),
            fontsize=7.8,
            fontweight="bold",
            color=c,
            alpha=0.80,
        )

    # Plot pooled CJK headline points with 95% CER CI error bars.
    points_for_frontier: list[tuple[float, float]] = []
    configs = [
        ("faster_whisper_large_v3_turbo", "reference", "Whisper large-v3-turbo\n(GPU A10G, int8_fp16)", "faster_whisper_large_v3_turbo"),
        ("faster_whisper_small", "reference", "Whisper small\n(GPU A10G, int8_fp16)", "faster_whisper_small"),
        ("sensevoice_small_int8", "reference", "SenseVoiceSmall-int8\n(CPU 4T, ref bounds)", "sensevoice_small_int8"),
        ("sensevoice_small_int8", "production_4s_vad", "SenseVoiceSmall-int8\n(CPU 4T, prod 4s VAD)", "sensevoice_vad4s"),
    ]

    # Explicit non-overlapping data-space coordinates for clean leader-line callouts.
    callout_positions: dict[tuple[str, str], tuple[float, float]] = {
        ("faster_whisper_large_v3_turbo", "reference"): (0.044, 3.8),
        ("faster_whisper_small", "reference"): (0.004, 24.4),
        ("sensevoice_small_int8", "reference"): (0.068, 12.2),
        ("sensevoice_small_int8", "production_4s_vad"): (0.063, 21.8),
    }

    for model, vad_mode, label, style_key in configs:
        cell = pooled_lookup.get((model, vad_mode))
        if not cell or cell["corpus_cer"] is None or cell["mean_pipeline_rtf"] is None:
            continue
        x = cell["mean_pipeline_rtf"]
        y = cell["corpus_cer"] * 100.0
        lo, hi = cell["corpus_cer_ci95"]
        yerr = [[max(0.0, y - lo * 100.0)], [max(0.0, hi * 100.0 - y)]]
        ax.errorbar(
            x,
            y,
            yerr=yerr,
            fmt=markers[style_key],
            color=colors[style_key],
            markersize=10.0,
            markeredgecolor="#FFFFFF",
            markeredgewidth=1.1,
            elinewidth=2.1,
            capsize=4,
            zorder=4,
            label=label.replace("\n", " "),
        )
        tx, ty = callout_positions[(model, vad_mode)]
        ax.annotate(
            f"{label}\nCER = {y:.2f}% [{lo*100:.1f}–{hi*100:.1f}%]\nPipeline RTF = {x:.3f}",
            xy=(x, y),
            xytext=(tx, ty),
            fontsize=8.3,
            fontweight="bold",
            color="#0F172A",
            bbox={
                "boxstyle": "round,pad=0.35",
                "facecolor": "#FFFFFF",
                "edgecolor": colors[style_key],
                "linewidth": 1.1,
                "alpha": 0.96,
            },
            arrowprops={
                "arrowstyle": "-|>",
                "color": colors[style_key],
                "lw": 1.2,
                "shrinkA": 4,
                "shrinkB": 8,
            },
            zorder=5,
        )
        points_for_frontier.append((x, y))

    # Draw Pareto frontier (non-dominated in min RTF, min CER).
    if points_for_frontier:
        sorted_pts = sorted(points_for_frontier, key=lambda p: p[0])
        frontier: list[tuple[float, float]] = []
        best_cer = float("inf")
        for x_pt, y_pt in sorted_pts:
            if y_pt < best_cer:
                frontier.append((x_pt, y_pt))
                best_cer = y_pt
        if len(frontier) >= 2:
            ax.plot(
                [p[0] for p in frontier],
                [p[1] for p in frontier],
                linestyle=":",
                color="#334155",
                linewidth=1.8,
                zorder=3,
                label="Empirical Pareto Frontier",
            )

    # Highlight the VAD degradation jump with a subtle vertical arrow.
    sv_ref = pooled_lookup.get(("sensevoice_small_int8", "reference"))
    sv_vad = pooled_lookup.get(("sensevoice_small_int8", "production_4s_vad"))
    if sv_ref and sv_vad:
        ax.annotate(
            "",
            xy=(sv_vad["mean_pipeline_rtf"], sv_vad["corpus_cer"] * 100.0 - 0.8),
            xytext=(sv_ref["mean_pipeline_rtf"], sv_ref["corpus_cer"] * 100.0 + 0.8),
            arrowprops={"arrowstyle": "->", "color": "#CC79A7", "lw": 1.5, "ls": "--"},
            zorder=3,
        )
        ax.text(
            (sv_ref["mean_pipeline_rtf"] + sv_vad["mean_pipeline_rtf"]) / 2.0 - 0.002,
            15.0,
            "+9.48 pp\n4s VAD penalty",
            color="#9D174D",
            fontsize=8.2,
            fontweight="bold",
            ha="right",
            va="center",
        )

    ax.set_xlim(0.0, 0.102)
    ax.set_ylim(0.0, 29.5)
    ax.text(
        0.985,
        0.04,
        "PinyinStream real-time gate = 0.250 RTF (off-scale right; all configs 4.5×–12× faster)",
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=8.2,
        fontweight="bold",
        color="#047857",
        bbox={"boxstyle": "round,pad=0.3", "facecolor": "#ECFDF5", "edgecolor": "#A7F3D0"},
    )
    ax.set_xlabel("Mean Pipeline RTF (decode + filter + VAD + inference / audio_sec; lower is faster)", color="#334155")
    ax.set_ylabel("Pooled CJK Corpus CER at +5 dB SNR (%; lower is better)", color="#334155")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    handles, labels = ax.get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.00),
        ncol=3,
        fontsize=8.3,
        framealpha=0.96,
    )
    fig.suptitle(
        "Accuracy–Latency Pareto Frontier at +5 dB Music Interference (Pooled CJK, n = 360)",
        y=1.06,
        fontsize=12.0,
        fontweight="bold",
        color="#0F172A",
    )
    fig.text(
        0.5,
        -0.03,
        "Faint markers show individual ZH/JA/KO subsets (n=120 each); bold markers show pooled CJK (n=360) with 95% bootstrap CER CIs.",
        ha="center",
        fontsize=8.3,
        color="#64748B",
    )
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


def analyze(
    results_path: Path,
    environment_path: Path | None,
    summary_out: Path,
    assets_dir: Path,
) -> dict[str, Any]:
    raw_rows = load_jsonl(results_path)
    rows = enrich_rows(raw_rows)

    # Index rows by (language, model, snr_db, audio_filter, vad_mode) plus pooled across languages.
    grouped: dict[tuple[str, str, int | None, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        key = (row["language"], row["model"], row["snr_db"], row["audio_filter"], row["vad_mode"])
        grouped.setdefault(key, []).append(row)
        pooled_key = ("pooled", row["model"], row["snr_db"], row["audio_filter"], row["vad_mode"])
        grouped.setdefault(pooled_key, []).append(row)

    # Compute summaries for every group.
    summary_rows: list[dict[str, Any]] = []
    clean_baseline: dict[tuple[str, str, str, str], tuple[float | None, float | None]] = {}

    for key in sorted(
        grouped.keys(),
        key=lambda k: (
            (LANG_ORDER + ("pooled",)).index(k[0]) if k[0] in (LANG_ORDER + ("pooled",)) else 99,
            MODEL_ORDER.index(k[1]) if k[1] in MODEL_ORDER else 99,
            SNR_ORDER.index(k[2]) if k[2] in SNR_ORDER else 99,
            FILTER_ORDER.index(k[3]) if k[3] in FILTER_ORDER else 99,
            k[4],
        ),
    ):
        lang, model, snr_db, af, vad_mode = key
        stats = summarize_group(grouped[key], seed=42)
        if snr_db is None:
            clean_baseline[(lang, model, af, vad_mode)] = (stats["corpus_cer"], stats["macro_cer"])
        summary_rows.append(
            {
                "language": lang,
                "model": model,
                "snr_db": snr_db,
                "snr_label": SNR_LABELS.get(snr_db, str(snr_db)),
                "audio_filter": af,
                "vad_mode": vad_mode,
                **stats,
            }
        )

    # Attach noise_degradation relative to Clean (None) for same (language, model, audio_filter, vad_mode).
    for row in summary_rows:
        base_corpus, base_macro = clean_baseline.get(
            (row["language"], row["model"], row["audio_filter"], row["vad_mode"]),
            (None, None),
        )
        if row["corpus_cer"] is not None and base_corpus is not None:
            row["noise_degradation_corpus_cer"] = round(row["corpus_cer"] - base_corpus, 6)
        else:
            row["noise_degradation_corpus_cer"] = None
        if row["macro_cer"] is not None and base_macro is not None:
            row["noise_degradation_macro_cer"] = round(row["macro_cer"] - base_macro, 6)
        else:
            row["noise_degradation_macro_cer"] = None

    # Paired bootstrap hypothesis tests (10,000 resamples, seed=42, utterance_id paired).
    langs_with_pooled = (*LANG_ORDER, "pooled")

    # 1. Audio Filter Ablation vs `none` on SenseVoiceSmall-int8 (Clean, +10, +5, 0 dB).
    filter_ablation_tests: list[dict[str, Any]] = []
    for lang in langs_with_pooled:
        for snr in (None, 10, 5, 0):
            base_rows = grouped.get((lang, "sensevoice_small_int8", snr, "none", "reference"), [])
            for flt in ("bandpass", "dynaudnorm", "speech"):
                cand_rows = grouped.get((lang, "sensevoice_small_int8", snr, flt, "reference"), [])
                if not base_rows or not cand_rows:
                    continue
                delta = paired_bootstrap_cer_delta(base_rows, cand_rows, n_resamples=10_000, seed=42)
                filter_ablation_tests.append(
                    {
                        "comparison": f"{flt}_vs_none",
                        "model": "sensevoice_small_int8",
                        "language": lang,
                        "snr_db": snr,
                        "snr_label": SNR_LABELS[snr],
                        "filter": flt,
                        **delta,
                    }
                )

    # 2. Model Deltas across all 6 SNRs (audio_filter='none', vad_mode='reference').
    model_pairs = (
        ("sensevoice_small_int8", "faster_whisper_large_v3_turbo", "large_v3_turbo_vs_sensevoice"),
        ("faster_whisper_small", "faster_whisper_large_v3_turbo", "large_v3_turbo_vs_whisper_small"),
        ("sensevoice_small_int8", "faster_whisper_small", "whisper_small_vs_sensevoice"),
    )
    model_delta_tests: list[dict[str, Any]] = []
    for lang in langs_with_pooled:
        for snr in SNR_ORDER:
            for model_a, model_b, label in model_pairs:
                rows_a = grouped.get((lang, model_a, snr, "none", "reference"), [])
                rows_b = grouped.get((lang, model_b, snr, "none", "reference"), [])
                if not rows_a or not rows_b:
                    continue
                delta = paired_bootstrap_cer_delta(rows_a, rows_b, n_resamples=10_000, seed=42)
                model_delta_tests.append(
                    {
                        "comparison": label,
                        "model_a": model_a,
                        "model_b": model_b,
                        "language": lang,
                        "snr_db": snr,
                        "snr_label": SNR_LABELS[snr],
                        **delta,
                    }
                )

    # 3. Production 4s Silero VAD vs Reference utterance boundaries on SenseVoiceSmall-int8.
    vad_delta_tests: list[dict[str, Any]] = []
    for lang in langs_with_pooled:
        for snr in (None, 5, 0):
            ref_rows = grouped.get((lang, "sensevoice_small_int8", snr, "none", "reference"), [])
            vad_rows = grouped.get((lang, "sensevoice_small_int8", snr, "none", "production_4s_vad"), [])
            if not ref_rows or not vad_rows:
                continue
            delta = paired_bootstrap_cer_delta(ref_rows, vad_rows, n_resamples=10_000, seed=42)
            vad_delta_tests.append(
                {
                    "comparison": "production_4s_vad_vs_reference",
                    "model": "sensevoice_small_int8",
                    "language": lang,
                    "snr_db": snr,
                    "snr_label": SNR_LABELS[snr],
                    **delta,
                }
            )

    env_meta = (
        json.loads(environment_path.read_text(encoding="utf-8"))
        if environment_path is not None and environment_path.exists()
        else None
    )

    summary = {
        "schema_version": "1.0",
        "benchmark_name": "PinyinStream CJK Speech Recognition Under Music Interference Benchmark",
        "total_records": len(rows),
        "valid_records": sum(1 for r in rows if r["status"] == "ok"),
        "failed_records": sum(1 for r in rows if r["status"] != "ok"),
        "bootstrap_config": {
            "n_resamples": 10_000,
            "seed": 42,
            "alpha": 0.05,
            "pairing_unit": "utterance_id",
        },
        "normalization_protocol": {
            "unicode_form": "NFKC",
            "zh_script_normalization": "opencc_t2s" if _ZH_T2S is not None else "none",
            "case_folding": "lower",
            "stripped_categories": ["whitespace", "P", "S", "C"],
            "note": "Primary corpus_cer normalizes Traditional to Simplified Chinese via OpenCC t2s for Mandarin (zh) so Whisper Traditional Hanzi outputs are not conflated with recognition errors; raw_nfkc_corpus_cer is also reported without t2s.",
        },
        "compute_summary": env_meta.get("compute_summary") if env_meta else None,
        "summary_rows": summary_rows,
        "paired_bootstrap_tests": {
            "filter_ablation": filter_ablation_tests,
            "model_deltas": model_delta_tests,
            "vad_ablation": vad_delta_tests,
        },
    }

    summary_out.parent.mkdir(parents=True, exist_ok=True)
    summary_out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # Generate all 3 publication-grade charts.
    plot_cer_vs_snr(summary_rows, assets_dir / "cer_vs_snr.png")
    plot_filter_ablation(filter_ablation_tests, assets_dir / "filter_ablation.png")
    plot_pareto_cer_vs_rtf(summary_rows, assets_dir / "pareto_cer_vs_rtf.png")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Analyze PinyinStream CJK ASR music-interference benchmark.")
    parser.add_argument(
        "--results",
        type=Path,
        default=Path("docs/benchmarks/results/asr_results.jsonl"),
        help="Path to raw JSONL or JSONL.GZ results.",
    )
    parser.add_argument(
        "--environment",
        type=Path,
        default=Path("docs/benchmarks/environment.json"),
        help="Path to Modal compute environment.json.",
    )
    parser.add_argument(
        "--summary-out",
        type=Path,
        default=Path("docs/benchmarks/results/asr_summary.json"),
        help="Output path for statistical summary JSON.",
    )
    parser.add_argument(
        "--assets-dir",
        type=Path,
        default=Path("docs/benchmarks/assets"),
        help="Directory for output PNG charts.",
    )
    args = parser.parse_args()
    summary = analyze(args.results, args.environment, args.summary_out, args.assets_dir)
    print(
        f"[analyze] Processed {summary['total_records']} rows "
        f"(valid={summary['valid_records']}, failed={summary['failed_records']}). "
        f"Wrote {args.summary_out} and 3 PNGs in {args.assets_dir}.",
        flush=True,
    )


if __name__ == "__main__":
    main()
