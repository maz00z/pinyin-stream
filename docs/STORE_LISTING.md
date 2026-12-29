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
> Local-first Mandarin video immersion: tone-colored Pinyin on YouTube & Netflix, optional local ASR, offline dictionary & Anki clips.

### Detailed Description
PinyinStream enhances native Chinese subtitles on **YouTube and Netflix** right out of the box — with zero Python or model installation required — and optionally connects to the free, open-source local PinyinStream sidecar (`127.0.0.1:8766`) for local speech recognition on compatible uncaptioned HTTP / `yt-dlp` VOD sources, offline dictionary glosses, and 1-key Anki scene clipping.

**Key Features:**
- **Instant Native Subtitle Enhancement (YouTube & Netflix — Zero Install):** Reads live Chinese subtitles on YouTube and Netflix (respecting DRM without modifying protected media streams) and upgrades them with tone-colored Pinyin ruby, hover-to-pause, English blur/peek (`E`), and clause replay (`R`).
- **Optional Local VOD Lookahead ASR (Compatible HTTP / `yt-dlp` VOD Sources):** When paired with the local sidecar (`127.0.0.1:8766`), pre-transcribes Mandarin speech ahead of your playhead using local Alibaba `SenseVoiceSmall-int8` (or optional local CUDA `faster-whisper`) — 100% locally with $0 API costs.
- **Learner-Sized Single-Clause Chunks:** Breaks ASR dialogue into clean 6–12 character clauses instead of dense paragraphs.
- **Tone-Colored Pinyin + Word Karaoke Spotlight:** Standard 5-tone palette (Red, Amber, Green, Blue, Grey) with syllable-level highlight sync.
- **Offline Hover-to-Define Dictionary (With Local Sidecar):** Hover any Chinese word to auto-pause playback and inspect Pinyin, tone colors, English definitions, and HSK badge (`CC-CEDICT`, 121k+ entries, offline). Includes experimental Japanese (`JMdict`) and Korean (`KengDic`) language packs.
- **1-Key Scene Clipper + AnkiConnect (`S`, With Local Sidecar):** Press `S` to save the actor's audio clip, video frame, Hanzi, Pinyin, and English sentence to a local SQLite vault and optionally export straight to Anki Desktop (`127.0.0.1:8765`).
- **Privacy First:** Zero accounts, zero analytics, zero cloud audio uploads, no `<all_urls>` host permission, and external subtitle catalog search (`Auto-Find Native .srt`) is **OFF by default**.

---

## Permission Justifications (For Store Reviewers)

| Permission | Why It Is Needed |
| :--- | :--- |
| `storage` | Persists user preferences (tone colors, display mode, character glossary, sidecar URL, optional LAN Bearer token, Anki deck name, and opt-in subtitle search flag) plus local episode resume timestamps. |
| `activeTab` | Allows the popup to read diagnostics from the active video tab and capture a JPEG video frame ONLY when the user explicitly triggers Scene Clip (`S` or Save Clip button). |
| `tabs` | Routes local sidecar caption/status updates from the background script to active supported video tabs. |
| `scripting` | Powers the optional, user-initiated **"Enable on This Site"** sticky per-origin opt-in (`scripting.registerContentScripts`) so users can activate PinyinStream on custom HTML5 video sites (e.g., Plex, Jellyfin, local servers) without granting `<all_urls>`. |
| `optional_host_permissions` (`http://*/*`, `https://*/*`) | Requested strictly on demand via `permissions.request()` only for the single origin the user clicks **"Enable on This Site"** on (and/or a user-configured private LAN/Tailscale sidecar host). |
| `host_permissions` (explicit streaming domains + `127.0.0.1` / `localhost`) | Enables automatic activation on supported mainstream video sites (YouTube, Netflix, Bilibili, Viki, iQIYI, Twitch, Vimeo) and loopback communication with the user's optional local sidecar (`127.0.0.1:8766`). |

---

## Privacy Policy Disclosure

- **Data Collection:** PinyinStream collects **zero** personal data, browsing history, analytics, or telemetry.
- **Extension-Only Mode:** On captioned YouTube and Netflix videos, all Pinyin annotation (`pinyin-pro`) and UI rendering run strictly inside the browser tab with zero external network requests.
- **Optional Local Sidecar:** When the user starts the optional local sidecar manually (or via the standalone Desktop Companion), all speech recognition (`SenseVoiceSmall-int8` / `faster-whisper`), dictionary lookups (`CC-CEDICT` / `JMdict` / `KengDic`), and scene clipping (`ffmpeg` + local SQLite) run strictly on the user's own local machine (or a user-configured private LAN/Tailscale sidecar protected by a Bearer token).
- **Opt-In Third-Party Subtitle Search (OFF by Default):** `autoSearchCaptions` (**Auto-Find Native `.srt`**) defaults to **`false`**. External subtitle catalog requests (OpenSubtitles Stremio, Wyzie, SubtitleCat) are **never** sent automatically unless the user explicitly enables that toggle or clicks **Find .srt**. When explicitly triggered, only the video's title and episode number are queried; no personal or account data is transmitted.

---

## Reviewer Build & Test Instructions (Mozilla AMO)

1. Environment: Node.js 22+ and npm.
2. Extract `pinyin-stream-source.zip` and run:
   ```bash
   npm ci
   npm run build:firefox
   ```
3. The resulting `dist/` directory matches `pinyin-stream-firefox.xpi` byte-for-byte in code structure (bundled cleanly with `esbuild` via `build.mjs`, zero minification obfuscation, zero remote code execution).
4. To test UI without installing the Python sidecar: load the extension on any Mandarin YouTube video with Chinese captions (or open the popup and click **Preview**) to verify tone-colored Pinyin rendering and hover-to-pause behavior.
