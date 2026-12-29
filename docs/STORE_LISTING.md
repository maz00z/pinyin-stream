# Browser Store Submission Pack (Mozilla AMO & Chrome Web Store)

This document contains ready-to-paste metadata, permission justifications, reviewer notes, and privacy disclosures for publishing **PinyinStream** to **Mozilla Add-ons (AMO)** and the **Chrome Web Store**.

---

## Release Artifacts

Run locally to generate all store-ready archives:

```bash
npm run check
npm run package:all
npm run package:source
```

| Artifact | Target | Purpose |
| :--- | :--- | :--- |
| `release/pinyin-stream-firefox.xpi` | Mozilla AMO | Signed / listed Firefox MV3 add-on |
| `release/pinyin-stream-source.zip` | Mozilla AMO | Reviewer source archive (required because TypeScript is bundled with `esbuild`) |
| `release/pinyin-stream-chrome.zip` | Chrome Web Store | Chromium MV3 package (Chrome, Brave, Edge, Arc) |

---

## Listing Copy

### Short Summary (≤ 132 chars)
> Local-first 0ms-lag Mandarin video immersion: tone-colored Pinyin, offline CC-CEDICT hover dictionary, karaoke spotlight & Anki clips.

### Detailed Description
PinyinStream turns any HTML5 video — on YouTube, Netflix, Bilibili, Viki, iQIYI, Plex, local video files, or any site you enable — into a zero-lag Mandarin Chinese immersion studio, even when no Chinese subtitles exist.

**Key Features:**
- **0ms-Lag Local VOD Lookahead ASR:** Connects to the free, open-source local PinyinStream sidecar (`127.0.0.1:8766`) to pre-transcribe Mandarin speech ahead of your playhead using Alibaba SenseVoiceSmall-int8 — 100% locally with $0 API costs.
- **Native Subtitle Upgrade (Netflix & YouTube):** Automatically reads live Chinese subtitles on Netflix and YouTube when available, upgrading them with tone-colored Pinyin, hover-to-pause, and offline dictionary lookups at 0% CPU.
- **Learner-Sized Single-Clause Chunks:** Breaks dialogue into clean 6–12 character clauses instead of overwhelming paragraphs.
- **Tone-Colored Pinyin + Word Karaoke Spotlight:** Standard Pleco/Anki 5-tone palette (Red, Amber, Green, Blue, Grey) with syllable-level karaoke sync.
- **Offline CC-CEDICT Hover-to-Define:** Hover any Chinese word to automatically pause playback and inspect Pinyin, tone colors, English definitions, and HSK badge (121,902 entries, offline).
- **1-Key Scene Clipper + AnkiConnect (`S`):** Press `S` to save the native actor audio clip, video frame, Hanzi, Pinyin, and English sentence to a local SQLite vault and optionally export straight to Anki Desktop.
- **Active Listening Scaffolding:** Blur English subtitles (`E`) until hovered, and replay the current clause anytime (`R`).
- **Privacy First:** Zero accounts, zero analytics, zero cloud audio uploads, and no `<all_urls>` host permission.

---

## Permission Justifications (For Store Reviewers)

| Permission | Why It Is Needed |
| :--- | :--- |
| `storage` | Persists user preferences (tone colors, display mode, character glossary, sidecar URL, Anki deck name) and local episode resume timestamps. |
| `activeTab` | Allows the popup to read diagnostics from the active video tab and capture a JPEG video frame ONLY when the user explicitly triggers Scene Clip (`S` or Save Clip button). |
| `tabs` | Routes local sidecar caption/status updates from the background script to active supported video tabs. |
| `scripting` | Powers the optional, user-initiated **"Enable on This Site"** button so users can activate PinyinStream on custom HTML5 video sites (e.g., Plex, Jellyfin, local servers) without granting `<all_urls>`. |
| `optional_host_permissions` (`http://*/*`, `https://*/*`) | Requested strictly on demand via `permissions.request()` only for the single origin the user clicks **"Enable on This Site"** on (and/or a user-configured LAN/Tailscale sidecar host). |
| `host_permissions` (explicit streaming domains + `127.0.0.1` / `localhost`) | Enables automatic activation on supported video sites (YouTube, Netflix, Bilibili, Viki, iQIYI, Twitch, Vimeo, Kisskh) and loopback communication with the user's local sidecar (`127.0.0.1:8766`). |

---

## Privacy Policy Disclosure

- **Data Collection:** PinyinStream collects **zero** personal data, browsing history, analytics, or telemetry.
- **Audio & Subtitles:** All speech recognition (`SenseVoiceSmall-int8` / `faster-whisper`), dictionary lookups (`CC-CEDICT`), and scene clipping (`ffmpeg` + local SQLite) run strictly on the user's own local machine (or a user-configured private LAN/Tailscale sidecar).
- **Optional Third-Party Requests:** Only if the user explicitly clicks **Find .srt** (or enables **Auto-Find Native .srt**), the extension queries public subtitle catalogs (OpenSubtitles Stremio, Wyzie, SubtitleCat) with the video's title and episode number. No personal or account data is transmitted.

---

## Reviewer Build & Test Instructions (Mozilla AMO)

1. Environment: Node.js 22+ and npm.
2. Extract `pinyin-stream-source.zip` and run:
   ```bash
   npm ci
   npm run build:firefox
   ```
3. The resulting `dist/` directory matches `pinyin-stream-firefox.xpi` byte-for-byte in code structure (bundled cleanly with `esbuild` via `build.mjs`, zero minification obfuscation, zero remote code execution).
4. To test UI without installing the Python sidecar: load the extension on any YouTube video, open the popup, and click **Preview** to render the interactive tone-colored Pinyin overlay and hover-pause behavior.
