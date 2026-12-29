(() => {
  const GITHUB_RELEASES_URL = "https://github.com/maz00z/pinyin-stream/releases";
  const hasTauri = Boolean(window.__TAURI__ && window.__TAURI__.core && window.__TAURI__.core.invoke);

  let currentStep = 1;
  let latestStatus = {
    sidecar_running: false,
    sidecar_version: "3.2.0",
    models_ready: false,
    dict_ready: false,
    extension_clients: 0,
    anki_connected: false,
    nvidia_gpu_detected: false,
    installed_browsers: [],
    native_host_registered: false,
    os_platform: "other",
    sidecar_model: null,
    sidecar_detail: null,
    sidecar_owned: false,
  };

  const el = (id) => document.getElementById(id);

  function setToast(message) {
    el("toastMsg").textContent = message;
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
      let dictReady = false;
      let modelsReady = false;
      let extensionClients = 0;
      let modelName = null;
      let detail = "Browser preview mode — run inside Tauri for native OS controls";

      try {
        const resp = await fetch("http://127.0.0.1:8766/state", { cache: "no-store" });
        if (resp.ok) {
          const data = await resp.json();
          sidecarRunning = true;
          dictReady = Boolean(data.dict_ready);
          modelsReady = Boolean(data.status && data.status.state !== "error");
          modelName = data.status ? data.status.model_name : "SenseVoiceSmall-int8";
          detail = data.status ? data.status.detail : "Connected to local sidecar";
          const seqActive = Number(data.seq || 0) > 0;
          const cuesActive = Number(data.lookahead_cues_count || 0) > 0;
          extensionClients = Number(data.extension_clients || data.ws_clients || (seqActive || cuesActive ? 1 : 0));
        }
      } catch (_) {
      }

      return {
        ...latestStatus,
        sidecar_running: sidecarRunning,
        models_ready: modelsReady,
        dict_ready: dictReady,
        extension_clients: extensionClients,
        sidecar_model: modelName,
        sidecar_detail: detail,
        os_platform: navigator.platform.toLowerCase().includes("mac")
          ? "macos"
          : navigator.platform.toLowerCase().includes("win")
            ? "windows"
            : "linux",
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
    el("engineVersionChip").textContent = `v${status.sidecar_version || "3.2.0"}`;
    el("engineDetail").textContent = status.sidecar_running
      ? (status.sidecar_detail || "Connected on 127.0.0.1:8766")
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

    const hostChip = el("hostStatusChip");
    hostChip.className = status.native_host_registered ? "chip emerald" : "chip muted";
    hostChip.textContent = status.native_host_registered
      ? "Native Host Registered ✓"
      : "Host not registered yet";

    const extConnected = Number(status.extension_clients || 0) > 0;
    const liveBanner = el("extensionLiveBanner");
    liveBanner.classList.toggle("connected", extConnected);
    el("extensionLiveTitle").textContent = extConnected
      ? "Browser Extension Connected!"
      : "Waiting for browser extension…";
    el("extensionLiveSub").textContent = extConnected
      ? "Live sync confirmed with your local PinyinStream sidecar."
      : "Auto-polling every 2s — open any video tab with PinyinStream enabled.";
    const clientsChip = el("extensionClientsChip");
    clientsChip.className = extConnected ? "chip emerald" : "chip muted";
    clientsChip.textContent = extConnected
      ? `${status.extension_clients} active`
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
      { ok: dictReady, label: dictReady ? "CC-CEDICT Ready" : "Dictionary Pending" },
      { ok: status.native_host_registered, label: status.native_host_registered ? "Browser Host Linked" : "Browser Host Optional" },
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
        renderStatus(status);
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
    } catch (err) {
      setToast(`Could not start sidecar: ${err}`);
      btn.disabled = false;
      btn.textContent = "Start Local Engine";
    }
  });

  el("registerHostBtn").addEventListener("click", async () => {
    try {
      const report = await invokeCommand("register_browser_hosts");
      if (report && report.targets && report.targets.length > 0) {
        setToast(`Registered native host at ${report.targets[0].manifest_path}`);
      }
      await pollStatus();
    } catch (err) {
      setToast(`Registration failed: ${err}`);
    }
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
  window.setInterval(pollStatus, 2000);
})();
