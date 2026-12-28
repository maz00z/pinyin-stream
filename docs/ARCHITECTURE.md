# PinyinStream Architecture

PinyinStream is a local-first Firefox WebExtension paired with a Python ASR & linguistic sidecar. Every design decision optimizes for **zero-lag playback synchronization**, **low cognitive load for language learners**, **strict local privacy**, and **deterministic testability**.

---

## 1. System Topology & Port Separation

```mermaid
flowchart TB
    subgraph FF["Firefox Browser Process"]
        subgraph Tab["Active Video Tab (Content Script)"]
            ADAPTER["Universal Site Adapter (YouTube / Bilibili / Viki / iQIYI / Plex / Local / Generic)"]
            HOOK["Early Media / HLS Hook"]
            OVERLAY["Subtitle Renderer + Tone Pinyin + Karaoke + Hover Dictionary"]
            CLIPUI["Scene Frame Capture + Hotkeys (T, P, R, S, E, sync offset)"]
        end

        subgraph BG["Extension Background (MV3)"]
            BRIDGE["Live ASR & Lookahead Bridge (runtime.connect Ports)"]
            NATIVE["Native Messaging Host Launcher"]
            ANKI_CLIENT["AnkiConnect Client"]
            CVERIFY["Native Subtitle CJK Verification Gate"]
        end
    end

    subgraph LOCAL["Localhost Loopback Services (127.0.0.1 Only)"]
        subgraph SIDECAR["PinyinStream Sidecar :8766"]
            WS["WebSocket + HTTP /state /define /clip"]
            LOOKAHEAD["VOD Lookahead Worker (ffmpeg -> Silero VAD -> ASR -> CTC Segmenter)"]
            STREAM["WASAPI Loopback + Streaming Zipformer Fallback"]
            WHISPER["Optional CUDA faster-whisper + Show Glossary"]
            CEDICT["Offline CC-CEDICT Longest-Match Dictionary"]
            CLIPPER["ffmpeg Exact-Clause MP3 Clipper"]
            CACHE["Atomic JSON Disk Cache (asr-sidecar/cache/)"]
        end
        ANKI["Anki Desktop + AnkiConnect :8765"]
    end

    ADAPTER --> OVERLAY
    HOOK --> ADAPTER
    OVERLAY <-->|"Persistent Port"| BRIDGE
    CLIPUI -->|"Scene Payload"| BRIDGE
    BRIDGE <-->|"ws://127.0.0.1:8766"| WS
    NATIVE -.->|"Auto-start / Stop"| SIDECAR
    BRIDGE -->|"HTTP POST 127.0.0.1:8765"| ANKI
    LOOKAHEAD --> CACHE
```

### Deliberate Port Separation (`8766` vs. `8765`)

Early prototypes bound the local ASR sidecar to port `8765`, which collides with **AnkiConnect**'s canonical default port (`127.0.0.1:8765`). In v2.0:

- **PinyinStream ASR Sidecar** binds exclusively to **`127.0.0.1:8766`** (`ws://127.0.0.1:8766` for bidirectional lookahead/caption streaming and `http://127.0.0.1:8766/*` for health, dictionary, and clip endpoints).
- **AnkiConnect** remains untouched on **`127.0.0.1:8765`**, allowing 1-key `S` scene exports to run concurrently with live ASR and VOD lookahead without port conflicts or manual Anki reconfiguration.

---

## 2. Functional Core / Imperative Shell Boundaries

Both runtimes enforce a strict separation between **pure, deterministic domain logic** (exhaustively unit-tested with zero I/O) and **thin imperative shells** (browser DOM, WebSockets, subprocesses, audio hardware, and filesystem I/O).

### Firefox Extension (Strict TypeScript + Zod)

| Layer | Directory | Responsibility |
| :--- | :--- | :--- |
| **Functional Core** | `src/core/` | Zero-DOM pure modules: Zod IPC & settings schemas (`schemas.ts`), SRT/VTT parsing + `pinyin-pro` tone annotation + binary-search cue lookup (`subtitles.ts`), 3-tier stall recovery state machine (`watchdog.ts`), CJK content verification (`caption-pipeline.ts`), episode navigation logic (`episodes.ts`), and site-adapter contracts. |
| **Content Shell** | `src/content/` | Site adapter detection, `<video>` binding, overlay rendering (tone-colored Pinyin, Word Karaoke spotlight, English blur/peek), hover-to-define popover + auto-pause, `<canvas>` video frame capture, keyboard shortcuts, and diagnostics snapshot. |
| **Background Shell** | `src/background/` | Persistent `runtime.connect()` port multiplexing to tabs, WebSocket client to `ws://127.0.0.1:8766` (with HTTP fallback), Native Messaging sidecar lifecycle management, and AnkiConnect `:8765` export requests. |
| **Page / Popup** | `src/page/`, `src/popup/` | Main-world HLS/media URL hook and compact settings/diagnostics popup UI. |

### Local ASR Sidecar (Strict Python 3.12 + Pydantic v2 + Pyright Strict)

| Layer | Module | Responsibility |
| :--- | :--- | :--- |
| **Functional Core** | `protocol.py`, `segmenter.py`, pure planners in `lookahead.py` | Strict Pydantic v2 wire contracts (`strict=True`), deterministic CTC clause segmentation (`segment_utterance_to_learner_cues`), interval merging (`merge_intervals`), lookahead scheduling (`plan_next_chunk`), boundary cue deduplication (`merge_timed_cues`), and CC-CEDICT longest-match lookup. |
| **Imperative Shell** | `server.py`, `lookahead.py` (`VodLookaheadEngine`), `engine.py`, `audio.py`, `models.py` | Loopback WebSocket/HTTP server (`:8766`), `ffmpeg` HTTP range audio slicing, Silero VAD + SenseVoiceSmall / CUDA `faster-whisper` / Streaming Zipformer inference, WASAPI loopback capture, `ffmpeg` scene `.mp3` clipping, and atomic JSON disk caching. |

---

## 3. VOD Lookahead Chunk Planner & Boundary Deduplication

Live speaker-loopback ASR suffers from an irreducible physics floor: you must wait for the actor to finish speaking before decoding, producing `1.5–2.2s` of subtitle lag and visual flicker. For VOD streams (`.mp4`, HLS, DASH, or local files), PinyinStream flips the pipeline by reading **ahead** of the playhead.

### Chunk Scheduling (`plan_next_chunk`)

The planner tracks covered timeline intervals `[(start, end), ...]` per content-hashed `episode_key` and schedules work within a rolling `120s` horizon:

| Parameter | Value | Purpose |
| :--- | :---: | :--- |
| `INITIAL_CHUNK_SEC` | `20.0s` | Fast time-to-first-caption immediately around the current playhead or after a seek. |
| `STEADY_CHUNK_SEC` | `45.0s` | Amortized `ffmpeg` + VAD + ASR throughput once playback is underway. |
| `LOOKAHEAD_HORIZON_SEC` | `120.0s` | Maintains a 2-minute decoded buffer ahead of `current_time` without over-fetching unwatched portions. |
| `BOUNDARY_OVERLAP_SEC` | `1.5s` | Prevents spoken sentences from being sliced in half at chunk edges. |
| `TARGET_SAMPLE_RATE` | `16000 Hz` | Mono `s16le` PCM streamed straight from `ffmpeg` stdout (`pipe:1`) into memory—no temporary WAV files. |

1. Adjacent or overlapping coverage ranges within `0.5s` are coalesced by `merge_intervals`.
2. When the user scrubs to an uncovered timestamp, `plan_next_chunk` immediately prioritizes a `20.0s` slice from the new playhead, then fills forward in `45.0s` slices up to `min(duration, current_time + 120.0s)`.
3. Decoded intervals and cues are persisted atomically (`.tmp` write + POSIX/Windows `replace()`) to `asr-sidecar/cache/<sha256>.json`, making rewatches and page reloads instant (`decode_ms = 0`).

### Boundary Overlap Deduplication (`merge_timed_cues`)

Each chunk starting at `start_sec > 0` actually fetches audio from `max(0.0, start_sec - 1.5s)` so utterances straddling a chunk boundary are decoded intact. When merging incoming cues into the episode timeline:

- Existing and incoming cues are sorted by `(start_sec, end_sec)`.
- Two consecutive cues are treated as boundary duplicates when they overlap significantly (`cue.start_sec < prev.end_sec - 0.25s`) and their midpoints agree within `1.25s` (`|cue_mid - prev_mid| < 1.25s`).
- Between overlapping duplicates, the merger keeps the **longer text** (preferring the complete utterance over a boundary-truncated fragment).

### Live Fallback Path

When a site uses DRM or a non-seekable live stream where `ffmpeg` cannot fetch the media stream directly, the sidecar seamlessly falls back to **Windows WASAPI loopback + Streaming Zipformer** (`~250ms` incremental latency), keeping captions working without browser CORS or DRM workarounds.

---

## 4. CTC Per-Character Learner Clause Segmenter

Raw VAD utterances of `4–6` seconds routinely yield `25–35` Hanzi characters—far too dense to read alongside spoken Mandarin. PinyinStream converts raw ASR output into broadcast-grade, single-clause learner captions using `SenseVoiceSmall`'s per-character CTC timestamps (`tokens` + `timestamps`):

```mermaid
flowchart LR
    RAW["VAD Speech Segment + Per-Char CTC Timestamps"] --> NORM["Normalize & Strip Model Tags"]
    NORM --> SPLIT1["Split on Hard (。？！?!…) & Soft (，；、,;) Punctuation"]
    SPLIT1 --> MERGE["Merge Tiny Orphans (under 4 Hanzi) & Short Breath Groups (up to 11 Hanzi, 2.8s)"]
    MERGE --> SPLIT2["Recursively Split Overlong Clauses (over 14 Hanzi)"]
    SPLIT2 --> CUES["Emit Monotonic Non-Overlapping TimedCues (min 0.75s) + Per-Char Timings"]
```

### Splitting Priority for Unpunctuated Runs (`> 14` Hanzi)

When a clause exceeds `HARD_MAX_HANZI = 14`, `_find_best_split_index` searches the balanced middle third (`[n/3, 2n/3]`) using a three-stage fallback:

1. **Mandarin Discourse & Clause Pivots:** Splits cleanly before natural pivots (`但是`, `因为`, `所以`, `如果`, `然后`, `就是`, `其实`, `而且`, `不过`, `虽然`, `可是`, `还是`, `或者`, `应该`, `觉得`, `知道`) closest to the midpoint.
2. **Acoustic Pause Detection:** If no lexical pivot is present, selects the largest inter-character timestamp gap in the CTC alignment (`gap >= 0.14s`).
3. **Balanced Midpoint:** Falls back to `n // 2` only for continuous rapid speech without pauses or pivots.

The retained character-level timing spans also drive the optional **Word Karaoke Spotlight**, highlighting each spoken syllable in lockstep with playback.

---

## 5. ASR Engine Tiers, Offline Dictionary & Scene Clipping

- **CPU Default (`SenseVoiceSmall-int8` + Silero VAD):** Fast ONNX Runtime CPU inference (`~60–100ms` per utterance), Mandarin-locked with inverse text normalization (`use_itn=True`).
- **GPU High-Accuracy Option (`faster-whisper` CUDA + Glossary):** Runs on local NVIDIA GPUs (e.g., GTX 1660) and accepts a per-show or domain character glossary (`initial_prompt`) so character names and terminology transcribe accurately instead of drifting to homophones.
- **Offline CC-CEDICT Hover Dictionary:** Loaded in memory locally for longest-match Hanzi segmentation, instant definition lookup, tone annotations, and HSK tagging—auto-pausing `<video>` on hover and resuming on mouse-out.
- **1-Key Scene Clipper (`S`):** Combines extension-side context (Hanzi, Pinyin, active English `<track>` cue, `<canvas>` frame snapshot, show/episode/timestamp metadata) with sidecar-side `ffmpeg` audio slicing (`[start_sec - 0.15s .. end_sec + 0.15s]` → `.mp3`), then writes directly to Anki via AnkiConnect (`127.0.0.1:8765`) or local storage.

---

## 6. Security, Privacy & Least-Privilege Guarantees

PinyinStream is engineered so users never have to trade privacy or browser security for AI captions:

1. **100% Local Processing:** No audio, video URLs, screenshots, transcripts, vocabulary lookups, or Anki cards are ever sent to third-party cloud APIs. Zero telemetry, zero analytics, zero accounts.
2. **Zero `<all_urls>` Permission:** The Firefox MV3 manifest avoids blanket `<all_urls>` access. Built-in adapters request only scoped host patterns for supported platforms, while custom sites use explicit user-granted `activeTab` / optional host permissions.
3. **Strict Loopback Binding & MV3 CSP:**
   - The Python sidecar binds solely to `127.0.0.1:8766` (never `0.0.0.0`), preventing LAN exposure.
   - Extension Content Security Policy (`connect-src`) explicitly restricts local network calls to `127.0.0.1:8766` (sidecar) and `127.0.0.1:8765` (AnkiConnect).
4. **Validated Boundaries:** Every WebSocket message, HTTP payload, native messaging frame, and cross-context extension message is validated against strict Zod schemas (TypeScript) and `ConfigDict(strict=True)` Pydantic v2 models (Python); malformed payloads are safely dropped.
5. **No Native Credential or Cookie Harvesting:** Audio extraction passes only minimal page origin headers needed for standard range requests; authentication cookies and browser storage are never persisted or transmitted outside Firefox.
