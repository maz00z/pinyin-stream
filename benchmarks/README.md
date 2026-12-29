# PinyinStream CJK Speech Recognition Under Music Interference Benchmark

A copyright-clean, fully reproducible Modal cloud benchmark evaluating CJK speech recognition accuracy, latency, FFmpeg audio filtering, and Silero VAD chunking under calibrated background music interference.

---

## 1. Datasets & License Provenance (Zero Copyrighted Media)

| Component | Dataset | License | Pinned Source & Provenance |
|---|---|---|---|
| **Speech** | Google FLEURS (`test` split: `cmn_hans_cn`, `ja_jp`, `ko_kr`) | **CC-BY-4.0** | HF commit `70bb2e84b976b7e960aa89f1c648e09c59f894dd` (Parquet direct); `120` deduplicated utterances per language = **`360` total utterances** (`seed=20261229`) |
| **Background Music** | OpenSLR-17 MUSAN (`music/fma`, strictly `vocals=N` instrumental tracks) | **CC-BY-4.0** | `openslr.trmal.net/resources/17/musan.tar.gz`; `8` deterministic held-out instrumental tracks spanning blues, jazz, rock/folk, pop/electronica, and mid-band / dynamic textures |

All dataset SHA-256 digests, track IDs, model SHA-256 hashes, and Modal worker telemetry are recorded in [environment.json](../docs/benchmarks/environment.json).

---

## 2. Mixing & Evaluation Protocol

- **Active-Speech RMS SNR Mixing:** Speech power $P_s$ is computed over 20 ms active-speech frames (10 ms hop) exceeding $-35\text{ dB}$ relative to peak frame RMS so leading/trailing silence cannot bias SNR. Music is scaled by $\alpha = \sqrt{P_s / (P_m \cdot 10^{r/10})}$ and mixed as $x = s + \alpha m$, peak-normalized linearly if $\max|x| > 0.99$ (zero clipping distortion). Each utterance uses the **exact same paired music track and sample offset** across all 6 SNRs (`Clean`, `+20 dB`, `+10 dB`, `+5 dB`, `0 dB`, `-5 dB`), models, filters, and VAD settings.
- **Experiments (`11,880` paired ASR runs, `0` failures):**
  1. **Model × SNR Sweep (`6,480` runs):** `SenseVoiceSmall-int8` (`sherpa-onnx`, CPU 4 threads), `faster-whisper small` (`int8_float16`, GPU, `beam_size=1`), and `faster-whisper large-v3-turbo` (`int8_float16`, GPU, `beam_size=1`) across 6 SNRs × 3 languages (`audio_filter="none"`, reference utterance boundaries).
  2. **4-Way FFmpeg Filter Ablation (`4,320` new runs + `1,440` paired `none` = `5,760` paired evaluations):** `none`, `bandpass` (`highpass=f=80,lowpass=f=7600`), `dynaudnorm` (`dynaudnorm=f=150:g=15:p=0.9`), and `speech` (`bandpass + dynaudnorm`) on `SenseVoiceSmall-int8` across `Clean, +10 dB, +5 dB, 0 dB`.
  3. **Production 4s Silero VAD Ablation (`1,080` runs):** Exact `lookahead.py` Silero VAD settings (`threshold=0.45`, `min_silence_duration=0.22s`, `min_speech_duration=0.20s`, `max_speech_duration=4.0s`, dropping `<0.18s` segments) before `SenseVoiceSmall-int8` across `Clean, +5 dB, 0 dB`.
- **Scoring & Statistics:** Unicode `NFKC` normalization, OpenCC `t2s` Traditional→Simplified conversion on Mandarin (`zh`) so Whisper Traditional Hanzi outputs are not conflated with recognition errors (raw NFKC CER without `t2s` is also stored in `asr_summary.json`), lowercasing, and stripping whitespace plus Unicode `P/S/C` categories. All confidence intervals use **10,000-resample paired bootstrap** (`seed=42`, resampled at the `utterance_id` level).

---

## 3. One-Command Reproduction

### Prerequisites
- Authenticated [Modal](https://modal.com) CLI (`modal token new`)
- [`uv`](https://docs.astral.sh/uv/) (for local analysis & plotting)

### Step 1: 30-second Smoke Test (Fail-Closed CUDA Assertion)
```bash
cd benchmarks
PYTHONUNBUFFERED=1 modal run modal_asr_benchmark.py --mode smoke
```

### Step 2: Full 11,880-Run Sharded Sweep on Modal (~12 min, ~$0.75)
```bash
cd benchmarks
PYTHONUNBUFFERED=1 modal run modal_asr_benchmark.py --mode full --run-id cjk_asr_v1
```

### Step 3: Download Artifacts & Regenerate Summary + Publication Charts
```bash
modal volume get pinyinstream-asr-bench runs/cjk_asr_v1/asr_results.jsonl docs/benchmarks/results/asr_results.jsonl --force
modal volume get pinyinstream-asr-bench runs/cjk_asr_v1/environment.json docs/benchmarks/environment.json --force
gzip -9 -f docs/benchmarks/results/asr_results.jsonl

uv run --with numpy --with matplotlib --with opencc-python-reimplemented \
  python benchmarks/analyze_asr_results.py \
    --results docs/benchmarks/results/asr_results.jsonl.gz \
    --environment docs/benchmarks/environment.json \
    --summary-out docs/benchmarks/results/asr_summary.json \
    --assets-dir docs/benchmarks/assets
```

---

## 4. Headline Empirical Results (`cjk_asr_v1`)

### Experiment 1: Corpus CER (%) Across Background Music SNRs (`audio_filter="none"`, Reference Boundaries)

| Language | Model | Clean | +20 dB | +10 dB | +5 dB | 0 dB | -5 dB | Mean Pipeline RTF (+5 dB) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **Mandarin (ZH)** | `SenseVoiceSmall-int8` (CPU 4T) | **7.05%** | **7.38%** | **8.27%** | **10.03%** | **14.94%** | **27.68%** | `0.0606` |
| **Mandarin (ZH)** | `Whisper large-v3-turbo` (A10G) | 8.10% | 8.29% | 10.24% | 12.86% | 20.15% | 36.16% | `0.0272` |
| **Mandarin (ZH)** | `Whisper small` (A10G) | 12.10% | 13.27% | 15.84% | 19.37% | 30.06% | 50.00% | `0.0236` |
| **Japanese (JA)** | `SenseVoiceSmall-int8` (CPU 4T) | 7.66% | 7.88% | 8.59% | 9.73% | 12.63% | **21.47%** | `0.0540` |
| **Japanese (JA)** | `Whisper large-v3-turbo` (A10G) | **5.05%** | **5.14%** | **5.40%** | **6.25%** | **8.97%** | 21.92% | `0.0218` |
| **Japanese (JA)** | `Whisper small` (A10G) | 13.39% | 13.58% | 15.78% | 17.82% | 23.20% | 43.57% | `0.0191` |
| **Korean (KO)** | `SenseVoiceSmall-int8` (CPU 4T) | 8.39% | 8.57% | 9.17% | 10.80% | 15.08% | 24.58% | `0.0525` |
| **Korean (KO)** | `Whisper large-v3-turbo` (A10G) | **4.98%** | **5.08%** | **5.51%** | **6.55%** | **10.32%** | **22.71%** | `0.0221` |
| **Korean (KO)** | `Whisper small` (A10G) | 8.27% | 8.54% | 10.27% | 12.07% | 19.94% | 43.59% | `0.0190` |
| **Pooled CJK (360)** | `SenseVoiceSmall-int8` (CPU 4T) | 7.76% | 8.00% | 8.72% | 10.19% | 14.10% | **24.17%** | `0.0557` |
| **Pooled CJK (360)** | `Whisper large-v3-turbo` (A10G) | **5.81%** | **5.93%** | **6.68%** | **8.06%** | **12.32%** | 25.86% | `0.0237` |
| **Pooled CJK (360)** | `Whisper small` (A10G) | 11.23% | 11.70% | 13.83% | 16.16% | 23.80% | 45.23% | `0.0206` |

### Experiment 2: FFmpeg Filter Ablation on `SenseVoiceSmall-int8` (Pooled CJK Δ Corpus CER vs `none`)

| Filter | Clean Δ (95% CI) | +10 dB Δ (95% CI) | +5 dB Δ (95% CI) | 0 dB Δ (95% CI) | Verdict |
|---|---|---|---|---|---|
| `bandpass` | **+0.26 pp** `[+0.09, +0.43]` * | +0.13 pp `[-0.05, +0.32]` | +0.16 pp `[-0.04, +0.37]` | +0.04 pp `[-0.19, +0.28]` | Hurts Clean speech; no music gain |
| `dynaudnorm` | +0.01 pp `[-0.11, +0.12]` | +0.06 pp `[-0.08, +0.19]` | +0.01 pp `[-0.14, +0.16]` | +0.10 pp `[-0.06, +0.27]` | Null overall; hurts JA at 0 dB (`+0.33 pp*`) |
| `speech` | +0.12 pp `[-0.06, +0.31]` | +0.10 pp `[-0.07, +0.29]` | +0.03 pp `[-0.16, +0.23]` | +0.07 pp `[-0.16, +0.30]` | Null overall; hurts JA at +10/+5/0 dB (`+0.35–0.47 pp*`) |

### Experiment 3: Production 4.0s Silero VAD Ablation on `SenseVoiceSmall-int8`

| Condition | Ref Boundaries CER | Prod 4s VAD CER | Δ CER (95% CI) | Deletion Rate (Ref → VAD) | Empty Dropouts |
|---|---:|---:|---|---:|---:|
| **Clean (Pooled 360)** | 7.76% | 11.47% | **+3.70 pp** `[+3.08, +4.37]` * | 3.2% → 3.9% | 0 / 360 |
| **+5 dB (Pooled 360)** | 10.19% | 19.67% | **+9.48 pp** `[+7.82, +11.33]` * | 3.7% → 10.9% | 6 / 360 |
| **0 dB (Pooled 360)** | 14.10% | 31.23% | **+17.13 pp** `[+14.69, +19.75]` * | 4.8% → 20.8% | 23 / 360 |

---

## 5. Artifacts

- Raw per-utterance JSONL (`11,880` rows): [docs/benchmarks/results/asr_results.jsonl.gz](../docs/benchmarks/results/asr_results.jsonl.gz)
- Full statistical summary & 10k paired bootstrap CIs: [docs/benchmarks/results/asr_summary.json](../docs/benchmarks/results/asr_summary.json)
- Compute, dataset & model provenance: [docs/benchmarks/environment.json](../docs/benchmarks/environment.json)
- Figures:
  - [docs/benchmarks/assets/cer_vs_snr.png](../docs/benchmarks/assets/cer_vs_snr.png)
  - [docs/benchmarks/assets/filter_ablation.png](../docs/benchmarks/assets/filter_ablation.png)
  - [docs/benchmarks/assets/pareto_cer_vs_rtf.png](../docs/benchmarks/assets/pareto_cer_vs_rtf.png)
