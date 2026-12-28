# PinyinStream

**Universal Local-First AI Video Language Immersion Engine for Firefox.**

PinyinStream turns any HTML5 `<video>`—on **YouTube, Bilibili, Viki, iQIYI, Plex, local video files, and custom sites**—into a zero-lag Mandarin immersion studio, even when **no Chinese subtitles exist**. Everything runs 100% locally on your machine with `$0` API costs and zero cloud telemetry.

---

## Highlights

- **`0ms`-Lag VOD Lookahead ASR:** Pulls audio up to 120 seconds *ahead* of your playhead via `ffmpeg` HTTP range requests, pre-transcribes and caches future cues on disk, and renders verbatim Hanzi in exact sync with zero flicker.
- **Per-Character CTC Single-Clause Chunking (`6–12` Hanzi):** Uses `SenseVoiceSmall`'s per-character CTC timestamps to break utterances into learner-optimal `6–12` Hanzi single-clause cues (`14`-character hard cap), merging tiny orphans and splitting long runs at natural Mandarin phrase pivots or acoustic pauses.
- **Tone-Colored Pinyin + Word Karaoke Spotlight:** Converts Hanzi offline with `pinyin-pro` into the Pleco/Anki tone color palette (**1 Red**, **2 Amber**, **3 Green**, **4 Blue**, **5 Grey**), with an optional syllable-level Karaoke spotlight synced to the actor's voice.
- **Offline CC-CEDICT Hover-to-Define:** Hover any Hanzi word in the overlay to auto-pause playback and inspect Pinyin, tone, English glosses, and HSK badge—100% offline with zero latency.
- **1-Key Scene Clipper + AnkiConnect (`S`):** Press `S` mid-playback to slice the exact native actor audio clip (`.mp3` via `ffmpeg`), capture the current video frame, and export Hanzi + tone-colored Pinyin + matching English line directly to **Anki** via AnkiConnect (`127.0.0.1:8765`).
- **Active Listening Scaffolding (`E` Blur/Peek & `R` Replay):** Blur English subtitles by default and reveal on hover or tap `E`; press `R` anytime to replay the current clause.
- **Flexible Local ASR Backends (CPU, CUDA + Glossary, Streaming Fallback):**
  - **Default CPU:** Alibaba `SenseVoiceSmall-int8` + Silero VAD (~60–100 ms per utterance, no GPU required).
  - **Optional CUDA + Glossary (`faster-whisper`):** GPU acceleration (e.g., GTX 1660) with per-show/domain character glossary prompts to eliminate proper-noun mishearings and push accuracy to ~97%+.
  - **Live Streaming Fallback (`Streaming Zipformer`):** ~250 ms WASAPI loopback streaming mode for live broadcasts or DRM-protected players where direct VOD audio URLs are unavailable.
- **Universal Site Adapters & Least-Privilege Privacy:** Modular adapters for YouTube, Bilibili, Viki, iQIYI, Plex, local HTML5 videos, and custom sites—no `<all_urls>` host permission, no cloud calls, and strict loopback isolation.

---

## Architecture Overview

```mermaid
flowchart LR
    subgraph Browser["Firefox Extension (MV3)"]
        VIDEO["HTML5 Video + Universal Site Adapters"]
        UI["Subtitle Overlay + Karaoke + Hover Popover"]
        BG["Background Bridge (Ports + Native Host)"]
        VIDEO --> UI
        UI <--> BG
    end

    subgraph Sidecar["Local Python Sidecar (ws://127.0.0.1:8766)"]
        WS["WebSocket + HTTP Loopback Server"]
        LA["VOD Lookahead Engine + Disk Cache"]
        LIVE["Streaming Zipformer WASAPI Fallback"]
        FF["ffmpeg Audio Slicer & Scene Clipper"]
        ASR["SenseVoiceSmall-int8 / Whisper CUDA + Glossary"]
        SEG["CTC Single-Clause Segmenter (6-12 Hanzi)"]
        DICT["Offline CC-CEDICT Index"]
        WS <--> LA
        WS <--> LIVE
        WS <--> DICT
        LA --> FF --> ASR --> SEG
    end

    ANKI["Anki Desktop (AnkiConnect 127.0.0.1:8765)"]

    BG <-->|"ws://127.0.0.1:8766"| WS
    BG -->|"Scene Clip + Media Export"| ANKI
```

> **Port Separation:** The local ASR sidecar runs on `127.0.0.1:8766` so it never collides with AnkiConnect's default port (`127.0.0.1:8765`).

For full module boundaries, lookahead deduplication math, CTC chunking rules, and security guarantees, see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

---

## Quickstart

### Prerequisites

- **Firefox 109+**
- **Node.js 20+** and `npm`
- **Python 3.12** and [`uv`](https://docs.astral.sh/uv/)
- **`ffmpeg`** available on `PATH`
- *(Optional)* **Anki** with the **AnkiConnect** add-on (`2055492159`) listening on `127.0.0.1:8765`
- *(Optional)* NVIDIA CUDA GPU (e.g., GTX 1660+) for `faster-whisper` + custom glossary mode

### 1. Build the Firefox Extension

```powershell
npm install
npm run check
```

### 2. Start the Local ASR Sidecar

Start the sidecar manually (auto-downloads `SenseVoiceSmall-int8` and Silero VAD on first run):

```powershell
.\start-asr.ps1
```

Or register the **Firefox Native Messaging host** once so Firefox automatically launches the sidecar when you open a video tab and stops it when you're done:

```powershell
.\install-native-host.ps1
```

### 3. Load PinyinStream in Firefox

**Option A — Temporary Load (Development):**
1. Open `about:debugging#/runtime/this-firefox`.
2. Click **Load Temporary Add-on…** and select `dist/manifest.json`.
3. Open any supported video page (YouTube, Bilibili, Viki, iQIYI, Plex, or a local `.mp4` in Firefox) and press play.

**Option B — Permanent Install (Signed `.xpi` via AMO Unlisted):**
1. Package a release archive:
   ```powershell
   npm run package
   ```
2. Sign the generated `.xpi` in `release/` using Mozilla Add-ons (AMO) self-distribution (`web-ext sign --channel=unlisted`) and drag the signed `.xpi` into Firefox for permanent installation without `about:debugging`.

---

## Keyboard Shortcuts

| Key | Action |
| :---: | :--- |
| **`T`** | Toggle Theater Mode layout (supported adapters) |
| **`P`** | Toggle Pinyin + Hanzi subtitle overlay |
| **`R`** | Replay current spoken clause |
| **`S`** | **Scene Clip:** slice audio + frame + Hanzi/Pinyin/English and export to AnkiConnect / local vault |
| **`E`** | Toggle English subtitle blur / peek |
| **`[`** | Shift subtitle sync earlier (`-0.25s`) |
| **`]`** | Shift subtitle sync later (`+0.25s`) |

---

## Documentation

- [**Architecture Reference (`docs/ARCHITECTURE.md`)**](docs/ARCHITECTURE.md) — Functional Core / Imperative Shell boundaries, port separation (`:8766` vs `:8765`), VOD Lookahead planner, CTC clause segmenter, and privacy guarantees.
- [**Case Study & Roadmap (`docs/CASE_STUDY_AND_ROADMAP.md`)**](docs/CASE_STUDY_AND_ROADMAP.md) — The engineering pivots behind `0ms` lookahead and single-clause chunking, the Mandarin immersion workflow, and the v2.0 → v3.0 roadmap.
- [**Contributing Guide (`CONTRIBUTING.md`)**](CONTRIBUTING.md) — Development setup, verification checks, code quality standards, and how to add a new Site Adapter.

---

## License

MIT License — see [`LICENSE`](LICENSE).
