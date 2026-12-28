# PinyinStream — Engineering Case Study, Immersion Loop & Product Roadmap

*Originally built in a focused ~3-hour rapid-iteration session (`v1.0` → `v1.4.1`) and expanded into a universal open-source immersion engine (`v2.0`).*

---

## Part 1: Engineering Case Study — Designing Local-First AI Software

PinyinStream began as a personal engineering experiment on a real-world HTML5 drama player testbed (Kisskh) where soft Chinese subtitles did not exist, playback stalled frequently, and off-the-shelf language extensions could not operate. Every major architectural breakthrough came from running the tool against real episodes, capturing forensic telemetry, and pivoting quickly when real-world evidence contradicted initial assumptions.

### Timeline & Key Architectural Pivots

| Phase | Starting Problem | What We Built / Discovered | Engineering Lesson |
| :--- | :--- | :--- | :--- |
| **1. Platform Boundaries** | When is a custom Firefox extension worth building vs. userscripts or generic add-ons? | Mapped Firefox MV3's real capabilities (`runtime.connect`, `nativeMessaging`, local loopback bridges) vs. hard sandbox limits. | Map platform security boundaries before writing code; work with the browser sandbox instead of fighting it. |
| **2. Real-World Testbed (`v1.0`)** | Initial testbed player had no Theater Mode, stalled frequently, and lacked reliable episode transitions. | Built a strict TypeScript + Zod extension isolating pure state machines (`watchdog`, `episodes`, `subtitles`) from DOM adapters, backed by automated unit tests. | Inspect real target DOM behavior instead of guessing selectors; isolate pure state machines from imperative DOM I/O. |
| **3. Forensic Telemetry (`v1.0.1`)** | Stall watchdog looped Tier 1 (`nudging buffer 1/3`) 4 times without escalating. | Our own `+0.35s` recovery seek changed `currentTime`, tricking the next tick into resetting the stall counter. Fixed via `recoveryBaselineTime`, locked in a regression test, and built a 1-click **Copy Debug Snapshot**. | Ship a 1-click forensic diagnostics snapshot early—it turns blind debugging into 10-second root-cause fixes. |
| **4. Tone-Colored Pinyin (`v1.1`)** | Needed Mandarin Pinyin aligned with Pleco/Anki study habits rather than plain monochrome text. | Integrated offline `pinyin-pro` with Pleco/Anki tone color-coding (**1 Red, 2 Amber, 3 Green, 4 Blue, 5 Grey**) alongside HLS buffer tuning and `preload="auto"`. | Personal learning tools compound when they mirror the visual encoding of your existing spaced-repetition stack. |
| **5. Subtitle Database Reality Check (`v1.2`)** | Target Mandarin shows frequently lacked native Chinese `<track>` files. | Built a multi-provider `.srt` fetcher with a **CJK Content Verification Gate** (catching English files mis-tagged as `zho`). Testing showed community `zh-CN` tracks were often double-translated (`ZH → EN → ZH`)—actively harmful for listening comprehension. | Never trust language metadata tags; verify content programmatically, and abandon corrupted data sources fast. |
| **6. Local Audio ASR Pivot (`v1.3`)** | Needed verbatim Mandarin matching the actors' actual spoken dialogue. | Built a strict Python (`uv`, Pyright strict, Pydantic v2, Ruff) local sidecar using Windows WASAPI loopback + Silero VAD + Alibaba `SenseVoiceSmall-int8`. Debug Snapshot surfaced Firefox MV3 permission & CSP quirks, solved cleanly via persistent `runtime.connect()` ports and explicit loopback CSP. | Local sidecars + WASAPI loopback bypass browser CORS/DRM limits cleanly at `$0/month` inference cost. |
| **7. `0ms` VOD Lookahead Pivot (`v1.4`)** | Live speaker-loopback ASR lagged `1.5–2.2s` behind speech and flickered as hypotheses updated. | Telemetry showed direct HTTP-range-accessible video streams. Flipped the physics of the pipeline to **VOD Lookahead**: `ffmpeg` range requests pull audio `120s` *ahead* of the playhead → Silero VAD + SenseVoice → cached future cues rendered at **`0.00s` lag** with zero flicker. | Rethink pipeline physics before micro-optimizing: VOD doesn't have to wait for speakers—lookahead beats faster live decoding. |
| **8. Cognitive-Load Chunking (`v1.4.1`)** | `4–5.5s` VAD segments produced overwhelming `25–35` character walls of text. | Leveraged `SenseVoiceSmall`'s per-character CTC timestamps (`tokens` + `timestamps`) to segment utterances into learner-optimal **`6–12` Hanzi single-clause cues** (`14` hard cap), merging tiny orphans and splitting long runs at Mandarin discourse pivots or acoustic pauses. | Ergonomics matter as much as raw WER—broadcast captioning rules directly protect learner working memory. |
| **9. Universal Immersion Engine (`v2.0`)** | Needed offline dictionary lookup, 1-key Anki mining, higher proper-noun accuracy, zero-friction startup, and support for mainstream video platforms. | Shipped offline **CC-CEDICT hover-to-define**, **`S`-key Scene Clipper + AnkiConnect** (moving sidecar to `:8766` to avoid `:8765` collision), **`E`-key English blur/peek**, **Word Karaoke spotlight**, **CUDA `faster-whisper` + Glossary**, **Streaming Zipformer fallback**, **`nativeMessaging` auto-launch**, and **Universal Site Adapters** (YouTube, Bilibili, Viki, iQIYI, Plex, local videos, custom sites) with zero `<all_urls>`. | Decoupling site adapters from the core lookahead + linguistic engine turns a single-site prototype into a durable universal tool. |

### Why This Engineering Loop Worked

1. **Tight Empirical Feedback Loops:** Every architectural leap came from watching real episodes and eliminating exact learner friction (looping stall recovery, double-translated captions, `2s` audio lag, paragraph walls, port collision with Anki).
2. **Observability as a First-Class Feature:** The 1-click **Debug Snapshot** repeatedly turned opaque browser/media issues into immediate root-cause fixes.
3. **Functional Core / Imperative Shell + Strict Contracts:** Keeping `watchdog.ts`, `subtitles.ts`, `caption-pipeline.ts`, `lookahead.py` planners, and `segmenter.py` pure, strictly typed, and unit-tested enabled rapid multi-version iteration without regressions.

---

## Part 2: The Language-Immersion Loop

PinyinStream is designed to turn daily video watching into a sustainable, low-friction acquisition flywheel rather than passive entertainment.

### The 1-Hotkey "Mine This Moment" Workflow

Because the local sidecar already holds `(video_url, start_sec, end_sec, text)` and `ffmpeg`, while Firefox holds the rendered video frame and soft English subtitle track:

1. **Press `S` (Scene Clip) mid-playback without breaking flow:**
   - Captures the exact single-clause Hanzi cue (`6–12` characters), tone-colored Pinyin, matching English subtitle line, show/episode/timestamp metadata, and current video frame.
   - Sidecar slices the exact **`1.5–3.0s` native actor audio clip (`.mp3`)** via `ffmpeg` from `[start_sec - 0.15 .. end_sec + 0.15]`.
2. **Protect Your Daily Anki Budget (`i+1` Focus):**
   - Hover any unknown word first (`CC-CEDICT` auto-pauses the player) to check whether a line is genuinely **`i+1`** (one unknown high-frequency word in an otherwise comprehensible sentence).
   - Export only high-signal `i+1` lines straight to **AnkiConnect (`:8765`)**:
     - *Front:* Native actor audio + Hanzi (Pinyin hidden) + scene frame.
     - *Back:* Tone-colored Pinyin + English + target word gloss + source timestamp.
   - Emotional scene context and native prosody make tone pairs and phrasing stick dramatically better than isolated textbook flashcards.
3. **Progressive Scaffolding Modes (Months 1 → 6):**
   - *Months 1–2:* `Pinyin + Hanzi` (or `Pinyin Only`) with English visible and Word Karaoke spotlight on to lock tone contours to spoken rhythm.
   - *Months 3–4:* `Hanzi Only` with English blurred by default (`E` key to peek or hover) + `R` single-clause replay + hover-to-define for quick comprehension checks.
   - *Months 5–6:* Active `S`-key sentence mining of earned `i+1` scenes directly into FSRS Anki decks.

---

## Part 3: Product Roadmap

### Core Differentiator

PinyinStream fills the exact gap left by existing immersion tools (which depend on platform-provided soft subtitles or paid cloud APIs):

- Works on **any HTML5 `<video>`**, even with **zero soft Chinese subtitles**.
- **`$0` marginal inference cost** (100% local CPU/GPU execution).
- **`0ms` VOD lookahead sync** with learner-calibrated `6–12` Hanzi single-clause chunking.
- **Privacy-first architecture** (strict loopback, zero telemetry, zero `<all_urls>`).

### Roadmap Status

#### Tier 1 — High-Leverage Learner Immersion *(Implemented in v2.0)*
- [x] **Offline CC-CEDICT Hover-to-Define:** Auto-pause on hover with instant Pinyin, tone, definitions, and HSK badge.
- [x] **`S`-Key Scene Clipper + AnkiConnect (`:8765`):** Exact `ffmpeg` actor audio slice + video frame + Hanzi/Pinyin/English export.
- [x] **`E`-Key English Blur/Peek:** Active listening toggle that hides English captions until hovered or tapped.
- [x] **CUDA `faster-whisper` + Custom Character Glossary:** Optional GPU backend (e.g., GTX 1660) with per-show character prompts to eliminate proper-noun mishearings (~93% → ~97%+ accuracy).
- [x] **Word-Level Karaoke Spotlight:** Optional per-syllable sync highlighting driven by CTC timestamps.

#### Tier 2 — Daily-Driver Polish & Universal Platform Support *(Implemented in v2.0)*
- [x] **Zero-Friction Startup (`nativeMessaging` + `.xpi` Packaging):** `install-native-host.ps1` auto-launches/stops the sidecar with Firefox, paired with `npm run package` for AMO Unlisted signed `.xpi` distribution.
- [x] **Universal Site Adapters:** Decoupled from the original testbed into modular adapters for **YouTube, Bilibili, Viki, iQIYI, Plex, local HTML5 videos, and custom sites** with zero `<all_urls>`.
- [x] **Streaming Zipformer Fallback (`~250ms` Live Mode):** True streaming transducer fallback over WASAPI loopback for live streams and DRM platforms where direct VOD audio slicing is unavailable.
- [x] **Port Separation (`:8766` Sidecar / `:8765` AnkiConnect):** Clean localhost port split preventing collisions with Anki.

#### Tier 3 — Public Launch & Multi-Language Expansion *(Next)*
- [ ] **Zero-Setup Native Desktop Companion (Rust Tray App):** Replace PowerShell + `uv` setup with a single signed desktop installer bundling ONNX Runtime, `ffmpeg`, and guided one-click model downloads for non-technical learners on Windows, macOS, and Linux.
- [ ] **Multi-Language Immersion Packs:** Leverage `SenseVoiceSmall`'s built-in multilingual weights to add first-class support for:
  - **Japanese (`ja`)** with furigana ruby annotations + offline JMdict hover dictionary.
  - **Korean (`ko`)** with morphological tokenization + offline Korean-English dictionary.
  - **Cantonese (`yue`)** with tone-colored Jyutping + CC-Canto definitions.
  - **English (`en`)** for ESL learners.
- [ ] **Cross-Browser Packaging (Chromium / Edge MV3):** Share the `src/core/` functional core across Firefox and Chromium builds while preserving strict local-only permissions.
- [ ] **Automated `i+1` Vocabulary Filter & Morning Shadowing Pack Builder:** Cross-reference known Anki vocabulary locally to highlight `i+1` lines in real time and concatenate recent starred clips into a 2-minute spaced-pause shadowing MP3 loop.
