(() => {
  const GITHUB_RELEASES_URL = "https://github.com/maz00z/pinyin-stream/releases";
  const SIDECAR_SERVICE_NAME = "pinyin-stream-sidecar";
  const hasTauri = Boolean(window.__TAURI__ && window.__TAURI__.core && window.__TAURI__.core.invoke);

  let currentStep = 1;
  let tokenRevealed = false;
  let startInFlight = false;
  let lastAutoExpandedError = null;
  let cachedTokenInfo = {
    available: false,
    token: null,
    masked: null,
    token_path: null,
  };
  let latestStatus = {
    sidecar_running: false,
    sidecar_version: null,
    sidecar_schema_version: null,
    auth_required: false,
    pairing_token_available: false,
    models_ready: false,
    dict_ready: false,
    active_ws_clients: 0,
    anki_connected: false,
    nvidia_gpu_detected: false,
    installed_browsers: [],
    os_platform: "other",
    sidecar_model: null,
    sidecar_detail: null,
    sidecar_owned: false,
    runtime_bundled: false,
    startup_phase: "idle",
    last_error: null,
    last_log_tail: [],
  };

  const el = (id) => document.getElementById(id);

  function setToast(message) {
    el("toastMsg").textContent = message;
  }

  function parseStrictHealth(data) {
    if (!data || typeof data !== "object") {
      return null;
    }
    if (
      typeof data.ok !== "boolean" ||
      typeof data.service !== "string" ||
      typeof data.version !== "string" ||
      typeof data.schema_version !== "number" ||
      !Number.isInteger(data.schema_version) ||
      typeof data.auth_required !== "boolean" ||
      typeof data.models_ready !== "boolean" ||
      typeof data.active_ws_clients !== "number" ||
      !Number.isInteger(data.active_ws_clients) ||
      data.active_ws_clients < 0
    ) {
      return null;
    }
    if (!data.ok || data.service !== SIDECAR_SERVICE_NAME) {
      return null;
    }
    return data;
  }

  async function invokeCommand(cmd, args = {}) {
    if (hasTauri) {
      return window.__TAURI__.core.invoke(cmd, args);
    }
    return browserPreviewFallback(cmd, args);
  }

  async function browserPreviewFallback(cmd, args) {
    if (cmd === "get_setup_status") {
      let sidecarRunning = false;
      let sidecarVersion = null;
      let sidecarSchemaVersion = null;
      let authRequired = false;
      let modelsReady = false;
      let activeWsClients = 0;
      let detail = "Browser preview mode — run inside Tauri for native OS controls";

      try {
        const resp = await fetch("http://127.0.0.1:8766/health", { cache: "no-store" });
        if (resp.ok) {
          const health = parseStrictHealth(await resp.json());
          if (health) {
            sidecarRunning = true;
            sidecarVersion = health.version.trim() || null;
            sidecarSchemaVersion = health.schema_version;
            authRequired = health.auth_required;
            modelsReady = health.models_ready;
            activeWsClients = health.active_ws_clients;
            detail = "Connected to local sidecar";
          }
        }
      } catch (_) {
      }

      return {
        ...latestStatus,
        sidecar_running: sidecarRunning,
        sidecar_version: sidecarVersion,
        sidecar_schema_version: sidecarSchemaVersion,
        auth_required: authRequired,
        pairing_token_available: false,
        models_ready: modelsReady,
        dict_ready: false,
        active_ws_clients: activeWsClients,
        sidecar_model: null,
        sidecar_detail: detail,
        runtime_bundled: false,
        startup_phase: sidecarRunning
          ? (modelsReady ? "ready" : "downloading_models")
          : "idle",
        last_error: null,
        last_log_tail: [],
        os_platform: navigator.platform.toLowerCase().includes("mac")
          ? "macos"
          : navigator.platform.toLowerCase().includes("win")
            ? "windows"
            : "linux",
      };
    }
    if (cmd === "get_pairing_token") {
      return {
        available: false,
        token: null,
        masked: null,
        token_path: null,
      };
    }
    if (cmd === "open_external_url" && args.url) {
      window.open(args.url, "_blank", "noopener,noreferrer");
      return null;
    }
    if (cmd === "hide_to_tray") {
      setToast("Preview mode: inside the desktop app this hides directly to the tray.");
      return null;
    }
    setToast(`Preview mode: '${cmd}' requires the native Tauri companion app.`);
    return null;
  }

  async function copyTextToClipboard(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch (_) {
      }
    }
    const helper = document.createElement("textarea");
    helper.value = text;
    helper.setAttribute("readonly", "");
    helper.className = "sr-copy-buffer";
    document.body.appendChild(helper);
    helper.select();
    let copied = false;
    try {
      copied = document.execCommand("copy");
    } catch (_) {
      copied = false;
    }
    document.body.removeChild(helper);
    return copied;
  }

  function renderPairingToken() {
    const chip = el("tokenStatusChip");
    const valueEl = el("pairingTokenValue");
    const copyBtn = el("copyTokenBtn");
    const toggleBtn = el("toggleTokenBtn");

    if (cachedTokenInfo && cachedTokenInfo.available && cachedTokenInfo.token) {
      chip.className = "chip emerald";
      chip.textContent = "Token Ready ✓";
      valueEl.textContent = tokenRevealed
        ? cachedTokenInfo.token
        : (cachedTokenInfo.masked || "••••••••");
      copyBtn.disabled = false;
      toggleBtn.disabled = false;
      toggleBtn.textContent = tokenRevealed ? "Hide" : "Reveal";
    } else {
      chip.className = "chip muted";
      chip.textContent = "Not generated yet";
      valueEl.textContent = hasTauri
        ? "Start Local Engine in Step 1 to generate your local pairing token."
        : "Run inside the native Tauri companion app to read your OS AppData pairing token.";
      copyBtn.disabled = true;
      toggleBtn.disabled = true;
      toggleBtn.textContent = "Reveal";
    }
  }

  async function refreshPairingToken() {
    try {
      const info = await invokeCommand("get_pairing_token");
      if (info && typeof info === "object") {
        cachedTokenInfo = info;
      }
    } catch (_) {
      cachedTokenInfo = { available: false, token: null, masked: null, token_path: null };
    }
    renderPairingToken();
  }

  function setStep(step) {
    currentStep = Math.max(1, Math.min(4, step));
    document.querySelectorAll(".step-tab").forEach((tab) => {
      const num = Number(tab.dataset.step);
      tab.classList.toggle("active", num === currentStep);
      tab.classList.toggle("done", num < currentStep);
    });
    document.querySelectorAll(".step-pane").forEach((pane) => {
      pane.classList.toggle("active", Number(pane.dataset.pane) === currentStep);
    });
    el("prevStepBtn").classList.toggle("is-hidden", currentStep === 1);
    el("nextStepBtn").textContent = currentStep === 4 ? "Hide to Tray" : "Continue";
    if (currentStep === 2) {
      refreshPairingToken();
    }
  }

  function renderStatus(status) {
    latestStatus = status;

    const platformMap = {
      windows: "Windows Desktop Companion",
      macos: "macOS Menu-Bar Companion",
      linux: "Linux Desktop Companion",
      other: "Local-First Immersion Engine",
    };
    el("platformSubtitle").textContent = platformMap[status.os_platform] || platformMap.other;

    const phase = status.startup_phase || (status.sidecar_running ? "ready" : "idle");
    const isBusyPhase =
      phase === "bootstrapping_runtime" ||
      phase === "downloading_models" ||
      phase === "starting_server";
    const isErrorPhase = phase === "error" && !status.sidecar_running;

    const globalPill = el("globalPill");
    globalPill.classList.toggle("live", status.sidecar_running);
    if (status.sidecar_running) {
      el("globalPillText").textContent = status.models_ready
        ? "Local Engine Online (:8766)"
        : "Downloading Models (:8766)";
    } else if (phase === "bootstrapping_runtime") {
      el("globalPillText").textContent = "Bootstrapping Runtime…";
    } else if (phase === "downloading_models") {
      el("globalPillText").textContent = "Downloading Models…";
    } else if (phase === "starting_server") {
      el("globalPillText").textContent = "Starting Local Engine…";
    } else if (isErrorPhase) {
      el("globalPillText").textContent = "Engine Startup Failed";
    } else {
      el("globalPillText").textContent = "Local Engine Offline";
    }

    const runtimeBadge = el("runtimeBadgeChip");
    if (status.runtime_bundled) {
      runtimeBadge.className = "chip emerald";
      runtimeBadge.textContent = "Bundled uv Runtime ✓";
    } else {
      runtimeBadge.className = "chip muted";
      runtimeBadge.textContent = "System uv Fallback";
    }

    const phaseHeadlines = {
      bootstrapping_runtime: "Bootstrapping Local Runtime…",
      downloading_models: "Downloading Local AI Models…",
      starting_server: "Starting Local Server…",
      error: "Engine Failed to Start",
    };
    el("engineHeadline").textContent = status.sidecar_running
      ? "Local Sidecar Running"
      : (phaseHeadlines[phase] || "Sidecar Not Started");

    const versionChip = el("engineVersionChip");
    if (status.sidecar_running && status.sidecar_version) {
      versionChip.className = "chip emerald";
      versionChip.textContent = `v${status.sidecar_version}`;
    } else if (status.sidecar_running) {
      versionChip.className = "chip muted";
      versionChip.textContent = "Version unreported";
    } else if (isBusyPhase) {
      versionChip.className = "chip orange";
      versionChip.textContent = "Starting";
    } else if (isErrorPhase) {
      versionChip.className = "chip orange";
      versionChip.textContent = "Error";
    } else {
      versionChip.className = "chip muted";
      versionChip.textContent = "Offline";
    }

    const phaseDetails = {
      bootstrapping_runtime:
        "Provisioning Python 3.12 and sidecar packages via uv (first run takes ~1–2 min; zero system Python or Git needed)…",
      downloading_models:
        "Downloading SenseVoiceSmall-int8, Silero VAD, and offline CC-CEDICT…",
      starting_server: "Waiting for local engine /health check on 127.0.0.1:8766…",
      error:
        "Startup interrupted. Inspect the error details below and click Retry Engine.",
    };
    el("engineDetail").textContent = status.sidecar_running
      ? (status.sidecar_detail || "Verified pinyin-stream-sidecar on 127.0.0.1:8766")
      : (phaseDetails[phase] || "Click Start Local Engine to launch PinyinStream locally.");

    const startBtn = el("startSidecarBtn");
    const retryBtn = el("retrySidecarBtn");
    if (status.sidecar_running) {
      startBtn.textContent = "Running Locally ✓";
      startBtn.disabled = true;
      retryBtn.classList.add("is-collapsed");
      retryBtn.disabled = false;
    } else if (isBusyPhase || startInFlight) {
      startBtn.textContent = "Starting…";
      startBtn.disabled = true;
      retryBtn.classList.add("is-collapsed");
    } else if (isErrorPhase) {
      startBtn.textContent = "Start Local Engine";
      startBtn.disabled = false;
      retryBtn.classList.remove("is-collapsed");
      retryBtn.disabled = false;
    } else {
      startBtn.textContent = "Start Local Engine";
      startBtn.disabled = false;
      retryBtn.classList.add("is-collapsed");
    }

    const progressWrap = el("startupProgressWrap");
    if (isBusyPhase || (startInFlight && !status.sidecar_running)) {
      progressWrap.classList.remove("is-collapsed");
      const progressLabels = {
        bootstrapping_runtime: "Phase 1/3 — Bootstrapping Python 3.12 & sidecar runtime",
        downloading_models: "Phase 2/3 — Downloading SenseVoiceSmall-int8 & dictionaries",
        starting_server: "Phase 3/3 — Starting local HTTP/WebSocket server (:8766)",
      };
      const progressChips = {
        bootstrapping_runtime: "Bootstrapping",
        downloading_models: "Downloading",
        starting_server: "Starting",
      };
      el("startupPhaseLabel").textContent =
        progressLabels[phase] || "Preparing local sidecar runtime…";
      el("startupPhaseChip").textContent = progressChips[phase] || "Starting";
    } else {
      progressWrap.classList.add("is-collapsed");
    }

    const errorBox = el("startupErrorBox");
    const errorText = el("startupErrorText");
    if (isErrorPhase && status.last_error) {
      errorBox.classList.remove("is-collapsed");
      errorText.textContent = status.last_error;
    } else {
      errorBox.classList.add("is-collapsed");
      errorText.textContent = "";
    }

    const logLines = Array.isArray(status.last_log_tail) ? status.last_log_tail : [];
    const logsDetails = el("startupLogsDetails");
    const logsCountChip = el("startupLogsCountChip");
    const logTailEl = el("startupLogTail");
    if (logLines.length > 0 || isErrorPhase) {
      logsDetails.classList.remove("is-collapsed");
      logsCountChip.textContent = `${logLines.length} ${logLines.length === 1 ? "line" : "lines"}`;
      logTailEl.textContent =
        logLines.length > 0
          ? logLines.join("\n")
          : "No process output captured before exit.";
      logTailEl.scrollTop = logTailEl.scrollHeight;
      if (isErrorPhase && status.last_error && status.last_error !== lastAutoExpandedError) {
        logsDetails.open = true;
        lastAutoExpandedError = status.last_error;
      }
    } else {
      logsDetails.classList.add("is-collapsed");
      logsCountChip.textContent = "0 lines";
      logTailEl.textContent = "";
    }

    const asrReady = status.sidecar_running && status.models_ready;
    const vadReady = status.sidecar_running && status.models_ready;
    const dictReady = status.sidecar_running && status.dict_ready;

    el("checkAsr").classList.toggle("ready", asrReady);
    el("checkAsrIcon").textContent = asrReady ? "✓" : "•";
    if (status.sidecar_model) {
      el("checkAsrDesc").textContent = `Active model: ${status.sidecar_model}`;
    } else {
      el("checkAsrDesc").textContent = "Fast local Mandarin / CJK neural transcription";
    }

    el("checkVad").classList.toggle("ready", vadReady);
    el("checkVadIcon").textContent = vadReady ? "✓" : "•";

    el("checkDict").classList.toggle("ready", dictReady);
    el("checkDictIcon").textContent = dictReady ? "✓" : "•";
    el("checkDictDesc").textContent = dictReady
      ? "CC-CEDICT loaded and ready for instant hover lookup"
      : "CC-CEDICT hover lookup & tone colors";

    const browserChips = el("browserChips");
    browserChips.replaceChildren();
    if (status.installed_browsers && status.installed_browsers.length > 0) {
      for (const browser of status.installed_browsers) {
        const chip = document.createElement("span");
        chip.className = "chip emerald";
        chip.textContent = `${browser.name} ✓`;
        browserChips.appendChild(chip);
      }
    } else {
      const emptyChip = document.createElement("span");
      emptyChip.className = "chip muted";
      emptyChip.textContent = hasTauri
        ? "No standard browser path detected — manual install still works"
        : "Detected automatically inside native desktop app";
      browserChips.appendChild(emptyChip);
    }

    const activeWsClients = Number(status.active_ws_clients || 0);
    const extConnected = status.sidecar_running && activeWsClients > 0;
    const liveBanner = el("extensionLiveBanner");
    liveBanner.classList.toggle("connected", extConnected);
    el("extensionLiveTitle").textContent = extConnected
      ? "Browser Extension Paired & Connected!"
      : "Waiting for browser extension…";
    el("extensionLiveSub").textContent = extConnected
      ? "Live WebSocket connection confirmed via /health."
      : "Copy the pairing token above into the extension popup, then open any video tab.";
    const clientsChip = el("extensionClientsChip");
    clientsChip.className = extConnected ? "chip emerald" : "chip muted";
    clientsChip.textContent = extConnected
      ? `${activeWsClients} active`
      : "0 connected";

    el("langZhTag").textContent = dictReady ? "CC-CEDICT Ready ✓" : "CC-CEDICT";

    el("ankiBadgeCard").classList.toggle("on", status.anki_connected);
    el("ankiBadgeSub").textContent = status.anki_connected
      ? "Anki desktop detected — 1-click scene clipping ready"
      : "Start Anki with AnkiConnect add-on (2055492159) to enable";
    el("ankiBadgePill").className = status.anki_connected ? "chip emerald" : "chip muted";
    el("ankiBadgePill").textContent = status.anki_connected ? "Connected ✓" : "Not Running";

    el("gpuBadgeCard").classList.toggle("on", status.nvidia_gpu_detected);
    el("gpuBadgeSub").textContent = status.nvidia_gpu_detected
      ? "NVIDIA hardware detected — ready for CUDA Whisper turbo"
      : "Running ultra-fast CPU int8 ONNX inference";
    el("gpuBadgePill").className = status.nvidia_gpu_detected ? "chip emerald" : "chip orange";
    el("gpuBadgePill").textContent = status.nvidia_gpu_detected ? "CUDA Ready ✓" : "CPU int8";

    if (status.os_platform === "linux") {
      el("audioPermDesc").textContent = "Linux PulseAudio / PipeWire capture requires no separate OS privacy prompt.";
    }

    const summaryPills = el("finalSummaryPills");
    summaryPills.replaceChildren();
    const items = [
      { ok: status.sidecar_running, label: status.sidecar_running ? "Sidecar Online" : "Sidecar Offline" },
      { ok: asrReady, label: asrReady ? "ASR Models Ready" : "Models Pending" },
      { ok: extConnected, label: extConnected ? `${activeWsClients} Extension Connected` : "Extension Not Paired Yet" },
      { ok: status.anki_connected, label: status.anki_connected ? "AnkiConnect Ready" : "Anki Offline" },
    ];
    for (const item of items) {
      const pill = document.createElement("span");
      pill.className = item.ok ? "chip emerald" : "chip muted";
      pill.textContent = item.ok ? `${item.label} ✓` : item.label;
      summaryPills.appendChild(pill);
    }
  }

  async function pollStatus() {
    try {
      const status = await invokeCommand("get_setup_status");
      if (status) {
        const tokenAvailabilityChanged =
          Boolean(status.pairing_token_available) !== Boolean(cachedTokenInfo.available);
        renderStatus(status);
        if (tokenAvailabilityChanged || (status.pairing_token_available && !cachedTokenInfo.token)) {
          await refreshPairingToken();
        }
      }
    } catch (err) {
      setToast(`Status check warning: ${err}`);
    }
  }

  document.querySelectorAll(".step-tab").forEach((tab) => {
    tab.addEventListener("click", () => setStep(Number(tab.dataset.step)));
  });

  el("prevStepBtn").addEventListener("click", () => setStep(currentStep - 1));
  el("nextStepBtn").addEventListener("click", async () => {
    if (currentStep < 4) {
      setStep(currentStep + 1);
    } else {
      await invokeCommand("hide_to_tray");
    }
  });

  async function triggerSidecarLaunch(commandName) {
    if (startInFlight) {
      return;
    }
    startInFlight = true;
    const btn = el("startSidecarBtn");
    const retryBtn = el("retrySidecarBtn");
    btn.disabled = true;
    retryBtn.disabled = true;
    btn.textContent = "Starting…";
    try {
      const outcome = await invokeCommand(commandName);
      setToast(`Sidecar status: ${outcome || "started"}`);
    } catch (err) {
      setToast(`Could not start sidecar: ${err}`);
    } finally {
      startInFlight = false;
      await pollStatus();
      await refreshPairingToken();
    }
  }

  el("startSidecarBtn").addEventListener("click", () => triggerSidecarLaunch("start_sidecar"));
  el("retrySidecarBtn").addEventListener("click", () => triggerSidecarLaunch("restart_sidecar"));

  el("copyTokenBtn").addEventListener("click", async () => {
    await refreshPairingToken();
    if (!cachedTokenInfo || !cachedTokenInfo.token) {
      setToast("No pairing token available yet — start the local engine first.");
      return;
    }
    const ok = await copyTextToClipboard(cachedTokenInfo.token);
    setToast(
      ok
        ? "Copied local pairing token to clipboard."
        : "Could not access clipboard — click Reveal to copy manually."
    );
  });

  el("toggleTokenBtn").addEventListener("click", async () => {
    if (!cachedTokenInfo || !cachedTokenInfo.token) {
      await refreshPairingToken();
    }
    tokenRevealed = !tokenRevealed;
    renderPairingToken();
  });

  el("openExtensionBtn").addEventListener("click", async () => {
    try {
      await invokeCommand("open_external_url", { url: GITHUB_RELEASES_URL });
      setToast("Opened GitHub Releases in your browser.");
    } catch (err) {
      setToast(`Failed to open releases: ${err}`);
    }
  });

  el("openReleasesFinalBtn").addEventListener("click", async () => {
    try {
      await invokeCommand("open_external_url", { url: GITHUB_RELEASES_URL });
    } catch (err) {
      setToast(`Failed to open releases: ${err}`);
    }
  });

  el("audioPermBtn").addEventListener("click", async () => {
    try {
      const result = await invokeCommand("open_audio_permissions");
      if (result === "linux_no_permission_dialog") {
        setToast("Linux does not require a separate microphone privacy dialog.");
      } else {
        setToast("Opened system audio settings.");
      }
    } catch (err) {
      setToast(`Could not open audio settings: ${err}`);
    }
  });

  el("minimizeTrayBtn").addEventListener("click", async () => {
    try {
      await invokeCommand("hide_to_tray");
    } catch (err) {
      setToast(`Hide to tray failed: ${err}`);
    }
  });

  setStep(1);
  pollStatus();
  refreshPairingToken();
  window.setInterval(pollStatus, 2000);
})();
