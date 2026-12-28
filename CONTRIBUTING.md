# Contributing to PinyinStream

Contributions are welcome! PinyinStream is built with strict typing, pure functional cores, and local-first privacy guarantees so new features and site adapters can be added safely without regressions.

---

## Prerequisites

- **Node.js 20+** and `npm`
- **Python 3.12** and [`uv`](https://docs.astral.sh/uv/)
- **`ffmpeg`** on `PATH`
- **Firefox 109+**

---

## Development Setup

```powershell
# 1. Install Firefox extension dependencies
npm install

# 2. Sync Python ASR sidecar environment (includes ruff, pyright, pytest)
cd asr-sidecar
uv sync
cd ..
```

### Loading Locally in Firefox

1. Build the extension (`npm run build` or `npm run check`).
2. Start the sidecar with `.\start-asr.ps1` (or register auto-launch with `.\install-native-host.ps1`).
3. Open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on…** → select `dist/manifest.json`.

---

## Required Verification Before Opening a PR

All pull requests must pass both the TypeScript extension checks and the Python sidecar checks cleanly:

### Firefox Extension

```powershell
# TypeScript strict check + Vitest unit tests + esbuild bundle
npm run check

# Build distributable .xpi archive in release/
npm run package
```

### Python ASR Sidecar

```powershell
cd asr-sidecar
uv run ruff check . && uv run pyright && uv run pytest
```

---

## Engineering Standards

1. **Functional Core / Imperative Shell:**
   - Place pure state machines, parsers, planners, segmenters, and schemas in `src/core/` (TypeScript) or pure functions in `asr-sidecar/asr_sidecar/` (Python) with thorough unit tests.
   - Keep browser DOM manipulation, network I/O, audio capture, and subprocess calls thin and isolated in shell modules.
2. **Strict Type Safety & Boundary Validation:**
   - **TypeScript:** `strict: true`, zero `any`, validate every cross-boundary message and persisted state object with **Zod**.
   - **Python:** `pyright` in `strict` mode, zero `ruff` warnings, validate all WebSocket/HTTP payloads with **Pydantic v2** (`strict=True`).
3. **Privacy & Least-Privilege Permissions:**
   - **100% local-first:** Do not add cloud telemetry, analytics, or external API dependencies required for core transcription, dictionary lookup, or clipping.
   - **No `<all_urls>`:** Never request blanket `<all_urls>` host permissions. Scope new site support to explicit host patterns or user-granted `activeTab`/optional permissions.
   - **Port convention:** Keep the ASR sidecar on `127.0.0.1:8766` and AnkiConnect on `127.0.0.1:8765`.
4. **Bug-to-Regression Discipline:**
   - Every bug fix should include a targeted unit/regression test reproducing the failure mode.

---

## Adding a Universal Site Adapter

To add support for a new legal HTML5 video platform:

1. Implement a focused site adapter exposing video element discovery, episode/video identity (`episodeKey`), optional English `<track>` detection, and optional theater layout hooks without polluting core subtitle logic.
2. Keep the adapter pure/testable where possible and add unit tests for URL matching and metadata extraction.
3. Verify playback sync (`0ms` lookahead or streaming fallback), hover-to-define auto-pause, `S`-key scene clipping, and `E`-key English blur on a live video in Firefox.
4. Run `npm run check` and `npm run package` before submitting your PR.
