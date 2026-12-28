# Changelog

All notable changes to **PinyinStream** are documented in this file.

## [2.1.0] - 2026-12-29

### Added
- **Cross-Platform Sidecar (Windows, macOS, Linux):** Gated Windows-only `pyaudiowpatch` behind `sys_platform == 'win32'`, added `start-asr.sh` and `install-native-host.sh`, and exposed the `pinyin-stream` CLI entrypoint for 1-command `uvx` launches without cloning.
- **Chromium MV3 Target:** Added Chrome / Brave / Edge / Arc Manifest V3 build (`npm run build:chrome`, `release/pinyin-stream-chrome.zip`) alongside Firefox (`release/pinyin-stream-firefox.xpi`).
- **Cross-Device Sidecar URL:** Configurable sidecar endpoint in the extension popup so laptops and secondary devices can connect over LAN or Tailscale to a desktop GPU sidecar.
- **SQLite Drama Vault (`clips/vault.db`):** Upgraded local clip persistence from flat JSONL to WAL-mode SQLite with `UNIQUE` and `CHECK` invariants plus automatic migration of existing `vault.jsonl` clips.
- **Property-Based Verification (`fast-check` + `Hypothesis`):** Added randomized fuzz / mini-DST tests covering the stall watchdog state machine, cue linger behavior, sidecar URL normalization, CTC single-clause segmentation invariants, and lookahead chunk planning.
- **Launch Demo Assets:** Added copyright-free README demo GIF (`docs/assets/demo.gif`) and 1080p60 launch demo video.

### Fixed
- **Zero-Flicker Hover-Pause & Cue Linger:** Fixed CSS `[hidden]` override, added hover-freeze guard + 240ms `mouseleave` debounce + popover hover bridge, and added `0.45s` playing / `1.2s` paused cue tail linger.
- **Opt-In Live Speaker Audio:** Live WASAPI loopback is now OFF by default (toggleable in popup), freeing CPU threads for VOD Lookahead and eliminating stray live-audio flashes.
- **Lookahead Sliver Prevention:** Skipped wasteful `<15s` lookahead fetches when already `>20s` ahead of the playhead.

## [2.0.0] - 2026-12-28

### Added
- Universal Site Adapters (YouTube, Bilibili, Viki, iQIYI, Plex, local HTML5 video, Kisskh).
- Offline CC-CEDICT hover-to-define dictionary (`121,902` entries) with HSK badges and auto-pause on hover.
- 1-key Scene Clipper (`S`) with `ffmpeg` audio slicing, tab frame capture, Drama Vault, and AnkiConnect export (`127.0.0.1:8765`, sidecar moved to `:8766`).
- Word-by-word Karaoke spotlight, English subtitle blur/peek (`E`), Drama Character Glossary, optional CUDA `faster-whisper` backend, optional Streaming Zipformer live mode, and Firefox Native Messaging host.
