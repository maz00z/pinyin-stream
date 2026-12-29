# PinyinStream

**Universal Local-First AI Video Language Immersion Engine for Firefox & Chrome.**

[![CI](https://github.com/maz00z/pinyin-stream/actions/workflows/ci.yml/badge.svg)](https://github.com/maz00z/pinyin-stream/actions/workflows/ci.yml)
![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)
![Browsers](https://img.shields.io/badge/browsers-Firefox%20%7C%20Chrome%20%7C%20Brave%20%7C%20Edge-orange.svg)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-brightgreen.svg)
![Local First](https://img.shields.io/badge/API%20cost-%240%20Local--First-10b981.svg)

PinyinStream turns any HTML5 `<video>`—on **YouTube, Netflix, Bilibili, Viki, iQIYI, Twitch, Vimeo, Plex, local video files, or any site you enable in 1 click**—into a zero-lag **Mandarin, Japanese, and Korean** immersion studio, even when **no subtitles exist**. Everything runs 100% locally on your machine with `$0` API costs and zero cloud telemetry.

**[📦 Download Latest Release (`v3.1.0`)](https://github.com/maz00z/pinyin-stream/releases/latest)** • **[🖥️ Desktop Companion & Guided Setup (`desktop-app/`)](desktop-app/README.md)** • **[📊 Empirical CJK Benchmark Scorecard (`docs/benchmarks/SCORECARD.md`)](docs/benchmarks/SCORECARD.md)**

![PinyinStream Demo — 0ms VOD Lookahead, Karaoke Spotlight, Hover-to-Define CC-CEDICT, and 1-Key Anki Clipping](docs/assets/demo.gif)

> **Full 1080p Launch Demo Video (with audio):** Download `pinyin-stream-launch-demo.mp4` from the [latest GitHub Release](https://github.com/maz00z/pinyin-stream/releases/latest).

---

## Streaming Compatibility Matrix

| Platform | Default Mode | Latency | Local CPU | Notes |
| :--- | :--- | :---: | :---: | :--- |
| **YouTube** (vlogs, podcasts, dramas, Shorts) | **`yt-dlp` VOD Lookahead** + Native CC upgrade | `0ms` | Low (`0%` w/ ZH CC) | Works even on raw uncaptioned Mandarin videos + `S` clips real `.mp3` audio |
| **Netflix** (C-dramas & Mandarin dubs) | **Native DOM Subtitle Upgrade** (`.player-timedtext`) | `0ms` | `0%` | 100% DRM-respecting: upgrades Netflix's Chinese subs with tone-colored Pinyin, hover CC-CEDICT & `S` clip |
| **Bilibili / Vimeo / Twitch VODs** | **`yt-dlp` VOD Lookahead** | `0ms` | Low | Pre-transcribes +120s ahead on disk with CTC single-clause chunking |
| **Kisskh / Plex / Jellyfin / Local MP4 & HLS** | **Direct HTTP Range VOD Lookahead** | `0ms` | Low | Direct `ffmpeg` range seek + Kisskh Theater Mode & stall auto-recovery |
| **Viki / iQIYI** | Native ZH track / VOD Lookahead | `0ms` | Low | Automatic Chinese `<track>` upgrade + hover dictionary |
| **Disney+, Prime Video, Douyin, Any Other Site** | **1-Click "Enable on This Site"** in popup | `0ms`–`250ms` | Low | Least-privilege per-origin activation (no `<all_urls>` permission!) |
| **Live Streams / Raw HTML5 (no subs)** | Optional **Cross-Platform Tab Audio Streaming** (or Windows WASAPI) | ~`250ms` | Medium | Toggleable in popup (OFF by default); streams 16kHz PCM per tab over WebSocket on Windows, macOS & Linux |

---

## Highlights

- **`0ms`-Lag VOD Lookahead ASR (Direct + `yt-dlp`):** Pulls audio up to 120 seconds *ahead* of your playhead (directly via `ffmpeg` HTTP range requests or via built-in `yt-dlp` on YouTube/Bilibili/Vimeo/Twitch VODs), pre-transcribes and caches future cues on disk, and renders verbatim Hanzi in exact sync.
- **Per-Character CTC Single-Clause Chunking (`6–12` Hanzi):** Uses `SenseVoiceSmall`'s per-character CTC timestamps to break utterances into learner-optimal `6–12` Hanzi single-clause cues (`14`-character hard cap) instead of overwhelming paragraphs.
- **Full Mandarin (`zh`), Japanese (`ja`), and Korean (`ko`) Immersion (SOTA Local Engines):**
  - **Mandarin:** Tone-colored Pinyin ruby + offline `CC-CEDICT` (`121k` entries, HSK badges).
  - **Japanese:** **Fugashi (MeCab) + UniDic-Lite** contextual Kanji → Hiragana **Furigana** `<ruby>` + deep verb/adjective lemmatization (`食べさせられなかった → 食べる`) + offline `JMdict` (`449k` entries, JLPT N5–N1 badges).
  - **Korean:** **Kiwi (`kiwipiepy` C++)** morphological analyzer handling irregular conjugations (`걸었어요 → 걷다`, `몰랐어요 → 모르다`) + official **Revised Romanization** `<ruby>` + offline `KengDic` (`106k` entries, TOPIK 1–6 badges).
  - **Empirically Verified (`pinyin-stream eval`):** **`100.0%`** Reading Accuracy, **`100.0%`** Lemma Recall, **`100.0%`** Def Hit Rate across our 65-case drama/anime benchmark at **`0.973ms` p99** — see [`docs/benchmarks/SCORECARD.md`](docs/benchmarks/SCORECARD.md).
- **Rust + Tauri v2 Desktop Companion & 4-Step Guided Onboarding (`desktop-app/`):** Native menu-bar / system-tray app with live auto-verifying setup checklist, 1-click browser Native Host registration, AnkiConnect & NVIDIA GPU auto-detection, OS permission deep-links, styled macOS drag-and-drop `.dmg` art, and Windows NSIS `.exe` / Linux `.AppImage` bundling (plus web-based Guided Setup at `http://127.0.0.1:8766/setup`).
- **Zero-Chrome Overlay + Corner Health Dot:** Clean caption-only box (no wasted header bar) paired with a quiet 8px status dot in the top-right corner of the player that expands on hover.
- **Zero-Flicker Hover-to-Define (Offline CC-CEDICT):** Hover any Hanzi word to freeze and auto-pause playback and inspect Pinyin, tone colors, English glosses, and HSK badge—121,902 entries, 100% offline.
- **1-Key Scene Clipper + SQLite Drama Vault + AnkiConnect (`S`):** Press `S` mid-playback to slice the exact native actor audio clip (`.mp3`), capture the current video frame, save to a local WAL SQLite vault (`clips/vault.db`), and optionally export straight to **Anki** via AnkiConnect (`127.0.0.1:8765`).
- **Active Listening Scaffolding (`E` Blur/Peek & `R` Replay):** Blur English subtitles by default and reveal on hover or tap `E`; press `R` anytime to replay the current clause.
- **Zero-`ffmpeg`-Install Cross-Platform Sidecar:** Bundles `imageio-ffmpeg` as an automatic fallback so **Windows, macOS, and Linux** users never have to install `ffmpeg` manually.
- **Cross-Device GPU Sharing (LAN / Tailscale):** Point the popup's **Sidecar Server URL** to your desktop GPU over LAN or Tailscale to stream `0ms` Mandarin captions to a thin laptop with zero local models.

---

## Quickstart (60 Seconds — No Clone, No Build, No `ffmpeg` Install)

### 1. Install `uv` (if not already installed)

| OS | Command |
| :--- | :--- |
| **Windows** | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| **macOS / Linux** | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

### 2. Start the Local ASR Sidecar (1 Command)

First run automatically fetches `SenseVoiceSmall-int8`, Silero VAD, bundled `ffmpeg`, `yt-dlp`, and the offline CC-CEDICT dictionary:

```bash
uvx --from "git+https://github.com/maz00z/pinyin-stream#subdirectory=asr-sidecar" pinyin-stream
```

Run a quick health check anytime with:

```bash
uvx --from "git+https://github.com/maz00z/pinyin-stream#subdirectory=asr-sidecar" pinyin-stream doctor
```

### 3. Install the Browser Extension

Download the pre-built package from the [**latest GitHub Release**](https://github.com/maz00z/pinyin-stream/releases/latest):

- **Chrome / Brave / Edge / Arc:**
  1. Download and unzip `pinyin-stream-chrome.zip`.
  2. Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and select the unzipped folder.
- **Firefox:**
  1. Download `pinyin-stream-firefox.xpi`.
  2. Open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on…** → select the `.xpi` file.
  *(For permanent installation without `about:debugging`, sign the `.xpi` via Mozilla Add-ons self-distribution: `web-ext sign --channel=unlisted`.)*

Open **YouTube, Netflix, Bilibili, Viki, iQIYI, Plex, or any video site** (click **Enable on This Site** in the popup for unlisted sites), press play, and enjoy `0ms` Mandarin immersion.

---

## Cross-Device GPU Sharing (LAN / Tailscale)

Want to watch on a lightweight laptop while your desktop GPU handles transcription?

1. On your desktop, start the sidecar bound to your private LAN / Tailscale interface:
   ```bash
   pinyin-stream --host 0.0.0.0 --port 8766
   ```
   *(Add `--engine whisper-cuda` on NVIDIA GPUs for CUDA `faster-whisper`.)*
2. On your laptop, open the **PinyinStream** popup → **Advanced** → set **Sidecar Server URL** to `http://<your-desktop-tailscale-or-lan-ip>:8766` → click **Save**.

---

## Architecture Overview

```mermaid
flowchart LR
    subgraph Browser["Firefox / Chromium Extension (MV3)"]
        VIDEO["HTML5 Video + Universal Site Adapters (YouTube, Netflix, Bilibili, Any Site)"]
        UI["Zero-Chrome Overlay + Karaoke + Hover Popover + Corner Health Dot"]
        BG["Background Bridge (WebSocket + HTTP + Native Host)"]
        VIDEO --> UI
        UI <--> BG
    end

    subgraph Sidecar["Local Python Sidecar (127.0.0.1:8766 or LAN/Tailscale)"]
        WS["Unified WebSocket + HTTP Server"]
        LA["VOD Lookahead Engine + yt-dlp Resolver + Disk Cache"]
        FF["ffmpeg (System or Bundled imageio-ffmpeg) + Scene Clipper"]
        ASR["SenseVoiceSmall-int8 / Whisper CUDA + Glossary"]
        SEG["CTC Single-Clause Segmenter (6-12 Hanzi)"]
        DICT["Offline CC-CEDICT Index (121k entries)"]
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

> **Port Separation:** The local ASR sidecar runs on `127.0.0.1:8766` so it never collides with AnkiConnect's default port (`127.0.0.1:8765`).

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

- **Windows:** `.\start-asr.ps1` (or register auto-launch with `.\install-native-host.ps1`)
- **macOS / Linux:** `./start-asr.sh` (or register auto-launch with `./install-native-host.sh`)

Run the Python sidecar verification suite:

```bash
cd asr-sidecar
uv sync --dev
uv run ruff check . && uv run pyright && uv run pytest
```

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

## Documentation

- [**Website Case Study & STAR Analysis (`docs/WEBSITE_CASE_STUDY.md`)**](docs/WEBSITE_CASE_STUDY.md) — End-to-end engineering pivots, STAR narrative, and empirical `v3.0 → v3.1` CJK benchmark scorecard.
- [**Empirical Benchmark Scorecard (`docs/benchmarks/SCORECARD.md`)**](docs/benchmarks/SCORECARD.md) — Reproducible `v3.0.0` vs. `v3.1.0` accuracy & p99 latency delta table (`pinyin-stream eval`).
- [**Product Roadmap: Path A → Path C (`docs/ROADMAP_PATH_A_TO_C.md`)**](docs/ROADMAP_PATH_A_TO_C.md) — Zero-friction distribution checklist and pluggable CJK Language Pack architecture.
- [**Store Submission Pack (`docs/STORE_LISTING.md`)**](docs/STORE_LISTING.md) — Mozilla AMO & Chrome Web Store listing copy, permission justifications, privacy policy, and reviewer steps.
- [**Architecture Reference (`docs/ARCHITECTURE.md`)**](docs/ARCHITECTURE.md) — Functional Core / Imperative Shell boundaries, VOD Lookahead planner, CTC clause segmenter, and privacy guarantees.
- [**Case Study & Roadmap (`docs/CASE_STUDY_AND_ROADMAP.md`)**](docs/CASE_STUDY_AND_ROADMAP.md) — Engineering pivots behind `0ms` lookahead and single-clause chunking.
- [**Changelog (`CHANGELOG.md`)**](CHANGELOG.md) | [**Contributing (`CONTRIBUTING.md`)**](CONTRIBUTING.md) | [**Security (`SECURITY.md`)**](SECURITY.md)

---

## License

MIT License — see [`LICENSE`](LICENSE).
