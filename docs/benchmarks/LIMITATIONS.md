# Scientific Limitations & Threats to Validity (`v3.3.0`)

Every empirical benchmark trades ecological realism against licensing hygiene, experimental control, and budget. This document records the exact boundaries of what our `v3.3.0` benchmark suite (`11,880` ASR runs, consumer lookahead suite, and `N = 150` 2×2 NLP factorial ablation) **does** and **does not** prove.

---

## 1. Acoustic & Ecological Validity (ASR Benchmark)

1. **Read Speech (FLEURS) vs. Authentic Drama / Entertainment Dialogue:**  
   Google FLEURS (Conneau et al., 2022) consists of prompted, studio-recorded Wikipedia sentences read cleanly by a single speaker. Authentic CJK dramas, variety shows, and anime feature spontaneous emotional prosody (whispering, crying, shouting), overlapping multi-speaker turns, dialectal/colloquial expressions, room reverberation, and rapid speaking rates. Absolute CERs on real entertainment audio will be materially higher than our FLEURS baselines; our numbers measure *relative model/filter/VAD sensitivity to calibrated music masking*, not absolute drama accuracy.
2. **Instrumental Linear Mixing (MUSAN) vs. Real Vocal OSTs & Studio Mixes:**  
   We strictly filtered OpenSLR-17 MUSAN `music/fma` (Snyder, Chen, & Povey, 2015) to `vocals=N` instrumental tracks and combined them linearly at fixed active-speech RMS SNR (`x = s + αm`). Real TV/film mixes include **vocal theme songs / insert ballads** (which induce far stronger hallucinated insertions and Silero VAD false positives than instrumental tracks), dynamic side-chain compression/ducking, sound effects (explosions, rain, footsteps), and lossy AAC/Opus streaming compression.
3. **Only Eight Instrumental Music Tracks:**  
   While the 8 selected FMA tracks span blues, jazz, rock/folk, and pop/electronica with broad spectral mid-band ratios (`0.016–0.816`) and dynamic CVs (`0.174–0.733`), they do not capture orchestral C-drama guzheng/erhu scores, K-drama ballad arrangements, or J-anime synth-rock mixes.
4. **Post-Fix VAD Parameters Not Yet Re-Swept on Modal:**  
   Experiment 3 proved that pre-`v3.3.0` Silero VAD (`threshold=0.45`, `max_speech_duration=4.0s`) caused a `+9.48 pp` (`+5 dB`) to `+17.13 pp` (`0 dB`) CER penalty. In `v3.3.0`, we relaxed production VAD defaults in `lookahead.py` to `threshold=0.30`, `min_silence_duration=0.35s`, and `max_speech_duration=12.0s`. While unit-tested locally, we have **not yet re-run** the 1,080-row Modal VAD sweep under the new parameters and therefore do not claim a measured post-fix CER reduction until that validation run executes.

---

## 2. Decoding, Hardware & Statistical Constraints

5. **Single-Pass Greedy Decoding (`beam_size=1`) for Whisper:**  
   Both `faster-whisper small` and `faster-whisper large-v3-turbo` were evaluated with `beam_size=1` (`int8_float16`) to match low-latency local subtitle budgets. Higher beam widths (`beam_size=5`) or FP16 precision could improve Whisper accuracy slightly at the cost of higher RTF, and Whisper's built-in `vad_filter=True` was disabled during Experiment 1 to keep utterance boundaries strictly comparable across models.
6. **Hardware Asymmetry Between CPU and GPU Runs:**  
   `SenseVoiceSmall-int8` ran on `4` virtual CPU threads (Modal Linux CPU workers) while both `faster-whisper` models ran on NVIDIA A10G GPUs (`24 GB` VRAM). RTF values therefore measure **practical deployment footprints** (zero-GPU laptop CPU vs. discrete/cloud GPU), not iso-hardware algorithmic FLOPs. Furthermore, local consumer lookahead was benchmarked on a single CPU (`AMD Ryzen 5 2600`, Windows 10) and has not been profiled across Apple Silicon, low-power laptop ultrabooks, or 6 GB consumer GPUs.
7. **ASR Sample Size (`n = 120` Utterances per Language):**  
   While `360` paired utterances (`16,360` reference characters) yield tight paired bootstrap CIs (`±0.2–0.3 pp` on filter ablations, `±1.0–1.5 pp` on model deltas), per-language subgroups (`n = 120`) remain underpowered to detect subtle `< 0.5 pp` differences — for example, Mandarin `bandpass` at `0 dB` (`-0.43 pp`, `p = 0.0704`) or Clean Mandarin `Whisper large-v3-turbo` vs `SenseVoiceSmall-int8` (`+1.05 pp`, `p = 0.0886`).
8. **FFmpeg Filter Parameter Parity Note:**  
   The Modal benchmark evaluated `dynaudnorm=f=150:g=15:p=0.9` (matching `evals.py`), whereas `media.py` omits `:p=0.9` (`dynaudnorm=f=150:g=15`, defaulting to `p=0.95` in FFmpeg). Both are disabled by default (`audio_filter="none"`).

---

## 3. NLP Benchmark & User-Impact Limitations

9. **Small-N Author-Curated Held-Out NLP Suite (`n = 50`/Language):**  
   Although `heldout_nlp_suite.json` enforces `0` programmatic overlap with all built-in fallback dictionaries, `50` sentences per language is modest: binomial 95% intervals span roughly `±8–10 pp`, and the `client vs. server` Mandarin Pinyin comparison (`96.0%` vs `92.0%`, `delta = +4.0 pp [-6.0, +14.0]`) is statistically inconclusive. Moreover, sentences were authored rather than sampled from natural drama subtitle corpora, and `zh` uses the same `cedict-maxmatch` backend in both legacy and modern modes (`0.0 pp` analyzer delta).
10. **No External Human Learner Study Yet:**  
    All `v3.3.0` benchmarks measure system-level accuracy, latency, memory, and deadline reliability. We have **zero** external learner-study evidence yet on reading load, comprehension gain, or long-term vocabulary retention (protocol drafted in [`docs/USER_STUDY_PROTOCOL.md`](../USER_STUDY_PROTOCOL.md)).
11. **Single-Timeline Lookahead Simulation:**  
    Our local lookahead benchmark used a synthetic `609.14 s` Mandarin FLEURS concatenation (`87.91%` speech density) from local disk rather than live throttled HLS/DASH network segments, meaning network jitter and CDN stalls are excluded from the reported `100.0%` deadline hit rate.
