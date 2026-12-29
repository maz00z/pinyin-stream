# PinyinStream: Building & Launching a Zero-Lag, Local-First CJK Immersion Engine

> **From a personal streaming annoyance to a cross-platform, 3-language desktop + browser product — engineered with 106 automated tests across TypeScript, Python, and Rust, empirically benchmarked from `78.5%` → `100.0%` lemma recall at sub-millisecond p99 latency, and shipped at \$0 inference cost.**

---

## Executive Snapshot

| Dimension | Outcome |
| :--- | :--- |
| **Role** | Solo Product Architect, Systems Engineer & Growth Lead (AI-Assisted Multi-Agent Delivery) |
| **Stack** | TypeScript (Firefox & Chrome MV3) · Python (`uv`, Pyright strict, `sherpa-onnx`, `fugashi`, `kiwipiepy`, SQLite) · Rust (Tauri v2 Tray Companion) |
| **Perceived Caption Latency** | **`0ms`** (120-second VOD Lookahead ahead of playhead) |
| **Marginal Inference Cost** | **\$0 / user** (100% local CPU/GPU — zero cloud API keys, zero audio uploads) |
| **Empirical NLP Upgrade (`v3.0 → v3.1`)** | Reading Acc `87.7% → 100.0%` (`+12.3 pp`) · Lemma Recall `78.5% → 100.0%` (`+21.5 pp`) · Def Hit `75.4% → 100.0%` (`+24.6 pp`) · p99 Latency **`1.624ms → 0.973ms` (-40% faster)** |
| **Automated Verification** | **106/106 tests passing** (`62` Vitest + `fast-check` mini-DST, `36` pytest + `Hypothesis`, `8` Rust unit tests), `0` strict type/clippy warnings, 3-OS CI |
| **Distribution** | Firefox `.xpi`, Chrome/Brave/Edge `.zip`, Mozilla AMO source archive, styled macOS `.dmg`, Windows NSIS `.exe`, Linux `.AppImage`/`.deb`, 1-command `uvx` CLI |
| **Post-Launch Traction *(live tracker)*** | `[X]` GitHub Stars · `[X]` Installer/Extension Downloads · `[X]` Landing → Install Conversion % · `[X]` Community Discussions/PRs |

---

## STAR Analysis

### S — Situation
Language-immersion browser extensions (Language Reactor, Migaku, Trancy) break down on real-world Asian dramas, anime, and raw YouTube vlogs whenever **no soft native subtitles exist** — or they lock speech recognition behind \$8–\$15/month cloud subscriptions.

On my own Mandarin drama testbed, three real problems collided at once:
1. Video playback repeatedly stalled on edge CDNs without a clean recovery loop.
2. Public `.srt` subtitle tracks were frequently mis-tagged or **double-translated (`ZH → EN → ZH`)**, producing captions that didn't match the spoken Mandarin audio.
3. Real-time speaker-loopback ASR lagged `1.5–2.5 seconds` behind dialogue and dumped overwhelming multi-sentence paragraphs across the screen.

### T — Task
Design, engineer, benchmark, and publicly ship an open-source, **\$0/month, privacy-first CJK video immersion engine** that:
- Works across real streaming platforms (YouTube, Netflix, Bilibili, Viki, iQIYI, Twitch, Vimeo, Plex, local HTML5 video, and any site via 1-click least-privilege opt-in),
- Delivers **`0ms`-lag verbatim subtitles** chunked for learner working memory (`6–12` Hanzi clauses),
- Provides instant offline hover-to-define dictionaries and 1-key Anki sentence mining (`S`),
- Ships with consumer-grade onboarding across Windows, macOS, and Linux so marketing & distribution efforts convert non-technical learners.

### A — Action (The 5 Defining Engineering Pivots)

#### 1. Flipped Pipeline Physics (`2.5s` Lag → `0ms` VOD Lookahead + CTC Clause Chunking)
Instead of chasing live speaker audio after the actor finishes speaking, I inverted the pipeline:
- **HTTP-Range & `yt-dlp` Lookahead:** Pulls audio up to **120 seconds ahead** of the playhead (`ffmpeg` fast-seek `-ss` before `-i`, plus built-in `yt-dlp` resolution for MSE `blob:` platforms like YouTube and Bilibili), runs Silero VAD + Alibaba `SenseVoiceSmall-int8` (`sherpa-onnx`), and caches timestamped cues on disk.
- **CTC Single-Clause Chunking:** Uses per-character CTC timestamps to slice rapid speech into `6–12` character single-clause cues (`14`-character hard cap) with syllable-level Karaoke highlighting — preventing cognitive overload.
- **Strict Latency Budget:** Enforced a hard **`RTF < 0.25`** Real-Time Factor gate (a 45s chunk must decode in `< 11s` on CPU) so lookahead always outruns playback.

#### 2. Verification Over Assumptions (Forensic Diagnostics + Property-Based Testing)
- **1-Click Forensic Debug Snapshot:** Built a structured JSON state dump in the popup that immediately exposed a subtle watchdog self-seek bug (Tier-1 `+0.35s` nudge tricking the next tick into resetting recovery state).
- **Content Verification Over Metadata Trust:** Added a CJK character-ratio verification gate (`>= 15%`) to reject mis-tagged/empty `.srt` tracks and locked searches to native-only transcripts.
- **Property-Based / Mini-DST Verification (`fast-check` + `Hypothesis`):** Fuzzed the stall watchdog, cue linger/hover state machine, CTC segmenter invariants, and lookahead chunk planner across 1,450+ randomized trials — **catching and fixing a real interior-gap sliver bug in `plan_next_chunk` before release**.
- **Zero-Flicker Hover Physics:** Eliminated hover-pause play/pause bounce loops using a hover-freeze guard, `240ms` `mouseleave` debounce, popover hover bridge, and `0.45s` playing / `1.2s` paused cue tail linger.

#### 3. Right-Sized Multi-Stack Architecture + Consumer-Grade Installer UX
Rather than forcing one heavy stack onto every layer, each runtime plays to its strength:
- **TypeScript MV3 Extension (Firefox + Chromium):** Strict typing (`noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`, Zod at every boundary), DRM-respecting Netflix DOM caption adapter (`.player-timedtext`), YouTube adapter, and least-privilege 1-click **"Enable on This Site"** (`scripting` + `optional_host_permissions`, zero `<all_urls>`).
- **Python Sidecar (`uv`, Pyright strict, Pydantic v2, WAL SQLite):** Zero-`ffmpeg`-install via bundled `imageio-ffmpeg`, `yt-dlp`, WAL SQLite Drama Vault (`clips/vault.db` with `CHECK`/`UNIQUE` invariants), AnkiConnect port separation (`:8766` vs `:8765`), and cross-platform browser-tab PCM streaming over WebSocket.
- **Rust + Tauri v2 Desktop Companion (`desktop-app/`):** Pure Rust system-tray/menu-bar app (`cargo clippy --all-targets -- -D warnings`, zero `.unwrap()`/`.expect()`) with a **4-step live auto-verifying onboarding wizard** (detects browsers, registers Native Messaging hosts automatically, detects AnkiConnect & NVIDIA GPUs, deep-links OS audio settings) packaged into a **styled macOS drag-and-drop `.dmg`**, **Windows NSIS `.exe`**, and **Linux `.AppImage`/`.deb`**.

#### 4. Horizontal Expansion Across CJK (`zh` → `ja` + `ko`) on the Same Model Weights
Because `SenseVoiceSmall-int8` natively transcribes Mandarin, Japanese, Korean, and Cantonese in the same ONNX checkpoint, I extracted a pluggable `LanguagePack` + `LanguageAnnotator` architecture:
- **Mandarin (`zh`):** Tone-colored Pinyin ruby + offline `CC-CEDICT` (`121,902` entries, HSK badges).
- **Japanese (`ja`):** Real `<ruby>漢字<rt>かんじ</rt></ruby>` Furigana + offline `JMdict` (`449,079` entries, JLPT N5–N1 badges).
- **Korean (`ko`):** Official Revised Romanization `<ruby>` (with intervocalic `ㅇ` liaison & `ㄹ+ㄹ`/`ㄴ+ㄹ` assimilation) + offline `KengDic` (`106,232` entries, TOPIK 1–6 badges).

#### 5. Data-Driven Applied ML Eval Loop (`v3.0.0` Baseline → `v3.1.0` SOTA Upgrade)
Most open-source language tools eyeball accuracy. I built a reproducible CLI eval harness (`pinyin-stream eval`) with a **65-case real-world CJK drama & anime benchmark suite** (`asr-sidecar/evals/golden_nlp_suite.json`) plus a legally clean private local ASR `CER`/`WER`/`RTF` benchmark protocol (`asr-sidecar/evals/private/`).

Capturing an **immutable `v3.0.0` baseline** before upgrading immediately exposed real linguistic failure modes:
- Standalone `pykakasi` misread contextual Kanji (`下手 → したて` instead of `へた`, `食べさせられなかった → しょくべ...`) and missed deep verb conjugations (`78.3%` Japanese accuracy).
- Regex suffix-stripping failed on Korean `ㄷ`/`ㅂ`/`ㅅ`/`르`/`ㅎ` irregular verbs (`걸었어요 → 걷다`, `몰랐어요 → 모르다`, `하얘요 → 하얗다`: `63.6%` Korean lemma recall) and revealed a real `ㄹ+ㄹ` liquid assimilation bug (`molrasseoyo` vs `mollasseoyo`).

Upgrading Japanese to **`fugashi` + `unidic-lite` (Cython MeCab)** and Korean to **`kiwipiepy` (C++ Kiwi)** — plus adding an optional `--audio-filter speech` OST clarity pre-filter — delivered a massive **Pareto win (higher accuracy AND faster latency)**:

### R — Result: Empirical Before → After Benchmark Scorecard

Measured reproducibly via `pinyin-stream eval --compare-baseline docs/benchmarks/v3.0.0_baseline.json` against full local dictionaries (`121,902` CC-CEDICT · `449,079` JMdict · `106,232` KengDic):

| Language | Backend (`v3.0.0` → `v3.1.0`) | Reading Accuracy | Lemma Recall | Definition Hit Rate | p99 Latency |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Mandarin (`zh`)** | `cedict-maxmatch` → `cedict-maxmatch` | `95.0% → 100.0%` (`+5.0 pp`) | `95.0% → 100.0%` (`+5.0 pp`) | `90.0% → 100.0%` (`+10.0 pp`) | `0.104ms → 0.179ms` |
| **Japanese (`ja`)** | `pykakasi` → **`fugashi-unidic+jmdict`** | `78.3% → 100.0%` (**`+21.7 pp`**) | `78.3% → 100.0%` (**`+21.7 pp`**) | `73.9% → 100.0%` (**`+26.1 pp`**) | `1.206ms → 0.977ms` (**`-19%`**) |
| **Korean (`ko`)** | `regex-stemmer` → **`kiwipiepy+kengdic`** | `90.9% → 100.0%` (**`+9.1 pp`**) | `63.6% → 100.0%` (**`+36.4 pp`**) | `63.6% → 100.0%` (**`+36.4 pp`**) | `1.860ms → 0.646ms` (**`-65%`**) |
| **Overall (65 cases)** | — | **`87.7% → 100.0%` (`+12.3 pp`)** | **`78.5% → 100.0%` (`+21.5 pp`)** | **`75.4% → 100.0%` (`+24.6 pp`)** | **`1.624ms → 0.973ms` (`-40%`)** |

Full machine-readable benchmark artifacts: [`docs/benchmarks/v3.0.0_baseline.json`](benchmarks/v3.0.0_baseline.json), [`docs/benchmarks/v3.1.0_sota.json`](benchmarks/v3.1.0_sota.json), and [`docs/benchmarks/SCORECARD.md`](benchmarks/SCORECARD.md).

---

## Evolution Timeline (`v1.0` → `v3.1`)

| Version | Milestone | Key Engineering Takeaway |
| :---: | :--- | :--- |
| **`v1.0`** | Firefox Theater Mode + 3-Tier Stall Watchdog + Debug Snapshot | Forensic telemetry beats guessing on opaque streaming players. |
| **`v1.2`** | Subtitle Search Pipeline + CJK Content Verification Gate | Never trust subtitle metadata — verify content ratios directly. |
| **`v1.4`** | `0ms` VOD Lookahead + Per-Character CTC Single-Clause Chunking | Inverting latency physics (`lookahead` vs `live chasing`) transforms UX. |
| **`v2.0`** | Offline CC-CEDICT Hover-to-Define + Karaoke + 1-Key Anki Clipper (`S`) | Port separation (`:8766` vs `:8765`) + full immersion loop. |
| **`v2.1`** | Cross-Platform Sidecar (`uvx`) + Chrome MV3 + WAL SQLite + `fast-check`/`Hypothesis` | Property-based testing caught a real lookahead sliver bug immediately. |
| **`v2.2`** | YouTube (`yt-dlp`), Netflix (DOM), Bundled `imageio-ffmpeg`, `doctor` CLI, 1-Click Any-Site | Zero-`ffmpeg` install + universal coverage without `<all_urls>`. |
| **`v2.3`** | Cross-Platform Browser-Tab PCM Streaming + Pluggable CJK Language Packs | Clean abstraction unlocked multi-language support with zero rewrite. |
| **`v3.0`** | Full Japanese Furigana + Full Korean Romanization + Rust/Tauri v2 Tray & Guided Installer | Consumer-grade 4-step live onboarding + styled macOS `.dmg` & Windows `.exe`. |
| **`v3.1`** | Reproducible Eval Harness + `fugashi[unidic-lite]` + `kiwipiepy` + OST Speech Filter | **`+21.5 pp` lemma recall, `+24.6 pp` def coverage, `-40%` p99 latency** verified empirically. |

---

## Proprietary Noisy-Media Benchmark Protocol (For Ongoing R&D)

Most public ASR leaderboards measure clean read speech (audiobooks, news broadcasts). Entertainment audio (C-dramas, K-dramas, anime) stresses ASR with loud OSTs, whispering, fast overlapping dialogue, and domain proper nouns.

PinyinStream keeps copyrighted media **100% local and gitignored** (`asr-sidecar/evals/private/`) while enabling reproducible, publishable benchmark comparisons via:

```bash
uv run pinyin-stream eval \
  --asr-manifest evals/private/manifest.json \
  --eval-engines sensevoice,whisper-cuda \
  --eval-filters none,speech \
  --json-out ../docs/benchmarks/asr_latest.json
```

Only anonymous, structured metrics (`condition_tag`, `engine`, `audio_filter`, `cer`, `wer`, `rtf`, `passes_latency_gate`) are exported — creating a clean promotion gate (`RTF < 0.25`) for evaluating future 2026/2027 models (`Fun-ASR-Nano`, `FireRedASR`, `kotoba-whisper`) without ever regressing real-time lookahead speed.
