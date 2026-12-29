# PinyinStream 20-Tester Activation & 7-Day Retention Study Protocol

This protocol operationalizes **Path A Gate C** (human activation & retention validation) for **PinyinStream**. Its purpose is to measure—honestly and reproducibly—whether **non-technical CJK language learners** can activate PinyinStream without developer tools, derive real study value, and voluntarily return over 7 days.

---

## 1. Study Objectives & Pre-Registered Success Thresholds

| Metric | Measurement Definition | Target Gate | Statistical Reporting Requirement |
| :--- | :--- | :---: | :--- |
| **Stage 1 Unassisted Activation** | Completes Extension-Only setup on a captioned Mandarin YouTube video (Pinyin visible + word hover + clause replay) with **zero facilitator hints** | **`≥ 16 / 20` (80%)** | Exact `k/20` + Wilson 95% CI |
| **Stage 1 Time-to-First-Pinyin** | Elapsed seconds from clicking install link to seeing tone-colored Pinyin on video | **Median `< 90s`** | Median + IQR (`P25–P75`) + range |
| **Stage 2 Companion Activation** | Completes optional Local ASR Companion install + pairing + first ASR cue on an uncaptioned Mandarin video with zero terminal usage | **`≥ 14 / 20` (70%)** | Exact `k/20` + Wilson 95% CI |
| **Stage 2 Time-to-First-ASR-Cue** | Elapsed minutes from downloading desktop installer to first live ASR caption on uncaptioned video | **Median `< 5 min`** | Median + IQR (`P25–P75`) + range |
| **7-Day Voluntary Return** | Uses PinyinStream at least once during Days 2–7 after the moderated session | **`≥ 8 / 20` (40%)** | Exact `k/20` + Wilson 95% CI |
| **7-Day Multi-Session Retention** | Completes **`≥ 3` distinct viewing sessions** (each `≥ 5 min`) across Days 1–7 | **`≥ 5 / 20` (25%)** | Exact `k/20` + Wilson 95% CI |

> **Pre-Registration Rule:** Never drop a participant who failed installation or timed out as `"outlier"` or `"user error"`. Every enrolled participant who starts Stage 1 stays in the denominator (`N = 20`).

---

## 2. Recruitment Profile (`N = 20`)

### Inclusion Criteria
- **Target Learners:** Active self-study or classroom CJK learners who watch YouTube, dramas, or online video at least twice per week:
  - **16 Mandarin learners** (HSK 1–5 equivalent) — primary cohort
  - **2 Japanese learners** (JLPT N5–N3 equivalent) + **2 Korean learners** (TOPIK I–II equivalent) — secondary experimental-pack check (still complete Stage 1 & Stage 2 on the standardized Mandarin tasks first, then optionally spend 3 minutes on their target language)
- **Non-Technical Screen (Mandatory):**
  - Does **not** work as a software engineer, DevOps engineer, or data scientist.
  - Has **no** Python, Git, `uv`, FFmpeg, or command-line package manager installed (verified at session start via quick verbal/screen check — *do not ask them to open a terminal*).
- **OS & Browser Stratification:**
  - **OS:** 12 Windows 10/11 users + 8 macOS users (Apple Silicon or Intel).
  - **Browser:** 12 Chrome users + 8 Firefox users (using their normal primary browser).

### Exclusion Criteria
- Anyone who previously tested PinyinStream or contributed to the repository.
- Devices restricted by corporate IT policies that completely block browser extension installs or unsigned local executables (note: Windows SmartScreen / macOS Gatekeeper prompts are **part of the real user experience** and must NOT be pre-bypassed before the session—record whether SmartScreen/Gatekeeper caused hesitation or drop-off).

---

## 3. Moderated Session Script (30–40 Minutes Total)

### Ground Rules for the Facilitator
1. **Think-Aloud Protocol:** Ask the participant to narrate what they expect to happen before clicking.
2. **Strict No-Coaching Rule:** Do **not** explain UI labels, tokens, or install steps while the timer is running. Only intervene if:
   - The participant explicitly asks to give up, **or**
   - Stage 1 exceeds **5 minutes** without Pinyin visible, **or**
   - Stage 2 exceeds **12 minutes** without an ASR cue visible.
   - Any assisted completion is scored as **Assisted (NOT Unassisted Pass)** for activation metrics, while still allowing the participant to continue so downstream friction is captured.
3. **Zero Terminal Rule:** If a participant ever feels forced to open PowerShell, Command Prompt, or macOS Terminal, immediately record failure mode `E_TERMINAL_REQUIRED`.

---

### Pre-Session Setup (2 min)
Read verbatim:
> *"Today we are testing PinyinStream, not you. If anything is confusing, slow, or broken, that's our product's fault—please tell us honestly as you think out loud. I won't give hints unless you get stuck and want to move on."*

Confirm screen share is active and prepare a stopwatch with lap markers.

---

### Stage 1: Extension-Only Activation on Captioned Mandarin YouTube (Target: `< 90s`, `≥ 16/20` unassisted)

**Facilitator Prompt (read verbatim):**
> *"First, imagine you found PinyinStream online and want to watch a Mandarin YouTube video with Pinyin on top of the Chinese captions. Here is the link to the extension listing [send AMO / Chrome Web Store or release install link] and a Mandarin YouTube video with Chinese captions [send standardized C01 video URL]. Please install it and try reading a few lines, checking the meaning of a word, and replaying one sentence."*

**Stopwatch Checkpoints & Scoring:**
- `t0`: Participant clicks the extension link.
- `t_install`: Extension installed and pinned/visible.
- `t_first_pinyin`: Tone-colored Pinyin `<ruby>` appears on the YouTube video (**Primary Stage 1 time = `t_first_pinyin - t0`**).
- **Task Sub-Checks (Pass/Fail):**
  1. Tone-colored Pinyin visible on video without double captions.
  2. Participant successfully hovers a Chinese word to pause and view its English gloss.
  3. Participant replays a clause (`R` key or replay control) or toggles English blur (`E`).
- **Stage 1 Unassisted Pass:** All 3 sub-checks completed with zero facilitator hints within 5 minutes.

---

### Stage 2: Optional Local ASR Companion Activation on Uncaptioned Video (Target: `< 5 min`, `≥ 14/20`)

**Facilitator Prompt (read verbatim):**
> *"Now imagine you want to watch a Mandarin video that does NOT have Chinese captions [send standardized C04 uncaptioned YouTube URL]. PinyinStream has an optional desktop companion app that runs speech recognition locally on your computer. Starting from our release page [send GitHub Releases / landing page link], please install the companion app, connect it to your browser extension, and get Pinyin captions showing on this uncaptioned video."*

**Stopwatch Checkpoints & Scoring:**
- `t0`: Participant clicks the companion download link.
- `t_installer_done`: Desktop Companion window opens after installer finishes (note any SmartScreen / Gatekeeper friction).
- `t_engine_ready`: Step 1 reaches `Local Sidecar Running` (`startup_phase == "ready"`). Record whether live progress phases (`Bootstrapping` → `Downloading` → `Starting`) kept the participant confident vs. anxious.
- `t_paired`: Participant copies the local pairing token into the extension popup and sees `Browser Extension Paired & Connected!`.
- `t_first_asr`: First ASR-generated Pinyin caption appears on the uncaptioned video (**Primary Stage 2 time = `t_first_asr - t0`**).
- **Stage 2 Pass:** Participant reaches `t_first_asr` with zero terminal commands and zero facilitator hints within 12 minutes.

---

### Immediate Post-Session Debrief (5 min)
Ask verbatim:
1. *"What was the single most confusing or frustrating moment during setup?"*
2. *"Between the browser extension alone and the desktop companion, which one would you actually keep using this week, and why?"*
3. *"Did the waiting time while the AI engine started feel understandable, or did you ever think it was frozen?"*
4. *"If you watch Netflix or another drama site, do you understand which sites support local speech recognition and which only enhance existing captions?"*

Remind the participant there is **no obligation** to keep using PinyinStream during the next 7 days—genuine natural usage is what we want to measure.

---

## 4. 7-Day Follow-Up Check-In Rubric

Send a 3-minute async check-in on **Day 7** (with an optional 10-minute video call for participants who dropped off or became heavy users):

1. **Voluntary Return Check:** *"Since our session 7 days ago, did you use PinyinStream on your own at least once? (Yes / No)"*
2. **Session Count & Duration:** *"How many separate viewing sessions of at least 5 minutes did you complete using PinyinStream over the past 7 days? (0 / 1 / 2 / 3–4 / 5+)"*
3. **Mode Used:** *"Which mode did you actually use? (Extension-only captioned videos / Local ASR companion on uncaptioned videos / Both / Neither)"*
4. **Primary Friction / Abandonment Reason (if `0` or `1` sessions):**
   - Stopped watching Mandarin videos this week (external)
   - Caption accuracy / timing was not good enough
   - Companion startup / CPU / memory felt too heavy
   - Site I wanted to watch wasn't supported (specify site)
   - Extension UI got in the way or broke player controls
   - Forgot it was installed
5. **Voluntary Local Summary Export:** Ask the participant (strictly optional) to paste the privacy-sanitized JSON summary below.

---

## 5. Privacy-Preserving Voluntary Local Session Summary JSON Template

PinyinStream collects **zero background telemetry**. Participants who consent to share structured study metrics fill in (or export) only this sanitized schema — **no URLs, no video titles, no watch history, no pairing tokens, and no PII**:

```json
{
  "schema_version": "1.0",
  "study_cohort": "v3.3.0-path-a-20-tester",
  "participant_code": "P01",
  "learner_profile": {
    "primary_language": "zh",
    "self_reported_level": "HSK3",
    "os_family": "windows",
    "browser_family": "chrome",
    "had_dev_tools_preinstalled": false
  },
  "stage1_extension_only": {
    "attempted": true,
    "unassisted_pass": true,
    "assisted_pass": false,
    "time_to_first_pinyin_sec": 54,
    "hover_lookup_ok": true,
    "clause_replay_ok": true,
    "failure_code": null
  },
  "stage2_local_companion": {
    "attempted": true,
    "unassisted_pass": true,
    "assisted_pass": false,
    "runtime_bundled": true,
    "os_security_prompt_seen": true,
    "time_to_engine_ready_sec": 138,
    "time_to_first_asr_cue_sec": 212,
    "terminal_required": false,
    "failure_code": null
  },
  "day7_followup": {
    "responded": true,
    "returned_days_2_to_7": true,
    "distinct_sessions_5min_plus": 4,
    "primary_mode_used": "both",
    "clips_saved_count": 6,
    "abandonment_code": null
  }
}
```

### Standard Failure & Drop-Off Taxonomy (`failure_code`)
Every non-pass in Stage 1 or Stage 2 **must** be assigned one primary code:

| Code | Meaning |
| :--- | :--- |
| `E_STORE_INSTALL` | Blocked or confused installing extension from AMO / Chrome Web Store / `.xpi` |
| `E_NO_CAPTIONS_VISIBLE` | Extension installed, but Pinyin overlay failed to appear or clashed with native captions |
| `E_SMART_SCREEN_GATEKEEPER` | Abandoned at Windows SmartScreen or macOS Gatekeeper warning |
| `E_RUNTIME_BOOTSTRAP` | Bundled `uv` / Python 3.12 / wheel download failed or timed out |
| `E_MODEL_DOWNLOAD` | SenseVoiceSmall-int8 / Silero VAD / CC-CEDICT download failed or stalled |
| `E_PAIRING_TOKEN` | Failed to locate, copy, or paste local pairing token into extension popup |
| `E_ASR_NO_CUES` | Engine connected, but uncaptioned video produced no usable cues within SLA |
| `E_TERMINAL_REQUIRED` | User had to open a terminal/shell to recover |
| `E_TIMEOUT_GAVE_UP` | Exceeded stage time cap or voluntarily abandoned |

---

## 6. Statistical Reporting & Honesty Rules

All published study reports (README, case study, release notes) **must** follow these reporting rules:

1. **Exact Counts + Wilson Score 95% Confidence Intervals:** Never report bare percentages without `k/N` and Wilson 95% CIs (`z = 1.959964`):

   $$\hat{p}_{\text{center}} = \frac{\hat{p} + \frac{z^2}{2n}}{1 + \frac{z^2}{n}}, \qquad \text{half-width} = \frac{z \sqrt{\frac{\hat{p}(1-\hat{p})}{n} + \frac{z^2}{4n^2}}}{1 + \frac{z^2}{n}}$$

   **Pre-Computed Wilson 95% CI Reference Table for `N = 20`:**

   | Exact `k/20` | Point Estimate | Wilson 95% CI | Gate Relevance |
   | :---: | :---: | :---: | :--- |
   | `5 / 20` | `25.0%` | `[11.2%, 46.9%]` | Minimum 7-day `≥ 3` sessions target |
   | `8 / 20` | `40.0%` | `[21.9%, 61.3%]` | Minimum 7-day return target |
   | `12 / 20` | `60.0%` | `[38.7%, 78.1%]` | Below Stage 2 target (remediate) |
   | `14 / 20` | `70.0%` | `[48.1%, 85.5%]` | Minimum Stage 2 companion target |
   | `16 / 20` | `80.0%` | `[58.4%, 91.9%]` | Minimum Stage 1 extension-only target |
   | `18 / 20` | `90.0%` | `[69.9%, 97.2%]` | Strong activation |
   | `20 / 20` | `100.0%` | `[83.9%, 100.0%]` | Perfect cohort activation |

2. **Timing Distributions:** Report **median**, **IQR (`P25–P75`)**, and **min–max** for all activation durations (cold downloads are right-skewed; mean alone is misleading).
3. **Full Failure-Mode Breakdown:** Publish a table listing every non-pass `failure_code` count and exact root cause alongside any engineering remediation taken before re-testing.
4. **No Post-Hoc Denominator Shrinkage:** If a participant fails to respond at Day 7, report both **strict intent-to-treat** (`k / 20`, treating non-responders as non-returners) and **respondent-only** (`k / n_responded`) side by side—never hide non-responders.

---

## 7. Go / Hold / Remediate Decision Gate

- **GO (Path A Validated):** All 4 quantitative targets met (`Stage 1 ≥ 16/20` with median `< 90s`; `Stage 2 ≥ 14/20` with median `< 5 min`; `7-day return ≥ 8/20`; `≥ 3 sessions ≥ 5/20`) and **zero** `E_TERMINAL_REQUIRED` failures. Proceed to broad store launch and Path B public benchmark release.
- **REMEDIATE & RE-TEST:** Any `E_RUNTIME_BOOTSTRAP`, `E_PAIRING_TOKEN`, or `E_TERMINAL_REQUIRED` failure affecting `≥ 2/20` users, or Stage 1 `< 16/20` / Stage 2 `< 14/20`. Fix the top 2 failure modes, cut a patch release, and re-run a fresh validation cohort (`N ≥ 10` for targeted fix verification, or full `N = 20` if onboarding flow changed materially).
- **HOLD / PIVOT:** Stage 1 passes (`≥ 16/20`) but 7-day return `< 5/20` due to perceived study value rather than install bugs — pause distribution expansion and prioritize comprehension/UX iteration before scaling outreach.
