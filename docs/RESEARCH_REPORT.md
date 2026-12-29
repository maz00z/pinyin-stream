# Can Local ASR Keep Up? Measuring CJK Speech Recognition Under Music Interference, VAD Chopping, and Subtitle Deadlines

**PinyinStream Empirical Technical Report (`v3.3.1` — 9-Model `v2` Expansion)**  
**Date:** December 29, 2026 · **Codebase:** [`maz00z/pinyin-stream`](https://github.com/maz00z/pinyin-stream) · **Pinned Benchmark Runs:** `cjk_asr_v1` (11,880 runs, `$0.75`) + `cjk_asr_v2` (2,880 CPU + 7,920 GPU = 10,800 runs, `$2.46`) = **`22,680` total runs (`0` failures, `$3.21` total compute)**  
**Licenses:** Code MIT · Benchmark Datasets & Artifacts CC-BY-4.0 (zero copyrighted media)

---

## Executive Summary: Four Surprising Empirical Findings

Clean read-speech benchmarks routinely mispredict how local speech recognition behaves when subtitling music-heavy East Asian video. Across **11,880 paired CJK ASR evaluations** on copyright-clean public audio (Google FLEURS + OpenSLR-17 MUSAN instrumental music, total cloud compute **\$0.75** on Modal), a **consumer-hardware lookahead benchmark** on a 2018 AMD Ryzen 5 2600 CPU, and a **zero-overlap 2×2 CJK NLP factorial ablation** (`N = 150`), four findings directly reversed our engineering priors:

1. **Production 4.0s Silero VAD Was a `+9.48 pp` to `+17.13 pp` CER Catastrophe — Larger Than Model Choice or Audio Filtering.**  
   Running PinyinStream's pre-`v3.3.0` Silero VAD settings (`threshold=0.45`, `max_speech_duration=4.0s`, `min_silence_duration=0.22s`) in front of `SenseVoiceSmall-int8` degraded pooled CJK corpus CER by **`+3.70 pp`** on Clean speech (`7.76% → 11.47%`), **`+9.48 pp`** at `+5 dB` (`10.19% → 19.67%`), and **`+17.13 pp`** at `0 dB` (`14.10% → 31.23%`, `p < 0.0001`). By hard-chopping continuous speech every 4 seconds and dropping music-masked frames, VAD retained only `60.3%–64.2%` of utterance audio, spiked deletion rates from `4.80%` to `20.82%` at `0 dB` (`30.98%` in Korean), and produced `23 / 360` total dropouts. Fixing VAD mattered far more than swapping to a 4× larger GPU model.
2. **A 4-Thread CPU `SenseVoiceSmall-int8` Model Beats A10G GPU `Whisper large-v3-turbo` on Mandarin Across Every Music SNR.**  
   On Mandarin (`zh`), quantized CPU `SenseVoiceSmall-int8` outperformed CUDA A10G `faster-whisper large-v3-turbo` (`int8_float16`, `beam_size=1`) at every single noise tier: `7.05%` vs `8.10%` on Clean (`-1.05 pp`, `p = 0.0886`), **`10.03%` vs `12.86%` at `+5 dB`** (`-2.83 pp`, `p < 0.0001`), **`14.94%` vs `20.15%` at `0 dB`** (`-5.22 pp`, `p < 0.0001`), and **`27.68%` vs `36.16%` at `-5 dB`** (`-8.48 pp`, `p = 0.0002`). The ranking flips cleanly on Japanese and Korean, where `Whisper large-v3-turbo` wins from Clean through `0 dB` (`-2.61` to `-3.66 pp` JA; `-3.41` to `-4.76 pp` KO) before converging at `-5 dB`.
3. **Honest Negative Result: FFmpeg `bandpass + dynaudnorm` Delivered Zero Pooled Gain and Significantly Hurt Japanese.**  
   Our pre-registered hypothesis that voice-band filtering (`highpass=f=80,lowpass=f=7600`) and dynamic loudness normalization (`dynaudnorm=f=150:g=15:p=0.9`) would rescue music-masked speech **failed**. Across `5,760` paired evaluations on `SenseVoiceSmall-int8`, the combined `speech` filter yielded a statistically null pooled effect (`+0.03 pp` at `+5 dB`, `p = 0.7942`; `+0.07 pp` at `0 dB`, `p = 0.5762`), `bandpass` alone significantly hurt Clean speech (`+0.26 pp`, `p = 0.0034`), and `speech` significantly **worsened Japanese** at `+10 dB` (`+0.35 pp`, `p = 0.0360`), `+5 dB` (`+0.35 pp`, `p = 0.0326`), and `0 dB` (`+0.47 pp`, `p = 0.0118`).
4. **Speculative Lookahead Hits `100.0%` of Subtitle Deadlines on a 2018 CPU at `402.6 MB` RSS — While Exposing an `88.0%` Seek-Waste Tax at `120s`.**  
   On a real 6-core AMD Ryzen 5 2600 (4 ASR threads, no GPU), PinyinStream's speculative VOD lookahead engine hit **`100.0%` of caption deadlines (`0` misses)** across all four horizons (`15s`, `30s`, `60s`, `120s`) at `0.068–0.090` end-to-end pipeline RTF and `402.59 MB` peak RSS. However, mid-video seek stress revealed that our legacy `120s` horizon wasted **`88.0%`** of speculatively transcribed audio (`770s / 875s`), versus **`80.0%`** at `60s`, **`62.5%`** at `30s`, and **`50.0%`** at `15s`. Separately, our zero-overlap `N = 150` 2×2 NLP factorial ablation confirmed that modern morphological analyzers (`fugashi`, `kiwipiepy`) add **`+44.0 pp`** (JA) and **`+36.0 pp`** (KO) gloss coverage above real dictionaries at `0.52 ms` median latency, while a client/server Mandarin Pinyin audit surfaced `86.0%` exact (`90.0%` toneless) agreement between browser `pinyin-pro` and server `CC-CEDICT`.

![CJK ASR Accuracy Under Background Music Interference](benchmarks/assets/cer_vs_snr.png)
*Figure 1. Corpus CER (%) across active-speech signal-to-music ratios (`Clean` to `-5 dB`) on `n = 120` paired Google FLEURS utterances per language (`360` total) mixed with OpenSLR-17 MUSAN instrumental music. Shaded bands show 10,000-resample paired bootstrap 95% CIs.*

---

## 1. Motivation & System Context

[PinyinStream](https://github.com/maz00z/pinyin-stream) is an open-source browser companion and optional local ASR sidecar for East Asian video immersion. On captioned YouTube and Netflix videos, it runs **extension-only with zero Python install** — upgrading native captions with tone-colored Mandarin Pinyin (`pinyin-pro`), hover-to-pause, English blur/peek, and clause replay. For uncaptioned HTML5/HLS/VOD streams and Japanese/Korean morphological glosses, an optional local sidecar (`asr-sidecar`) performs speculative lookahead decoding with `ffmpeg`, `Silero VAD`, `SenseVoiceSmall-int8` (`sherpa-onnx`) or `faster-whisper`, and offline dictionaries (`CC-CEDICT`, `JMdict`, `KengDic`).

Prior to `v3.3.0`, three operational assumptions had never been measured on held-out public benchmarks:
1. Whether a lightweight CPU `int8` encoder (`SenseVoiceSmall-int8`; An et al., 2024) holds up against GPU Whisper models (Radford et al., 2023) once loud background music enters the mix.
2. Whether `ffmpeg` voice-band filtering and `dynaudnorm` help or harm ASR under music interference — and how much damage our `4.0s` Silero VAD slicing caused.
3. Whether speculative lookahead actually meets real-time caption deadlines on aging consumer CPUs without excessive RAM or seek-induced wasted compute.

---

## 2. Experimental Design & Reproducibility Protocol

### 2.1 Copyright-Clean Datasets & Calibrated Active-Speech Mixing

To ensure zero copyrighted drama or anime audio enters our benchmark or redistributed artifacts, we constructed a strictly CC-BY-4.0 evaluation harness pinned by cryptographic SHA-256 digests in [`docs/benchmarks/environment.json`](benchmarks/environment.json):

- **Speech (`360` utterances):** Google FLEURS `test` split (Conneau et al., 2022), pinned to Hugging Face commit `70bb2e84b976b7e960aa89f1c648e09c59f894dd`, configs `cmn_hans_cn` (`zh`, `4,198` ref chars), `ja_jp` (`ja`, `6,319` ref chars), and `ko_kr` (`ko`, `5,843` ref chars) — `120` deduplicated utterances per language (`seed = 20261229`; `16,360` pooled reference characters).
- **Background Music (`8` tracks):** OpenSLR-17 MUSAN `music/fma` subset (Snyder, Chen, & Povey, 2015), strictly filtered to `vocals=N` instrumental tracks spanning blues, jazz, rock/folk, and pop/electronica with measured mid-band spectral energy ratios (`0.016–0.816`) and dynamic CVs (`0.174–0.733`).
- **Active-Speech RMS SNR Mixing:** Speech power $P_s$ is computed solely over `20 ms` active-speech frames (`10 ms` hop) exceeding `-35 dB` relative to peak frame RMS so leading/trailing silence cannot distort target SNR. Each utterance is paired with the exact same deterministic music track and sample offset across all `6` SNRs (`Clean`, `+20 dB`, `+10 dB`, `+5 dB`, `0 dB`, `-5 dB`), scaled by $\alpha = \sqrt{P_s / (P_m \cdot 10^{r/10})}$, summed as $x = s + \alpha m$, and linearly peak-normalized only if $\max|x| > 0.99$ (zero clipping distortion; mean achieved active-frame SNR error `< 0.12 dB`).

### 2.2 Evaluation Matrix, Normalization & Statistical Rigor

Across `99` parallel Modal workers (`6,575.4` total worker-seconds processing `146,871.1 s` = `40.8 hours` of audio for **\$0.7484** estimated cloud cost), we executed **`11,880` paired ASR runs** with **`0` failed decodes**:

| Experiment | Factors Evaluated | Hardware / Runtime | Runs |
|---|---|---|---:|
| **Exp 1: Model × SNR** | 3 models × 3 langs × 6 SNRs (`audio_filter="none"`, ref bounds) | `SenseVoiceSmall-int8` (`sherpa-onnx` 2.0.4, CPU 4T) vs `faster-whisper` `small` & `large-v3-turbo` (`ctranslate2` 4.9.5, `int8_float16`, `beam_size=1`, NVIDIA A10G) | `6,480` |
| **Exp 2: 4-Way Filter Ablation** | `none` vs `bandpass` vs `dynaudnorm` vs `speech` across `Clean, +10, +5, 0 dB` on `SenseVoiceSmall-int8` | CPU 4T (`ffmpeg` `-af` pipeline) | `4,320` new (`5,760` paired) |
| **Exp 3: Production 4s VAD** | Exact pre-`v3.3.0` Silero VAD (`threshold=0.45`, `min_silence=0.22s`, `min_speech=0.20s`, `max_speech=4.0s`, drop `<0.18s`) across `Clean, +5, 0 dB` | CPU 4T (`silero_vad.onnx` + `SenseVoiceSmall-int8`) | `1,080` |

**Text Normalization & Script Parity:** Both references and hypotheses undergo Unicode `NFKC` normalization, lowercasing, and removal of whitespace and Unicode `P/S/C` punctuation/symbol/control categories. Crucially, for Mandarin (`zh`), primary `corpus_cer` applies OpenCC `t2s` (Traditional → Simplified) so Whisper's frequent Traditional Hanzi emissions are not miscounted as acoustic recognition errors. Without `t2s`, `Whisper small` on Clean Mandarin would show `21.89%` raw NFKC CER instead of its true `12.10%` (`+9.79 pp` pure script artifact); `raw_nfkc_corpus_cer` is preserved alongside `corpus_cer` in [`asr_summary.json`](benchmarks/results/asr_summary.json). All CIs and two-sided `p`-values use **10,000-resample paired bootstrap** (`seed = 42`) resampled at the `utterance_id` level.

---

## 3. ASR Findings: Model × Music SNR, Audio Filtering, and VAD Chopping

### 3.1 Experiment 1: Model Robustness Across Music Interference (`6,480` Runs)

| Language | Model (Runtime) | Clean | +20 dB | +10 dB | +5 dB | 0 dB | -5 dB | Pipe RTF (`+5 dB`) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **Mandarin (`zh`)** | `SenseVoiceSmall-int8` (CPU 4T) | **7.05%** `[5.18, 9.08]` | **7.38%** `[5.47, 9.46]` | **8.27%** `[6.40, 10.28]` | **10.03%** `[7.98, 12.22]` | **14.94%** `[12.29, 17.73]` | **27.68%** `[23.54, 31.94]` | `0.0606` |
| **Mandarin (`zh`)** | `Whisper large-v3-turbo` (A10G) | 8.10% `[6.16, 10.29]` | 8.29% `[6.39, 10.45]` | 10.24% `[8.24, 12.46]` | 12.86% `[10.60, 15.42]` | 20.15% `[16.88, 23.70]` | 36.16% `[31.10, 41.45]` | `0.0272` |
| **Mandarin (`zh`)** | `Whisper small` (A10G) | 12.10% `[9.99, 14.49]` | 13.27% `[11.07, 15.71]` | 15.84% `[13.46, 18.48]` | 19.37% `[16.63, 22.19]` | 30.06% `[26.31, 34.10]` | 50.00% `[43.91, 56.39]` | `0.0236` |
| **Japanese (`ja`)** | `SenseVoiceSmall-int8` (CPU 4T) | 7.66% `[6.34, 9.13]` | 7.88% `[6.49, 9.44]` | 8.59% `[7.24, 10.05]` | 9.73% `[8.39, 11.16]` | 12.63% `[11.06, 14.34]` | **21.47%** `[18.75, 24.37]` | `0.0540` |
| **Japanese (`ja`)** | `Whisper large-v3-turbo` (A10G) | **5.05%** `[4.09, 6.05]` | **5.14%** `[4.18, 6.14]` | **5.40%** `[4.41, 6.44]` | **6.25%** `[5.20, 7.37]` | **8.97%** `[7.54, 10.50]` | 21.92% `[17.26, 27.01]` | `0.0217` |
| **Japanese (`ja`)** | `Whisper small` (A10G) | 13.39% `[11.91, 14.88]` | 13.58% `[12.08, 15.17]` | 15.78% `[13.98, 17.69]` | 17.82% `[16.07, 19.66]` | 23.20% `[20.86, 25.70]` | 43.57% `[35.90, 54.02]` | `0.0191` |
| **Korean (`ko`)** | `SenseVoiceSmall-int8` (CPU 4T) | 8.39% `[6.66, 10.20]` | 8.57% `[6.78, 10.49]` | 9.17% `[7.35, 11.11]` | 10.80% `[8.83, 12.86]` | 15.08% `[12.57, 17.73]` | 24.58% `[20.97, 28.21]` | `0.0525` |
| **Korean (`ko`)** | `Whisper large-v3-turbo` (A10G) | **4.98%** `[3.39, 6.77]` | **5.08%** `[3.46, 6.91]` | **5.51%** `[3.89, 7.37]` | **6.55%** `[4.86, 8.45]` | **10.32%** `[8.13, 12.73]` | **22.71%** `[18.82, 26.78]` | `0.0221` |
| **Korean (`ko`)** | `Whisper small` (A10G) | 8.27% `[6.42, 10.23]` | 8.54% `[6.70, 10.53]` | 10.27% `[8.26, 12.45]` | 12.07% `[9.84, 14.52]` | 19.94% `[16.83, 23.16]` | 43.59% `[37.17, 50.29]` | `0.0190` |
| **Pooled (`360`)** | `SenseVoiceSmall-int8` (CPU 4T) | 7.76% `[6.80, 8.78]` | 8.00% `[7.01, 9.07]` | 8.72% `[7.74, 9.76]` | 10.19% `[9.18, 11.28]` | 14.10% `[12.80, 15.46]` | **24.17%** `[22.19, 26.23]` | `0.0557` |
| **Pooled (`360`)** | `Whisper large-v3-turbo` (A10G) | **5.81%** `[4.94, 6.76]` | **5.93%** `[5.05, 6.88]` | **6.68%** `[5.77, 7.66]` | **8.06%** `[7.08, 9.13]` | **12.32%** `[10.98, 13.75]` | 25.86% `[23.15, 28.63]` | `0.0237` |
| **Pooled (`360`)** | `Whisper small` (A10G) | 11.23% `[10.17, 12.34]` | 11.70% `[10.60, 12.83]` | 13.83% `[12.62, 15.07]` | 16.16% `[14.88, 17.46]` | 23.80% `[22.04, 25.53]` | 45.23% `[40.97, 49.96]` | `0.0206` |

**Three structural takeaways from Experiment 1:**
- **Mandarin is SenseVoice's home turf — and its advantage widens as music gets louder.** Paired deltas (`Whisper large-v3-turbo − SenseVoiceSmall-int8`) grow monotonically: `+1.05 pp` (`p = 0.0886`) on Clean → `+1.98 pp` (`p = 0.0002`) at `+10 dB` → `+2.83 pp` (`p < 0.0001`) at `+5 dB` → `+5.22 pp` (`p < 0.0001`) at `0 dB` → `+8.48 pp` (`p = 0.0002`) at `-5 dB`. Because FunAudioLLM trained SenseVoice heavily on Mandarin speech and non-autoregressive CTC decoding avoids autoregressive hallucination cascades, a quantized CPU encoder beats an 809M-parameter GPU Whisper model by `8.48 pp` under extreme `-5 dB` music.
- **Japanese & Korean favor `Whisper large-v3-turbo` from Clean through `0 dB`, then converge at `-5 dB`.** At `+5 dB`, `large-v3-turbo` cuts CER by `-3.48 pp` in Japanese (`p < 0.0001`) and `-4.24 pp` in Korean (`p < 0.0001`). At `-5 dB`, however, `SenseVoiceSmall-int8` actually edges out `large-v3-turbo` in pooled CJK (`24.17%` vs `25.86%`, `p = 0.0516`) because `large-v3-turbo`'s deletion and substitution rates jump sharply under heavy music masking.
- **`Whisper small` collapses catastrophically below `+5 dB`.** At `-5 dB`, `Whisper small` hits `45.23%` pooled CER (`50.00%` ZH) and emits **`41 / 360` completely empty hypotheses** (`16` ZH, `3` JA, `22` KO), plus `8.55%` Japanese insertion rate from hallucination loops. Neither `SenseVoiceSmall-int8` (`1 / 360` empty at `-5 dB`) nor `large-v3-turbo` (`0 / 360` empty) exhibits this collapse.

### 3.2 Experiment 2: Honest Negative Result — FFmpeg Audio Filtering (`5,760` Paired Runs)

A common folk heuristic in subtitle sidecars is to apply an `ffmpeg` voice-band filter (`highpass=f=80,lowpass=f=7600`) plus dynamic loudness normalization (`dynaudnorm=f=150:g=15:p=0.9`) to boost quiet dialogue over background soundtracks. Our 4-way paired ablation on `SenseVoiceSmall-int8` decisively falsified that heuristic:

![FFmpeg Audio Filter Ablation on SenseVoiceSmall-int8](benchmarks/assets/filter_ablation.png)
*Figure 2. Paired Δ Corpus CER (filter − `none`, in percentage points; negative = better) across Mandarin, Japanese, Korean, and Pooled CJK (`n = 360`) with 10,000-resample 95% bootstrap CIs.*

| Filter vs `none` | Clean Δ (95% CI, `p`) | +10 dB Δ (95% CI, `p`) | +5 dB Δ (95% CI, `p`) | 0 dB Δ (95% CI, `p`) | Japanese (`ja`) Max Degradation |
|---|---|---|---|---|---|
| **`bandpass`** (`80–7600 Hz`) | **+0.26 pp** `[+0.09, +0.43]` (`p=0.0034`)* | +0.13 pp `[-0.05, +0.32]` (`p=0.1706`) | +0.16 pp `[-0.04, +0.37]` (`p=0.1304`) | +0.04 pp `[-0.19, +0.28]` (`p=0.7324`) | **+0.33 pp*** (Clean), **+0.32 pp*** (`+5 dB`) |
| **`dynaudnorm`** (`f=150:g=15:p=0.9`) | +0.01 pp `[-0.11, +0.12]` (`p=0.9532`) | +0.06 pp `[-0.08, +0.19]` (`p=0.4484`) | +0.01 pp `[-0.14, +0.16]` (`p=0.9016`) | +0.10 pp `[-0.06, +0.27]` (`p=0.2346`) | **+0.33 pp*** (`0 dB`, `p=0.0052`) |
| **`speech`** (`bandpass + dynaudnorm`) | +0.12 pp `[-0.06, +0.31]` (`p=0.2072`) | +0.10 pp `[-0.07, +0.29]` (`p=0.2826`) | +0.03 pp `[-0.16, +0.23]` (`p=0.7942`) | +0.07 pp `[-0.16, +0.30]` (`p=0.5762`) | **+0.35 pp*** (`+10/+5 dB`), **+0.47 pp*** (`0 dB`, `p=0.0118`) |

**Why it fails acoustically:** First, `highpass=80,lowpass=7600` attenuates high-frequency fricative/sibilant cues (`s`, `sh`, `ts`, `ch`) near the `8 kHz` Nyquist edge of `16 kHz` audio — hurting Clean Japanese (`+0.33 pp`, `p = 0.0076`) and Clean Korean (`+0.41 pp`, `p = 0.0144`). Second, `dynaudnorm` lifts gain during quiet inter-syllabic gaps, actively pumping background music upward inside dialogue pauses (`+0.33 pp` in Japanese at `0 dB`, `p = 0.0052`). Mandarin showed small, non-significant directional improvements (`-0.43 pp` for `bandpass` at `0 dB`, `p = 0.0704`), nowhere near justifying default activation.

### 3.3 Experiment 3: The `+9.48 pp` to `+17.13 pp` Production 4.0s Silero VAD Catastrophe (`1,080` Runs)

The single largest error source in the entire pipeline was not the ASR model or `ffmpeg` — it was **our own production Silero VAD configuration** (`threshold=0.45`, `min_silence_duration=0.22s`, `min_speech_duration=0.20s`, `max_speech_duration=4.0s`, dropping `<0.18s` chunks), originally tightened to keep subtitle cues visually short before downstream segmentation existed.

![Accuracy-Latency Pareto Frontier at +5 dB Music Interference](benchmarks/assets/pareto_cer_vs_rtf.png)
*Figure 3. Accuracy–latency Pareto frontier at `+5 dB` music interference (`n = 360` pooled CJK). Removing the `4.0s` VAD bottleneck cuts `SenseVoiceSmall-int8` CER by `9.48 pp` (`19.67% → 10.19%`) — more than four times the `2.13 pp` gap between CPU `SenseVoiceSmall-int8` and A10G GPU `Whisper large-v3-turbo` (`8.06%`).*

| Language / Scope | SNR | Ref Bounds CER | Prod 4s VAD CER | Δ CER (95% CI, all `p < 0.0001`) | Deletion Rate (Ref → VAD) | Retained Audio | Empty Dropouts |
|---|---|---:|---:|---|---:|---:|---:|
| **Mandarin (`zh`)** | Clean | 7.05% | 9.03% | **+1.98 pp** `[+1.25, +2.77]`* | 3.26% → 3.64% | 63.6% | 0 / 120 |
| **Mandarin (`zh`)** | +5 dB | 10.03% | 18.06% | **+8.03 pp** `[+5.53, +10.84]`* | 3.74% → 9.98% | 66.3% | 0 / 120 |
| **Mandarin (`zh`)** | 0 dB | 14.94% | 30.01% | **+15.08 pp** `[+11.26, +19.21]`* | 5.86% → 20.56% | 61.9% | 2 / 120 |
| **Japanese (`ja`)** | Clean | 7.66% | 13.36% | **+5.70 pp** `[+4.47, +6.99]`* | 1.76% → 2.45% | 62.6% | 0 / 120 |
| **Japanese (`ja`)** | +5 dB | 9.73% | 19.01% | **+9.27 pp** `[+6.27, +12.70]`* | 2.25% → 7.18% | 62.3% | 3 / 120 |
| **Japanese (`ja`)** | 0 dB | 12.63% | 26.16% | **+13.53 pp** `[+9.63, +17.79]`* | 2.83% → 11.60% | 64.4% | 6 / 120 |
| **Korean (`ko`)** | Clean | 8.39% | 11.18% | **+2.79 pp** `[+1.88, +3.75]`* | 4.62% → 5.72% | 63.3% | 0 / 120 |
| **Korean (`ko`)** | +5 dB | 10.80% | 21.55% | **+10.75 pp** `[+7.95, +13.89]`* | 5.19% → 15.47% | 64.0% | 3 / 120 |
| **Korean (`ko`)** | 0 dB | 15.08% | 37.58% | **+22.51 pp** `[+17.99, +27.30]`* | 6.16% → 30.98% | 54.5% | 15 / 120 |
| **Pooled CJK (`360`)** | **Clean** | **7.76%** | **11.47%** | **+3.70 pp** `[+3.08, +4.37]`* | 3.17% → 3.92% | 63.2% | 0 / 360 |
| **Pooled CJK (`360`)** | **+5 dB** | **10.19%** | **19.67%** | **+9.48 pp** `[+7.82, +11.33]`* | 3.68% → 10.86% | 64.2% | 6 / 360 |
| **Pooled CJK (`360`)** | **0 dB** | **14.10%** | **31.23%** | **+17.13 pp** `[+14.69, +19.75]`* | 4.80% → 20.82% | 60.3% | 23 / 360 |

**Root-cause diagnosis:** Two mechanisms compound here. First, `max_speech_duration = 4.0s` forces hard acoustic cuts mid-word on `10–15s` utterances (splitting every utterance into `2.10–2.63` segments), stripping left/right acoustic and lexical context from SenseVoice's bidirectional encoder — explaining why Clean Japanese jumps `+5.70 pp` (`7.66% → 13.36%`) even without music. Second, at `threshold = 0.45`, loud instrumental music drives Silero VAD's frame speech probability below threshold, silently dropping `36%–45%` of the utterance before ASR ever sees it — causing Korean deletion rate to quintuple (`6.16% → 30.98%`) with `15 / 120` complete dropouts at `0 dB`. Crucially, PinyinStream *already* splits long ASR outputs into learner-readable captions via token-timestamp segmentation (`segment_utterance_to_learner_cues()`) — so using `max_speech_duration = 4.0s` for caption length control was completely redundant and actively destructive.

---

## 4. Consumer-Hardware Lookahead Deadlines & Seek-Waste Trade-Off

To verify real-time subtitling on realistic user hardware (not just datacenter GPUs), we ran the real end-to-end lookahead pipeline (`ffmpeg` → `Silero VAD` → `SenseVoiceSmall-int8`, `4` CPU threads, `initial_chunk=20s`, `steady_chunk=45s`, `boundary_overlap=1.5s`, `sync_heartbeat=5.0s`) on a **2018 AMD Ryzen 5 2600** (6 cores / 12 logical CPUs, Windows 10) across a `609.14 s` Mandarin FLEURS timeline (`50` utterances, `87.9%` speech density, `seed = 42`).

![Consumer-Hardware Lookahead Horizon Trade-Off](benchmarks/assets/lookahead_deadlines.png)
*Figure 4. Continuous cold-start playback (`0s → 300s`, Panel A) vs. mid-video seek stress (`5` uncached jumps + `2` warm-cache jumps, `15s` dwell per stop, Panel B) on an AMD Ryzen 5 2600 (4 CPU threads).*

| Horizon | Continuous Chunks | Overlap Amp. | TTFC (`s`) | Deadline Hit Rate | End-to-End Pipe RTF | Peak RSS (`MB`) | Cold Seek p50 / p95 (`s`) | Warm Seek p50 (`ms`) | Wasted Speculative Audio |
|---|---:|---:|---:|---:|---:|---:|---|---:|---:|
| **`15s`** | 58 | `1.285×` | **0.64s** | **100.0%** (`90/90`) | `0.0896` | 382.8 | **0.92s** / **1.25s** | `0.0040 ms` | **50.0%** (`105s / 210s`) |
| **`30s`** | 29 | `1.140×` | 1.33s | **100.0%** (`90/90`) | `0.0749` | 395.6 | 1.24s / 2.05s | `0.0060 ms` | **62.5%** (`175s / 280s`) |
| **`60s`** | 18 | `1.085×` | 1.13s | **100.0%** (`88/88`) | **0.0677** | 401.0 | 1.42s / 1.71s | `0.0117 ms` | **80.0%** (`420s / 525s`) |
| **`120s`** | 16 | `1.075×` | 1.55s | **100.0%** (`86/86`) | `0.0729` | 401.9 | 1.33s / 1.80s | `0.0132 ms` | **88.0%** (`770s / 875s`) |

*Overall process peak RSS across the full sweep: **`402.59 MB`** (`402.6 MB`). All horizons ran `11×–15×` faster than real time on a 2018 mid-range CPU with `0` missed caption deadlines.*

**The architectural trade-off:** Longer horizons amortize `1.5s` chunk-boundary overlap (`1.285×` at `15s` down to `1.075×` at `120s`) and minimize continuous pipeline RTF (`0.0677` at `60s`), because `ffmpeg` spawns `18` chunks instead of `58`. Under frequent scrubbing (jumping every `15s`), however, `120s` lookahead speculatively transcribes `875s` of audio while the viewer watches only `105s` (`88.0%` wasted compute). Dropping the default horizon from `120s` to `60s` captures the **minimum continuous RTF (`0.0677`)**, faster cold-start TTFC (`1.13s` vs `1.55s`), and lower seek waste (`80.0%`), while horizon-scaling the sliver guard enables users who scrub aggressively to dial down to `30s` (`62.5%` waste) cleanly.

---

## 5. Uncontaminated 2×2 CJK NLP Factorial Ablation & Pinyin Parity Audit

Following our `v3.2.1` self-audit — where we discovered and retracted `44/45` JA/KO fallback-dictionary contamination in our original 65-case regression suite — we built a brand-new held-out suite (`asr-sidecar/evals/heldout_nlp_suite.json`, `N = 150`: `50` ZH, `50` JA, `50` KO) with **programmatically asserted `0` overlap** against all built-in fallback dictionaries (`51` ZH, `180` JA, `160` KO entries). We crossed `analyzer_mode ∈ {legacy, modern}` against `dictionary_source ∈ {fallback_only, real_dict_no_fallback}` (`CC-CEDICT` `121,902` entries, `JMdict` V2 `461,423`, `KengDic` `106,231`).

![Uncontaminated 2x2 Factorial CJK NLP Ablation](benchmarks/assets/nlp_factorial.png)
*Figure 5. Uncontaminated 2×2 factorial gloss keyword coverage (`0%` fallback overlap, Panel A) and paired 10,000-resample bootstrap causal decomposition (Panel B) across `N = 150` held-out sentences.*

### 5.1 2×2 Factorial Results (`N = 150`, Zero Fallback Overlap)

| Factorial Cell | Lang | Backend | Reading Match | Lemma Hit | Gloss Coverage | Exact All-3 | Latency `p50` / `p95` / `p99` (`ms`) |
|---|---|---|---:|---:|---:|---:|---|
| **Legacy + Fallback** | Overall (`150`) | Legacy + fallback only | 56.7% | 12.7% | 0.0% | 0.0% | `0.214` / `2.219` / `2.844` |
| **Legacy + Real Dict** | `zh` (`50`) | `cedict-maxmatch` | 92.0% | 88.0% | 88.0% | 88.0% | `0.105` / `0.159` / `0.200` |
| **Legacy + Real Dict** | `ja` (`50`) | `pykakasi + jmdict-maxmatch` | 54.0% | 48.0% | 48.0% | 46.0% | `0.968` / `1.442` / `1.652` |
| **Legacy + Real Dict** | `ko` (`50`) | `regex-stemmer + kengdic` | 100.0% | 58.0% | 58.0% | 58.0% | `0.180` / `0.251` / `0.330` |
| **Legacy + Real Dict** | **Overall (`150`)** | Legacy + real dicts | **82.0%** | **64.7%** | **64.7%** | **64.0%** | `0.183` / `1.281` / `1.536` |
| **Modern + Fallback** | Overall (`150`) | Modern + fallback only | 66.0% | 64.0% | 0.0% | 0.0% | `0.590` / `1.236` / `1.608` |
| **Modern + Real Dict** | `zh` (`50`) | `cedict-maxmatch` | **92.0%** | **88.0%** | **88.0%** | **88.0%** | `0.127` / `0.208` / `0.291` |
| **Modern + Real Dict** | `ja` (`50`) | `fugashi-unidic + jmdict` | **98.0%** | **92.0%** | **92.0%** | **92.0%** | `0.717` / `1.292` / `1.569` |
| **Modern + Real Dict** | `ko` (`50`) | `kiwipiepy + kengdic` | **100.0%** | **96.0%** | **94.0%** | **94.0%** | `0.620` / `0.985` / `1.160` |
| **Modern + Real Dict** | **Overall (`150`)** | **Modern + real dicts** | **96.7%** | **92.0%** | **91.3%** | **91.3%** | **`0.521` / `1.114` / `1.400`** |

**Causal decomposition & error taxonomy:**
- Given real dictionaries, upgrading to modern morphological analyzers (`fugashi` / `unidic-lite`, McCann 2020; and `kiwipiepy`) delivered **`+44.0 pp` `[+26.0, +62.0]`** gloss coverage in Japanese, **`+36.0 pp` `[+22.0, +50.0]`** in Korean, and **`+26.7 pp` `[+18.7, +34.7]`** overall (`44` cases rescued from legacy failures, notably Japanese passive/causative/te-form inflections and Korean irregular verbs). Because fallback dictionaries have zero held-out overlap, the gloss interaction synergy equals `+44.0 pp` (JA) and `+36.0 pp` (KO): learners only receive definitions when *both* the morphological lemmatizer and the real dictionary are present.
- Latency stays sub-2ms at `p99` (`1.400 ms` overall across `3,000` timed lookups). Notably, `fugashi` (`p50 = 0.717 ms`) is faster than legacy `pykakasi` (`0.968 ms`), while `kiwipiepy` (`0.620 ms`) is `3.4×` slower at `p50` than the legacy regex stemmer (`0.180 ms`) yet `36 pp` more accurate.
- **Remaining `13 / 150` failures in `Modern + Real Dict`:** `6` ZH (`4` greedy maxmatch over-merging/under-splitting e.g. `摇滚乐队`, `朝霞`→`cháo xiá`, `2` 3-char compounds `辩论赛`/`练习室` split as `2+1`), `4` JA (`3` lemma splits e.g. `図書館`→`図書+館`, `開けて`→`開け+て`; `1` auxiliary span `届かなかったらしい`), and `3` KO (`2` irregular stems `노래요`→`노래`, `지었어요`→`지다`; `1` KengDic gloss wording miss on `젓다`).

### 5.2 Mandarin Client (`pinyin-pro`) vs. Server (`CC-CEDICT`) Parity Audit

Because extension-only Mandarin users rely on browser-side `pinyin-pro` (`v3.29.5`, Node `v22.24.0`) while sidecar hover glosses use `CC-CEDICT maxmatch`, we audited reading agreement on all `50` held-out Mandarin sentences:
- **Exact tone-bearing agreement:** `43 / 50` (**`86.0%`**); **toneless syllable agreement:** `45 / 50` (**`90.0%`**).
- **Ground-truth reading match:** Client `pinyin-pro` **`96.0%`** (`48/50`) vs. Server `CC-CEDICT` **`92.0%`** (`46/50`), delta `+4.0 pp [-6.0, +14.0]` (not statistically significant at `n = 50`).
- **Breakdown of the `7` divergences:** `3` server greedy maxmatch span overlaps (`摇滚乐队`, `民间传说`, `历史博物馆`), `2` true polyphone disagreements (`朝霞`: client `zhāo xiá` ✓ vs server `cháo xiá` ✗; `传承`: server `chuán chéng` ✓ vs client `zhuàn chéng` ✗), and `2` tone conventions (`还是` neutral vs 4th tone — both valid; `一清二楚` tone sandhi `yì` vs citation tone `yī`).

---

## 6. Closed-Loop Production Fixes Shipped in `v3.3.0`

Every empirical finding directly changed production defaults in `asr-sidecar/asr_sidecar/lookahead.py` (`v3.3.0`):

| Empirical Finding | Pre-`v3.3.0` Behavior | `v3.3.0` Production Fix |
|---|---|---|
| **4s Silero VAD caused `+9.48` to `+17.13 pp` CER penalty** | `threshold=0.45`, `min_silence=0.22s`, `max_speech=4.0s` | Relaxed to `VAD_THRESHOLD=0.30`, `VAD_MIN_SILENCE_DURATION_SEC=0.35`, `VAD_MAX_SPEECH_DURATION_SEC=12.0`; cue brevity delegated strictly to downstream token-timestamp segmentation (`segment_utterance_to_learner_cues()`). |
| **FFmpeg `speech` filter was null pooled & hurt JA (`+0.35–0.47 pp*`)** | Optional `speech` filter hypothesized as noisy-video cure | Kept `audio_filter="none"` as the uncontested production default; documented `bandpass`/`dynaudnorm`/`speech` as opt-in diagnostics only. |
| **`120s` lookahead wasted `88.0%` audio under seeks** | `LOOKAHEAD_HORIZON_SEC=120.0`, fixed `20s`/`15s` sliver guard | Reduced default `LOOKAHEAD_HORIZON_SEC=60.0` (lowest continuous RTF `0.0677`, `100.0%` deadline hits, `1.13s` TTFC) and scaled sliver guards (`min(20.0, horizon*0.5)`, `min(15.0, horizon*0.5)`) so shorter horizons (`30s`, `15s`) work cleanly. |
| **CPU `SenseVoiceSmall-int8` beats A10G Whisper on ZH; flips on JA/KO** | Undifferentiated model guidance | Documented evidence-backed routing: `SenseVoiceSmall-int8` (CPU) as primary Mandarin default; `faster-whisper large-v3-turbo` (CUDA GPU) recommended for Japanese and Korean. |

> **Validation Closure (`v3.3.1`):** Both gaps flagged in `v3.3.0` are now **closed and empirically verified** in Section 6A below: (1) re-running the `1,080`-row Silero VAD sweep with `v3.3.0`'s relaxed defaults (`12.0s` / `threshold=0.30`) recovers **`-5.16 pp`** at `+5 dB` and **`-7.50 pp`** at `0 dB` (`p < 0.0001`), and (2) evaluating **`8` MUSAN `vocals=Y` vocal-music tracks** (`1,080` rows) quantifies the real-OST vocal penalty (`+7.74 pp` pooled at `0 dB`, `+12.74 pp` ZH at `0 dB`).

---

## 6A. Benchmark `v2` Expansion: 9-Model SOTA Sweep, Closed-Loop VAD Recovery & Vocal Music Stress (`+10,800` Runs; `22,680` Total)

To test whether newer 2025–2026 open-weight speech models change our conclusions—and to close the two empirical gaps left open in `v3.3.0`—we executed **`10,800` additional paired evaluations** (`2,880` CPU runs on Modal `4 vCPU` for **`$0.1139`** + `7,920` GPU runs on Modal `A10G`/`L40S` for **`$2.3461`**; **`0` failures**). Combined with `cjk_asr_v1`, the complete archive spans **`22,680` controlled CJK ASR evaluations across 9 distinct models (`$3.21` cumulative compute)** in [`v2_local_summary.json`](benchmarks/results/v2_local_summary.json), [`v2_gpu_summary.json`](benchmarks/results/v2_gpu_summary.json), and [`v2_gpu_environment.json`](benchmarks/results/v2_gpu_environment.json).

### 6A.1 9-Model SOTA Comparison (`7,920` GPU Runs + `720` CPU `Paraformer-zh` Runs)

![9-Model SOTA CJK ASR Comparison Under Background Music](benchmarks/assets/v2_sota_model_comparison.png)
*Figure 6. Corpus CER (%) across active-speech signal-to-music ratios (`Clean` to `-5 dB`) comparing the `v1` baseline models against five new `v2` GPU SOTA models (`Qwen3-ASR-1.7B`, `Qwen3-ASR-0.6B`, `FireRedASR-AED-L`, `nvidia/parakeet-tdt_ctc-0.6b-ja`, and causal-streaming `nvidia/nemotron-3.5-asr-streaming-0.6b`).*

| Lang | Model (Runtime) | Clean | +20 dB | +10 dB | +5 dB | 0 dB | -5 dB | avg p50 Inf RTF |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **ZH** | **`Qwen3-ASR-1.7B`** (A10G `bf16`) | **6.55%** | 7.34% | 7.43% | 8.19% | **10.31%** | **17.17%** | `0.0638` |
| **ZH** | **`Qwen3-ASR-0.6B`** (A10G `bf16`) | 6.96% | **7.15%** | **7.34%** | **7.98%** | 11.03% | 20.15% | `0.0619` |
| **ZH** | **`FireRedASR-AED-L`** (A10G `bf16`) | 8.93% | 8.55% | 9.08% | 10.27% | 13.91% | 21.37% | `0.0525` |
| **ZH** | `SenseVoiceSmall-int8` (CPU 4T) | 7.05% | 7.38% | 8.27% | 10.03% | 14.94% | 27.68% | `0.0395` |
| **ZH** | `Whisper large-v3-turbo` (A10G) | 8.10% | 8.29% | 10.24% | 12.86% | 20.15% | 36.16% | `0.0188` |
| **ZH** | `Paraformer-zh int8` (CPU 4T) | 9.96% | 10.31% | 12.27% | 15.65% | 25.56% | 46.78% | `0.0293` |
| **ZH** | `Nemotron-3.5-Streaming-0.6B` (L40S) | 20.49% | 19.89% | 21.68% | 25.18% | 32.04% | 46.26% | `0.0425` |
| **JA** | **`Qwen3-ASR-1.7B`** (L40S `bf16`) | **4.83%** | **4.92%** | **5.52%** | **5.92%** | 7.60% | 16.35% | `0.0455` |
| **JA** | **`Parakeet-TDT-CTC-0.6B-JA`** (L40S) | 5.44% | 5.73% | 5.60% | 6.08% | **7.28%** | **13.32%** | **`0.0043`** |
| **JA** | `Whisper large-v3-turbo` (A10G) | 5.05% | 5.14% | 5.40% | 6.25% | 8.97% | 21.92% | `0.0155` |
| **JA** | `SenseVoiceSmall-int8` (CPU 4T) | 7.66% | 7.88% | 8.59% | 9.73% | 12.63% | 21.47% | `0.0357` |
| **JA** | `Qwen3-ASR-0.6B` (L40S `bf16`) | 8.74% | 8.74% | 9.72% | 10.67% | 14.01% | 24.39% | `0.0435` |
| **JA** | `Nemotron-3.5-Streaming-0.6B` (L40S) | 14.34% | 14.51% | 15.71% | 17.65% | 24.32% | 39.22% | `0.0328` |
| **KO** | **`Qwen3-ASR-1.7B`** (L40S `bf16`) | **4.89%** | **4.96%** | **5.15%** | **5.66%** | **8.04%** | **14.98%** | `0.0499` |
| **KO** | `Whisper large-v3-turbo` (A10G) | 4.98% | 5.08% | 5.51% | 6.55% | 10.32% | 22.71% | `0.0146` |
| **KO** | `Qwen3-ASR-0.6B` (A10G `bf16`) | 6.16% | 5.96% | 6.32% | 7.31% | 10.56% | 20.33% | `0.0827` |
| **KO** | `SenseVoiceSmall-int8` (CPU 4T) | 8.39% | 8.57% | 9.17% | 10.80% | 15.08% | 24.58% | `0.0362` |
| **KO** | `Nemotron-3.5-Streaming-0.6B` (L40S) | 10.83% | 11.19% | 12.22% | 13.95% | 19.58% | 35.50% | `0.0332` |

**Key `v2` Model Findings (10,000-resample paired bootstrap vs `Whisper large-v3-turbo`):**
- **`Qwen3-ASR-1.7B` dominates heavy music across ZH & KO:** `#1` in Mandarin under heavy music (`10.31%` at `0 dB`, **`-9.84 pp`**, `p < 0.0001`; `17.17%` at `-5 dB`, **`-18.99 pp`**, `95% CI [-22.54, -15.61]`, `p < 0.0001`) and `#1` in Korean across **all 6 SNRs** (`4.89%` Clean → `14.98%` at `-5 dB`, **`-7.74 pp`**, `p < 0.0001`).
- **`Qwen3-ASR-0.6B` is the best sub-1B Mandarin model under music:** Beats `Whisper large-v3-turbo` at every Mandarin SNR (`-1.14 pp` Clean, `-4.88 pp` `+5 dB`, `-9.12 pp` `0 dB`, **`-16.01 pp`** `-5 dB`, `p < 0.0001`).
- **`nvidia/parakeet-tdt_ctc-0.6b-ja` is a speed-and-robustness outlier on Japanese:** Runs at **`p50 RTF = 0.0043`** (`~230×` real time on L40S, `114.2 s` total wall time for `720` runs / `2.68 h` audio) while ranking **`#1` JA at `0 dB` (`7.28%`, `-1.69 pp`) and `-5 dB` (`13.32%`, `-8.59 pp`, `p < 0.0001`)**.
- **`FireRedASR-AED-L` vs. `Paraformer-zh int8`:** On Mandarin heavy noise, `FireRedASR-AED-L` cuts CER by **`-14.79 pp`** vs `Whisper large-v3-turbo` at `-5 dB` (`21.37%` vs `36.16%`, `p < 0.0001`). On CPU (`V2-B`), `Paraformer-zh int8` is faster (`p50 RTF 0.0265–0.0313` vs `0.0351–0.0444`, `1.18×–1.56×` faster inference RTF) but loses significantly to `SenseVoiceSmall-int8` across **every single SNR** (`+2.91 pp` Clean → `+10.62 pp` `0 dB` → `+19.10 pp` `-5 dB`, all `p < 0.0001`).
- **Honest negative finding — causal streaming `nvidia/nemotron-3.5-asr-streaming-0.6b`:** Even after stripping trailing `<zh-CN>`/`<ja-JP>`/`<ko-KR>` locale tags, causal streaming severely trails bidirectional/non-streaming baselines across every language and SNR (`20.49%–46.26%` ZH, `14.34%–39.22%` JA, `10.83%–35.50%` KO; `+5.85` to `+17.30 pp` worse than `Whisper large-v3-turbo`, all `p < 0.0001`; `3` ZH and `4` JA empty outputs at `-5 dB`). This empirically justifies **PinyinStream's speculative VOD lookahead architecture** (which preserves full bidirectional utterance context) over causal chunk-by-chunk streaming.

### 6A.2 Closed-Loop `v3.3.0` Silero VAD Recovery (`V2-A`, `1,080` Runs)

Re-running the exact `1,080`-row `SenseVoiceSmall-int8` Silero VAD sweep with `v3.3.0`'s relaxed defaults (`threshold=0.30`, `min_silence_duration=0.35s`, `max_speech_duration=12.0s`) confirms a large, statistically significant recovery across every language and SNR (all `p < 0.0001`):

![Closed-Loop v3.3.0 Silero VAD Recovery](benchmarks/assets/v2_vad_recovery.png)
*Figure 7. Paired recovery moving from `v3.2.1` (`4.0s` / `0.45`) to `v3.3.0` (`12.0s` / `0.30`) Silero VAD vs. oracle reference utterance boundaries (`n = 120`/lang, `360` pooled).*

| Scope | SNR | `v3.2.1` 4s VAD | `v3.3.0` 12s VAD | Paired Δ CER (`95% CI`, `p < 0.0001`) | Retained Audio | Empty (`v3.2.1 → v3.3.0`) |
|---|---|---:|---:|---|---:|---:|
| **Pooled CJK (`360`)** | **Clean** | 11.47% | **9.96%** | **`-1.51 pp`** `[-1.93, -1.11]` | `63.2% → 67.4%` | `0 → 0` |
| **Pooled CJK (`360`)** | **+5 dB** | 19.67% | **14.51%** | **`-5.16 pp`** `[-6.19, -4.21]` | `64.2% → 72.7%` | `6 → 0` |
| **Pooled CJK (`360`)** | **0 dB** | 31.23% | **23.73%** | **`-7.50 pp`** `[-8.61, -6.46]` | `60.3% → 70.6%` | `23 → 1` |
| **ZH (`120`)** | 0 dB | 30.01% | **23.08%** | **`-6.93 pp`** `[-8.91, -5.10]` | `61.9% → 72.0%` | `2 → 0` |
| **JA (`120`)** | 0 dB | 26.16% | **19.70%** | **`-6.46 pp`** `[-8.15, -4.80]` | `64.4% → 74.9%` | `6 → 0` |
| **KO (`120`)** | 0 dB | 37.58% | **28.55%** | **`-9.04 pp`** `[-10.98, -7.17]` | `54.5% → 64.8%` | `15 → 1` |

### 6A.3 Vocal-Music Stress Slice (`V2-C`, `MUSAN vocals=Y`, `1,080` Runs)

To quantify how singing background vocals (common in drama OSTs) degrade ASR relative to instrumental tracks (`vocals=N`), we ran `SenseVoiceSmall-int8` across `8` deterministic OpenSLR-17 MUSAN `music/fma` tracks labeled `vocals=Y` (`+10, +5, 0 dB`):

![Vocal Music vs Instrumental Music Stress Test](benchmarks/assets/v2_vocal_vs_instrumental.png)
*Figure 8. Vocal music (`MUSAN vocals=Y`) vs. instrumental music (`vocals=N`) on `SenseVoiceSmall-int8` across `ZH`, `JA`, `KO`, and Pooled CJK (`n = 360`).*

| Scope | SNR | Instrumental (`vocals=N`) | Vocal (`vocals=Y`) | Paired Δ CER (`95% CI`) | Δ Sub / Del / Ins (`pp`) |
|---|---|---:|---:|---|---|
| **Pooled (`360`)** | **+10 dB** | 8.72% | **9.47%** | **`+0.76 pp`** `[+0.42, +1.10]` (`p < 0.0001`) | `+0.60 / +0.13 / +0.03` |
| **Pooled (`360`)** | **+5 dB** | 10.19% | **12.05%** | **`+1.86 pp`** `[+1.24, +2.51]` (`p < 0.0001`) | `+1.40 / +0.38 / +0.09` |
| **Pooled (`360`)** | **0 dB** | 14.10% | **21.83%** | **`+7.74 pp`** `[+6.21, +9.40]` (`p < 0.0001`) | **`+4.52 / +2.70 / +0.52`** |
| **ZH (`120`)** | 0 dB | 14.94% | **27.68%** | **`+12.74 pp`** `[+8.86, +17.13]` (`p < 0.0001`) | `+5.69 / +6.26 / +0.79` |
| **JA (`120`)** | 0 dB | 12.63% | **18.80%** | **`+6.17 pp`** `[+4.28, +8.08]` (`p < 0.0001`) | `+4.61 / +1.36 / +0.21` |
| **KO (`120`)** | 0 dB | 15.08% | **20.91%** | **`+5.84 pp`** `[+3.44, +8.64]` (`p < 0.0001`) | `+3.58 / +1.59 / +0.67` |

Vocal background tracks amplify errors sharply below `+5 dB` (`+7.74 pp` pooled at `0 dB`, peaking at **`+12.74 pp`** on Mandarin) and drive a **`+0.52 pp` pooled insertion-rate bump** (`1.05% → 1.56%`, `+0.79 pp` ZH, `+0.67 pp` KO) as singing lyrics bleed into speech hypotheses.

---

## 7. Limitations & Threats to Validity

A full technical analysis appears in [`docs/benchmarks/LIMITATIONS.md`](benchmarks/LIMITATIONS.md). Key constraints readers should weigh before generalizing these numbers:
1. **Read Speech vs. Authentic Drama Dialogue:** Google FLEURS consists of clean, studio-read Wikipedia sentences. Real dramas feature whispered/shouted speech, rapid overlapping speakers, laughter, slang, and reverberant rooms, which will yield higher absolute CERs than reported here.
2. **Linear Mixing vs. Dynamic Studio Ducking (Vocal OSTs Now Tested):** While `v2` (`V2-C`) directly measured `8` vocal-music tracks (`MUSAN vocals=Y`, `+7.74 pp` pooled at `0 dB`), mixtures still use fixed linear active-speech RMS SNR rather than dynamic side-chain compression/ducking or multi-language drama OST vocals (e.g., Mandarin/Japanese/Korean ballad singing).
3. **Causal Streaming vs. Non-Streaming Asymmetry:** `nvidia/nemotron-3.5-asr-streaming-0.6b` is a causal streaming architecture evaluated utterance-by-utterance without future right context (even after stripping trailing `<zh-CN>`/`<ja-JP>`/`<ko-KR>` locale tags), so its CER gap relative to non-streaming models reflects architectural lookahead constraints as much as acoustic capacity.
3. **Sample Size (`n = 120`/lang ASR; `n = 50`/lang NLP):** Wide enough to resolve `1–2 pp` ASR deltas via paired bootstrapping on `16,360` pooled characters, but `n = 50`/lang in NLP has ~`±8–10 pp` binomial width on rare categories and cannot prove small client-vs-server Mandarin Pinyin gaps.
4. **Hardware Asymmetry & Single-Pass Decoding:** `SenseVoiceSmall-int8` ran on 4 CPU threads while Whisper models ran on NVIDIA A10G (`int8_float16`, greedy `beam_size=1`); RTF comparisons reflect practical deployment footprints (CPU-only laptop vs. cloud/discrete GPU) rather than iso-hardware FLOPs, and beam search (`beam_size=5`) was not swept.
5. **No External Learner User Study Yet:** Our lookahead and NLP benchmarks measure system-level accuracy and deadlines, not human vocabulary retention or comprehension (an IRB-clean learner study protocol is drafted in [`docs/USER_STUDY_PROTOCOL.md`](USER_STUDY_PROTOCOL.md)).

---

## 8. One-Command Reproduction

Every table and figure in this report regenerates deterministically from pinned open artifacts:

```bash
# 1. ASR Modal Benchmark (11,880 runs, ~12 min, ~$0.75 on Modal)
cd benchmarks
PYTHONUNBUFFERED=1 modal run modal_asr_benchmark.py --mode full --run-id cjk_asr_v1
modal volume get pinyinstream-asr-bench runs/cjk_asr_v1/asr_results.jsonl ../docs/benchmarks/results/asr_results.jsonl --force
modal volume get pinyinstream-asr-bench runs/cjk_asr_v1/environment.json ../docs/benchmarks/environment.json --force
gzip -9 -f ../docs/benchmarks/results/asr_results.jsonl
cd ..
uv run --with numpy --with matplotlib --with opencc-python-reimplemented \
  python benchmarks/analyze_asr_results.py \
    --results docs/benchmarks/results/asr_results.jsonl.gz \
    --environment docs/benchmarks/environment.json \
    --summary-out docs/benchmarks/results/asr_summary.json \
    --assets-dir docs/benchmarks/assets

# 2. Local Lookahead Deadline & Seek Benchmark (AMD/Intel CPU or CUDA)
uv run --project asr-sidecar python benchmarks/lookahead_deadline_bench.py

# 3. Uncontaminated 2x2 Held-Out NLP Factorial + Client/Server Pinyin Audit
uv run --project asr-sidecar python benchmarks/heldout_nlp_bench.py

# 4. Regenerate Lookahead & NLP Publication Figures
uv run --with numpy --with matplotlib python benchmarks/plot_local_benchmarks.py
```

---

## 9. References

1. Conneau, A., Ma, M., Khanuja, S., Zhang, Y., Axelrod, V., Dalmia, S., Riesa, J., Rivera, C., & Bapna, A. (2022). *FLEURS: Few-shot Learning Evaluation of Universal Representations of Speech*. IEEE Spoken Language Technology Workshop (SLT 2022), arXiv:2205.12446.
2. Snyder, D., Chen, G., & Povey, D. (2015). *MUSAN: A Music, Speech, and Noise Corpus*. arXiv:1510.08484 (OpenSLR SLR17, CC-BY-4.0).
3. An, K., Chen, Q., Deng, C., Du, Z., Gao, C., Gao, Z., Gu, Y., He, T., Hu, H., Hu, K., Ji, S., Li, Y., Li, Z., Lu, H., Luo, H., Lv, X., Ma, B., Ni, Z., Song, C., Shi, J., Tong, X., Wang, C., Wang, H., Wang, Q., Wang, X., Xiang, Y., Yan, Z., Zhang, S., Zhang, Z., & Zhao, Z. (2024). *FunAudioLLM: Voice Understanding and Generation Foundation Models for Natural Interaction Between Humans and LLMs*. arXiv:2407.04051.
4. Radford, A., Kim, J. W., Xu, T., Brockman, G., McLeavey, C., & Sutskever, I. (2023). *Robust Speech Recognition via Large-Scale Weak Supervision*. ICML 2023, arXiv:2212.04356.
5. McCann, P. O. (2020). *fugashi, a Tool for Tokenizing Japanese in Python*. Proceedings of the Second Workshop for NLP Open Source Software (NLP-OSS), EMNLP 2020, pp. 44–51, arXiv:2010.06858.

---

## AI-Assisted Disclosure

*AI coding and writing assistants were used for implementation scaffolding, test generation, and prose editing. All experimental design, data splits, statistical analyses, citations, and final claims were independently verified by the author.*
