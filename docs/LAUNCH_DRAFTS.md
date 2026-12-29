# PinyinStream `v3.3.1` Launch & Distribution Drafts

> **Distribution Principle (`publishing-playbook.md` §5):** Lead with the **empirical findings and negative results**, never generic app hype. Every number below is verified against `docs/benchmarks/results/{asr_summary,v2_local_summary,v2_gpu_summary,lookahead_results,nlp_ablation}.json` (`22,680` runs across 9 distinct models, `0` failures, **`$3.21`** cumulative Modal compute). Explicitly invite critiques, methodological challenges, and PRs adding new ASR models.

---

## 1. Hacker News (`Show HN`)

### Title Options (pick one; under 80 chars)
- **Primary:** `Show HN: 22,680-run CJK ASR benchmark under music, VAD, and CPU deadlines ($3.21)`
- **Alt (punchier):** `Show HN: Qwen3-ASR beats Whisper by -19 pp under music; 4s VAD hurt by +17 pp`

### First Comment (Maker Note)
> Hey HN — I'm the author of [PinyinStream](https://github.com/maz00z/pinyin-stream), an open-source browser companion for East Asian video immersion (extension-only for captioned YouTube/Netflix, plus an optional local ASR sidecar for uncaptioned VODs).
>
> Before shipping `v3.3.0`, I wanted to stop guessing about how local CJK ASR actually behaves under background music, FFmpeg filters, Silero VAD, and real-time subtitle deadlines. Using strictly CC-BY-4.0 public audio (Google FLEURS `zh/ja/ko` + OpenSLR-17 MUSAN instrumental tracks), I ran 11,880 paired ASR evaluations on Modal (total cloud bill: $0.75), a local lookahead benchmark on a 2018 Ryzen 5 2600 CPU, and a zero-overlap 2×2 NLP ablation.
>
> Four things genuinely surprised me — and forced immediate fixes in our codebase:
>
> 1. **Our own 4.0s Silero VAD was a +9.48 pp (+5 dB) to +17.13 pp (0 dB) CER disaster.** We originally capped `max_speech_duration=4.0s` at `threshold=0.45` to keep subtitle cues short. Under music, that dropped 36–45% of utterance audio, spiked Korean deletions to 30.98% at 0 dB, and caused 23/360 complete dropouts. Fixing VAD mattered 4× more than switching models (in `v3.3.0` we relaxed VAD to 12.0s / 0.30 and left cue splitting to downstream token timestamps).
> 2. **4-thread CPU `SenseVoiceSmall-int8` beat A10G GPU `Whisper large-v3-turbo` on Mandarin at every SNR:** 7.05% vs 8.10% Clean, 10.03% vs 12.86% at +5 dB, 14.94% vs 20.15% at 0 dB, and 27.68% vs 36.16% at -5 dB. The ranking flips cleanly on Japanese and Korean, where `large-v3-turbo` wins from Clean through 0 dB (-2.6 to -4.8 pp).
> 3. **Honest negative result — FFmpeg `bandpass + dynaudnorm` didn't help.** Pooled CJK delta was null (+0.03 pp at +5 dB, `p=0.794`), `bandpass` hurt Clean speech (+0.26 pp, `p=0.003`), and `speech` significantly worsened Japanese (+0.35 to +0.47 pp, `p<0.05`) by clipping high-frequency sibilants and pumping music during pauses.
> 4. **Speculative lookahead hit 100.0% of subtitle deadlines on a 2018 Ryzen 5 2600 at 402.6 MB RSS**, but our old 120s horizon wasted 88.0% of transcribed audio under frequent seeking (vs 62.5% at 30s and 80.0% at 60s).
>
> **Update (`v2` expansion — `22,680` total runs across 9 models, `$3.21` compute):** We added `10,800` more runs covering `Qwen3-ASR-1.7B` (`#1` ZH heavy music, **`-18.99 pp`** vs `Whisper large-v3-turbo` at `-5 dB`, and `#1` KO across all 6 SNRs), `Qwen3-ASR-0.6B` (best sub-1B ZH under music, `-16.01 pp` vs `turbo` at `-5 dB`), `nvidia/parakeet-tdt_ctc-0.6b-ja` (**`0.0043` p50 RTF = `~230×` real time** & `#1` JA at `0/-5 dB`), `FireRedASR-AED-L` (`-14.79 pp` vs `turbo` at `-5 dB` ZH), `Paraformer-zh int8` (faster CPU but loses to `SenseVoiceSmall-int8` across every SNR), and causal streaming `nvidia/nemotron-3.5-asr-streaming-0.6b` (`+5.85` to `+17.30 pp` worse, empirically justifying our speculative lookahead over causal streaming). We also **re-tested `v3.3.0`'s relaxed 12.0s/0.30 VAD** (**`-5.16 pp`** at `+5 dB`, **`-7.50 pp`** at `0 dB`, `p < 0.0001`, dropouts `23 → 1`) and **vocal music (`MUSAN vocals=Y`)** (**`+7.74 pp`** pooled at `0 dB`, `+12.74 pp` ZH, `+0.52 pp` insertions).

> Full write-up, raw JSONL.gz archives (`22,680` rows), 10k paired bootstrap CIs, limitations, and 1-command reproduction:
> - Report: `https://github.com/maz00z/pinyin-stream/blob/main/docs/RESEARCH_REPORT.md`
> - Benchmarks & repro: `https://github.com/maz00z/pinyin-stream/tree/main/benchmarks`
>
> Would love methodological critiques or PRs adding `Qwen3-ASR`, `FunASR Paraformer`, `Kotoba-Whisper`, or `whisper.cpp` into the sweep!

---

## 2. `r/MachineLearning` (`[R]` / `[P]` Framing)

### Title
`[R] Measuring CJK ASR Under Calibrated Music Interference, 4s Silero VAD Chopping, and FFmpeg Pre-Filtering (11,880 Paired Runs, $0.75 Compute, CC-BY-4.0)`

### Post Body
We built a copyright-clean, pinned Modal benchmark (`google/fleurs` test `zh/ja/ko`, `n=120`/lang = 360 utterances, linearly mixed at active-speech RMS SNRs from Clean to `-5 dB` with 8 instrumental `vocals=N` MUSAN tracks) to test three open-weight CJK ASR models (`SenseVoiceSmall-int8` on 4 CPU threads vs. `faster-whisper` `small` and `large-v3-turbo` `int8_float16`, `beam_size=1` on NVIDIA A10G), a 4-way FFmpeg filter ablation, and production Silero VAD segmentation.

**Key empirical results (10,000-resample paired bootstrap 95% CIs; Mandarin scored with OpenCC `t2s` so Whisper Traditional Hanzi isn't penalized as recognition error):**

- **VAD chopping > model choice:** Pre-`v3.3.0` Silero VAD (`threshold=0.45`, `max_speech_duration=4.0s`) degraded `SenseVoiceSmall-int8` pooled CER by **`+3.70 pp`** Clean, **`+9.48 pp`** at `+5 dB` (`10.19% → 19.67%`), and **`+17.13 pp`** at `0 dB` (`14.10% → 31.23%`, all `p < 0.0001`), retaining only `60.3%–64.2%` of utterance audio.
- **Cross-lingual reversal (CPU vs. GPU):** On Mandarin, CPU `SenseVoiceSmall-int8` beats A10G `Whisper large-v3-turbo` at every SNR (`-1.05 pp` Clean, `-2.83 pp` at `+5 dB`, `-5.22 pp` at `0 dB`, `-8.48 pp` at `-5 dB`, `p ≤ 0.0002` from `+10 dB` down). On Japanese and Korean, `large-v3-turbo` wins by `-2.61` to `-4.76 pp` from Clean through `0 dB`, converging at `-5 dB`. Meanwhile `Whisper small` collapses at `-5 dB` (`45.23%` pooled CER, `41/360` empty hypotheses).
- **Negative result on FFmpeg pre-filtering (`5,760` paired runs):** `bandpass` (`80–7600 Hz`), `dynaudnorm` (`f=150:g=15:p=0.9`), and their combination (`speech`) produced zero statistically significant gains anywhere, hurt Clean speech (`bandpass +0.26 pp`, `p=0.0034`), and significantly degraded Japanese (`speech +0.35` to `+0.47 pp`, `p<0.05`).
- **Uncontaminated 2×2 NLP ablation (`N=150`, 0% fallback overlap):** Crossing legacy vs. modern morphological analyzers (`fugashi`, `kiwipiepy`) × fallback vs. real dictionaries (`CC-CEDICT`, `JMdict` V2, `KengDic`) isolates `+44.0 pp` (JA) and `+36.0 pp` (KO) gloss coverage from morphological lemmatization at `0.52 ms` p50 (`1.40 ms` p99).

**Explicit Limitations:** FLEURS is clean studio read speech (not spontaneous overlapping dialogue), MUSAN tracks are strictly instrumental (no vocal OSTs), Whisper used greedy `beam_size=1`, and the post-fix `12.0s / 0.30` VAD setting has not yet been re-swept on Modal.

- Technical report: `https://github.com/maz00z/pinyin-stream/blob/main/docs/RESEARCH_REPORT.md`
- Raw 11,880-row JSONL + repro scripts: `https://github.com/maz00z/pinyin-stream/tree/main/benchmarks`
- Limitations audit: `https://github.com/maz00z/pinyin-stream/blob/main/docs/benchmarks/LIMITATIONS.md`

Critiques on the mixing protocol, normalization, or PRs adding newer CJK ASR models are very welcome.

---

## 3. `r/LocalLLaMA` (Local Hardware / Edge Inference Framing)

### Title
`11,880-run local CJK ASR benchmark for $0.75: 4-thread CPU SenseVoiceSmall-int8 beats A10G Whisper large-v3-turbo on Mandarin, and a 2018 Ryzen 5 2600 hits 100% real-time deadlines at 402 MB RAM`

### Post Body
If you run local ASR on a CPU-only laptop or modest desktop (no 24 GB GPU required), we just published an open 11,880-run benchmark comparing `SenseVoiceSmall-int8` (`sherpa-onnx`, 4 CPU threads) vs. `faster-whisper small` and `large-v3-turbo` (`int8_float16`, A10G) under calibrated background music (`Clean` down to `-5 dB`), plus a real-hardware lookahead test on a 2018 **AMD Ryzen 5 2600**.

**Practical takeaways for local setups:**
- **For Mandarin, don't bother spinning up a GPU:** `SenseVoiceSmall-int8` on 4 CPU threads beat A10G `Whisper large-v3-turbo` at every music level (`10.03%` vs `12.86%` CER at `+5 dB`; `14.94%` vs `20.15%` at `0 dB`; `27.68%` vs `36.16%` at `-5 dB`), running at `~0.068` end-to-end RTF (`~15×` faster than real time) and **`402.6 MB` peak RAM** on a 2018 Ryzen 5 2600.
- **For Japanese & Korean, GPU `large-v3-turbo` is worth it** if you have VRAM: `-3.5` to `-4.8 pp` lower CER from Clean to `0 dB` at `~0.022` RTF. Skip `Whisper small` on noisy audio — it drops `41/360` utterances completely blank at `-5 dB`.
- **Check your Silero VAD `max_speech_duration`!** Tight `4.0s` VAD chopping (`threshold=0.45`) added **`+9.48 pp`** (`+5 dB`) to **`+17.13 pp`** (`0 dB`) CER — way worse than using a smaller model. Relaxing VAD and letting downstream timestamps handle subtitle lengths is a massive free win.
- **Skip `ffmpeg dynaudnorm` / bandpass pre-filtering by default:** Null pooled gain (`+0.03 pp`) and actively worse on Japanese (`+0.35–0.47 pp`).
- **Lookahead tuning:** Speculative 60s lookahead hit `100.0%` of subtitle deadlines on the Ryzen 5 2600 (`1.13s` time-to-first-caption, `0.0677` RTF), whereas 120s wasted `88.0%` of CPU work when users scrub around the video.

The entire 11,880-run sweep (40.8 hours of audio across 99 Modal workers) cost **$0.75** total and reproduces in one command:
- Full report & charts: `https://github.com/maz00z/pinyin-stream/blob/main/docs/RESEARCH_REPORT.md`
- Repo: `https://github.com/maz00z/pinyin-stream`

Happy to take PRs if anyone wants to benchmark `whisper.cpp`, `Moonshine`, `Parakeet`, or `Qwen3-ASR` on the same pinned FLEURS+MUSAN harness.

---

## 4. `r/languagelearning` (Learner-First Framing)

### Title
`I built a free, open-source browser extension for Mandarin immersion on YouTube & Netflix (zero install) — plus an optional local offline ASR sidecar for uncaptioned CJK videos`

### Post Body
Hey everyone! I've been building [PinyinStream](https://github.com/maz00z/pinyin-stream), a free open-source Firefox & Chrome companion for learning Mandarin (with experimental Japanese & Korean packs) through native video immersion.

**Start in under 90 seconds (Extension-Only, zero setup):**
If you watch captioned Mandarin videos on YouTube or Netflix, you don't need Python, API keys, or any local install. Install the extension and it upgrades existing captions with:
- Tone-colored Pinyin ruby above Hanzi (computed locally in-browser via `pinyin-pro`)
- Hover-to-pause word lookup & English blur/peek (`E` key) so you don't accidentally read English translations first
- Instant clause replay (`R` key)

**Optional Local Sidecar (for uncaptioned videos, Japanese Furigana, Korean glosses, & Anki clips):**
If you watch uncaptioned HTML5/HLS videos or want offline Japanese (`fugashi` + 461k-entry `JMdict`) and Korean (`kiwipiepy` + 106k-entry `KengDic`) morphological lookup, you can optionally run the local sidecar. Nothing is uploaded to the cloud — even on an 8-year-old Ryzen 5 2600 CPU (no GPU, ~400 MB RAM), our benchmark hit **100% of subtitle deadlines** (~1.1s startup).

We also just finished a huge `v3.3.0` accuracy benchmark on background music interference (11,880 test runs on open speech + instrumental music) that caught and fixed a major VAD bug that was dropping dialogue during loud soundtrack scenes.

- GitHub & setup guide: `https://github.com/maz00z/pinyin-stream`
- Honest technical report & limitations (no hype — we document exactly where it breaks on heavy music and rare compounds): `https://github.com/maz00z/pinyin-stream/blob/main/docs/RESEARCH_REPORT.md`

Feedback from Mandarin/Japanese/Korean learners is super welcome — especially on what breaks on your favorite channels!

---

## 5. X / LinkedIn Short Thread (Anchored on `docs/benchmarks/assets/cer_vs_snr.png`)

### Post 1 (Attach `docs/benchmarks/assets/cer_vs_snr.png`)
Clean ASR leaderboards hide what actually breaks real-world video subtitling.

We ran **11,880 paired CJK ASR evaluations** on Google FLEURS + MUSAN instrumental music (total Modal bill: **$0.75**), plus a 2018 CPU lookahead test and an uncontaminated 2×2 NLP ablation.

4 surprising findings that forced immediate fixes in PinyinStream v3.3.0 🧵👇

### Post 2
**1/ Our own 4.0s Silero VAD was a +9.48 to +17.13 pp CER disaster.**

Hard-chopping continuous speech every 4s at `threshold=0.45` dropped 36–45% of utterance audio under music, spiked Korean deletions to 30.98% at 0 dB, and caused 23/360 blank dropouts.

Fixing VAD mattered 4× more than swapping to a much larger GPU model.

### Post 3
**2/ 4-thread CPU `SenseVoiceSmall-int8` beat A10G GPU `Whisper large-v3-turbo` on Mandarin at EVERY music SNR:**
- Clean: 7.05% vs 8.10%
- +5 dB: 10.03% vs 12.86% (-2.83 pp)
- 0 dB: 14.94% vs 20.15% (-5.22 pp)
- -5 dB: 27.68% vs 36.16% (-8.48 pp)

On Japanese & Korean, `large-v3-turbo` flips back ahead (-2.6 to -4.8 pp through 0 dB). Meanwhile `Whisper small` collapses at -5 dB (41/360 empty outputs).

### Post 4
**3/ Honest negative result: FFmpeg `bandpass + dynaudnorm` didn't help.**

Across 5,760 paired runs, `speech` filtering gave a null pooled effect (+0.03 pp at +5 dB, p=0.794), `bandpass` hurt Clean speech (+0.26 pp*), and `speech` significantly hurt Japanese (+0.35 to +0.47 pp*) by clipping sibilants and pumping music during pauses.

Keeping `audio_filter="none"` as default.

### Post 5
**4/ A 2018 Ryzen 5 2600 (CPU only, 402.6 MB RAM) hit 100.0% of subtitle deadlines** at 0.068 pipeline RTF (~15× real time) — but our legacy 120s lookahead wasted **88.0%** of audio under frequent seeking (vs 62.5% at 30s, 80.0% at 60s).

Everything is CC-BY-4.0 / MIT, 1-command reproducible, with full limitations documented:
https://github.com/maz00z/pinyin-stream/blob/main/docs/RESEARCH_REPORT.md

PRs to add new ASR models welcome!
