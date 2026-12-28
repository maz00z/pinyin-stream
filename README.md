# PinyinStream

**Universal Local-First AI Video Language Immersion Engine for Firefox & Chrome.**

![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)
![Browsers](https://img.shields.io/badge/browsers-Firefox%20%7C%20Chrome%20%7C%20Brave%20%7C%20Edge-orange.svg)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-brightgreen.svg)
![Local First](https://img.shields.io/badge/API%20cost-%240%20Local--First-10b981.svg)

PinyinStream turns any HTML5 `<video>`—on **YouTube, Bilibili, Viki, iQIYI, Plex, local video files, and custom sites**—into a zero-lag Mandarin immersion studio, even when **no Chinese subtitles exist**. Everything runs 100% locally on your machine with `$0` API costs and zero cloud telemetry.

![PinyinStream Demo — 0ms VOD Lookahead, Karaoke Spotlight, Hover-to-Define CC-CEDICT, and 1-Key Anki Clipping](docs/assets/demo.gif)

> **Full 1080p Launch Demo Video (with audio):** Download `pinyin-stream-launch-demo.mp4` from the [latest GitHub Release](https://github.com/maz00z/pinyin-stream/releases/latest).

---

## Highlights

- **`0ms`-Lag VOD Lookahead ASR:** Pulls audio up to 120 seconds *ahead* of your playhead via `ffmpeg` HTTP range requests, pre-transcribes and caches future cues on disk, and renders verbatim Hanzi in exact sync with zero flicker.
- **Per-Character CTC Single-Clause Chunking (`6–12` Hanzi):** Uses `SenseVoiceSmall`'s per-character CTC timestamps to break utterances into learner-optimal `6–12` Hanzi single-clause cues (`14`-character hard cap), merging tiny orphans and splitting long runs at natural Mandarin phrase pivots or acoustic pauses.
- **Tone-Colored Pinyin + Word Karaoke Spotlight:** Converts Hanzi offline with `pinyin-pro` into the Pleco/Anki tone color palette (**1 Red**, **2 Amber**, **3 Green**, **4 Blue**, **5 Grey**), with a syllable-level Karaoke spotlight synced to the actor's voice.
- **Zero-Flicker Hover-to-Define (Offline CC-CEDICT):** Hover any Hanzi word in the overlay to freeze and auto-pause playback and inspect Pinyin, tone colors, English glosses, and HSK badge—121,902 entries, 100% offline with zero latency.
- **1-Key Scene Clipper + SQLite Drama Vault + AnkiConnect (`S`):** Press `S` mid-playback to slice the exact native actor audio clip (`.mp3` via `ffmpeg`), capture the current video frame, save to a local WAL SQLite vault (`clips/vault.db`), and optionally export straight to **Anki** via AnkiConnect (`127.0.0.1:8765`).
- **Active Listening Scaffolding (`E` Blur/Peek & `R` Replay):** Blur English subtitles by default and reveal on hover or tap `E`; press `R` anytime to replay the current clause.
- **Cross-Platform & Cross-Device (LAN / Tailscale):** Runs on **Windows, macOS, and Linux** across **Firefox, Chrome, Brave, Edge, and Arc**. Point the popup's **Sidecar Server URL** to your desktop GPU over LAN or Tailscale to stream `0ms` Mandarin captions to a thin laptop with zero local models.
- **Flexible Local ASR Backends:**
  - **Default CPU:** Alibaba `SenseVoiceSmall-int8` + Silero VAD (~60–100 ms per utterance, no GPU required).
  - **Optional CUDA + Glossary (`faster-whisper`):** GPU acceleration with per-show character glossary prompts to eliminate proper-noun mishearings.
  - **Optional Live Speaker Audio Fallback (Windows WASAPI, OFF by default):** Toggleable in the popup for live broadcasts or DRM-protected players where direct VOD audio URLs aren't available.

---

## Architecture Overview

```mermaid
flowchart LR
    subgraph Browser["Firefox / Chromium Extension (MV3)"]
        VIDEO["HTML5 Video + Universal Site Adapters"]
        UI["Subtitle Overlay + Karaoke + Hover Popover"]
        BG["Background Bridge (WebSocket + HTTP + Native Host)"]
        VIDEO --> UI
        UI <--> BG
    end

    subgraph Sidecar["Local Python Sidecar (127.0.0.1:8766 or LAN/Tailscale)"]
        WS["Unified WebSocket + HTTP Server"]
        LA["VOD Lookahead Engine + Disk Cache"]
        LIVE["Optional Live Speaker Audio Fallback"]
        FF["ffmpeg Audio Slicer & Scene Clipper"]
        ASR["SenseVoiceSmall-int8 / Whisper CUDA + Glossary"]
        SEG["CTC Single-Clause Segmenter (6-12 Hanzi)"]
        DICT["Offline CC-CEDICT Index (121k entries)"]
        DB["SQLite Drama Vault (clips/vault.db)"]
        WS <--> LA
        WS <--> LIVE
        WS <--> DICT
        WS <--> DB
        LA --> FF --> ASR --> SEG
    end

    ANKI["Anki Desktop (AnkiConnect 127.0.0.1:8765)"]

    BG <-->|"ws://127.0.0.1:8766"| WS
    FF -->|"Audio + Frame + Sentence"| ANKI
```

> **Port Separation:** The local ASR sidecar runs on `127.0.0.1:8766` so it never collides with AnkiConnect's default port (`127.0.0.1:8765`).

For module boundaries, lookahead deduplication math, CTC chunking rules, and security guarantees, see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Quickstart (No Build Required)

### 1. Install `ffmpeg` and `uv`

| OS | Install `ffmpeg` | Install `uv` |
| :--- | :--- | :--- |
| **Windows** | `winget install Gyan.FFmpeg` | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |
| **macOS** | `brew install ffmpeg` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| **Linux** | `sudo apt install ffmpeg` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |

### 2. Start the Local ASR Sidecar (1 Command — No Clone Needed)

First run automatically downloads `SenseVoiceSmall-int8`, Silero VAD, and the offline CC-CEDICT dictionary:

```bash
uvx --from "git+https://github.com/maz00z/pinyin-stream#subdirectory=asr-sidecar" pinyin-stream
```

### 3. Install the Browser Extension

Download the pre-built package from the [**latest GitHub Release**](https://github.com/maz00z/pinyin-stream/releases/latest):

- **Chrome / Brave / Edge / Arc:**
  1. Download and unzip `pinyin-stream-chrome.zip`.
  2. Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and select the unzipped folder.
- **Firefox:**
  1. Download `pinyin-stream-firefox.xpi` (or load `dist/manifest.json` from source).
  2. Open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on…** → select the `.xpi` file.
  *(For permanent installation without `about:debugging`, sign the `.xpi` via Mozilla Add-ons self-distribution: `web-ext sign --channel=unlisted`.)*

Open any supported video page (YouTube, Bilibili, Viki, iQIYI, Plex, or a local `.mp4`), press play, and enjoy `0ms` Mandarin immersion.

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

## Building From Source

```bash
git clone https://github.com/maz00z/pinyin-stream.git
cd pinyin-stream

# Build & verify both Firefox (dist/) and Chrome (dist-chrome/) extensions
npm install
npm run check
npm run package:all
```

Start the sidecar from source:

- **Windows:** `.\start-asr.ps1` (or register auto-launch with `.\install-native-host.ps1`)
- **macOS / Linux:** `./start-asr.sh` (or register auto-launch with `./install-native-host.sh`)

Run the Python sidecar test & property-test suite:

```bash
cd asr-sidecar
uv sync --group dev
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

- [**Architecture Reference (`docs/ARCHITECTURE.md`)**](docs/ARCHITECTURE.md) — Functional Core / Imperative Shell boundaries, port separation (`:8766` vs `:8765`), VOD Lookahead planner, CTC clause segmenter, and privacy guarantees.
- [**Case Study & Roadmap (`docs/CASE_STUDY_AND_ROADMAP.md`)**](docs/CASE_STUDY_AND_ROADMAP.md) — The engineering pivots behind `0ms` lookahead and single-clause chunking, the Mandarin immersion workflow, and the roadmap.
- [**Changelog (`CHANGELOG.md`)**](CHANGELOG.md) — Version history and release highlights.
- [**Contributing Guide (`CONTRIBUTING.md`)**](CONTRIBUTING.md) — Development setup, verification checks, and how to add a new Site Adapter.
- [**Security Policy (`SECURITY.md`)**](SECURITY.md) — Local-first privacy boundaries and vulnerability reporting.

---

## License

MIT License — see [`LICENSE`](LICENSE).
