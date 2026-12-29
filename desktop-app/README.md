# PinyinStream Desktop Companion (Tauri v2 + Rust)

Native Menu-Bar / System-Tray companion app and 4-step guided onboarding wizard for **PinyinStream**.

## What It Includes

- **System Tray / Menu Bar App:** Launches or attaches to your local PinyinStream sidecar (`127.0.0.1:8766`) without ever killing an externally started daemon, serializes start/stop/restart lifecycle calls, verifies `/health` readiness (`ok == true` and `service == "pinyin-stream-sidecar"`), hides cleanly to tray on window close, and tears down only its own child process on quit.
- **4-Step Guided Onboarding Wizard (`ui/index.html`):**
  1. **Local AI Engine:** Truthful `/health` detection (`models_ready`, server-reported version, authenticated `/state` dictionary status) and 1-click startup for `SenseVoiceSmall-int8`, `Silero VAD`, and offline `CC-CEDICT`.
  2. **Pair Your Browser Extension:** Reminds users that captioned videos already work extension-only without the companion, reads the sidecar's local OS AppData pairing token (`auth.token`) for 1-click copy, scans installed browsers, and shows live WebSocket connections strictly from `active_ws_clients`.
  3. **Languages & Superpowers:** Displays language packs (`CC-CEDICT`, `JMdict`, `KengDic`), live `AnkiConnect (:8765)` status, NVIDIA GPU detection, and OS audio-settings deep links.
  4. **All Set:** 1-click minimize to Menu Bar / System Tray.
- **Branded Assets & Styled macOS `.dmg`:** Zero-dependency generator (`scripts/generate-assets.mjs`) creates multi-resolution app icons (`32x32.png`, `128x128.png`, `128x128@2x.png`, `icon.png`, `icon.ico`) and a `1320x800` Retina macOS `.dmg` drag-and-drop background (`src-tauri/assets/dmg-background.png`).

## Zero-Prerequisite Self-Contained Runtime

Release installers (`.exe`, `.dmg`, `.AppImage`, `.deb`) are **100% self-contained for end users** — requiring **zero system Python, Git, `uv`, or FFmpeg**:

- **Bundled `uv` + `uvx` binary:** Built by `.github/workflows/release-desktop.yml` from the pinned official `uv 0.6.14` release archive (SHA-256 verified) and packaged into the Tauri bundle (`resources/bin/uv(.exe)` and `resources/bin/uvx(.exe)`). `uv` automatically provisions isolated Python 3.12 on first launch.
- **Bundled sidecar wheel & zero-`git` fallback:** Release builds stage the pure-Python `pinyin_stream_sidecar-3.2.1-py3-none-any.whl` inside `resources/wheel/` (and attach it to the GitHub Release). When no local checkout or bundled wheel is present, the fallback uses the pinned HTTPS tag archive (`https://github.com/maz00z/pinyin-stream/archive/refs/tags/v3.2.1.tar.gz#subdirectory=asr-sidecar`) — never `git+https://` — so `git` is never required on the user's machine.
- **Bundled FFmpeg:** `asr-sidecar` pulls `imageio-ffmpeg`, so no system `ffmpeg` install is needed.
- **Live Startup Telemetry:** Child `stdout`/`stderr` streams into a bounded 40-line ring buffer that drives live phase indicators (`bootstrapping_runtime` → `downloading_models` → `starting_server` → `ready` / `error`), expandable logs, and 1-click **Retry Engine** recovery in Step 1.

## Sidecar & Runtime Resolution

- **`uv` / `uvx` binary resolution order:**
  1. Bundled inside Tauri app resources (`<resource_dir>/resources/bin/uv(.exe)` / `uvx(.exe)`)
  2. OS AppData bin (`%LOCALAPPDATA%\PinyinStream\bin\uv(.exe)` on Windows; `~/Library/Application Support/PinyinStream/bin/uv` on macOS; `$XDG_DATA_HOME/pinyinstream/bin/uv` on Linux)
  3. System `PATH` fallback
- **Sidecar package lookup order:**
  1. `PINYINSTREAM_DEV_SIDECAR_DIR` environment variable (explicit local checkout override for development)
  2. Bundled `asr-sidecar/` source directory alongside the executable or OS AppData
  3. Bundled `resources/wheel/pinyin_stream_sidecar-*.whl` executed via `uvx --python 3.12 --from <wheel> pinyin-stream`
  4. Pinned zero-`git` HTTPS archive fallback (`https://github.com/maz00z/pinyin-stream/archive/refs/tags/v3.2.1.tar.gz#subdirectory=asr-sidecar`)
- **Pairing token (`auth.token`) paths:**
  - **Windows:** `%LOCALAPPDATA%\PinyinStream\auth.token`
  - **macOS:** `~/Library/Application Support/PinyinStream/auth.token`
  - **Linux:** `$XDG_DATA_HOME/pinyinstream/auth.token` (or `~/.local/share/pinyinstream/auth.token`)

## Build-From-Source Prerequisites (Developers Only)

- **Rust** (`rustup` / `cargo` 1.77+)
- **Node.js** 20+ (only needed for `@tauri-apps/cli` and `scripts/generate-assets.mjs`)
- Platform Tauri v2 prerequisites:
  - **Windows:** WebView2 Runtime + MSVC Build Tools
  - **macOS:** Xcode Command Line Tools (`xcode-select --install`)
  - **Linux:** `libwebkit2gtk-4.1-dev`, `libayatana-appindicator3-dev`, `librsvg2-dev`, `patchelf`

## Local Development & Verification

```bash
cd desktop-app

# Regenerate branded icons + Retina macOS DMG background
npm run generate-assets

# Run Rust lints (zero warnings), unit tests, and UI syntax check
npm run check

# Point at a local asr-sidecar checkout when developing
PINYINSTREAM_DEV_SIDECAR_DIR=../asr-sidecar npm run dev
```

## Building Native Installers

```bash
cd desktop-app
npm install
npm run build
```

Platform bundle outputs under `src-tauri/target/release/bundle/`:

- **Windows:** NSIS installer (`nsis/PinyinStream_3.2.1_x64-setup.exe`)
- **macOS:** Styled `.dmg` (`dmg/PinyinStream_3.2.1_*.dmg`) with custom `660x400` Finder window (`PinyinStream.app` at `(180, 190)` -> `/Applications` at `(480, 190)`)
- **Linux:** `.AppImage` and `.deb` packages
