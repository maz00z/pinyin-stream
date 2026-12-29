# PinyinStream Product Roadmap: Path A → Path C

This document codifies the product and evidence plan for **PinyinStream**:
- **Phase 1 — Path A (Active Priority):** Zero-Friction Extension-Only Wedge, Security/Reliability Hardening & Store Distribution.
- **Phase 2 — Path B (Next Milestone — `v3.3.0`):** Held-Out Empirical Evidence (FLEURS + OST-SNR ASR Benchmarks & 2×2 Held-Out NLP Ablations).
- **Phase 3 — Path C (Selective Expansion):** Mandarin Core + Experimental Japanese & Korean Packs (Cantonese explicitly cut from active scope).

---

## Release Status Summary

| Release | Status | Scope |
| :--- | :---: | :--- |
| **`v3.0.0` – `v3.1.0`** | Shipped | Multi-language CJK foundation (`fugashi`, `kiwipiepy`, `JMdict`, `KengDic`), Rust/Tauri v2 desktop companion, initial 65-case NLP regression suite |
| **`v3.2.0`** | Shipped | P0/P1 AppSec lockdown (origin allowlist, LAN Bearer auth, SSRF/CRLF guards, zero-CVE `zod` v4), universal custom player support (`allFrames`, sticky per-origin opt-in, open Shadow DOM), wire-contract parity, fixed desktop release uploads |
| **`v3.2.1`** | Shipped | Sol & Astra audit remediation: dictionary de-contamination (real dicts always beat fallbacks), JMdict `<re_restr>`/`<stagk>`/`<stagr>`/`<pos>` parsing, Korean NFC + nasalization/palatalization/aspiration, publication-grade eval harness (`corpus_cer`, `inference_rtf` vs `pipeline_rtf`, `wer=None` for ZH/JA, decode-failure gating, paired bootstrap 95% CIs, provenance hashing), `autoSearchCaptions=false` privacy alignment, honest docs |
| **`v3.3.0`** | **Shipped (Evidence & Distribution Release)** | 11,880-run held-out CJK OST-ASR benchmark (`$0.75` Modal), Ryzen 5 2600 lookahead deadline sweep, 150-sentence 0%-overlap 2×2 NLP factorial, closed-loop Silero VAD & 60s lookahead tuning, self-contained bundled-`uv` Tauri installers, draggable/fullscreen vertical subtitle positioning, Typst Research Brief PDF, HF dataset card & repeatable 10-video/20-tester validation protocols |
| **`v4.0`** | **Planned Future Track (Collaborative)** | Arabic (`ar`) MSA-first pack (RTL/Bidi rendering, unsplit cursive ligatures, contextual *tashkeel*/transliteration, root/clitic morphology + open lexicon, `faster-whisper` ASR + 4-language `ar_eg` OST-SNR benchmark) — built with real Arabic-learning testers |

---

## Path A: Zero-Friction Distribution & Universal Compatibility

### Objective
Convert Mandarin learners into active users in **under 90 seconds** via an **Extension-Only (Zero Install)** wedge on captioned YouTube & Netflix videos, with the local ASR companion positioned cleanly as an optional upgrade for uncaptioned VODs and Anki scene clipping.

### Path A Checklist

#### A1. Streaming Compatibility & Universal Player Support
- [x] **Extension-Only Native Caption Upgrade (YouTube & Netflix):** Instant in-browser tone-colored Pinyin ruby, hover-to-pause, English blur/peek (`E`), and clause replay (`R`) with zero Python/model install and zero DRM bypass.
- [x] **Direct HTTP VOD Lookahead:** `ffmpeg` HTTP range speculative pre-transcription on compatible `.mp4` / `.m3u8` streams (Plex, Jellyfin, local HTML5 video, Kisskh via opt-in).
- [x] **`yt-dlp` VOD Lookahead:** Automatic watch-URL audio extraction and disk-cached speculative pre-transcription for uncaptioned YouTube, Bilibili, Vimeo, and Twitch VODs.
- [x] **Universal Custom Player Hardening (`v3.2.0`):** `allFrames: true` iframe support, sticky per-origin opt-in via `scripting.registerContentScripts` (no `<all_urls>`), open Shadow DOM `<video>` traversal, and custom caption container support (Video.js, JW Player, Plyr, Artplayer, Shaka, DPlayer).
- [x] **Honest Platform Compatibility Matrix:** Documented in `README.md` without `"0ms"` or `"works on every site"` overclaims.

#### A2. Security, Privacy & Sidecar Ergonomics
- [x] **Localhost Origin Lockdown & LAN Bearer Auth (`v3.2.0`):** Strict origin allowlist across HTTP & WebSocket, mandatory 256-bit Bearer token on non-loopback binds, SSRF/CRLF/protocol-whitelist guards.
- [x] **Zero-`ffmpeg`-Install Sidecar & `pinyin-stream doctor`:** Bundled `imageio-ffmpeg` fallback + 1-command `uvx` launch + native Rust/Tauri v2 desktop tray companion (`desktop-app/`).
- [x] **Opt-In Subtitle Catalog Privacy (`v3.2.1`):** `autoSearchCaptions` defaults to `false` across code, README, and store disclosures.
- [ ] **Store Listings (`v3.3.0` — Human Maintainer Sign-Off):**
  - Publish signed Firefox Add-on on **Mozilla Add-ons (AMO)** (`release/pinyin-stream-firefox.xpi` + `release/pinyin-stream-source.zip` + `docs/STORE_LISTING.md`).
  - Publish on **Chrome Web Store** (`release/pinyin-stream-chrome.zip` + `docs/STORE_LISTING.md`).
- [ ] **Extension-Only Onboarding Wedge (`v3.3.0`):** Streamline first-run extension UX so captioned YouTube/Netflix users get immediate value before ever seeing sidecar setup prompts.
- [ ] **Landing Page & Demo Video Redesign (Pinned for Later):** Refresh `docs/index.html` and demo video assets separately once `v3.3.0` benchmarks land.

#### A3. Distribution & Trust Hygiene
- [x] 3-OS GitHub Actions CI (`ubuntu-latest`, `macos-latest`, `windows-latest`).
- [x] Copyright-free launch demo assets (`docs/assets/demo.gif`, release `.mp4`).
- [x] Issue Templates, `SECURITY.md`, `CHANGELOG.md`, and clean AMO source bundle (`npm run package:source`).

---

## Path B (`v3.3.0`): Evidence & Empirical Benchmarking

> Core deliverable for `v3.3.0` before any broad marketing push.

1. [ ] **Held-Out CJK OST-ASR Benchmark:**
   - Evaluate `SenseVoiceSmall-int8` vs. `faster-whisper` (`small`, `large-v3-turbo`) on public held-out Mandarin, Japanese, and Korean speech (Google FLEURS) mixed with controlled synthetic background music SNRs (`clean`, `+10 dB`, `+5 dB`, `0 dB`).
   - Run the 4-way `ffmpeg` audio filter ablation (`none`, `bandpass`, `dynaudnorm`, `speech`) and report corpus CER, macro CER, Sub/Del/Ins breakdown, spaced Korean WER, `inference_rtf`, `pipeline_rtf`, and 10,000-resample paired bootstrap 95% CIs.
2. [ ] **Lookahead Deadline Hit-Rate & Buffering Latency Benchmark:**
   - Measure actual startup time-to-first-cue, seek re-buffer latency, and percentage of playhead cues delivered on time across CPU-only and CUDA hardware.
3. [ ] **Held-Out 2×2 NLP Factorial Ablation:**
   - Expand beyond the 65-case regression suite to a larger held-out CJK sentence sample (zero overlap with fallback rows) to measure unbiased reading match, lemma hit, and gloss coverage with `disable_fallback=True`.

---

## Path C: Focused Language Pack Scope

| Language | Status | Reading / Pronunciation Layer | Offline Dictionary | Notes |
| :--- | :---: | :--- | :--- | :--- |
| **Mandarin (`zh`)** | **Primary (Production)** | `pinyin-pro` (in-browser) + `CC-CEDICT` | `CC-CEDICT` (`121k` entries + HSK) | Works extension-only on captioned YouTube/Netflix + full sidecar ASR/clipping |
| **Japanese (`ja`)** | **Experimental Pack** | `fugashi` (MeCab) + `unidic-lite` Furigana `<ruby>` | `JMdict` (`461k` entries w/ `<re_restr>`/`<stagk>`/`<stagr>`/`<pos>` + JLPT) | Requires local sidecar for dictionary/Furigana and ASR |
| **Korean (`ko`)** | **Experimental Pack** | `kiwipiepy` + NFC Revised Romanization (liaison, assimilation, nasalization, palatalization, aspiration) | `KengDic` (`106k` entries + TOPIK) | Requires local sidecar for lemmatization/glosses and ASR |
| **Arabic (`ar` — MSA)** | **Planned (`v4.0`)** | RTL/Bidi caption layer + contextual *tashkeel* / transliteration (TBD) | Open Arabic–English lexicon + root/clitic analyzer (TBD) | Scoped to Modern Standard Arabic first; requires `faster-whisper` (`SenseVoiceSmall` lacks Arabic) |
| **Cantonese (`yue`)** | **Explicitly Cut** | — | — | **Cut from active roadmap** (no Jyutping / `CC-Canto` pack planned). `SenseVoiceSmall` retains raw `yue` ASR support as an unsupported toggle, but active engineering stays focused on Mandarin core + Experimental JA/KO. |

---

## Path D: `v4.0` Arabic (MSA) & Comprehensible Input (Future Parking Lot)

> Deferred until `v3.3.0` held-out benchmarks and AMO/CWS store listings ship.

### D1. `v4.0` Arabic (`ar`) — MSA-First Collaborative Track
*Motivation: Strong learner demand with real Arabic-learning friends available for authentic viewing-list testing and dialect feedback.*
1. [ ] **Extension-Only MSA MVP (`dir="rtl"` + Bidi-Safe UI):** Add `direction: "ltr" | "rtl"` to `LanguageInfo` (`src/core/languages/types.ts`), isolate Latin transliteration/glosses inside `<bdi>`/`dir="ltr"`, keep whole Arabic words unsplit so cursive ligatures never break, and ship word-level hover lookup on captioned Arabic YouTube/news first.
2. [ ] **Morphology, Clitics & Optional *Tashkeel* Spike:** Integrate root/lemma/clitic stripping (e.g., `وبكتابه` → `و + ب + كتاب + ه`) + optional contextual diacritization (*tashkeel*) / Latin transliteration, backed by an open Arabic–English lexicon and validated on real learner-sourced sentences (explicitly noting MSA vs. dialect limits).
3. [ ] **`faster-whisper` Routing & 4-Language Benchmark:** Route `ar` to `faster-whisper` (since `SenseVoiceSmall` only covers `zh/ja/ko/yue/en`), switch cue chunking in `languages.py` from CJK char caps to word-count caps, and optionally add `google/fleurs` (`ar_eg`) into the music-interference SNR benchmark harness.

### D2. Comprehensible Input
1. [ ] **Personal Known-Word Graph + Fading Scaffolding:** Local SQLite mastery state (`unknown` → `learning` → `known`) synced from Anki to fade Pinyin/Furigana on already-known words.
2. [ ] **True `i+1` Sentence Scorer & Auto-Mining:** Flag lookahead lines with 1 unknown target word and queue clips to `clips/vault.db`.
3. [ ] **Adaptive Playback Physics:** Optional blind-first reveal and cue-locked `R` replay with pre-roll.
