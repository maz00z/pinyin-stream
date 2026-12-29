(() => {
  const GITHUB_RELEASES_URL = "https://github.com/maz00z/pinyin-stream/releases";
  const SIDECAR_SERVICE_NAME = "pinyin-stream-sidecar";
  const hasTauri = Boolean(window.__TAURI__ && window.__TAURI__.core && window.__TAURI__.core.invoke);

  let currentStep = 1;
  let tokenRevealed = false;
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

    const globalPill = el("globalPill");
    globalPill.classList.toggle("live", status.sidecar_running);
    el("globalPillText").textContent = status.sidecar_running
      ? "Local Engine Online (:8766)"
      : "Local Engine Offline";

    el("engineHeadline").textContent = status.sidecar_running
      ? "Local Sidecar Running"
      : "Sidecar Not Started";
    const versionChip = el("engineVersionChip");
    if (status.sidecar_running && status.sidecar_version) {
      versionChip.className = "chip emerald";
      versionChip.textContent = `v${status.sidecar_version}`;
    } else if (status.sidecar_running) {
      versionChip.className = "chip muted";
      versionChip.textContent = "Version unreported";
    } else {
      versionChip.className = "chip muted";
      versionChip.textContent = "Offline";
    }

    el("engineDetail").textContent = status.sidecar_running
      ? (status.sidecar_detail || "Verified pinyin-stream-sidecar on 127.0.0.1:8766")
      : "Click Start Local Engine to launch PinyinStream locally.";

    const startBtn = el("startSidecarBtn");
    if (status.sidecar_running) {
      startBtn.textContent = "Running Locally ✓";
      startBtn.disabled = true;
    } else {
      startBtn.textContent = "Start Local Engine";
      startBtn.disabled = false;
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

  el("startSidecarBtn").addEventListener("click", async () => {
    const btn = el("startSidecarBtn");
    btn.disabled = true;
    btn.textContent = "Starting…";
    try {
      const outcome = await invokeCommand("start_sidecar");
      setToast(`Sidecar status: ${outcome || "started"}`);
      await pollStatus();
      await refreshPairingToken();
    } catch (err) {
      setToast(`Could not start sidecar: ${err}`);
      btn.disabled = false;
      btn.textContent = "Start Local Engine";
    }
  });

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
