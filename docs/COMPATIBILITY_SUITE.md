# PinyinStream Repeatable 10-Video Compatibility & Release QA Suite

This document defines the mandatory, repeatable pre-release verification matrix for **PinyinStream** across **Google Chrome** and **Mozilla Firefox** (and across the **Extension-Only** path vs. the **Local ASR Companion** path).

Every release candidate (`v3.2.x` / `v3.3.0+`) must execute all **10 video scenarios** plus the **4 negative, security, and persistence checks** below before publishing to Mozilla Add-ons (AMO), Chrome Web Store, or GitHub Releases.

---

## Test Environment Matrix

Record the exact environment under test at the top of each QA run:

| Dimension | Required Coverage |
| :--- | :--- |
| **Browsers** | Latest stable **Firefox** (`release/pinyin-stream-firefox.xpi`) **and** latest stable **Chrome** (`release/pinyin-stream-chrome.zip`) |
| **OS Targets** | Windows 11 x64 (fresh user profile with **zero** Python/Git/`uv`/FFmpeg installed for companion check) + macOS arm64 (or Linux x64) |
| **Extension State** | Clean browser profile per browser (no pre-existing `chrome.storage` / `browser.storage` keys) |
| **Sidecar State** | **Off** for Scenarios 1–3 and Scenario 6 (Extension-Only validation); **On** (launched via native Desktop Companion 1-click installer) for Scenarios 4–5 and 7–10 |

---

## The 10-Video Compatibility Suite

> **Selection Rules:** Use publicly reachable, family-safe videos matching each scenario criteria. Record exact URL, duration, and observed timing in the run log table at the bottom. Never substitute synthetic test pages for Scenarios 1–6.

### A. Captioned Mandarin YouTube — Extension-Only Path (3 Videos)

*Sidecar must be **stopped / uninstalled** during Scenarios 1–3 to verify zero-install activation.*

| ID | Scenario & Video Profile | Setup Path | Verification Criteria (All Must Pass) | Target SLA |
| :---: | :--- | :--- | :--- | :--- |
| **C01** | **Conversational Mandarin YouTube Vlog** (native Simplified Chinese CC track + English track, 5–15 min, clean studio/mic speech) | Extension-Only (Zero Install) | 1. Install extension and open video without installing desktop companion.<br>2. Tone-colored Pinyin `<ruby>` renders cleanly above Hanzi with zero clipping or double-rendered captions.<br>3. Hovering a word pauses playback and opens CC-CEDICT/in-browser gloss tooltip.<br>4. Pressing `E` blurs/peeks English; pressing `R` replays the active clause cleanly. | Time-to-first-Pinyin **`< 90s`** |
| **C02** | **Mandarin News / Documentary YouTube** (dense multi-syllable vocabulary, Traditional or Simplified CC track, fast speaker cadence) | Extension-Only (Zero Install) | 1. Multi-character word segmentation and tone colors render without flickering on rapid subtitle transitions.<br>2. Seeking forward (`+60s`) and backward (`-30s`) updates Pinyin cue immediately.<br>3. Fullscreen toggle preserves overlay scale, legibility, and keyboard shortcuts (`E`, `R`). | Zero dropped cues across 3 scrubs |
| **C03** | **Mandarin Drama Clip / Interview on YouTube** (two-line dialogue cues, punctuation, numbers/English loanwords mixed with Hanzi) | Extension-Only (Zero Install) | 1. Mixed ASCII/numbers and Hanzi render inline without layout corruption.<br>2. Hover-to-pause resumes reliably when pointer leaves subtitle container.<br>3. Extension popup clearly shows active caption mode without nagging to install the sidecar. | Zero console errors; clean resume |

### B. Uncaptioned / Auto-Caption-Only Mandarin YouTube — Local ASR Lookahead (2 Videos)

*Launch Desktop Companion via 1-click installer on a clean profile (bundled `uv` runtime), pair token in extension popup, then run Scenarios 4–5.*

| ID | Scenario & Video Profile | Setup Path | Verification Criteria (All Must Pass) | Target SLA |
| :---: | :--- | :--- | :--- | :--- |
| **C04** | **Uncaptioned Mandarin YouTube Video** (no human Chinese CC track, clean single-speaker speech, 5–20 min) | Local Companion (`yt-dlp` + `SenseVoiceSmall-int8`) | 1. Companion transitions cleanly through live startup phases (`bootstrapping_runtime` → `downloading_models` → `starting_server` → `ready`) with zero terminal commands.<br>2. Extension attaches via paired Bearer token and receives speculative VOD lookahead cues.<br>3. Pinyin + hover gloss + `R` clause replay work on ASR cues.<br>4. Seeking `+90s` then `-45s` triggers lookahead recovery and displays synchronized cues. | First ASR cue delivered; seek recovery **`< 15s`** on CPU |
| **C05** | **Auto-Caption-Only Mandarin Drama / Street Interview** (background OST/ambient noise, 10–30 min) | Local Companion (`yt-dlp` + `SenseVoiceSmall-int8`) | 1. Switching from YouTube auto-captions to Local ASR Lookahead yields timestamped cues without duplicate overlays.<br>2. Lookahead stays ahead of playhead during continuous 2-minute playback without stalling.<br>3. Saving a scene clip writes audio/metadata into `clips/vault.db` and returns HTTP 200. | Continuous 2 min playback with zero WS disconnect |

### C. DRM Streaming Platform — Native Subtitle Enhancement Only (1 Video)

| ID | Scenario & Video Profile | Setup Path | Verification Criteria (All Must Pass) | Target SLA |
| :---: | :--- | :--- | :--- | :--- |
| **C06** | **Netflix Mandarin Show / Drama Episode** (with native Chinese subtitle track enabled, Widevine/PlayReady DRM stream) | Extension-Only (Native Caption Enhancement ONLY) | 1. Native Netflix Chinese subtitles are enhanced in-place with tone-colored Pinyin `<ruby>`, hover-to-pause, and clause replay.<br>2. If the user opens Local ASR / Lookahead controls on Netflix, the UI displays **truthful, explicit messaging** explaining that DRM-protected streams block VOD audio extraction/lookahead (and **never** attempts DRM bypass or hangs on an infinite spinner).<br>3. Zero broken Netflix player controls in windowed and fullscreen modes. | Truthful DRM notice; zero bypass attempts |

### D. Direct HTTP MP4 / HLS VOD Videos — Generic Adapter & Opt-In Site Access (2 Videos)

| ID | Scenario & Video Profile | Setup Path | Verification Criteria (All Must Pass) | Target SLA |
| :---: | :--- | :--- | :--- | :--- |
| **C07** | **Direct HTTP `.mp4` Video Page** (HTML5 `<video src="https://.../*.mp4">`, e.g., self-hosted Jellyfin/Plex or public HTTP MP4 test page) | Generic Adapter + Opt-In `"Enable on This Site"` + Local Companion | 1. Before clicking `"Enable on This Site"`, extension injects **nothing** on the third-party origin (no `<all_urls>` grant).<br>2. Clicking `"Enable on This Site"` grants sticky per-origin access (`scripting.registerContentScripts`) and survives full page reload.<br>3. Direct HTTP range lookahead (`ffmpeg` bundled via `imageio-ffmpeg`) produces synced Pinyin captions on the `<video>` element. | Sticky across reload; synced lookahead cues |
| **C08** | **Direct HTTP HLS `.m3u8` / Custom Web Player VOD** (Video.js, JW Player, Plyr, Artplayer, Shaka, DPlayer, or iframe / open Shadow DOM player) | Generic Adapter + Opt-In `"Enable on This Site"` + Local Companion | 1. `allFrames: true` and open Shadow DOM traversal locate the active `<video>` element.<br>2. Subtitle overlay anchors cleanly inside the player container (and stays visible in fullscreen).<br>3. HLS lookahead pre-transcribes upcoming segments and recovers cleanly after scrubbing. | Correct `<video>` detection + seek recovery |

### E. Experimental Japanese & Korean Language Packs (2 Videos)

| ID | Scenario & Video Profile | Setup Path | Verification Criteria (All Must Pass) | Target SLA |
| :---: | :--- | :--- | :--- | :--- |
| **C09** | **Experimental Japanese Anime / YouTube Clip** (conversational Japanese with kanji compounds, readings, and particles) | Local Companion (`ja` pack: `fugashi` + `unidic-lite` + `JMdict`) | 1. Furigana `<ruby>` renders accurate hiragana readings above kanji (not katakana-only gibberish and not fallback stubs).<br>2. Hovering kanji/words queries offline `JMdict` (respecting `<re_restr>`/`<stagk>`/`<stagr>`/`<pos>`) and displays clean English glosses.<br>3. UI labels Japanese accurately as an **Experimental Pack**. | Accurate Furigana + live `JMdict` gloss |
| **C10** | **Experimental Korean Drama / YouTube Clip** (conversational Hangul with phonological assimilation triggers, e.g., `한국말`, `같이`, `좋다`, `국민`) | Local Companion (`ko` pack: `kiwipiepy` + `KengDic`) | 1. Revised Romanization applies NFC normalization and phonological rules (**liaison, nasalization, palatalization, and aspiration**) cleanly above Hangul.<br>2. Hovering inflected verbs/nouns lemmatizes via `kiwipiepy` and displays offline `KengDic` English glosses.<br>3. UI labels Korean accurately as an **Experimental Pack**. | Accurate phonological romanization + `KengDic` gloss |

---

## Mandatory Negative, Security & Persistence Checks

Every release QA run must also verify all 4 checks below (each is a **release blocker** if failed):

| ID | Check | Exact Verification Procedure | Pass Criterion |
| :---: | :--- | :--- | :--- |
| **N01** | **Honest Unsupported DRM / `blob:` Messaging** | Open a DRM-protected or unextractable MSE `blob:` video page with **no** compatible native captions and request Local ASR Lookahead. | UI renders a clear, honest explanation that the stream cannot be extracted for lookahead (no silent stall, no unhandled rejection, no misleading `"0ms"` claim). |
| **N02** | **`autoSearchCaptions` OFF by Default (Privacy Gate)** | Install extension into a fresh browser profile. Open DevTools Network tab (extension background + content page) and play a captioned video (C01) and an uncaptioned video (C04) **without** toggling subtitle catalog search. | `autoSearchCaptions === false` in storage; **zero** outbound requests to external third-party subtitle catalog APIs until the user explicitly opts in. |
| **N03** | **Clip Vault Persistence Across Restarts (`clips/vault.db`)** | Save a scene clip in C04/C05 via the extension/sidecar. Confirm `clips/vault.db` exists inside OS AppData (`%LOCALAPPDATA%\PinyinStream\clips\vault.db`, `~/Library/Application Support/PinyinStream/clips/vault.db`, or `~/.local/share/pinyinstream/clips/vault.db`). Quit Desktop Companion completely, relaunch it, restart the sidecar, and query `/clips` (authenticated). | Previously saved clip record and media metadata persist intact across full companion + sidecar restarts. |
| **N04** | **Localhost Auth Token Enforcement** | While sidecar is running on `127.0.0.1:8766`, issue unauthenticated `GET /state` and `POST /clip` requests (no `Authorization: Bearer` header), then issue `GET /health`. | `/health` returns `200` with `service == "pinyin-stream-sidecar"` and `auth_required == true`; unauthenticated `/state` and `/clip` return `401 Unauthorized`. |

---

## Release QA Sign-Off Template

Copy this table into the release checklist / GitHub Release PR before tagging:

```markdown
### QA Run Metadata
- **Release Tag / Commit SHA:** `vX.Y.Z` (`<commit>`)
- **Tester:** `<name>`
- **Date (UTC):** `YYYY-MM-DD`
- **Windows Test Machine:** Windows 11 x64 (Clean profile, no Python/Git/uv/FFmpeg: Yes/No)
- **Firefox Version:** `...` | **Chrome Version:** `...`

| ID | Scenario | Chrome | Firefox | Observed Metric / Notes |
| :---: | :--- | :---: | :---: | :--- |
| C01 | Captioned Mandarin YT (Vlog) | PASS / FAIL | PASS / FAIL | Activation: __s |
| C02 | Captioned Mandarin YT (News/Doc) | PASS / FAIL | PASS / FAIL | Scrubs: 3/3 ok |
| C03 | Captioned Mandarin YT (Mixed Dialogue) | PASS / FAIL | PASS / FAIL | Hover/resume ok |
| C04 | Uncaptioned Mandarin YT (Clean ASR) | PASS / FAIL | PASS / FAIL | First cue: __s, seek: __s |
| C05 | Auto-Caption Mandarin YT (OST/Noise) | PASS / FAIL | PASS / FAIL | 2 min stable + clip ok |
| C06 | Netflix Mandarin (Native Only + DRM Notice) | PASS / FAIL | PASS / FAIL | Honest DRM notice verified |
| C07 | Direct HTTP MP4 (Generic + Opt-In) | PASS / FAIL | PASS / FAIL | Sticky reload ok |
| C08 | Direct HTTP HLS / Custom Player | PASS / FAIL | PASS / FAIL | Shadow DOM / iframe ok |
| C09 | Experimental Japanese (Furigana + JMdict) | PASS / FAIL | PASS / FAIL | Reading + gloss ok |
| C10 | Experimental Korean (RR + KengDic) | PASS / FAIL | PASS / FAIL | Assimilation + gloss ok |
| N01 | Unsupported DRM / blob: Honest Message | PASS / FAIL | PASS / FAIL | Clear explanation shown |
| N02 | autoSearchCaptions Default OFF | PASS / FAIL | PASS / FAIL | 0 external subtitle calls |
| N03 | clips/vault.db Persistence in OS AppData | PASS / FAIL | PASS / FAIL | Survived full restart |
| N04 | Loopback Bearer Auth Enforcement | PASS / FAIL | PASS / FAIL | 401 without token |
```

### Release Gate Policy
- **Ship:** `10/10` scenarios + `4/4` negative/security checks **PASS** on both Firefox and Chrome.
- **Hold & Fix:** Any failure in `C01–C06`, `N01–N04`, or Windows zero-prerequisite companion launch blocks release publication.
- **Known-Issue Annotation Allowed (Non-Blocking Only With Explicit Release Note):** Site-specific upstream layout change on an external HLS player in `C08` or non-critical dictionary edge case in experimental `C09`/`C10`, provided a tracking issue is opened and disclosed honestly in `CHANGELOG.md`.
