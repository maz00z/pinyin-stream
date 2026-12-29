# PinyinStream

**Local-First Mandarin Video Immersion Engine for Firefox & Chrome (with Experimental Japanese & Korean Packs).**

[![CI](https://github.com/maz00z/pinyin-stream/actions/workflows/ci.yml/badge.svg)](https://github.com/maz00z/pinyin-stream/actions/workflows/ci.yml)
![Release](https://img.shields.io/badge/release-v3.3.0-0ea5e9.svg)
![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)
![Browsers](https://img.shields.io/badge/browsers-Firefox%20%7C%20Chrome%20%7C%20Brave%20%7C%20Edge-orange.svg)
![Platforms](https://img.shields.io/badge/platforms-Windows%20%7C%20macOS%20%7C%20Linux-brightgreen.svg)
![Local First](https://img.shields.io/badge/API%20cost-%240%20Local--First-10b981.svg)

PinyinStream enhances native Chinese subtitles on **YouTube and Netflix** directly in your browser (zero install required), and pairs with an optional self-contained desktop companion to add **speculative VOD lookahead speech recognition**, **offline hover dictionaries**, and **1-key Anki scene clipping** on uncaptioned HTTP / `yt-dlp` VOD sources. Everything runs locally on your machine with `$0` inference APIs and zero cloud telemetry.

**[Download Latest Release (`v3.3.0`)](https://github.com/maz00z/pinyin-stream/releases/latest)** • **[Research Report (`docs/RESEARCH_REPORT.md`)](docs/RESEARCH_REPORT.md)** • **[Research Brief PDF (`v3.3`)](docs/benchmarks/PinyinStream_Research_Brief_v3.3.pdf)** • **[Benchmark Scorecard](docs/benchmarks/SCORECARD.md)** • **[1-Command Repro (`benchmarks/README.md`)](benchmarks/README.md)**

---

## Empirical Findings: 9-Model CJK Speech Recognition Under Music Interference (`22,680` Runs)

Clean read-speech leaderboards hide how open-weight CJK ASR pipelines behave under drama soundtracks. Across **22,680 controlled runs across 9 distinct models** (`11,880` `v1` + `2,880` `v2` CPU + `7,920` `v2` GPU = `$3.21` cumulative Modal compute, `0` failed decodes, 10,000-resample paired bootstrap CIs) on Google FLEURS (`360` test utterances) × OpenSLR-17 MUSAN (`8` instrumental `vocals=N` + `8` vocal `vocals=Y` tracks):

![9-Model SOTA CJK Corpus CER Across Background Music SNRs](docs/benchmarks/assets/v2_sota_model_comparison.png)

- **`Qwen3-ASR-1.7B` & `Parakeet-TDT-CTC-0.6B-JA` lead heavy music:** `Qwen3-ASR-1.7B` ranks **`#1` on Mandarin under heavy music** (`17.17%` vs `36.16%` `Whisper large-v3-turbo` at `-5 dB`, **`-18.99 pp`**) and **`#1` on Korean across all 6 SNRs** (`4.89% → 14.98%`). `Qwen3-ASR-0.6B` is the best sub-1B Mandarin model (`-16.01 pp` vs `turbo` at `-5 dB`). On Japanese, `nvidia/parakeet-tdt_ctc-0.6b-ja` runs at **`p50 RTF 0.0043` (`~230×` real time)** and ranks **`#1` at `0 / -5 dB`** (`7.28%` / `13.32%`).
- **On CPU-only laptops, `SenseVoiceSmall-int8` beats both `Paraformer-zh int8` and GPU `Whisper large-v3-turbo` on Mandarin:** `-2.83 pp` vs `turbo` at `+5 dB` (`10.03%` vs `12.86%`), `-5.22 pp` at `0 dB`, and `-8.48 pp` at `-5 dB` (all `p <= 0.0002`), and beats faster CPU `Paraformer-zh int8` at every SNR (`-2.91` to `-19.10 pp`).
- **Closed-loop Silero VAD fix & vocal-music stress:** Pre-`v3.3.0` `4.0s` VAD (`0.45`) added **`+9.48 pp`** (`+5 dB`) and **`+17.13 pp`** (`0 dB`). Re-testing `v3.3.0`'s relaxed VAD (`12.0s` / `0.30`) recovers **`-5.16 pp`** at `+5 dB` and **`-7.50 pp`** at `0 dB` (`p < 0.0001`, dropouts `23 → 1`). Vocal OST-style music (`MUSAN vocals=Y`) adds **`+7.74 pp`** pooled at `0 dB` (`+12.74 pp` ZH, `+0.52 pp` insertion bump).
- **Honest negative results:** FFmpeg `bandpass + dynaudnorm` gave null pooled gain (`+0.03 pp`, `p = 0.794`) and hurt Japanese (`+0.35` to `+0.47 pp`, `p < 0.05`); causal streaming `nvidia/nemotron-3.5-asr-streaming-0.6b` trailed non-streaming models by `+5.85` to `+17.30 pp` — empirically justifying PinyinStream's **`60s` speculative VOD lookahead** (`100.0%` deadline hit rate, `0.068` pipeline RTF, `402.6 MB` peak RSS on an AMD Ryzen 5 2600).

Reproduce every number and plot from pinned CC-BY-4.0 datasets: **[`benchmarks/README.md`](benchmarks/README.md)** · Full writeup: **[`docs/RESEARCH_REPORT.md`](docs/RESEARCH_REPORT.md)** · Typeset PDF: **[`docs/benchmarks/PinyinStream_Research_Brief_v3.3.pdf`](docs/benchmarks/PinyinStream_Research_Brief_v3.3.pdf)**.

![PinyinStream Demo — VOD Lookahead, Karaoke Spotlight, Hover-to-Define CC-CEDICT, and 1-Key Anki Clipping](docs/assets/demo.gif)

> **Full 1080p Launch Demo Video (with audio):** Download `pinyin-stream-launch-demo.mp4` from the [latest GitHub Release](https://github.com/maz00z/pinyin-stream/releases/latest).

---

## Quickstart Path 1: Extension-Only (Zero Install — Under 90 Seconds)

If you watch **Mandarin videos with existing Chinese captions on YouTube or Netflix**, you do **not** need the desktop companion, Python, a terminal, or any local model downloads:

1. Download the extension from the [**latest GitHub Release (`v3.3.0`)**](https://github.com/maz00z/pinyin-stream/releases/latest):
   - **Chrome / Brave / Edge / Arc:** Unzip `pinyin-stream-chrome.zip` → open `chrome://extensions` → enable **Developer mode** → click **Load unpacked** → select the unzipped folder.
   - **Firefox:** Download `pinyin-stream-firefox.xpi` → open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on…** → select the `.xpi` file.
     *(For permanent Firefox installation before AMO listing, sign via Mozilla self-distribution: `web-ext sign --channel=unlisted`.)*
2. Open any **Mandarin YouTube video with Chinese captions enabled** (or a **Netflix C-drama** with Chinese subtitles).
3. Press play — PinyinStream immediately upgrades captions in-browser with **tone-colored Pinyin ruby**, **hover-to-pause**, **English blur/peek (`E`)**, and **clause replay (`R`)** at zero local ASR CPU cost.

> **Privacy default:** External subtitle catalog lookups (**Auto-Find Native `.srt`**, `autoSearchCaptions`) are **OFF by default** and only run if you explicitly click **Find .srt** or opt in.

---

## Quickstart Path 2: Self-Contained Desktop Companion (Uncaptioned Video, Offline Dictionaries & Anki Clips)

Want local speech recognition on **uncaptioned Mandarin videos**, full **offline CC-CEDICT / JMdict / KengDic hover glosses**, or **1-key `.mp3` + frame Anki Scene Clipping (`S`)**?

### Option A: Self-Contained Desktop Installer (Recommended — Zero Python, Git, `uv`, or FFmpeg Needed)

Download the native installer for your OS from the [**latest GitHub Release (`v3.3.0`)**](https://github.com/maz00z/pinyin-stream/releases/latest):

| OS | Installer | What Is Bundled |
| :--- | :--- | :--- |
| **Windows** | `PinyinStream_3.3.0_x64-setup.exe` (NSIS) | SHA-256-verified `uv 0.6.14` + prebuilt sidecar `.whl` + bundled `imageio-ffmpeg` |
| **macOS** | `PinyinStream_3.3.0_*.dmg` (Apple Silicon / Intel) | Styled drag-and-drop `.dmg`, bundled `uv 0.6.14` + sidecar `.whl` + `imageio-ffmpeg` |
| **Linux** | `PinyinStream_3.3.0_*.AppImage` / `.deb` | Bundled `uv 0.6.14` + sidecar `.whl` + `imageio-ffmpeg` |

1. Launch **PinyinStream** — the 4-step guided wizard bootstraps an isolated Python 3.12 runtime automatically with a live 3-phase progress indicator (`Bootstrapping` → `Downloading models` → `Starting server`), downloads `SenseVoiceSmall-int8`, Silero VAD, and `CC-CEDICT`, and runs quietly in your menu bar / system tray.
2. Copy the local pairing token shown in Step 2 into the browser extension popup to pair over authenticated loopback (`127.0.0.1:8766`).

See [`desktop-app/README.md`](desktop-app/README.md) for runtime resolution and build details.

### Option B: CLI / Terminal Launch (`uvx`, No Repo Clone Required)

If you already have [`uv`](https://docs.astral.sh/uv/) installed and prefer running the sidecar directly from a terminal:

```bash
uvx --from "https://github.com/maz00z/pinyin-stream/archive/refs/tags/v3.3.0.tar.gz#subdirectory=asr-sidecar" pinyin-stream
```

Run environment diagnostics anytime:

```bash
uvx --from "https://github.com/maz00z/pinyin-stream/archive/refs/tags/v3.3.0.tar.gz#subdirectory=asr-sidecar" pinyin-stream doctor
```

---

## Platform Compatibility Matrix

| Platform | Default Mode | Notes |
| :--- | :--- | :--- |
| **YouTube** (captioned Mandarin videos) | **Extension-Only Native CC Upgrade** | Instant in-browser tone-colored Pinyin ruby with zero local ASR CPU |
| **YouTube** (uncaptioned VODs & Shorts) | **Local `yt-dlp` VOD Lookahead** | Requires local companion; pre-transcribes `60s` ahead of playhead + `S` clips `.mp3` audio |
| **Netflix** (C-dramas & Mandarin dubs) | **Native DOM Subtitle Upgrade** (`.player-timedtext`) | DRM-respecting DOM upgrade only (no DRM decryption); works extension-only, with optional companion for CC-CEDICT glosses & frame clips |
| **Bilibili / Vimeo / Twitch VODs** | **Local `yt-dlp` VOD Lookahead** | Requires local companion; pre-transcribes ahead of playhead and caches cues on disk |
| **Plex / Jellyfin / Kisskh / Direct MP4 & HLS** | **Direct HTTP Range VOD Lookahead** | Requires local companion (`ffmpeg` range requests on compatible HTTP VOD streams); Kisskh adapter available via 1-click sticky per-origin opt-in |
| **Viki / iQIYI** | Native Chinese `<track>` upgrade / VOD Lookahead | Automatic Chinese track upgrade; VOD lookahead when direct HTTP/HLS stream is accessible |
| **Other HTML5 Video Sites** | **1-Click "Enable on This Site"** in popup | Sticky per-origin opt-in via `scripting.registerContentScripts` (no `<all_urls>`); supports open Shadow DOM & embedded `<iframe>` players |
| **Live Streams (no subtitles)** | Optional **Tab Audio Streaming** (or Windows WASAPI) | Opt-in toggle (OFF by default); streams 16 kHz mono PCM to local sidecar over WebSocket |

---

## Highlights

- **Speculative `60s` VOD Lookahead ASR (Direct HTTP + `yt-dlp`):** Pulls audio ahead of your playhead (`ffmpeg` range requests or `yt-dlp`), runs softened Silero VAD (`threshold=0.30`, `max_speech_duration=12.0s`) + `SenseVoiceSmall-int8`, and caches cues on disk — verified at **`100.0%` deadline hit rate** (`0.000s` p95 lateness, `0.068` pipeline RTF, `402.6 MB` peak RSS) on an AMD Ryzen 5 2600 ([`docs/benchmarks/SCORECARD.md`](docs/benchmarks/SCORECARD.md)).
- **Clause-Aware Subtitle Segmentation (`4–11` Target Hanzi, `14` Cap):** Uses per-token CTC timestamps (and subdivided word timings on optional `faster-whisper`) to slice rapid speech into single-clause learner cues rather than multi-sentence blocks.
- **Mandarin Core + Experimental Japanese & Korean Language Packs:**
  - **Mandarin (`zh` — Primary):** Tone-colored Pinyin ruby (`pinyin-pro` in-browser) + offline `CC-CEDICT` (`121,902` entries, HSK badges) via sidecar.
  - **Japanese (`ja` — Experimental):** Local **Fugashi (MeCab) + UniDic-Lite** Furigana `<ruby>`, verb/adjective lemmatization, and offline `JMdict` (`461,423` entries with `<re_restr>`/`<stagk>`/`<stagr>`/`<pos>` restriction parsing and JLPT N5–N1 badges).
  - **Korean (`ko` — Experimental):** Local **Kiwi (`kiwipiepy`)** morphological analyzer handling irregular conjugations, NFC-normalized Revised Romanization (liaison, liquid assimilation, nasalization, palatalization, aspiration), and offline `KengDic` (`106,231` entries, TOPIK 1–6 badges).
  - **Uncontaminated 150-Sentence 2×2 NLP Factorial:** `91.3%` overall gloss coverage (`88.0%` ZH, `92.0%` JA, `94.0%` KO) at `0.521 ms` p50 / `1.400 ms` p99 with `0` fallback dictionary overlap.
- **Zero-Chrome Overlay + Corner Health Dot:** Clean caption box paired with an 8px status dot in the top-right corner of the player that expands on hover.
- **Hover-to-Pause & Offline Hover Dictionary:** Hover any word to pause playback and inspect readings, tone colors, English glosses, and HSK/JLPT/TOPIK badges locally.
- **1-Key Scene Clipper + SQLite Drama Vault + AnkiConnect (`S`):** Press `S` mid-playback to slice the audio clip (`.mp3`), capture the current video frame, store in a local WAL SQLite vault (`clips/vault.db`), and optionally export straight to **Anki** via AnkiConnect (`127.0.0.1:8765`).
- **Active Listening Scaffolding (`E` Blur/Peek & `R` Replay):** Blur English subtitles by default and reveal on hover or tap `E`; press `R` anytime to replay the current clause.
- **Local-First Security & Privacy:** `Host` header DNS-rebinding defense, strict origin allowlisting on loopback (`127.0.0.1:8766`), local OS AppData pairing tokens + single-use WebSocket tickets, mandatory 256-bit Bearer auth on non-loopback binds, SSRF/CRLF protection on media fetches, zero analytics, and `autoSearchCaptions` OFF by default.

---

## Architecture Overview

```mermaid
flowchart LR
    subgraph Browser["Firefox / Chromium Extension (MV3)"]
        VIDEO["HTML5 Video + Site Adapters (YouTube, Netflix, Bilibili, Sticky Opt-In)"]
        UI["Zero-Chrome Overlay + Tone Pinyin + Hover Popover + Corner Health Dot"]
        BG["Background Bridge (Tab-Scoped WebSocket + HTTP)"]
        VIDEO --> UI
        UI <--> BG
    end

    subgraph Sidecar["Optional Local Python Sidecar (127.0.0.1:8766)"]
        WS["Authenticated HTTP + Ticketed WS Server (Strict Origin + Host Guard)"]
        LA["60s VOD Lookahead Engine + yt-dlp Resolver + Disk Cache"]
        FF["ffmpeg (System or Bundled imageio-ffmpeg) + Scene Clipper"]
        ASR["Softened Silero VAD + SenseVoiceSmall-int8 / Whisper CUDA + Glossary"]
        SEG["Clause-Aware Segmenter (4-11 Target Hanzi, 14 Cap)"]
        DICT["Offline Dictionaries (CC-CEDICT + Experimental JMdict / KengDic)"]
        DB["SQLite Drama Vault (clips/vault.db)"]
        WS <--> LA
        WS <--> DICT
        WS <--> DB
        LA --> FF --> ASR --> SEG
    end

    ANKI["Anki Desktop (AnkiConnect 127.0.0.1:8765)"]

    BG <-->|"ws://127.0.0.1:8766 (single-use ticket)"| WS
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

## Documentation & Research Artifacts

- [**Empirical Research Report (`docs/RESEARCH_REPORT.md`)**](docs/RESEARCH_REPORT.md) — Complete `v3.3.1` writeup covering the **22,680-run, 9-model** music-interference ASR benchmark (`$3.21` compute), closed-loop VAD recovery, vocal-music stress test, local Ryzen 5 2600 lookahead sweep, and 150-sentence uncontaminated NLP factorial.
- [**Research Brief PDF (`docs/benchmarks/PinyinStream_Research_Brief_v3.3.pdf`)**](docs/benchmarks/PinyinStream_Research_Brief_v3.3.pdf) — Compiled Typst research brief with publication plots and statistical tables.
- [**Master Benchmark Scorecard (`docs/benchmarks/SCORECARD.md`)**](docs/benchmarks/SCORECARD.md) — Central index of all scorecards, charts, JSON artifacts, methodology, and limitations.
- [**1-Command Benchmark Reproduction (`benchmarks/README.md`)**](benchmarks/README.md) — Reproducible Modal + local analysis commands from pinned CC-BY-4.0 FLEURS and MUSAN datasets.
- [**Engineering Case Study (`docs/WEBSITE_CASE_STUDY.md`)**](docs/WEBSITE_CASE_STUDY.md) — STAR engineering writeup with verified receipts, failure modes, and honest open gaps.
- [**Compatibility QA Suite (`docs/COMPATIBILITY_SUITE.md`)**](docs/COMPATIBILITY_SUITE.md) & [**20-Tester Study Protocol (`docs/USER_STUDY_PROTOCOL.md`)**](docs/USER_STUDY_PROTOCOL.md) — Repeatable 10-video browser QA matrix and pre-registered human activation/retention protocol.
- [**Desktop Companion (`desktop-app/README.md`)**](desktop-app/README.md) · [**Store Submission Pack (`docs/STORE_LISTING.md`)**](docs/STORE_LISTING.md) · [**Architecture (`docs/ARCHITECTURE.md`)**](docs/ARCHITECTURE.md)
- [**Changelog (`CHANGELOG.md`)**](CHANGELOG.md) | [**Contributing (`CONTRIBUTING.md`)**](CONTRIBUTING.md) | [**Security (`SECURITY.md`)**](SECURITY.md)

---

## License

MIT License — see [`LICENSE`](LICENSE).
