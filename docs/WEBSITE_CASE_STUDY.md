# Building a Local Speech Recognition Pipeline for Mandarin Video Immersion

*How speculative transcription, timestamp-aware segmentation, and honest empirical benchmarking made uncaptioned video usable on consumer hardware.*

---

## Project Summary

| Dimension | Verified State (`v3.3.0`) |
| :--- | :--- |
| **Role** | Independent developer and maintainer |
| **Stack** | TypeScript (Firefox & Chromium MV3) · Python (`uv`, Pyright strict, Pydantic v2, `sherpa-onnx`, `fugashi`, `kiwipiepy`, WAL SQLite) · Rust (Tauri v2 desktop companion) |
| **Primary Target** | Mandarin (`zh`) browser video immersion, with experimental Japanese (`ja`) and Korean (`ko`) packs |
| **Inference Cost & Privacy** | `$0` inference APIs (100% local CPU or optional CUDA GPU), zero telemetry, external `.srt` search OFF by default |
| **ASR Evaluation Scope** | **`22,680` paired runs across 9 distinct models** (`11,880` `v1` + `2,880` `v2` CPU + `7,920` `v2` GPU; `$3.21` cumulative Modal compute, `0` failed decodes) |
| **Local Lookahead Profile** | `100.0%` caption deadline hit rate, `0.000s` p95 lateness, `0.068` pipeline RTF, `402.6 MB` peak RSS at `60s` horizon on an AMD Ryzen 5 2600 (4 CPU threads) |
| **Uncontaminated NLP Profile** | `150` held-out sentences (`0` fallback overlap): `91.3%` gloss coverage, `96.7%` reading match, `0.521 ms` p50 / `1.400 ms` p99 |
| **External User Validation** | `docs/USER_STUDY_PROTOCOL.md` (20-tester activation & 7-day retention protocol) ready to run; **not yet executed** |

---

## S — Situation

Browser immersion extensions such as Language Reactor, Migaku, and Trancy work well when a streaming platform ships clean native soft subtitles. They break down on real-world Mandarin dramas, variety shows, and uncaptioned YouTube vlogs where no usable Chinese subtitle track exists—or they gate transcription behind recurring cloud API subscriptions.

While watching uncaptioned Mandarin video on a consumer desktop, three practical failure modes showed up repeatedly:

1. **Missing or corrupted subtitle tracks:** Public `.srt` catalogs frequently returned mis-tagged files or machine back-translations (`ZH → EN → ZH`) that diverged from the spoken dialogue.
2. **Live speech-recognition lag:** Streaming speaker-loopback audio through a local ASR model only begins decoding after the actor finishes speaking, leaving captions roughly `1.5–2.5 seconds` behind the lip sync.
3. **Unreadable caption walls:** Raw ASR transcripts emit long multi-clause utterances that force learners to pause every few seconds just to read a single line.

---

## T — Task

Build and maintain a local-first Mandarin video immersion pipeline under five explicit constraints:

- **Consumer hardware budget:** Run reliably on an older mid-range CPU (tested on a 6-core AMD Ryzen 5 2600) with optional CUDA GPU acceleration when available, without starving browser playback.
- **`$0` marginal inference cost:** No paid transcription APIs, no cloud audio uploads, and no accounts required.
- **Privacy-first defaults:** Zero analytics, strict loopback authentication, no `<all_urls>` host grant, and external subtitle lookups (`autoSearchCaptions`) disabled by default.
- **Browser integration without DRM bypass:** Enhance existing captions in-browser on captioned YouTube and Netflix (zero sidecar required), and respect DRM boundaries honestly rather than attempting decryption.
- **Variable media sources:** Handle native HTML5 `<video>`, direct HTTP `.mp4`/HLS streams, embedded `<iframe>` and open Shadow DOM players, and MSE `blob:` VODs (YouTube, Bilibili, Vimeo, Twitch) via an optional local companion.

---

## A — Action: Five Engineering Decisions and Their Receipts

### 1. Speculative VOD Lookahead to Hide Inference Latency

For pre-recorded video, the audio ahead of the current playhead already exists. Instead of transcribing live speaker output behind playback, the Python sidecar ([`asr-sidecar/asr_sidecar/lookahead.py`](../asr-sidecar/asr_sidecar/lookahead.py)) fetches upcoming audio windows ahead of the playhead via `ffmpeg` HTTP range requests (or `yt-dlp` stream resolution for MSE `blob:` VODs), runs Silero VAD and `SenseVoiceSmall-int8` (`sherpa-onnx`), and caches timestamped cues on disk.

To verify whether speculative lookahead actually holds deadlines on modest local hardware—and to choose the lookahead horizon empirically—I ran a deterministic horizon sweep (`15s`, `30s`, `60s`, `120s`) on an **AMD Ryzen 5 2600** (6 cores / 12 threads, `asr_num_threads=4`, Windows 10, `Python 3.12.4`, `sherpa-onnx 2.0.4`) over 50 concatenated Google FLEURS `cmn_hans_cn` utterances (`535.5s` speech in a `609.1s` timeline; `300.0s` continuous playback plus a 7-jump seek stress test with `5` uncached jumps and `2` warm-cache jumps, `15.0s` dwell per stop; full data in [`docs/benchmarks/results/lookahead_results.json`](benchmarks/results/lookahead_results.json)):

| Lookahead Horizon | Chunks (`300s` Play) | Overlap Amplification | Time to First Caption | Deadline Hit Rate (p95 Lateness) | Pipeline RTF | Peak RSS | Cold Seek p50 / p95 | Wasted Audio on Seek Stress |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **`15s`** | `58` | `1.285×` (`385.5s` decoded) | `0.643s` | `100.0%` (`0.000s`) | `0.0896` | `382.8 MB` | `0.916s / 1.251s` | `50.0%` (`105s / 210s`) |
| **`30s`** | `29` | `1.140×` (`342.0s` decoded) | `1.329s` | `100.0%` (`0.000s`) | `0.0749` | `395.6 MB` | `1.240s / 2.048s` | `62.5%` (`175s / 280s`) |
| **`60s` *(v3.3.0 default)*** | **`18`** | **`1.085×`** (`325.5s` decoded) | **`1.134s`** | **`100.0%` (`0.000s`)** | **`0.0677`** | **`401.0 MB`** | **`1.417s / 1.713s`** | `80.0%` (`420s / 525s`) |
| **`120s` *(prior default)*** | `16` | `1.075×` (`322.5s` decoded) | `1.548s` | `100.0%` (`0.000s`) | `0.0729` | `401.9 MB` | `1.329s / 1.805s` | **`88.0%`** (`770s / 875s`) |

*Overall process peak RSS across the full sweep was `402.6 MB`; warm-cache seeks resolved in `0.004–0.013 ms` (`0.012 ms` at `60s`).*

![Local Hardware Lookahead Horizon Sweep](benchmarks/assets/lookahead_deadlines.png)

The sweep surfaced two real trade-offs that directly changed production defaults:
- At **`15s`**, fixed `1.5s` boundary overlaps combined with the fixed sliver threshold caused **`58` small chunks and `1.285×` overlap amplification**, inflating pipeline RTF to `0.0896`.
- At **`120s`**, rapid episode scrubbing wasted **`88.0%`** (`770s` of `875s`) of speculatively transcribed audio while offering no deadline advantage over `60s`.

In `v3.3.0`, I lowered the default lookahead horizon from `120s` to **`60s`** (where pipeline RTF hit its minimum of `0.068`) and made the lookahead sliver guard proportional to the configured horizon.

---

### 2. Clause-Aware Subtitle Segmentation & Honest Timestamp Disclosure

Raw ASR utterances often span 25–40 Hanzi characters in a single block. [`asr-sidecar/asr_sidecar/segmenter.py`](../asr-sidecar/asr_sidecar/segmenter.py) splits decoded text along hard punctuation (`。？！?!…`), soft clause punctuation (`，；、,;`), conversational Mandarin clause pivots (`但是`, `因为`, `所以`, `如果`, `然后`, etc.), and learner character budgets (`4–11` target Hanzi, `14`-character hard cap, `>= 0.75s` minimum cue duration) before emitting `TimedCue` spans to the browser overlay.

Two implementation limits are disclosed explicitly rather than papered over:
- `SenseVoiceSmall` exposes per-token CTC timestamps directly, whereas the optional GPU `faster-whisper` backend ([`asr-sidecar/asr_sidecar/transcriber.py`](../asr-sidecar/asr_sidecar/transcriber.py)) emits word-level timestamps (`word_timestamps=True`) that are evenly subdivided across characters within each word (`(w_end - w_start) / len(chars)`).
- When an upstream decode omits token timestamps or returns mismatched lengths, `_synthetic_timed_tokens()` uniformly synthesizes character timings across the utterance duration so segmentation degrades gracefully rather than dropping the cue.

---

### 3. Designing for Cross-Runtime Failures & Localhost AppSec

Running a browser extension, a local Python HTTP/WebSocket daemon, and a Rust/Tauri tray app creates failure modes at every boundary. Three concrete receipts shaped the hardening work:

- **Watchdog self-seek escalation bug ([`tests/watchdog.test.ts`](../tests/watchdog.test.ts)):** The stall watchdog's Tier-1 recovery (`micro_seek`) nudged `video.currentTime` forward, which tricked the next 1-second tick into seeing a `currentTime` delta, clearing the stall counter, and looping Tier-1 forever instead of escalating to Tier-2 (`rekick_play`) and Tier-3 (`hard_reload`). Fixing the state machine to distinguish self-initiated seeks from genuine playback progress—and locking it behind deterministic unit and `fast-check` property tests—resolved the infinite loop.
- **TS/Python clip wire-contract drift ([`tests/contract.test.ts`](../tests/contract.test.ts)):** Early scene-clipping iterations drifted across runtimes (`thumbnail_data_url` vs `frame_data_url`, numeric vs string `episode`, and response field mismatches for `vault_count`, `clip_number`, and `anki_sent`). Enforcing strict Zod schemas on the TypeScript side, Pydantic `extra="forbid"` on the Python side, and golden cross-language contract tests eliminated silent wire breaks.
- **Cross-model adversarial AppSec audit (`gpt-6.2-sol` + `gpt-6.3-astra`):** An independent two-model security review identified real localhost and browser attack surfaces that were closed across `v3.2.0–v3.2.1`:
  - **DNS rebinding & CORS lockdown:** Validated HTTP `Host` headers and replaced wildcard CORS with strict extension, loopback, and Tauri origin allowlists.
  - **Loopback pairing & WS tickets:** Generated a local OS AppData pairing token (`auth.token`) enforced via `Authorization: Bearer` on state/mutation endpoints and exchanged for single-use WebSocket tickets (`buildTicketedWsUrl`) so arbitrary tabs cannot hijack the sidecar.
  - **Fail-closed media egress:** Blocked private/loopback/cloud-metadata SSRF targets (unless `--allow-local-media` is explicitly passed), sanitized `page_origin` and `ffmpeg -headers` against CRLF/NUL injection, enforced `-protocol_whitelist http,https,tcp,tls,crypto`, capped clip length to `<= 60s`, and verified JPEG/PNG/WebP magic bytes on uploaded frames.
  - **Browser input & tab isolation:** Added `event.isTrusted` guards on clip shortcuts and scoped WebSocket audio/caption routing per active tab (`LiveAsrBridge`) so concurrent tabs cannot cross-contaminate captions.

---

### 4. Catching & Repairing Our Own Evaluation Leakage

In `v3.1.0`, I originally reported `100.0%` accuracy and `"40% faster"` latency across a 65-case CJK NLP test suite. During the `v3.2.1` self-audit, inspecting the dictionary merge path and raw latency quantiles exposed two methodological flaws:

1. **Fallback dictionary leakage (`44/45` JA/KO overlap):** `JapaneseDictionary` and `KoreanDictionary` called `merged.update(fallback)` *after* loading `JMdict`/`KengDic`, allowing built-in fallback rows to overwrite real dictionary entries across `22/23` Japanese and `22/22` Korean test cases (`97.8%`).
2. **Misleading latency summary:** While overall `p99` dropped from `1.624 ms` to `0.973 ms` because a single Korean regex-stemmer outlier disappeared, overall median (`p50`) latency actually **increased `+275%`** (`0.1216 ms → 0.4558 ms`) because full morphological analyzers (`fugashi` / `kiwipiepy`) do real work per sentence.

I retracted both claims permanently, inverted merge precedence so downloaded dictionaries always win (`setdefault` only fills missing keys), reclassified the 65 cases as a deterministic regression suite ([`docs/benchmarks/NLP_REGRESSION.md`](benchmarks/NLP_REGRESSION.md)), and built a new **150-sentence (`50` ZH / `50` JA / `50` KO) 2×2 NLP factorial** ([`docs/benchmarks/results/nlp_ablation.json`](benchmarks/results/nlp_ablation.json)) with programmatic **`0` overlap** against all fallback tables (`asserted_zero_overlap: true`) and 20-pass calibrated timing (`3,000` lookups/cell, `10,000`-resample paired bootstrap CIs):

| Factorial Cell (`n = 150`, `0` Fallback Overlap) | Reading Match | Lemma Hit | Gloss Coverage | Calibrated p50 (95% CI) | Calibrated p99 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `legacy + fallback_only` | `56.7%` | `12.7%` | `0.0%` | `0.214 ms` `[0.208, 0.220]` | `2.844 ms` |
| `legacy + real_dict` (`disable_fallback=True`) | `82.0%` | `64.7%` | `64.7%` | `0.183 ms` `[0.179, 0.186]` | `1.536 ms` |
| `modern + fallback_only` | `66.0%` | `64.0%` | `0.0%` | `0.590 ms` `[0.559, 0.624]` | `1.608 ms` |
| **`modern + real_dict` (`disable_fallback=True`)** | **`96.7%`** | **`92.0%`** | **`91.3%`** | **`0.521 ms` `[0.508, 0.534]`** | **`1.400 ms`** |

![Uncontaminated 150-Sentence 2x2 NLP Factorial](benchmarks/assets/nlp_factorial.png)

Key findings from the uncontaminated factorial:
- **Clean causal attribution (`0.0% → 91.3%` overall gloss coverage):** `+64.7 pp` (`[+56.7, +72.0]`) comes from loading real downloaded dictionaries under legacy analysis, and an additional `+26.7 pp` (`[+18.7, +34.7]`) comes from upgrading to modern morphological analyzers (`fugashi` + `kiwipiepy`) on top of real dictionaries (`88.0%` ZH, `92.0%` JA, `94.0%` KO).
- **Greedy `JMdict` absorption failure:** Adding the `461,423`-entry `JMdict` to legacy `pykakasi` max-match *degraded* Japanese reading accuracy by **`-16.0 pp`** (`70.0% → 54.0%`, 95% CI `[-32.0, 0.0]`) because longest-match greedily absorbed target stems into longer entries; switching to `fugashi + unidic-lite` reversed this completely (`+44.0 pp` given real dict, `54.0% → 98.0%`).
- **Mandarin client vs. server agreement (`n = 50`):** Browser `pinyin-pro 3.29.5` and server `CC-CEDICT` max-match agreed exactly on **`86.0%` (`43/50`)** of targets (`90.0%` toneless); client `96.0%` vs. server `92.0%` ground-truth reading match (`+4.0 pp`, 95% CI `[-6.0, +14.0]`, not statistically significant). The `7` divergences broke down into `3` server compound-span overlaps (`摇滚乐队`, `民间传说`, `历史博物馆`), `2` tone-mark differences on identical syllables (`还是`, `一清二楚`), and `2` polyphone disagreements (`朝霞` where client won; `传承` where server won).
- **Complete 13-case failure taxonomy (`137/150` exact all-3 pass):** `6` Mandarin (`4` max-match compound-span overlaps, `2` lemma normalization misses), `4` Japanese (`3` lemma normalization misses, `1` segmentation/deinflection miss), and `3` Korean (`2` lemma normalization misses, `1` gloss keyword mismatch).

---

### 5. Testing Acoustic Assumptions With 11,880 Controlled ASR Runs (`$0.75` Modal Compute)

Clean read-speech leaderboards do not reflect drama dialogue under loud background music. Using strictly open-license corpora—**360 Google FLEURS `test` utterances** (`120` ZH, `120` JA, `120` KO; CC-BY-4.0) mixed with **8 instrumental (`vocals=N`) OpenSLR-17 MUSAN tracks** (CC-BY-4.0) at active-speech RMS SNRs (`Clean`, `+20`, `+10`, `+5`, `0`, `-5 dB`)—I ran **`11,880` paired ASR evaluations** across `99` Modal workers (`$0.75` total compute, `146,871s` audio processed, `0` failed decodes, `10,000`-resample utterance-paired bootstrap CIs; full protocol in [`benchmarks/README.md`](../benchmarks/README.md) and [`docs/RESEARCH_REPORT.md`](RESEARCH_REPORT.md)). Primary Mandarin CER applies OpenCC `t2s` normalization so Whisper Traditional Hanzi outputs are not miscounted as recognition errors (raw NFKC CER without `t2s` is stored alongside it).

![CJK Corpus CER Across Background Music SNRs](benchmarks/assets/cer_vs_snr.png)

Three empirical results directly shaped production architecture:

1. **CPU `SenseVoiceSmall-int8` beats GPU `Whisper large-v3-turbo` on Mandarin across all noisy SNRs:** On Mandarin (`zh`, reference boundaries, `audio_filter="none"`), 4-thread CPU `SenseVoiceSmall-int8` outperformed NVIDIA A10G `faster-whisper large-v3-turbo` (`int8_float16`) at every SNR tested—with statistically significant gains from `+10 dB` downward: **`-1.98 pp`** at `+10 dB` (`8.27%` vs `10.24%`, `p = 0.0002`), **`-2.83 pp`** at `+5 dB` (`10.03%` vs `12.86%`, `p < 0.0001`), **`-5.22 pp`** at `0 dB` (`14.94%` vs `20.15%`, `p < 0.0001`), and **`-8.48 pp`** at `-5 dB` (`27.68%` vs `36.16%`, `p = 0.0002`). Conversely, `Whisper large-v3-turbo` led on Japanese and Korean from Clean through `0 dB` (`-2.61` to `-4.76 pp`, `p < 0.0001`) before converging at `-5 dB`. This validated keeping CPU `SenseVoiceSmall-int8` as the zero-GPU Mandarin default while retaining optional GPU Whisper for JA/KO users.
2. **Honest negative result — FFmpeg `bandpass + dynaudnorm` does not improve noisy CJK ASR:** In `v3.1.0`, I added `--audio-filter speech` (`highpass=f=80,lowpass=f=7600,dynaudnorm=f=150:g=15:p=0.9`) assuming speech band-pass and dynamic normalization would help under drama music. Across `5,760` paired evaluations on `SenseVoiceSmall-int8`, `speech` yielded a **null pooled effect** at `+5 dB` (**`+0.03 pp`**, 95% CI `[-0.16, +0.23]`, `p = 0.794`) and **statistically significantly degraded Japanese** across noisy SNRs (`+0.35 pp` at `+10 dB`, `p = 0.036`; `+0.35 pp` at `+5 dB`, `p = 0.033`; `+0.47 pp` at `0 dB`, `p = 0.012`). `bandpass` alone also hurt pooled Clean speech (`+0.26 pp`, `p = 0.0034`). Default remains `audio_filter="none"`.
3. **Biggest surprise — production `4.0s` Silero VAD was the largest error source under music:** Running exact production `lookahead.py` Silero VAD (`threshold=0.45`, `max_speech_duration=4.0s`, dropping `<0.18s` segments) before `SenseVoiceSmall-int8` degraded pooled CJK CER by **`+3.70 pp`** on Clean (`7.76% → 11.47%`), **`+9.48 pp`** at `+5 dB` (`10.19% → 19.67%`, deletions `3.7% → 10.9%`), and **`+17.13 pp`** at `0 dB` (`14.10% → 31.23%`, deletions `4.8% → 20.8%`, `23/360` empty dropouts; Mandarin `+15.08 pp`, Korean `+22.51 pp`). The `4.0s` cap and `0.45` threshold were chopping active speech under music beds. That finding drove our `v3.3.0` Silero VAD softening (`threshold=0.30`, `max_speech_duration=12.0s`).

### `v2` Expansion: 9-Model SOTA Sweep, Closed-Loop VAD Recovery & Vocal Music Stress (`+10,800` Runs)

Following `v1`, I ran **`10,800` additional paired runs** (`2,880` CPU `$0.1139` + `7,920` GPU `$2.3461`; **`22,680` cumulative runs across 9 models, `$3.21` total compute, `0` failures**):
- **`Qwen3-ASR-1.7B` & `Parakeet-TDT-CTC-0.6B-JA`:** `Qwen3-ASR-1.7B` led Mandarin under heavy music (`17.17%` vs `36.16%` `Whisper large-v3-turbo` at `-5 dB`, **`-18.99 pp*`**) and Korean across all 6 SNRs (`4.89% → 14.98%`). `Parakeet-TDT-CTC-0.6B-JA` hit **`p50 RTF 0.0043` (`~230×` real time)** and `#1` JA at `0/-5 dB` (`7.28%` / `13.32%`). `Qwen3-ASR-0.6B` led sub-1B Mandarin under music (`-16.01 pp*` vs `turbo` at `-5 dB`), and `FireRedASR-AED-L` cut ZH `-5 dB` by `-14.79 pp*`. On CPU, `Paraformer-zh int8` ran `1.18×–1.56×` faster than `SenseVoiceSmall-int8` but lost across every SNR (`+2.91` to `+19.10 pp*`).
- **Causal streaming negative result (`Nemotron-3.5-Streaming-0.6B`):** Even after stripping `<zh-CN>`/`<ja-JP>`/`<ko-KR>` tags, causal streaming trailed non-streaming baselines by `+5.85` to `+17.30 pp*`, empirically validating speculative VOD lookahead over causal streaming.
- **Closed-loop VAD recovery (`V2-A`):** Re-testing `v3.3.0`'s relaxed Silero VAD (`12.0s` / `0.30`) recovered **`-1.51 pp*`** Clean, **`-5.16 pp*`** `+5 dB`, and **`-7.50 pp*`** `0 dB` (all `p < 0.0001`; dropouts `23 → 1`).
- **Vocal-music stress (`V2-C`, `MUSAN vocals=Y`):** Singing background vocals added **`+7.74 pp*`** pooled at `0 dB` (`+12.74 pp*` ZH at `0 dB`) and a **`+0.52 pp`** insertion-rate bump.

![9-Model SOTA CJK ASR Comparison](benchmarks/assets/v2_sota_model_comparison.png)

---

## R — Result: Verified Evidence & Honest Open Gaps

### Compact Verified Evidence Table

| Subsystem | Measurement | Verified Result | Primary Artifact |
| :--- | :--- | :--- | :--- |
| **Mandarin ASR under Music** | `SenseVoiceSmall-int8` (CPU 4T) vs `Whisper large-v3-turbo` (A10G) | `7.05%` Clean · `10.03%` (`-2.83 pp*`) at `+5 dB` · `14.94%` (`-5.22 pp*`) at `0 dB` · `27.68%` (`-8.48 pp*`) at `-5 dB` | [`asr_summary.json`](benchmarks/results/asr_summary.json) |
| **FFmpeg `speech` Filter Ablation** | Pooled CJK & JA Δ CER vs `none` (`5,760` paired evals) | Pooled `+5 dB`: `+0.03 pp` (`p = 0.794`, null); JA `+10/+5/0 dB`: `+0.35` to `+0.47 pp*` degradation | [`ASR_SCORECARD.md`](benchmarks/ASR_SCORECARD.md) |
| **Silero VAD `4.0s` Bottleneck** | Pooled CJK Δ CER vs reference boundaries (`1,080` runs) | `+3.70 pp*` Clean · `+9.48 pp*` at `+5 dB` · `+17.13 pp*` at `0 dB` (`23/360` empty) → softened in `v3.3.0` | [`RESEARCH_REPORT.md`](RESEARCH_REPORT.md) |
| **Local Lookahead Deadlines** | Ryzen 5 2600, `60s` horizon, `300s` playback + 7-jump seek stress | `100.0%` deadline hit rate (`0.000s` p95 lateness), `0.068` pipeline RTF, `402.6 MB` peak RSS, `1.417s` p50 cold seek | [`lookahead_results.json`](benchmarks/results/lookahead_results.json) |
| **Uncontaminated NLP Factorial** | `150` zero-overlap CJK sentences (`modern + real_dict`) | `91.3%` gloss coverage (`+64.7 pp` dict + `+26.7 pp` analyzer), `96.7%` reading, `0.521 ms` p50 / `1.400 ms` p99 | [`nlp_ablation.json`](benchmarks/results/nlp_ablation.json) |
| **Self-Contained Packaging** | Windows / macOS / Linux Tauri v2 companion (`v3.3.0`) | Bundled SHA-256-verified `uv 0.6.14` + prebuilt sidecar `.whl` + zero-`git` fallback + live 3-phase `<progress>` UI | [`desktop-app/README.md`](../desktop-app/README.md) |

*\*Statistically significant at `p < 0.05` under 10,000-resample utterance-paired bootstrap.*

### Honest Open Gaps

- **External learner study not yet executed:** The pre-registered 20-tester unassisted activation and 7-day retention protocol ([`docs/USER_STUDY_PROTOCOL.md`](USER_STUDY_PROTOCOL.md)) and 10-video cross-browser QA matrix ([`docs/COMPATIBILITY_SUITE.md`](COMPATIBILITY_SUITE.md)) are complete and ready to run, but external user data has not yet been collected. No external adoption, star, or retention metrics are claimed here.
- **Linear mixing vs. studio ducking (vocal music now quantified):** `v2` (`V2-C`) directly measured `8` vocal-music tracks (`MUSAN vocals=Y`, `+7.74 pp` pooled at `0 dB`), and `V2-A` verified the post-fix `12.0s` Silero VAD recovery (`-5.16 pp` at `+5 dB`, `-7.50 pp` at `0 dB`, `p < 0.0001`). Real dramas also include dynamic ducking, CJK-language OST vocals, overlapping dialogue, and room reverberation ([`docs/benchmarks/LIMITATIONS.md`](benchmarks/LIMITATIONS.md)).
- **Store review & OS signing:** Public Mozilla AMO / Chrome Web Store listing review and OS code-signing (Windows SmartScreen / macOS notarization) remain open distribution steps.

---

## Resume Bullets (Verified Today)

- **Built and maintained PinyinStream**, a local-first TypeScript (Firefox/Chrome MV3), Python (`sherpa-onnx`, WAL SQLite), and Rust/Tauri v2 speech-recognition and dictionary immersion pipeline for Mandarin video with zero cloud inference APIs and self-contained desktop installers bundling SHA-256-verified `uv 0.6.14` and prebuilt sidecar wheels.
- **Engineered speculative VOD lookahead and clause-aware CTC segmentation**, achieving `100.0%` caption deadline hit rate (`0.000s` p95 lateness, `0.068` pipeline RTF, `402.6 MB` peak RSS) at a `60s` horizon on an AMD Ryzen 5 2600 after benchmarking `15s–120s` horizons to eliminate `1.285×` sliver overlap amplification and `88.0%` scrub waste.
- **Executed an 11,880-run controlled CJK music-interference ASR benchmark on Modal (`$0.75` compute)** across 360 Google FLEURS utterances × 8 MUSAN instrumental tracks × 6 SNRs, demonstrating that 4-thread CPU `SenseVoiceSmall-int8` beats A10G `Whisper large-v3-turbo` on Mandarin (`-2.83 pp` at `+5 dB`, `-5.22 pp` at `0 dB`, `-8.48 pp` at `-5 dB`), disproving FFmpeg `bandpass+dynaudnorm` gains (`+0.03 pp`, `p = 0.794`), and isolating a `+17.13 pp` `0 dB` Silero VAD deletion bottleneck that drove production VAD softening.
- **Audited and repaired evaluation leakage and localhost security boundaries**, replacing a contaminated 65-case suite with a zero-overlap 150-sentence 2×2 CJK NLP factorial (`91.3%` gloss coverage at `0.521 ms` p50, exposing a `-16.0 pp` legacy `JMdict` greedy-absorption failure) and closing DNS rebinding, SSRF/CRLF media egress, and cross-tab WebSocket isolation issues via strict Zod/Pydantic wire contracts and loopback pairing tokens.

---

## AI-Assisted Development Disclosure

AI coding and writing assistants were used for implementation scaffolding, test generation, adversarial security/evaluation audits, and prose editing. All experimental design, data splits, statistical analyses, citations, and final claims were independently verified by the author against the committed JSON artifacts in [`docs/benchmarks/results/`](benchmarks/results/).
