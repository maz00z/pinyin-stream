# Scientific Limitations & Threats to Validity (`v3.3.1`)

Every empirical benchmark trades ecological realism against licensing hygiene, experimental control, and budget. This document records the exact boundaries of what our `v3.3.1` benchmark suite (`22,680` ASR runs across 9 distinct models, consumer lookahead suite, and `N = 150` 2×2 NLP factorial ablation) **does** and **does not** prove.

---

## 1. Acoustic & Ecological Validity (ASR Benchmark)

1. **Read Speech (FLEURS) vs. Authentic Drama / Entertainment Dialogue:**  
   Google FLEURS (Conneau et al., 2022) consists of prompted, studio-recorded Wikipedia sentences read cleanly by a single speaker. Authentic CJK dramas, variety shows, and anime feature spontaneous emotional prosody (whispering, crying, shouting), overlapping multi-speaker turns, dialectal/colloquial expressions, room reverberation, and rapid speaking rates. Absolute CERs on real entertainment audio will be materially higher than our FLEURS baselines; our numbers measure *relative model/filter/VAD sensitivity to calibrated music masking*, not absolute drama accuracy.
2. **Linear Mixing vs. Dynamic Studio Ducking (Vocal Music Now Tested in `v2`):**  
   In `v1`, we filtered OpenSLR-17 MUSAN `music/fma` to `vocals=N` instrumental tracks; in `v2` (`V2-C`), we **resolved** that blind spot by adding `8` `vocals=Y` singing tracks (`1,080` runs, quantifying **`+7.74 pp`** pooled at `0 dB`, **`+12.74 pp`** ZH at `0 dB`, and **`+0.52 pp`** insertion-rate bump). Remaining gaps: real TV/film mixes also use dynamic side-chain compression/ducking, sound effects, CJK-language OST vocals (MUSAN FMA vocals are predominantly English), and lossy AAC/Opus streaming compression.
3. **Eight Tracks Per Music Subset:**  
   Both the `8` instrumental (`vocals=N`) and `8` vocal (`vocals=Y`) FMA tracks span diverse genres and spectral ratios, but do not exhaust orchestral C-drama guzheng/erhu scores, K-drama ballad arrangements, or J-anime synth-rock mixes.
4. **Post-Fix `12.0s` Silero VAD — Resolved & Verified in `v2` (`V2-A`):**  
   Previously listed as pending, the relaxed `v3.3.0` Silero VAD (`threshold=0.30`, `min_silence_duration=0.35s`, `max_speech_duration=12.0s`) has now been **re-swept across all `1,080` paired rows on Modal** (`v2_vad_retest.jsonl.gz`), recovering **`-1.51 pp`** Clean, **`-5.16 pp`** at `+5 dB`, and **`-7.50 pp`** at `0 dB` (all `p < 0.0001`; empty dropouts cut `23 → 1`). Remaining gap vs. oracle utterance boundaries is still `+4.32 pp` at `+5 dB` and `+9.63 pp` at `0 dB`, leaving headroom for music-aware VAD or longer contextual windowing.

---

## 2. Decoding, Hardware & Statistical Constraints

5. **Single-Pass Greedy Decoding (`beam_size=1`) for Whisper:**  
   Both `faster-whisper small` and `faster-whisper large-v3-turbo` were evaluated with `beam_size=1` (`int8_float16`) to match low-latency local subtitle budgets. Higher beam widths (`beam_size=5`) or FP16 precision could improve Whisper accuracy slightly at the cost of higher RTF, and Whisper's built-in `vad_filter=True` was disabled during Experiment 1 to keep utterance boundaries strictly comparable across models.
6. **Hardware Asymmetry Between CPU and GPU Runs:**  
   `SenseVoiceSmall-int8` ran on `4` virtual CPU threads (Modal Linux CPU workers) while both `faster-whisper` models ran on NVIDIA A10G GPUs (`24 GB` VRAM). RTF values therefore measure **practical deployment footprints** (zero-GPU laptop CPU vs. discrete/cloud GPU), not iso-hardware algorithmic FLOPs. Furthermore, local consumer lookahead was benchmarked on a single CPU (`AMD Ryzen 5 2600`, Windows 10) and has not been profiled across Apple Silicon, low-power laptop ultrabooks, or 6 GB consumer GPUs.
7. **ASR Sample Size (`n = 120` Utterances per Language):**  
   While `360` paired utterances (`16,360` reference characters) yield tight paired bootstrap CIs (`±0.2–0.3 pp` on filter ablations, `±1.0–1.5 pp` on model deltas), per-language subgroups (`n = 120`) remain underpowered to detect subtle `< 0.5 pp` differences — for example, Mandarin `bandpass` at `0 dB` (`-0.43 pp`, `p = 0.0704`) or Clean Mandarin `Whisper large-v3-turbo` vs `SenseVoiceSmall-int8` (`+1.05 pp`, `p = 0.0886`).
8. **Causal Streaming vs. Non-Streaming Model Asymmetry (`Nemotron-3.5-Streaming`):**  
   `nvidia/nemotron-3.5-asr-streaming-0.6b` is a causal streaming model evaluated utterance-by-utterance without future acoustic right context (even after stripping trailing `<zh-CN>`/`<ja-JP>`/`<ko-KR>` locale tags), so its large CER gap relative to non-streaming baselines (`+5.85` to `+17.30 pp`) reflects causal lookahead limits as well as acoustic capacity.
9. **FFmpeg Filter Parameter Parity Note:**  
   The Modal benchmark evaluated `dynaudnorm=f=150:g=15:p=0.9` (matching `evals.py`), whereas `media.py` omits `:p=0.9` (`dynaudnorm=f=150:g=15`, defaulting to `p=0.95` in FFmpeg). Both are disabled by default (`audio_filter="none"`).

---

## 3. NLP Benchmark & User-Impact Limitations

9. **Small-N Author-Curated Held-Out NLP Suite (`n = 50`/Language):**  
   Although `heldout_nlp_suite.json` enforces `0` programmatic overlap with all built-in fallback dictionaries, `50` sentences per language is modest: binomial 95% intervals span roughly `±8–10 pp`, and the `client vs. server` Mandarin Pinyin comparison (`96.0%` vs `92.0%`, `delta = +4.0 pp [-6.0, +14.0]`) is statistically inconclusive. Moreover, sentences were authored rather than sampled from natural drama subtitle corpora, and `zh` uses the same `cedict-maxmatch` backend in both legacy and modern modes (`0.0 pp` analyzer delta).
10. **No External Human Learner Study Yet:**  
    All `v3.3.0` benchmarks measure system-level accuracy, latency, memory, and deadline reliability. We have **zero** external learner-study evidence yet on reading load, comprehension gain, or long-term vocabulary retention (protocol drafted in [`docs/USER_STUDY_PROTOCOL.md`](../USER_STUDY_PROTOCOL.md)).
11. **Single-Timeline Lookahead Simulation:**  
    Our local lookahead benchmark used a synthetic `609.14 s` Mandarin FLEURS concatenation (`87.91%` speech density) from local disk rather than live throttled HLS/DASH network segments, meaning network jitter and CDN stalls are excluded from the reported `100.0%` deadline hit rate.
