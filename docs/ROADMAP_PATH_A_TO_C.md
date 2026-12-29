# PinyinStream Product Roadmap: Path A → Path C

This document codifies the strategic product plan for **PinyinStream**:
- **Phase 1 — Path A (Top Priority):** Zero-Friction Distribution & Universal Streaming Compatibility.
- **Phase 2 — Path C (Near-to-Long Term):** Universal Open-Source CJK Immersion Platform.

---

## Path A: Zero-Friction Distribution & Universal Compatibility

### Objective
Eliminate installation friction ("open terminal + install ffmpeg + load developer add-on") and guarantee clear, reliable behavior across the world's largest streaming platforms so open-source marketing and organic word-of-mouth convert visitors into active users in **under 60 seconds**.

### Definition of Done (Path A Completion Checklist)

#### A1. Universal Streaming Compatibility
- [x] **Direct VOD (`0ms` Lookahead):** `ffmpeg` HTTP range lookahead for direct `.mp4` / `.m3u8` (Kisskh, Plex, Jellyfin, local HTML5 video).
- [x] **YouTube / Bilibili / Vimeo / Twitch VOD (`0ms` Lookahead via `yt-dlp`):** Automatic `blob:` watch-URL handoff into `yt-dlp` audio extraction + `0ms` lookahead caching, plus instant zero-CPU YouTube `.ytp-caption-segment` reading when native Chinese captions are already on.
- [x] **Netflix (`0ms` Native DOM Caption Mode):** Dedicated `NetflixSiteAdapter` reading `.player-timedtext` Chinese subtitles cleanly (zero DRM bypass) with tone-colored Pinyin, hover-to-pause, offline CC-CEDICT popover, and `S`-key Scene Clipping.
- [x] **Any Website On-Demand (Least-Privilege Universal Support):** 1-click **"Enable on This Site"** button in the popup using `optional_host_permissions` + `scripting` injection (zero `<all_urls>` permission), unlocking Disney+, Prime Video, Douyin, Emby, and custom servers immediately.
- [x] **Honest Platform Compatibility Matrix:** Documented in `README.md` so users know upfront which sites get `0ms` VOD Lookahead, `0ms` DOM Subtitles, or Live Audio Fallback.

#### A2. Zero-Friction Sidecar & Onboarding
- [x] **Zero-`ffmpeg`-Install:** Bundle `imageio-ffmpeg` fallback in `pinyin-stream-sidecar` so Windows, macOS, and Linux users never have to install `ffmpeg` separately.
- [x] **1-Command Cross-Platform Launch:** `uvx --from "git+https://github.com/maz00z/pinyin-stream#subdirectory=asr-sidecar" pinyin-stream` works on Windows, macOS, and Linux without cloning.
- [x] **Self-Diagnosing CLI (`pinyin-stream doctor`):** Instant green/red diagnostic check for Python, `ffmpeg` (system vs bundled), `yt-dlp`, ONNX models, CC-CEDICT, port `8766`, and AnkiConnect (`8765`).
- [x] **In-Popup Zero-Friction Setup Card:** When the sidecar is offline, show a 1-click **Copy Launch Command** + **Reconnect** card right inside the extension popup.
- [ ] **1-Click Store Listings (Human Maintainer Sign-Off):**
  - Publish signed Firefox Add-on on **Mozilla Add-ons (AMO)** (using `release/pinyin-stream-firefox.xpi` + `release/pinyin-stream-source.zip` + `docs/STORE_LISTING.md`).
  - Publish on **Chrome Web Store** (using `release/pinyin-stream-chrome.zip` + `docs/STORE_LISTING.md`).
- [x] **Native Desktop Tray Installer (`v3.0`, `desktop-app/`):** Pure Rust + Tauri v2 companion tray app with 4-step live guided onboarding wizard, styled macOS drag-and-drop `.dmg`, Windows NSIS `.exe`, and Linux `.AppImage`/`.deb` release automation.
- [ ] **Universal Custom Player Hardening (`v3.2.0` — Queued Next):**
  - **Embedded `<iframe>` players (`allFrames: true`):** Pass `allFrames: true` in `scripting.insertCSS` / `scripting.executeScript` and route diagnostics from the active video frame so embedded iframe players work automatically on custom sites.
  - **Sticky per-origin opt-in (`scripting.registerContentScripts`):** Persist user-approved custom origins across reloads and future visits (with an optional "Disable on This Site" unregister toggle — strictly per-origin, zero `<all_urls>`).
  - **Shadow DOM `<video>` traversal & standard custom player captions:** Traverse open `shadowRoot` trees inside `GenericSiteAdapter.findVideo()` and read custom DOM caption overlays (`.vjs-text-track-display`, `.jw-captions`, `.plyr__captions`, `.art-subtitle`).
- [ ] **Landing Page & Demo Video Redesign (Pinned for Later):** Refresh `docs/index.html` and launch demo video visual craft separately before major marketing push.

#### A3. Distribution & Trust Hygiene
- [x] 3-OS GitHub Actions CI (`ubuntu-latest`, `macos-latest`, `windows-latest`) on public repo (`$0`).
- [x] 1080p Launch Demo Video + looping README GIF (`docs/assets/demo.gif`) — 100% copyright-free.
- [x] Pre-built GitHub Release artifacts (`.xpi`, Chrome `.zip`, AMO `source.zip`, launch `.mp4`).
- [x] Issue Templates (Bug Report w/ Debug Snapshot JSON + Site Adapter Request), `SECURITY.md`, `CHANGELOG.md`, Discussions enabled.

---

## Path C: Universal CJK Immersion Platform (Post-Path A)

### Why Path C Is a Natural Extension
`SenseVoiceSmall-int8` **already natively transcribes Mandarin (`zh`), Japanese (`ja`), Korean (`ko`), Cantonese (`yue`), and English (`en`)** in the exact same ONNX model already bundled in PinyinStream.

### Clean Pluggable Language Pack Architecture

Once Path A store listings are live, extract Mandarin-specific annotation & dictionary logic behind a clean `LanguagePack` contract:

| Language | ASR Code (`SenseVoiceSmall`) | Reading / Pronunciation Layer | Offline Dictionary | Chunking Cap |
| :--- | :---: | :--- | :--- | :---: |
| **Mandarin (`zh`)** | `zh` | `pinyin-pro` (tone-colored Pinyin ruby) | CC-CEDICT (`121k` entries + HSK) | 6–12 Hanzi (14 cap) |
| **Japanese (`ja`)** | `ja` | Kuroshiro / Kuromoji (Furigana ruby + pitch accent) | JMdict (`200k+` entries + JLPT) | 8–16 Kana/Kanji |
| **Korean (`ko`)** | `ko` | Hangul morpheme splitter + optional Revised Romanization | KEngDict / Open Korean Dict (TOPIK) | 4–8 Eojeol words |
| **Cantonese (`yue`)** | `yue` | PyCantonese / ToJyutping (tone-colored Jyutping) | CC-Canto (`50k+` entries) | 6–12 Hanzi (14 cap) |

### Path C Execution Milestones
1. [x] **Language Pack Interface (`v2.3`):** `LanguageAnnotator` contract (`src/core/languages/`), `GET /languages`, and language-scoped lookahead cache.
2. [x] **Full Japanese Pack (`v3.0` → `v3.1` SOTA):** Offline `fugashi` (MeCab) + `unidic-lite` Furigana `<ruby>`, deep verb/adjective lemmatization, `JMdict` (`449k` entries, JLPT N5–N1 badges) — verified `100.0%` on 23-case drama/anime benchmark at `0.977ms` p99.
3. [x] **Full Korean Pack (`v3.0` → `v3.1` SOTA):** Offline `kiwipiepy` (C++ Kiwi) irregular-verb lemmatization + glossary support, official Revised Romanization with liaison/assimilation, `KengDic` (`106k` entries, TOPIK 1–6 badges) — verified `100.0%` on 22-case K-drama benchmark at `0.646ms` p99.
4. [x] **Cross-Platform Browser-Tab Audio Streaming (`v2.3`):** `16kHz` PCM streaming over WebSocket per tab across Windows, macOS, and Linux.
5. [ ] **Cantonese Pack (`v3.3`):** Offline Jyutping ruby + `CC-Canto` hover dictionary (`SenseVoiceSmall` `yue` already wired).
