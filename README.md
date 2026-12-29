# PinyinStream

**Local-First Mandarin Video Immersion Engine for Firefox & Chrome (with Experimental Japanese & Korean Packs).**

[![CI](https://github.com/maz00z/pinyin-stream/actions/workflows/ci.yml/badge.svg)](https://github.com/maz00z/pinyin-stream/actions/workflows/ci.yml)
![Release](https://img.shields.io/badge/release-v3.2.1-0ea5e9.svg)
![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)
![Browsers](https://img.shields.io/badge/browsers-Firefox%20%7C%20Chrome%20%7C%20Brave%20%7C%20Edge-orange.svg)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-brightgreen.svg)
![Local First](https://img.shields.io/badge/API%20cost-%240%20Local--First-10b981.svg)

PinyinStream enhances native Chinese subtitles on **YouTube and Netflix** directly in your browser (zero install required), and pairs with an optional local Python sidecar to add **VOD lookahead speech recognition**, **offline hover dictionaries**, and **1-key Anki scene clipping** on compatible uncaptioned HTTP / `yt-dlp` VOD sources. Everything runs locally on your machine with `$0` API costs and zero cloud telemetry.

**[📦 Download Latest Release (`v3.2.1`)](https://github.com/maz00z/pinyin-stream/releases/latest)** • **[🖥️ Desktop Companion & Guided Setup (`desktop-app/`)](desktop-app/README.md)** • **[📊 Regression & Eval Scorecard (`docs/benchmarks/SCORECARD.md`)](docs/benchmarks/SCORECARD.md)**

![PinyinStream Demo — VOD Lookahead, Karaoke Spotlight, Hover-to-Define CC-CEDICT, and 1-Key Anki Clipping](docs/assets/demo.gif)

> **Full 1080p Launch Demo Video (with audio):** Download `pinyin-stream-launch-demo.mp4` from the [latest GitHub Release](https://github.com/maz00z/pinyin-stream/releases/latest).

---

## Quickstart Path 1: Extension-Only (Zero Install — Under 90 Seconds)

If you watch **Mandarin videos with existing Chinese captions on YouTube or Netflix**, you do **not** need Python, a terminal, or any local model downloads:

1. Download the extension from the [**latest GitHub Release (`v3.2.1`)**](https://github.com/maz00z/pinyin-stream/releases/latest):
   - **Chrome / Brave / Edge / Arc:** Unzip `pinyin-stream-chrome.zip` → open `chrome://extensions` → enable **Developer mode** → click **Load unpacked** → select the unzipped folder.
   - **Firefox:** Download `pinyin-stream-firefox.xpi` → open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on…** → select the `.xpi` file.
     *(For permanent Firefox installation before AMO listing, sign via Mozilla self-distribution: `web-ext sign --channel=unlisted`.)*
2. Open any **Mandarin YouTube video with Chinese captions enabled** (or a **Netflix C-drama** with Chinese subtitles).
3. Press play — PinyinStream immediately upgrades the captions in-browser with **tone-colored Pinyin ruby**, **hover-to-pause**, **English blur/peek (`E`)**, and **clause replay (`R`)** at zero local ASR CPU cost.

> **Privacy default:** External subtitle catalog lookups (**Auto-Find Native `.srt`**, `autoSearchCaptions`) are **OFF by default** and only run if you explicitly click **Find .srt** or opt in.

---

## Quickstart Path 2: Local ASR Companion (For Uncaptioned Videos, Offline Dictionaries & Anki Clips)

Want local speech recognition on **uncaptioned Mandarin videos**, full **offline CC-CEDICT / JMdict / KengDic hover glosses**, or **1-key `.mp3` + frame Anki Scene Clipping (`S`)**? Start the optional local companion sidecar:

### 1. Install `uv` (if not already installed)

| OS | Command |
| :--- | :--- |
| **Windows** | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| **macOS / Linux** | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

### 2. Start the Local Sidecar (1 Command — No Clone, No Manual `ffmpeg` Install)

First run automatically downloads `SenseVoiceSmall-int8`, Silero VAD, bundled `imageio-ffmpeg`, `yt-dlp`, and the offline `CC-CEDICT` dictionary:

```bash
uvx --from "git+https://github.com/maz00z/pinyin-stream#subdirectory=asr-sidecar" pinyin-stream
```

Run environment diagnostics anytime:

```bash
uvx --from "git+https://github.com/maz00z/pinyin-stream#subdirectory=asr-sidecar" pinyin-stream doctor
```

*(Prefer a native menu-bar / system-tray app? See the Rust + Tauri v2 Desktop Companion in [`desktop-app/README.md`](desktop-app/README.md).)*

---

## Platform Compatibility Matrix

| Platform | Default Mode | Notes |
| :--- | :--- | :--- |
| **YouTube** (captioned Mandarin videos) | **Extension-Only Native CC Upgrade** | Instant in-browser tone-colored Pinyin ruby with zero local ASR CPU |
| **YouTube** (uncaptioned VODs & Shorts) | **Local `yt-dlp` VOD Lookahead** | Requires local sidecar; speculative pre-transcription ahead of playhead + `S` clips `.mp3` audio |
| **Netflix** (C-dramas & Mandarin dubs) | **Native DOM Subtitle Upgrade** (`.player-timedtext`) | DRM-respecting DOM upgrade only (no DRM decryption); works extension-only, with optional sidecar for CC-CEDICT glosses & frame clips |
| **Bilibili / Vimeo / Twitch VODs** | **Local `yt-dlp` VOD Lookahead** | Requires local sidecar; pre-transcribes ahead of playhead and caches cues on disk |
| **Plex / Jellyfin / Kisskh / Direct MP4 & HLS** | **Direct HTTP Range VOD Lookahead** | Requires local sidecar (`ffmpeg` range requests on compatible HTTP VOD streams); Kisskh adapter available via 1-click sticky per-origin opt-in |
| **Viki / iQIYI** | Native Chinese `<track>` upgrade / VOD Lookahead | Automatic Chinese track upgrade; VOD lookahead when direct HTTP/HLS stream is accessible |
| **Other HTML5 Video Sites** | **1-Click "Enable on This Site"** in popup | Sticky per-origin opt-in via `scripting.registerContentScripts` (no `<all_urls>`); supports open Shadow DOM & embedded `<iframe>` players |
| **Live Streams (no subtitles)** | Optional **Tab Audio Streaming** (or Windows WASAPI) | Opt-in toggle (OFF by default); streams 16 kHz mono PCM to local sidecar over WebSocket |

---

## Highlights

- **Speculative VOD Lookahead ASR (Direct HTTP + `yt-dlp`):** Pulls audio chunks ahead of your playhead (via `ffmpeg` HTTP range requests on compatible VOD streams or `yt-dlp` on YouTube/Bilibili/Vimeo/Twitch VODs), pre-transcribes and caches future cues on disk, and hides ASR inference latency once the lookahead buffer is filled. *(Formal lookahead deadline hit-rate and music-SNR accuracy benchmarks are the core deliverable of `v3.3.0` — see [`docs/benchmarks/SCORECARD.md`](docs/benchmarks/SCORECARD.md).)*
- **Per-Character CTC Single-Clause Chunking (`6–12` Hanzi):** Uses `SenseVoiceSmall`'s per-character CTC timestamps to break utterances into learner-sized `6–12` Hanzi single-clause cues (`14`-character hard cap) rather than dense paragraphs.
- **Mandarin Core + Experimental Japanese & Korean Language Packs:**
  - **Mandarin (`zh` — Primary):** Tone-colored Pinyin ruby (`pinyin-pro` in-browser) + offline `CC-CEDICT` (`121k` entries, HSK badges) via sidecar.
  - **Japanese (`ja` — Experimental Language Pack):** Local **Fugashi (MeCab) + UniDic-Lite** contextual Kanji → Hiragana Furigana `<ruby>`, verb/adjective lemmatization (`食べさせられなかった → 食べる`), and offline `JMdict` (`461k` entries with `<re_restr>`/`<stagk>`/`<stagr>`/`<pos>` restriction parsing and JLPT N5–N1 badges).
  - **Korean (`ko` — Experimental Language Pack):** Local **Kiwi (`kiwipiepy`)** morphological analyzer handling irregular conjugations (`걸었어요 → 걷다`, `몰랐어요 → 모르다`), NFC-normalized Revised Romanization (with liaison, liquid assimilation, nasalization, palatalization, and aspiration), and offline `KengDic` (`106k` entries, TOPIK 1–6 badges).
  - **Reproducible Regression Harness (`pinyin-stream eval`):** 65-case CJK Linguistic Regression Suite with 2×2 fallback/analyzer factorial ablations and 10,000-resample paired bootstrap confidence intervals — see [`docs/benchmarks/SCORECARD.md`](docs/benchmarks/SCORECARD.md).
- **Zero-Chrome Overlay + Corner Health Dot:** Clean caption-only box paired with a subtle 8px status dot in the top-right corner of the player that expands on hover.
- **Hover-to-Pause & Offline Hover Dictionary:** Hover any word to pause playback and inspect readings, tone colors, English glosses, and HSK/JLPT/TOPIK badges locally.
- **1-Key Scene Clipper + SQLite Drama Vault + AnkiConnect (`S`):** Press `S` mid-playback to slice the actor's audio clip (`.mp3`), capture the current video frame, store in a local WAL SQLite vault (`clips/vault.db`), and optionally export straight to **Anki** via AnkiConnect (`127.0.0.1:8765`).
- **Active Listening Scaffolding (`E` Blur/Peek & `R` Replay):** Blur English subtitles by default and reveal on hover or tap `E`; press `R` anytime to replay the current clause.
- **Local-First Security & Privacy:** Strict origin allowlisting on loopback HTTP/WS (`127.0.0.1:8766`), mandatory 256-bit Bearer token auth on non-loopback binds, SSRF/CRLF protection on media fetches, zero analytics, and `autoSearchCaptions` OFF by default.

---

## Architecture Overview

```mermaid
flowchart LR
    subgraph Browser["Firefox / Chromium Extension (MV3)"]
        VIDEO["HTML5 Video + Site Adapters (YouTube, Netflix, Bilibili, Sticky Opt-In)"]
        UI["Zero-Chrome Overlay + Tone Pinyin + Hover Popover + Corner Health Dot"]
        BG["Background Bridge (WebSocket + HTTP)"]
        VIDEO --> UI
        UI <--> BG
    end

    subgraph Sidecar["Optional Local Python Sidecar (127.0.0.1:8766)"]
        WS["Unified WebSocket + HTTP Server (Strict Origin Allowlist)"]
        LA["VOD Lookahead Engine + yt-dlp Resolver + Disk Cache"]
        FF["ffmpeg (System or Bundled imageio-ffmpeg) + Scene Clipper"]
        ASR["SenseVoiceSmall-int8 / Whisper CUDA + Glossary"]
        SEG["CTC Single-Clause Segmenter (6-12 Hanzi)"]
        DICT["Offline Dictionaries (CC-CEDICT + Experimental JMdict / KengDic)"]
        DB["SQLite Drama Vault (clips/vault.db)"]
        WS <--> LA
        WS <--> DICT
        WS <--> DB
        LA --> FF --> ASR --> SEG
    end

    ANKI["Anki Desktop (AnkiConnect 127.0.0.1:8765)"]

    BG <-->|"ws://127.0.0.1:8766"| WS
    FF -->|"Audio + Frame + Sentence"| ANKI
```

> **Port Separation:** The local ASR sidecar listens on `127.0.0.1:8766` so it never collides with AnkiConnect (`127.0.0.1:8765`).

---

## Keyboard Shortcuts

| Key | Action |
| :---: | :--- |
| **`T`** | Toggle Theater Mode layout (supported adapters) |
| **`P`** | Toggle Pinyin + Hanzi subtitle overlay |
| **`R`** | Replay current spoken clause |
| **`S`** | **Scene Clip:** slice audio + frame + Hanzi/Pinyin/English to SQLite Drama Vault & AnkiConnect |
| **`E`** | Toggle English subtitle blur / peek |
| **`[`** | Shift subtitle sync earlier (`-0.25s`) |
| **`]`** | Shift subtitle sync later (`+0.25s`) |

---

## Building From Source

```bash
git clone https://github.com/maz00z/pinyin-stream.git
cd pinyin-stream

# Build & verify both Firefox (dist/) and Chrome (dist-chrome/) extensions + AMO source zip
npm install
npm run check
npm run package:all
npm run package:source
```

Start the sidecar from source:

- **Windows:** `.\start-asr.ps1`
- **macOS / Linux:** `./start-asr.sh`

Run the Python sidecar verification suite:

```bash
cd asr-sidecar
uv sync --dev
uv run ruff check . && uv run pyright && uv run pytest
```

---

## Advanced: Cross-Device GPU Sharing (LAN / Tailscale)

To offload transcription from a thin laptop to a desktop GPU over a private LAN or Tailscale network:

1. On your desktop, bind the sidecar to your private interface. Non-loopback binds automatically generate and enforce a mandatory 256-bit Bearer token (or supply `--auth-token <token>`):
   ```bash
   pinyin-stream --host 0.0.0.0 --port 8766 --engine whisper-cuda
   ```
2. On your laptop, open the **PinyinStream** popup → **Advanced** → set **Sidecar Server URL** to `http://<your-desktop-tailscale-or-lan-ip>:8766` and paste the printed **Bearer Token** → click **Save**.

---

## Documentation

- [**Regression & Eval Scorecard (`docs/benchmarks/SCORECARD.md`)**](docs/benchmarks/SCORECARD.md) — Transparent self-audit, 2×2 NLP factorial ablation on real downloaded dictionaries, and `v3.3.0` held-out ASR benchmark plan.
- [**Evaluation Methodology (`docs/benchmarks/METHODOLOGY.md`)**](docs/benchmarks/METHODOLOGY.md) — Corpus vs. macro CER, WER applicability, inference vs. pipeline RTF, decode-failure gating, and paired bootstrap CI definitions.
- [**Product Roadmap: Path A → Path C (`docs/ROADMAP_PATH_A_TO_C.md`)**](docs/ROADMAP_PATH_A_TO_C.md) — Distribution checklist, `v3.3.0` Evidence & Distribution milestones, and language pack scope.
- [**Store Submission Pack (`docs/STORE_LISTING.md`)**](docs/STORE_LISTING.md) — Mozilla AMO & Chrome Web Store listing copy, permission justifications, privacy policy, and reviewer steps.
- [**Architecture Reference (`docs/ARCHITECTURE.md`)**](docs/ARCHITECTURE.md) — Functional Core / Imperative Shell boundaries, VOD Lookahead planner, CTC clause segmenter, and privacy guarantees.
- [**Changelog (`CHANGELOG.md`)**](CHANGELOG.md) | [**Contributing (`CONTRIBUTING.md`)**](CONTRIBUTING.md) | [**Security (`SECURITY.md`)**](SECURITY.md)

---

## License

MIT License — see [`LICENSE`](LICENSE).
