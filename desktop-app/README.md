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

## Sidecar Resolution & Pairing Token

- **Sidecar lookup order:**
  1. `PINYINSTREAM_DEV_SIDECAR_DIR` environment variable (explicit local checkout override for development)
  2. Bundled companion runtime directory alongside the desktop executable or OS AppData
  3. Pinned `uvx` fallback (`git+https://github.com/maz00z/pinyin-stream.git@v3.2.1#subdirectory=asr-sidecar`)
- **Pairing token (`auth.token`) paths:**
  - **Windows:** `%LOCALAPPDATA%\PinyinStream\auth.token`
  - **macOS:** `~/Library/Application Support/PinyinStream/auth.token`
  - **Linux:** `$XDG_DATA_HOME/pinyinstream/auth.token` (or `~/.local/share/pinyinstream/auth.token`)

## Prerequisites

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
