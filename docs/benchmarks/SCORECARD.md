# PinyinStream `v3.3.1` Master Benchmark Scorecard

Central index of all empirical benchmarks, statistical protocols, limitations, charts, and machine-readable artifacts for **PinyinStream `v3.3.1`** (`22,680` controlled CJK ASR evaluations across **9 distinct models**, `0` failures, **`$3.21`** cumulative Modal compute).

---

## Artifact Index

### Reports & Documentation
| Document | Purpose |
| :--- | :--- |
| [**Empirical Research Report (`docs/RESEARCH_REPORT.md`)**](../RESEARCH_REPORT.md) | Complete technical report covering all three `v3.3.0` empirical studies and closed-loop production fixes |
| [**Typeset Research Brief (`PinyinStream_Research_Brief_v3.3.pdf`)**](PinyinStream_Research_Brief_v3.3.pdf) | Compiled Typst research brief with headline tables and publication figures |
| [**ASR Music-Interference Scorecard (`ASR_SCORECARD.md`)**](ASR_SCORECARD.md) | Full 11,880-run FLEURS × MUSAN model, filter, and Silero VAD tables with 10,000-resample paired bootstrap CIs |
| [**CJK NLP Regression Suite (`NLP_REGRESSION.md`)**](NLP_REGRESSION.md) | Deterministic 65-case regression suite (reclassified from `v3.1.0` following the `v3.2.1` self-audit) |
| [**Evaluation Methodology (`METHODOLOGY.md`)**](METHODOLOGY.md) | Corpus vs. macro CER, OpenCC `t2s`, WER applicability, inference vs. pipeline RTF, decode-failure gating, and bootstrap CI rules |
| [**Limitations & Threats to Validity (`LIMITATIONS.md`)**](LIMITATIONS.md) | Explicit scope boundaries (synthetic vs. live OST mixes, timestamp subdivision, pending post-fix VAD re-sweep, unexecuted user study) |
| [**1-Command Reproduction Guide (`benchmarks/README.md`)**](../../benchmarks/README.md) | Modal cloud sweep + local analysis commands from pinned CC-BY-4.0 FLEURS and MUSAN datasets |

### Verified Figures (`docs/benchmarks/assets/`)
- [**`cer_vs_snr.png`**](assets/cer_vs_snr.png) — Corpus CER (%) across 6 background-music SNRs (`Clean` to `-5 dB`) for `SenseVoiceSmall-int8` (CPU 4T), `Whisper large-v3-turbo` (A10G), and `Whisper small` (A10G) across ZH, JA, and KO.
- [**`pareto_cer_vs_rtf.png`**](assets/pareto_cer_vs_rtf.png) — Accuracy (`CER`) vs. speed (`pipeline_rtf`) Pareto frontier across models and languages.
- [**`filter_ablation.png`**](assets/filter_ablation.png) — 4-way FFmpeg audio filter ablation (`none`, `bandpass`, `dynaudnorm`, `speech`) showing null pooled gain and Japanese degradation.
- [**`lookahead_deadlines.png`**](assets/lookahead_deadlines.png) — Local AMD Ryzen 5 2600 horizon sweep (`15s / 30s / 60s / 120s`): overlap amplification, pipeline RTF, seek recovery, and scrub waste.
- [**`nlp_factorial.png`**](assets/nlp_factorial.png) — Uncontaminated 150-sentence 2×2 NLP factorial (`legacy` vs `modern` × `fallback_only` vs `real_dict`) with `0` fallback overlap.
- [**`v2_sota_model_comparison.png`**](assets/v2_sota_model_comparison.png) — Full 9-model `v2` SOTA comparison (`Qwen3-ASR-1.7B`, `Qwen3-ASR-0.6B`, `FireRedASR-AED-L`, `Parakeet-TDT-CTC-0.6B-JA`, `Paraformer-zh`, `Nemotron-3.5-Streaming-0.6B` + `v1` baselines).
- [**`v2_vad_recovery.png`**](assets/v2_vad_recovery.png) — Closed-loop `v3.3.0` Silero VAD recovery (`12.0s` / `0.30` vs `4.0s` / `0.45`: `-5.16 pp` at `+5 dB`, `-7.50 pp` at `0 dB`, `p < 0.0001`).
- [**`v2_vocal_vs_instrumental.png`**](assets/v2_vocal_vs_instrumental.png) — Vocal music (`MUSAN vocals=Y`) vs instrumental (`vocals=N`) stress slice (`+7.74 pp` pooled at `0 dB`, `+12.74 pp` ZH at `0 dB`).

### Machine-Readable Ground-Truth Results (`docs/benchmarks/results/`)
- [`asr_summary.json`](results/asr_summary.json) & [`asr_results.jsonl.gz`](results/asr_results.jsonl.gz) (`v1`: `11,880` rows, `0` failures, `$0.7484`)
- [`v2_local_summary.json`](results/v2_local_summary.json) + [`v2_vad_retest.jsonl.gz`](results/v2_vad_retest.jsonl.gz), [`v2_paraformer_zh.jsonl.gz`](results/v2_paraformer_zh.jsonl.gz), [`v2_vocal_music.jsonl.gz`](results/v2_vocal_music.jsonl.gz) (`v2` CPU: `2,880` rows, `0` failures, `$0.1139`)
- [`v2_gpu_summary.json`](results/v2_gpu_summary.json), [`v2_gpu_environment.json`](results/v2_gpu_environment.json) & [`v2_gpu_models.jsonl.gz`](results/v2_gpu_models.jsonl.gz) (`v2` GPU: `7,920` rows, `0` failures, `$2.3461`)
- [`environment.json`](environment.json) (dataset commit SHA, Parquet & track SHA-256 digests, model SHA-256 hashes, 99 Modal worker telemetry records)
- [`lookahead_results.json`](results/lookahead_results.json) (AMD Ryzen 5 2600 `15s/30s/60s/120s` continuous + seek-stress telemetry)
- [`nlp_ablation.json`](results/nlp_ablation.json) (`150`-case zero-overlap factorial, 20-pass calibrated latencies, Mandarin client-vs-server audit, 13-case failure taxonomy)

---

## Headline Verified Numbers (`v3.3.0`)

| Study Pillar | Scope & Hardware | Primary Verified Metrics | Closed-Loop Engineering Impact |
| :--- | :--- | :--- | :--- |
| **1. CJK Music-Interference ASR (`cjk_asr_v1`)** | `11,880` paired runs (`360` Google FLEURS × `8` MUSAN `vocals=N` tracks × 6 SNRs), `99` Modal workers (`$0.75`, `0` failures) | **ZH:** CPU `SenseVoiceSmall-int8` beats A10G `Whisper large-v3-turbo` across all noisy SNRs (`10.03%` vs `12.86%` at `+5 dB`, **`-2.83 pp*`**; `14.94%` vs `20.15%` at `0 dB`, **`-5.22 pp*`**; `27.68%` vs `36.16%` at `-5 dB`, **`-8.48 pp*`**). **JA/KO:** `Whisper large-v3-turbo` leads Clean–`0 dB` (`-2.61` to `-4.76 pp*`). | Kept CPU `SenseVoiceSmall-int8` as zero-GPU Mandarin default; retained optional GPU Whisper for JA/KO users. |
| **1b. FFmpeg Filter Ablation** | `5,760` paired evals (`none`, `bandpass`, `dynaudnorm`, `speech`) on `SenseVoiceSmall-int8` | **`speech` (`bandpass+dynaudnorm`):** null pooled effect at `+5 dB` (**`+0.03 pp`**, `[-0.16, +0.23]`, `p = 0.794`); degrades Japanese across `+10/+5/0 dB` (**`+0.35` to `+0.47 pp*`**). `bandpass` alone hurts Clean pooled speech (`+0.26 pp*`). | Kept `audio_filter="none"` as the default; treated `speech` strictly as opt-in diagnostic flag. |
| **1c. Production `4.0s` Silero VAD Ablation** | `1,080` runs (`Clean`, `+5 dB`, `0 dB`) on `SenseVoiceSmall-int8` | Production `4.0s` VAD (`threshold=0.45`) added **`+3.70 pp*`** Clean, **`+9.48 pp*`** at `+5 dB`, and **`+17.13 pp*`** at `0 dB` (`23/360` empty dropouts). **Closed-loop `v3.3.0` re-test (`V2-A`):** **`-1.51 pp*`** Clean, **`-5.16 pp*`** `+5 dB`, **`-7.50 pp*`** `0 dB` (`23 → 1` empty). | Verified `threshold=0.30`, `max_speech_duration=12.0s` in production (`v3.3.0`). |
| **1d. `v2` 9-Model SOTA & Vocal Music Expansion** | `10,800` new runs (`2,880` CPU `$0.1139` + `7,920` GPU `$2.3461`); grand total **`22,680` (`$3.21`)** | **`Qwen3-ASR-1.7B`:** `#1` ZH (`17.17%` at `-5 dB`, **`-18.99 pp*`** vs Whisper turbo) & `#1` KO across all 6 SNRs. **`Parakeet-TDT-CTC-0.6B-JA`:** **`0.0043` p50 RTF** (`~230×` RT) & `#1` JA at `0/-5 dB`. **`Nemotron-3.5-Streaming`:** negative result (`+5.85` to `+17.30 pp*`). **Vocal music (`vocals=Y`):** **`+7.74 pp*`** pooled at `0 dB` (`+12.74 pp*` ZH, `+0.52 pp` ins). | Empirically justifies speculative VOD lookahead over causal streaming; adds Qwen3/Parakeet routing notes. |
| **2. Local Hardware Lookahead Sweep** | AMD Ryzen 5 2600 (6C/12T, 4 ASR threads), `50` FLEURS `cmn_hans_cn` utterances (`300s` play + 7-jump seek stress) | At **`60s` horizon:** **`100.0%`** deadline hit rate (`0.000s` p95 lateness), **`0.068`** (`0.0677`) pipeline RTF, **`402.6 MB`** overall peak RSS (`401.0 MB` at `60s`), `1.134s` TTFUC, `1.417s` p50 / `1.713s` p95 cold seek, `0.012 ms` warm seek. Exposed `1.285×` overlap amplification at `15s` and `88.0%` scrub waste at `120s`. | Tuned default lookahead horizon from `120s` → **`60s`** and made the sliver guard proportional to horizon in `v3.3.0`. |
| **3. Zero-Overlap 2×2 NLP Factorial** | `150` held-out sentences (`50` ZH / `50` JA / `50` KO), `asserted_zero_overlap=true`, `3,000` timed lookups/cell | **`modern + real_dict` (`disable_fallback=True`):** **`91.3%`** overall gloss coverage (`88.0%` ZH, `92.0%` JA, `94.0%` KO; **`+64.7 pp`** dict + **`+26.7 pp`** analyzer), **`96.7%`** reading, **`92.0%`** lemma, **`0.521 ms` p50** (`[0.508, 0.534]`) / **`1.400 ms` p99**. Legacy `JMdict` max-match degraded JA reading by **`-16.0 pp`** (greedy absorption). ZH client (`pinyin-pro`) vs server (`CC-CEDICT`) exact agreement: **`86.0%`** (`43/50`). `13/150` failures cataloged. | Validated `fugashi` + `kiwipiepy` + real-dict merge precedence; documented all 13 residual failure cases for future lexicon/segmentation work. |

*\*Statistically significant at `p < 0.05` (10,000-resample paired bootstrap, `seed=42`).*

---

## Historical Self-Audit Record (`v3.1.0` → `v3.2.1`)

During our `v3.2.1` audit, we retracted two flawed `v3.1.0` claims on the original 65-case suite (`asr-sidecar/evals/golden_nlp_suite.json`):
1. **Fallback dictionary leakage (`44/45` JA/KO overlap):** Built-in fallback rows previously overwrote real downloaded `JMdict`/`KengDic` entries. Fixed in `v3.2.1` so real dictionaries always win on merge (`setdefault` only fills missing keys), and the 65-case suite was permanently reclassified as the deterministic regression suite in [`NLP_REGRESSION.md`](NLP_REGRESSION.md).
2. **Retracted `"40% faster"` claim:** Overall `p50` latency rose `+275%` (`0.1216 ms → 0.4558 ms`) when moving from regex/`pykakasi` to `fugashi`/`kiwipiepy`, even though `p99` dropped from an outlier (`1.624 ms → 0.973 ms`). Calibrated 20-pass latency distributions with 95% bootstrap CIs are now reported in [`nlp_ablation.json`](results/nlp_ablation.json).
