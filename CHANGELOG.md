# Changelog

All notable changes to **PinyinStream** are documented in this file.

## [3.2.1] - 2026-12-29

### NLP De-Contamination, Phonology & Dictionary Fidelity
- **Eliminated Fallback Overlay Contamination (`dictionary.py`, `japanese.py`, `korean.py`):** Inverted dictionary merge precedence so real downloaded `CC-CEDICT`, `JMdict`, and `KengDic` entries always take precedence over built-in fallback rows (fallbacks now only fill missing keys via `setdefault`), and added `disable_fallback: bool = False` plus `analyzer_mode: Literal["modern", "legacy"]` for clean 2×2 factorial ablations.
- **JMdict `<re_restr>`, `<stagk>`, `<stagr>` & `<pos>` Fidelity (`japanese.py`):** Replaced naive `rebs[0]` assignment and sense flattening with per-reading/per-sense restriction parsing and V2 index caching (`jmdict_index.json`), using `fugashi` (`unidic-lite`) `kana`/`lForm` reading and `pos1` hints to disambiguate homographs.
- **Korean Phonology & NFC Normalization (`korean.py`):** Normalized Hangul inputs to `NFC` and implemented standard Revised Romanization nasalization (`국물 → gungmul`, `학년 → hangnyeon`, `국민 → gungmin`, `있는 → inneun`, `밥물 → bammul`), palatalization (`같이 → gachi`, `굳이 → guji`), and aspiration (`좋다 → jota`, `축하 → chuka`, `많다 → manta`) while preserving intervocalic `ㅇ` liaison and `ㄹ`/`ㄴ` liquid assimilation.

### Publication-Grade Evaluation Harness (`asr_sidecar/evals.py`, `tests/test_evals.py`)
- **Strict ASR Manifest & Decode Integrity:** Reject duplicate `clip.id` entries with `ValueError`; mark failed or 0-sample decodes as `status="decode_failed"`, exclude them from RTF mean/p95, and unconditionally fail the latency/validity gate instead of reporting `RTF = 0.0`.
- **Scientific ASR Metrics & 4-Way Filter Ablations:** Added corpus CER alongside macro CER, separate substitution/deletion/insertion rates, distinct `inference_rtf` vs. end-to-end `pipeline_rtf` (decode + filter + VAD + transcribe), `wer_applicable=False` (`wer=None`) for unspaced `zh`/`ja`, 4-way `ffmpeg` audio filter support (`none`, `bandpass`, `dynaudnorm`, `speech`), and `whisper_model`/`compute_type`/`use_vad` forwarding.
- **Statistical Rigor & Provenance:** Added deterministic 10,000-resample `paired_bootstrap_ci()`, `collect_environment_provenance()` (git SHA, Python/OS/CPU, library versions, and model/dictionary SHA-256 hashes), `fallback_overlap_count` reporting, and canonical NLP metric names (`reading_match_rate`, `lemma_hit_rate`, `gloss_keyword_coverage`).

### Security, Reliability, Privacy & Documentation Honesty
- **Privacy & Trust Defaults:** Documented `autoSearchCaptions` (`false` by default, opt-in only) consistently across `README.md` and `docs/STORE_LISTING.md`, and aligned extension/sidecar hardening fixes from the Sol & Astra audits.
- **Honest Claims & Benchmark Retractions (`README.md`, `docs/benchmarks/SCORECARD.md`, `docs/benchmarks/METHODOLOGY.md`, `docs/ROADMAP_PATH_A_TO_C.md`):** Flipped README onboarding to **Extension-Only (Zero Install, <90s)** first, removed `"0ms lag"`, `"100% SOTA"`, `"works on every site"`, and `"40% faster"` claims, labeled Japanese & Korean as Experimental Language Packs, cut Cantonese from the active roadmap, reclassified the 65-case suite as the **CJK Linguistic Regression Suite** with transparent `v3.1.0` self-audit findings (44/45 fallback overlap & `+275%` median latency increase), and scoped held-out FLEURS + OST-SNR ASR benchmarks to `v3.3.0`.

## [3.2.0] - 2026-12-29

### Security & Hardening
- **Localhost Origin Lockdown & LAN Bearer Auth (`asr_sidecar/security.py`, `server.py`):** Removed wildcard `Access-Control-Allow-Origin: *` and `Access-Control-Allow-Private-Network: true`; strictly allowlisted extension, loopback sidecar, and Tauri origins (returning HTTP 403 to arbitrary webpages across HTTP & WebSocket); auto-generated mandatory 256-bit Bearer token on non-loopback (`0.0.0.0`) LAN/Tailscale binds + optional popup token field (redacted from Debug Snapshot JSON).
- **CRLF, SSRF, Protocol Whitelist & Image Validation (`media.py`, `lookahead.py`, `clipper.py`, `protocol.py`):** Sanitized `page_origin` and `ffmpeg -headers` against `\r`/`\n`/NUL injection, blocked private/loopback/cloud-metadata SSRF IPs (`--allow-local-media` opt-in), enforced `-protocol_whitelist http,https,tcp,tls,crypto`, capped clip duration to `<= 60s`, validated JPEG/PNG/WebP magic bytes on uploaded frames, and evicted expired `yt-dlp` stream cache entries on `ffmpeg` errors.
- **Tauri Desktop Companion AppSec (`desktop-app/`):** Synced all versions to `3.2.0`, externalized `styles.css` + `app.js` to drop `'unsafe-inline'` CSP completely, enforced strict domain/URI allowlist in `validate_external_target`, replaced `rundll32` and unqualified `reg` with `%SystemRoot%`-resolved binaries, pinned fallback `uvx` to `@v3.2.0`, and fixed UTF-8 (`chcp 65001`) Windows native host launchers for CJK usernames.
- **Zero Runtime JS/Python CVEs:** Upgraded `zod` to `^4.6.7` (`npm audit --omit=dev`: **0 vulnerabilities**; `pip-audit`: **0 vulnerabilities**).

### Added & Fixed
- **Universal Custom Player Support (`allFrames: true`, Sticky Per-Origin Opt-In, Open Shadow DOM):** Embedded `<iframe>` players now work automatically (dormant child frames until `<video>` appears + active video-frame targeting in popup), **Enable on This Site** persists across reloads via `scripting.registerContentScripts` with a contextual **Remove site** button, open Shadow DOM `<video>` elements are traversed via `queryAllDeep`, and custom HTML5 caption containers (Video.js, JW Player, Plyr, Artplayer, Shaka, DPlayer) are supported across Mandarin, Japanese, and Korean.
- **Wire Contract & Multi-Language Fixes:** Fixed `thumbnail_data_url` → `frame_data_url` + string `episode` + `vault_count`/`clip_number`/`anki_sent` parity (`extra="forbid"` + golden contract tests in `tests/contract.test.ts`), added Japanese/Korean `<track>` detection, moved `/dict` off the `asyncio` event loop via `asyncio.to_thread`, added 20s WS keepalive pings, and trimmed `manifest.json` to least-privilege mainstream defaults (keeping Kisskh adapter available via 1-click sticky opt-in).
- **Fixed Desktop Release Upload Glob (`.github/workflows/release-desktop.yml`):** Fixed directory upload error on `appimage/` & `deb/` so macOS `.dmg`, Windows `.exe`, and Linux `.AppImage`/`.deb` attach cleanly to GitHub Releases.

## [3.1.0] - 2026-12-29

### Added
- **Reproducible CJK NLP & ASR Eval Harness (`pinyin-stream eval`, `asr_sidecar/evals.py`):**
  - 65-case Golden CJK Drama & Anime NLP Suite (`asr-sidecar/evals/golden_nlp_suite.json`) + private local ASR `CER`/`WER`/`RTF < 0.25` benchmark runner (`asr-sidecar/evals/private/`).
  - Immutable `v3.0.0` baseline (`docs/benchmarks/v3.0.0_baseline.json`) and side-by-side Before → After scorecard (`docs/benchmarks/SCORECARD.md`).
- **SOTA Morphological Analyzers (`fugashi[unidic-lite]` + `kiwipiepy`):**
  - **Japanese (`ja`):** Upgraded from standalone `pykakasi` to **Fugashi (Cython MeCab) + UniDic-Lite** — Reading Accuracy `78.3% → 100.0%` (`+21.7 pp`), Lemma Recall `78.3% → 100.0%` (`+21.7 pp`), Def Hit Rate `73.9% → 100.0%` (`+26.1 pp`), p99 latency `1.206ms → 0.977ms` (`-19%`).
  - **Korean (`ko`):** Upgraded from regex stemmer to **Kiwi (`kiwipiepy` C++)** with `kiwi.add_user_word()` glossary support + fixed Revised Romanization `ㄹ+ㄹ`/`ㄴ+ㄹ`/`ㄹ+ㄴ` liquid assimilation in both Python and TypeScript — Reading Accuracy `90.9% → 100.0%` (`+9.1 pp`), Lemma Recall `63.6% → 100.0%` (`+36.4 pp`), p99 latency `1.860ms → 0.646ms` (`-65%`).
  - **Mandarin (`zh`):** Preserved modern everyday vocabulary (`手冲`) and spoken reading precedence (`便宜` → `pián yi`) — `95.0% → 100.0%` across all metrics.
- **Optional OST Speech-Clarity Pre-Filter (`--audio-filter speech`):** Lightweight `ffmpeg` speech band-pass + dynamic normalization (`highpass=f=80,lowpass=f=7600,dynaudnorm`) for loud OST anime & dramas.
- **Flagship Website STAR Case Study (`docs/WEBSITE_CASE_STUDY.md`):** Portfolio-ready STAR narrative with embedded empirical `v3.0 → v3.1` benchmarks.

### Fixed
- **Linux Desktop Installer CI (`.github/workflows/release-desktop.yml`):** Removed conflicting legacy `libappindicator3-dev` alongside `libayatana-appindicator3-dev` on Ubuntu runners so all 3 OS desktop installers (macOS `.dmg`, Windows `.exe`, Linux `.AppImage`/`.deb`) build and attach cleanly.

## [3.0.0] - 2026-12-29

### Added
- **Full Japanese (`ja`) Support — Offline Furigana + JMdict + JLPT Badges:**
  - `asr_sidecar/japanese.py`: Offline Kanji → Hiragana Furigana & Hepburn Romaji via `pykakasi`, verb/adjective de-inflection (`食べなかった → 食べる`, `行きました → 行く`), streaming EDRDG `JMdict_e.gz` loader + ~170-word high-frequency fallback dictionary with JLPT N5–N1 levels.
  - Extension: Real `<ruby>漢字<rt>かんじ</rt></ruby>` Furigana rendering over Kanji (keeping pure kana clean), Karaoke spotlight alignment, and JMdict hover popover with de-inflected lemma + Romaji + JLPT badge.
- **Full Korean (`ko`) Support — Revised Romanization + KengDic + TOPIK Badges:**
  - Pure algorithmic South Korean Revised Romanization in both TypeScript (`src/core/languages/korean.ts`, 0ms in-browser) and Python (`asr_sidecar/korean.py`, Unicode Hangul decomposition + intervocalic `ㅇ` liaison).
  - Korean particle & verb/adjective stemmer (`먹었어요 → 먹다`, `친구가 → 친구`), lazy `KengDic` TSV loader + ~150-word K-drama fallback dictionary with TOPIK 1–6 badges, and Hangul + Romanization `<ruby>` rendering.
- **Rust + Tauri v2 Desktop Companion Tray App & Styled Installer (`desktop-app/`):**
  - Pure Rust (`cargo clippy -D warnings` clean, 8/8 unit tests) Tauri v2 menu-bar/system-tray app managing the sidecar lifecycle without disturbing external daemons.
  - **4-Step Live Guided Onboarding Wizard** (Local AI Engine → Auto-detected Browsers + 1-click Native Messaging Host registration + live green-check extension ping → Languages / AnkiConnect / NVIDIA GPU / OS Audio Settings deep-links → Quiet menu-bar/tray home).
  - Pre-configured **styled macOS drag-and-drop `.dmg`** (`1320×800` Retina arrow background pointing to `Applications`), Windows NSIS `.exe`, and Linux `.AppImage`/`.deb` bundling.
- **Sidecar Guided Setup Web UI & API (`/setup`, `/api/setup/status`, `/api/setup/register-browsers`):**
  - Accessible directly at `http://127.0.0.1:8766/setup` or via the **Guided Setup** button in the extension popup, with live 2s polling and 1-click cross-platform browser Native Host registration.

## [2.3.0] - 2026-12-29

### Added
- **Marketing Landing Page (`docs/index.html` + GitHub Pages):** Zero-dependency product landing page with interactive tone-colored Pinyin hover playground, streaming compatibility matrix, 1-click `uvx` copy box, and crisp 2.1 MB `demo.gif` (`https://maz00z.github.io/pinyin-stream/`).
- **Cross-Platform Browser-Tab Audio Streaming (`tab-audio.ts` + `tab_audio.py`):** Captures `<video>` audio via `captureStream`/`mozCaptureStream` + zero-gain `AudioContext`, downsamples to 16kHz mono Int16 PCM, and streams binary WebSocket frames straight into the sidecar's Silero VAD + SenseVoice pipeline across Windows, macOS, and Linux (no OS audio drivers required, opt-in via Live Audio toggle).
- **Path C Foundation — Pluggable CJK Language Packs (`src/core/languages/` + `asr_sidecar/languages.py`):**
  - Added `LanguageAnnotator` contract (`MandarinAnnotator`, `JapaneseAnnotator`, `KoreanAnnotator`, `CantoneseAnnotator`) and `GET /languages` sidecar endpoint.
  - Added **Language** selector in the popup (`zh` Mandarin full-featured default; `ja` Japanese, `ko` Korean, and `yue` Cantonese Beta ASR + Karaoke + Scene Clipping powered natively by SenseVoiceSmall).
  - Lazy per-language SenseVoice recognizer caching and language-scoped lookahead disk cache keys (preserving existing Mandarin caches).

## [2.2.0] - 2026-12-29

### Added
- **Universal Streaming Support (YouTube, Netflix, Bilibili, Vimeo, Twitch + Any Site):**
  - `YouTubeSiteAdapter`: `blob:` watch-URL handoff into `yt-dlp` for `0ms`-lag VOD Lookahead on *any* YouTube video (including raw uncaptioned vlogs/Shorts), plus 0%-CPU native `.ytp-caption-segment` Chinese caption upgrade.
  - `NetflixSiteAdapter`: DRM-respecting native `.player-timedtext` Chinese subtitle reader with tone-colored Pinyin, hover-to-pause, offline CC-CEDICT popover, and `S`-key Scene Clipping.
  - **1-Click "Enable on This Site"** button in the popup (`scripting` + `optional_host_permissions`, no `<all_urls>`) to activate PinyinStream on Disney+, Prime Video, Jellyfin, Douyin, or any HTML5 video site.
- **Zero-`ffmpeg`-Install Sidecar (`imageio-ffmpeg` + `yt-dlp`):** Automatically falls back to bundled `imageio-ffmpeg` when `ffmpeg` is not on `PATH` and resolves audio streams on YouTube/Bilibili/Vimeo/Twitch VODs for both VOD Lookahead and `S`-key `.mp3` Scene Clipping.
- **`pinyin-stream doctor` CLI & In-Popup Quick Setup Card:** Instant diagnostics CLI plus a 1-click **Copy Launch Command** + **Reconnect** setup card inside the popup when the sidecar is offline.
- **Store Submission Pack (`docs/STORE_LISTING.md`, `npm run package:source`):** Clean Mozilla AMO reviewer source archive (`release/pinyin-stream-source.zip`) and Path A → Path C roadmap (`docs/ROADMAP_PATH_A_TO_C.md`).
- **Zero-Chrome Subtitle Box + Corner System Health Dot:** Removed the subtitle header row and moved lookahead/sidecar health into a quiet 8px hover-expandable dot in the top-right corner of the video player.

## [2.1.0] - 2026-12-29

### Added
- **Cross-Platform Sidecar (Windows, macOS, Linux):** Gated Windows-only `pyaudiowpatch` behind `sys_platform == 'win32'`, added `start-asr.sh` and `install-native-host.sh`, and exposed the `pinyin-stream` CLI entrypoint for 1-command `uvx` launches without cloning.
- **Chromium MV3 Target:** Added Chrome / Brave / Edge / Arc Manifest V3 build (`npm run build:chrome`, `release/pinyin-stream-chrome.zip`) alongside Firefox (`release/pinyin-stream-firefox.xpi`).
- **Cross-Device Sidecar URL:** Configurable sidecar endpoint in the extension popup so laptops and secondary devices can connect over LAN or Tailscale to a desktop GPU sidecar.
- **SQLite Drama Vault (`clips/vault.db`):** Upgraded local clip persistence from flat JSONL to WAL-mode SQLite with `UNIQUE` and `CHECK` invariants plus automatic migration of existing `vault.jsonl` clips.
- **Property-Based Verification (`fast-check` + `Hypothesis`):** Added randomized fuzz / mini-DST tests covering the stall watchdog state machine, cue linger behavior, sidecar URL normalization, CTC single-clause segmentation invariants, and lookahead chunk planning.
- **Launch Demo Assets:** Added copyright-free README demo GIF (`docs/assets/demo.gif`) and 1080p60 launch demo video.

### Fixed
- **Zero-Flicker Hover-Pause & Cue Linger:** Fixed CSS `[hidden]` override, added hover-freeze guard + 240ms `mouseleave` debounce + popover hover bridge, and added `0.45s` playing / `1.2s` paused cue tail linger.
- **Opt-In Live Speaker Audio:** Live WASAPI loopback is now OFF by default (toggleable in popup), freeing CPU threads for VOD Lookahead and eliminating stray live-audio flashes.
- **Lookahead Sliver Prevention:** Skipped wasteful `<15s` lookahead fetches when already `>20s` ahead of the playhead.

## [2.0.0] - 2026-12-28

### Added
- Universal Site Adapters (YouTube, Bilibili, Viki, iQIYI, Plex, local HTML5 video, Kisskh).
- Offline CC-CEDICT hover-to-define dictionary (`121,902` entries) with HSK badges and auto-pause on hover.
- 1-key Scene Clipper (`S`) with `ffmpeg` audio slicing, tab frame capture, Drama Vault, and AnkiConnect export (`127.0.0.1:8765`, sidecar moved to `:8766`).
- Word-by-word Karaoke spotlight, English subtitle blur/peek (`E`), Drama Character Glossary, optional CUDA `faster-whisper` backend, optional Streaming Zipformer live mode, and Firefox Native Messaging host.
