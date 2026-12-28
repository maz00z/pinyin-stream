import {
  ContentResponseSchema,
  DEFAULT_SETTINGS,
  normalizeSidecarUrls,
  PinyinDisplayModeSchema,
  type BackgroundRequest,
  type ContentRequest,
  type DiagnosticsSnapshot,
  type UserSettings
} from "../core/schemas";
import { webext } from "../core/webext";
import { loadSettings, saveSettings } from "../content/storage";

interface PopupElements {
  readonly statusDot: HTMLElement;
  readonly statusText: HTMLElement;
  readonly metricsPanel: HTMLElement;
  readonly metricEpisode: HTMLElement;
  readonly metricPlayback: HTMLElement;
  readonly metricRecoveries: HTMLElement;
  readonly toggleTheater: HTMLInputElement;
  readonly toggleHideSidebar: HTMLInputElement;
  readonly toggleWatchdog: HTMLInputElement;
  readonly toggleAutoplay: HTMLInputElement;
  readonly toggleResume: HTMLInputElement;
  readonly toggleLiveAsr: HTMLInputElement;
  readonly toggleLiveAudioFallback: HTMLInputElement;
  readonly liveAsrHint: HTMLElement;
  readonly togglePinyin: HTMLInputElement;
  readonly toggleAutoSearch: HTMLInputElement;
  readonly toggleToneColors: HTMLInputElement;
  readonly toggleKaraoke: HTMLInputElement;
  readonly toggleHoverPause: HTMLInputElement;
  readonly toggleHoverDict: HTMLInputElement;
  readonly toggleBlurEnglish: HTMLInputElement;
  readonly toggleAnki: HTMLInputElement;
  readonly inputAnkiDeck: HTMLInputElement;
  readonly btnSaveAnki: HTMLButtonElement;
  readonly inputGlossary: HTMLInputElement;
  readonly btnSaveGlossary: HTMLButtonElement;
  readonly btnSaveClip: HTMLButtonElement;
  readonly selectPinyinMode: HTMLSelectElement;
  readonly subStatus: HTMLElement;
  readonly candidateRow: HTMLElement;
  readonly selectCandidate: HTMLSelectElement;
  readonly btnFindSubs: HTMLButtonElement;
  readonly inputSrtFile: HTMLInputElement;
  readonly btnPreviewPinyin: HTMLButtonElement;
  readonly btnClearSrt: HTMLButtonElement;
  readonly fallbackLinks: HTMLElement;
  readonly linkSubdl: HTMLAnchorElement;
  readonly linkSubhd: HTMLAnchorElement;
  readonly linkZimuku: HTMLAnchorElement;
  readonly inputSidecarUrl: HTMLInputElement;
  readonly btnSaveSidecarUrl: HTMLButtonElement;
  readonly inputWyzieKey: HTMLInputElement;
  readonly btnSaveWyzie: HTMLButtonElement;
  readonly btnRecover: HTMLButtonElement;
  readonly btnNext: HTMLButtonElement;
  readonly btnCopyDebug: HTMLButtonElement;
  readonly feedback: HTMLElement;
}

function requireElement<T extends HTMLElement>(id: string, ctor: new () => T): T {
  const el = document.getElementById(id);
  if (!(el instanceof ctor)) {
    throw new Error(`Missing required popup element #${id}`);
  }
  return el;
}

function getElements(): PopupElements {
  return {
    statusDot: requireElement("status-dot", HTMLElement),
    statusText: requireElement("status-text", HTMLElement),
    metricsPanel: requireElement("metrics-panel", HTMLElement),
    metricEpisode: requireElement("metric-episode", HTMLElement),
    metricPlayback: requireElement("metric-playback", HTMLElement),
    metricRecoveries: requireElement("metric-recoveries", HTMLElement),
    toggleTheater: requireElement("toggle-theater", HTMLInputElement),
    toggleHideSidebar: requireElement("toggle-hide-sidebar", HTMLInputElement),
    toggleWatchdog: requireElement("toggle-watchdog", HTMLInputElement),
    toggleAutoplay: requireElement("toggle-autoplay", HTMLInputElement),
    toggleResume: requireElement("toggle-resume", HTMLInputElement),
    toggleLiveAsr: requireElement("toggle-live-asr", HTMLInputElement),
    toggleLiveAudioFallback: requireElement("toggle-live-audio-fallback", HTMLInputElement),
    liveAsrHint: requireElement("live-asr-hint", HTMLElement),
    togglePinyin: requireElement("toggle-pinyin", HTMLInputElement),
    toggleAutoSearch: requireElement("toggle-auto-search", HTMLInputElement),
    toggleToneColors: requireElement("toggle-tone-colors", HTMLInputElement),
    toggleKaraoke: requireElement("toggle-karaoke", HTMLInputElement),
    toggleHoverPause: requireElement("toggle-hover-pause", HTMLInputElement),
    toggleHoverDict: requireElement("toggle-hover-dict", HTMLInputElement),
    toggleBlurEnglish: requireElement("toggle-blur-english", HTMLInputElement),
    toggleAnki: requireElement("toggle-anki", HTMLInputElement),
    inputAnkiDeck: requireElement("input-anki-deck", HTMLInputElement),
    btnSaveAnki: requireElement("btn-save-anki", HTMLButtonElement),
    inputGlossary: requireElement("input-glossary", HTMLInputElement),
    btnSaveGlossary: requireElement("btn-save-glossary", HTMLButtonElement),
    btnSaveClip: requireElement("btn-save-clip", HTMLButtonElement),
    selectPinyinMode: requireElement("select-pinyin-mode", HTMLSelectElement),
    subStatus: requireElement("sub-status", HTMLElement),
    candidateRow: requireElement("candidate-row", HTMLElement),
    selectCandidate: requireElement("select-candidate", HTMLSelectElement),
    btnFindSubs: requireElement("btn-find-subs", HTMLButtonElement),
    inputSrtFile: requireElement("input-srt-file", HTMLInputElement),
    btnPreviewPinyin: requireElement("btn-preview-pinyin", HTMLButtonElement),
    btnClearSrt: requireElement("btn-clear-srt", HTMLButtonElement),
    fallbackLinks: requireElement("fallback-links", HTMLElement),
    linkSubdl: requireElement("link-subdl", HTMLAnchorElement),
    linkSubhd: requireElement("link-subhd", HTMLAnchorElement),
    linkZimuku: requireElement("link-zimuku", HTMLAnchorElement),
    inputSidecarUrl: requireElement("input-sidecar-url", HTMLInputElement),
    btnSaveSidecarUrl: requireElement("btn-save-sidecar-url", HTMLButtonElement),
    inputWyzieKey: requireElement("input-wyzie-key", HTMLInputElement),
    btnSaveWyzie: requireElement("btn-save-wyzie", HTMLButtonElement),
    btnRecover: requireElement("btn-recover", HTMLButtonElement),
    btnNext: requireElement("btn-next", HTMLButtonElement),
    btnCopyDebug: requireElement("btn-copy-debug", HTMLButtonElement),
    feedback: requireElement("feedback", HTMLElement)
  };
}

async function getActiveTabId(): Promise<number | null> {
  const tabs = await webext.tabs.query({ active: true, currentWindow: true });
  return tabs[0]?.id ?? null;
}

async function sendToActiveTab(
  request: ContentRequest
): Promise<{ readonly ok: boolean; readonly diagnostics: DiagnosticsSnapshot | null; readonly message: string }> {
  const tabId = await getActiveTabId();
  if (tabId === null) {
    return { ok: false, diagnostics: null, message: "" };
  }
  try {
    const raw: unknown = await webext.tabs.sendMessage(tabId, request);
    const parsed = ContentResponseSchema.safeParse(raw);
    if (!parsed.success) {
      return { ok: false, diagnostics: null, message: "" };
    }
    if (!parsed.data.ok) {
      return { ok: false, diagnostics: null, message: parsed.data.error };
    }
    return {
      ok: true,
      diagnostics: parsed.data.diagnostics ?? null,
      message: parsed.data.message ?? ""
    };
  } catch {
    return { ok: false, diagnostics: null, message: "" };
  }
}

function applySettingsToInputs(el: PopupElements, settings: UserSettings): void {
  el.toggleTheater.checked = settings.theaterMode;
  el.toggleHideSidebar.checked = settings.hideSidebar;
  el.toggleWatchdog.checked = settings.stallRecovery;
  el.toggleAutoplay.checked = settings.autoplayNext;
  el.toggleResume.checked = settings.autoResume;
  el.toggleLiveAsr.checked = settings.liveAsrEnabled;
  el.toggleLiveAudioFallback.checked = settings.liveAudioFallbackEnabled;
  el.togglePinyin.checked = settings.pinyinEnabled;
  el.toggleAutoSearch.checked = settings.autoSearchCaptions;
  el.toggleToneColors.checked = settings.toneColors;
  el.toggleKaraoke.checked = settings.karaokeEnabled;
  el.toggleHoverPause.checked = settings.hoverPauseEnabled;
  el.toggleHoverDict.checked = settings.hoverDictEnabled;
  el.toggleBlurEnglish.checked = settings.blurEnglish;
  el.toggleAnki.checked = settings.ankiEnabled;
  el.inputAnkiDeck.value = settings.ankiDeck;
  el.inputGlossary.value = settings.glossary;
  el.selectPinyinMode.value = settings.pinyinMode;
  el.inputSidecarUrl.value = settings.sidecarUrl;
  el.inputWyzieKey.value = settings.wyzieApiKey;
}

function readSettingsFromInputs(el: PopupElements, current: UserSettings): UserSettings {
  const modeParsed = PinyinDisplayModeSchema.safeParse(el.selectPinyinMode.value);
  const deck = el.inputAnkiDeck.value.trim();
  const sidecarUrl = normalizeSidecarUrls(el.inputSidecarUrl.value).httpBaseUrl;
  return {
    theaterMode: el.toggleTheater.checked,
    hideSidebar: el.toggleHideSidebar.checked,
    stallRecovery: el.toggleWatchdog.checked,
    autoplayNext: el.toggleAutoplay.checked,
    autoResume: el.toggleResume.checked,
    liveAsrEnabled: el.toggleLiveAsr.checked,
    liveAudioFallbackEnabled: el.toggleLiveAudioFallback.checked,
    sidecarUrl,
    pinyinEnabled: el.togglePinyin.checked,
    autoSearchCaptions: el.toggleAutoSearch.checked,
    allowTranslatedCaptions: current.allowTranslatedCaptions,
    toneColors: el.toggleToneColors.checked,
    pinyinMode: modeParsed.success ? modeParsed.data : current.pinyinMode,
    subtitleOffsetSec: current.subtitleOffsetSec,
    wyzieApiKey: el.inputWyzieKey.value.trim(),
    hoverPauseEnabled: el.toggleHoverPause.checked,
    hoverDictEnabled: el.toggleHoverDict.checked,
    blurEnglish: el.toggleBlurEnglish.checked,
    karaokeEnabled: el.toggleKaraoke.checked,
    ankiEnabled: el.toggleAnki.checked,
    ankiDeck: deck.length > 0 ? deck : "Mandarin::Drama Mining",
    glossary: el.inputGlossary.value.trim()
  };
}

function renderDiagnostics(el: PopupElements, diag: DiagnosticsSnapshot | null): void {
  if (!diag) {
    el.statusDot.dataset["state"] = "idle";
    el.statusText.textContent = "Open Kisskh, YouTube, Bilibili, Viki, iQIYI, or local video";
    el.metricsPanel.hidden = true;
    el.btnRecover.disabled = true;
    el.btnNext.disabled = true;
    el.btnSaveClip.disabled = true;
    el.btnPreviewPinyin.disabled = true;
    el.btnFindSubs.disabled = true;
    el.btnClearSrt.hidden = true;
    el.candidateRow.hidden = true;
    el.fallbackLinks.hidden = true;
    return;
  }

  el.metricsPanel.hidden = false;
  el.btnRecover.disabled = !diag.hasVideo;
  el.btnNext.disabled = !diag.supportsAutoplayNext || diag.nextEpisode === null;
  el.btnSaveClip.disabled = !diag.hasVideo;
  el.btnPreviewPinyin.disabled = !diag.hasVideo;
  el.btnFindSubs.disabled = !diag.hasVideo || diag.subtitles.pipelineStatus === "searching";
  el.btnFindSubs.textContent =
    diag.subtitles.pipelineStatus === "searching" ? "Searching..." : "Find .srt";

  const isStalled = diag.watchdog.stalledMs >= 3_000;
  const siteLabel = diag.siteAdapterId === "kisskh" ? "Kisskh" : "Video";
  el.statusDot.dataset["state"] = isStalled ? "stalled" : "active";
  el.statusText.textContent = isStalled
    ? `Stalled ${Math.round(diag.watchdog.stalledMs / 1000)}s (tier ${diag.watchdog.tier}/3)`
    : diag.liveAsr.connected
      ? `Active (${siteLabel}) • ASR (${diag.liveAsr.modelName ?? "SenseVoice"})`
      : diag.theaterApplied
        ? `Active on ${siteLabel} • Theater ON`
        : `Active on ${siteLabel}`;

  if (!diag.settings.liveAsrEnabled) {
    el.liveAsrHint.textContent = "Disabled — toggle on to connect to local ASR";
  } else if (diag.liveAsr.connected) {
    if (diag.liveAsr.lookahead.state === "ready" && diag.liveAsr.lookahead.detail.length > 0) {
      el.liveAsrHint.textContent = `Lookahead: ${diag.liveAsr.lookahead.detail}`;
    } else if (diag.liveAsr.lookahead.state === "fetching") {
      el.liveAsrHint.textContent = diag.liveAsr.lookahead.detail || "Pre-transcribing ahead...";
    } else {
      const lat = diag.liveAsr.lastLatencyMs !== null ? ` • ${diag.liveAsr.lastLatencyMs}ms` : "";
      el.liveAsrHint.textContent = `Connected: ${diag.liveAsr.modelName ?? "SenseVoice"}${lat}`;
    }
  } else {
    el.liveAsrHint.textContent = diag.liveAsr.lastError ?? "Offline — start start-asr.ps1 (port 8766)";
  }

  el.metricEpisode.textContent =
    diag.currentEpisode !== null
      ? diag.totalEpisodes > 0
        ? `EP ${diag.currentEpisode} / ${diag.totalEpisodes}`
        : `EP ${diag.currentEpisode}`
      : "—";

  if (!diag.video) {
    el.metricPlayback.textContent = "No video";
  } else if (diag.video.hasError) {
    el.metricPlayback.textContent = "Error";
  } else if (diag.video.ended) {
    el.metricPlayback.textContent = "Ended";
  } else if (diag.video.paused) {
    el.metricPlayback.textContent = diag.watchdog.userPaused ? "Paused" : "Waiting";
  } else {
    el.metricPlayback.textContent = `Buf +${Math.round(diag.video.bufferedAheadSec)}s`;
  }

  el.metricRecoveries.textContent = String(diag.watchdog.recoveriesCount);

  if (diag.subtitles.activeSource === "lookahead") {
    el.subStatus.textContent = `VOD Lookahead active • 0ms lag (${diag.subtitles.lookaheadCuesCount} cues cached)`;
  } else if (diag.subtitles.activeSource === "live_asr") {
    el.subStatus.textContent = "Live audio fallback active (Lookahead warming up...)";
  } else if (diag.subtitles.pipelineMessage.length > 0) {
    el.subStatus.textContent = diag.subtitles.pipelineMessage;
  } else if (diag.subtitles.customCuesCount > 0 && diag.subtitles.customFileName) {
    el.subStatus.textContent = `Loaded: ${diag.subtitles.customFileName} (${diag.subtitles.customCuesCount} cues)`;
  } else if (diag.subtitles.activeSource === "native_zh_track") {
    el.subStatus.textContent = "Using site's native Chinese caption track";
  } else {
    el.subStatus.textContent = diag.liveAsr.connected
      ? "Live ASR ready — play video for Mandarin + Pinyin"
      : "Run start-asr.ps1 (port 8766) or drop a native .srt";
  }

  el.btnClearSrt.hidden = diag.subtitles.customCuesCount === 0;

  if (diag.subtitles.candidates.length > 1) {
    el.candidateRow.hidden = false;
    el.selectCandidate.textContent = "";
    for (const candidate of diag.subtitles.candidates) {
      const opt = document.createElement("option");
      opt.value = candidate.id;
      const tag = candidate.isTranslated ? "tr" : "native";
      opt.textContent = `[${candidate.provider}/${tag}] ${candidate.label} (${candidate.cuesCount})`;
      if (candidate.id === diag.subtitles.selectedCandidateId) {
        opt.selected = true;
      }
      el.selectCandidate.appendChild(opt);
    }
  } else {
    el.candidateRow.hidden = true;
  }

  if (diag.dramaTitle.length > 0) {
    const q = encodeURIComponent(diag.dramaTitle);
    el.linkSubdl.href = `https://subdl.com/search/${q}`;
    el.linkSubhd.href = `https://subhd.tv/search/${q}`;
    el.linkZimuku.href = `https://zimuku.org/search?q=${q}`;
    el.fallbackLinks.hidden = false;
  } else {
    el.fallbackLinks.hidden = true;
  }
}

async function initPopup(): Promise<void> {
  const el = getElements();
  let latestDiagnostics: DiagnosticsSnapshot | null = null;
  let currentSettings: UserSettings = DEFAULT_SETTINGS;

  try {
    currentSettings = await loadSettings();
  } catch {
    currentSettings = DEFAULT_SETTINGS;
  }
  applySettingsToInputs(el, currentSettings);

  const initialRes = await sendToActiveTab({ type: "get_diagnostics" });
  latestDiagnostics = initialRes.diagnostics;
  if (latestDiagnostics) {
    currentSettings = latestDiagnostics.settings;
    applySettingsToInputs(el, currentSettings);
  }
  renderDiagnostics(el, latestDiagnostics);

  const showFeedback = (msg: string): void => {
    el.feedback.textContent = msg;
    window.setTimeout(() => {
      if (el.feedback.textContent === msg) {
        el.feedback.textContent = "";
      }
    }, 2_600);
  };

  const onSettingChange = async (): Promise<void> => {
    currentSettings = readSettingsFromInputs(el, currentSettings);
    await saveSettings(currentSettings);
    const res = await sendToActiveTab({
      type: "update_settings",
      settings: currentSettings
    });
    if (res.diagnostics) {
      latestDiagnostics = res.diagnostics;
    }
    renderDiagnostics(el, latestDiagnostics);
  };

  for (const control of [
    el.toggleTheater,
    el.toggleHideSidebar,
    el.toggleWatchdog,
    el.toggleAutoplay,
    el.toggleResume,
    el.toggleLiveAsr,
    el.toggleLiveAudioFallback,
    el.togglePinyin,
    el.toggleAutoSearch,
    el.toggleToneColors,
    el.toggleKaraoke,
    el.toggleHoverPause,
    el.toggleHoverDict,
    el.toggleBlurEnglish,
    el.toggleAnki,
    el.selectPinyinMode
  ]) {
    control.addEventListener("change", () => {
      void onSettingChange();
    });
  }

  el.btnSaveGlossary.addEventListener("click", () => {
    void (async () => {
      await onSettingChange();
      showFeedback("Glossary saved");
    })();
  });

  el.btnSaveAnki.addEventListener("click", () => {
    void (async () => {
      await onSettingChange();
      showFeedback("Anki deck saved");
    })();
  });

  el.btnSaveSidecarUrl.addEventListener("click", () => {
    void (async () => {
      await onSettingChange();
      el.inputSidecarUrl.value = currentSettings.sidecarUrl;
      const bgReq: BackgroundRequest = {
        type: "configure_live_asr",
        enabled: currentSettings.liveAsrEnabled && currentSettings.pinyinEnabled,
        liveAudioFallback:
          currentSettings.liveAsrEnabled &&
          currentSettings.pinyinEnabled &&
          currentSettings.liveAudioFallbackEnabled,
        sidecarUrl: currentSettings.sidecarUrl
      };
      await webext.runtime.sendMessage(bgReq).catch(() => undefined);
      showFeedback("Sidecar URL saved");
    })();
  });

  el.btnSaveWyzie.addEventListener("click", () => {
    void (async () => {
      await onSettingChange();
      showFeedback("Key saved");
    })();
  });

  el.btnSaveClip.addEventListener("click", () => {
    void (async () => {
      el.btnSaveClip.disabled = true;
      const res = await sendToActiveTab({ type: "save_clip_now" });
      if (res.diagnostics) {
        latestDiagnostics = res.diagnostics;
      }
      renderDiagnostics(el, latestDiagnostics);
      showFeedback(res.message || (res.ok ? "Clipped!" : "Clip failed"));
    })();
  });

  el.btnFindSubs.addEventListener("click", () => {
    void (async () => {
      el.btnFindSubs.disabled = true;
      el.btnFindSubs.textContent = "Searching...";
      el.subStatus.textContent = "Searching native Chinese tracks...";
      const res = await sendToActiveTab({ type: "search_captions_now" });
      latestDiagnostics = res.diagnostics;
      renderDiagnostics(el, latestDiagnostics);
      showFeedback(
        latestDiagnostics?.subtitles.pipelineStatus === "found" ? "Captions loaded" : "Search done"
      );
    })();
  });

  el.selectCandidate.addEventListener("change", () => {
    const candidateId = el.selectCandidate.value;
    if (!candidateId) {
      return;
    }
    void (async () => {
      showFeedback("Switching...");
      const res = await sendToActiveTab({
        type: "select_caption_candidate",
        candidateId
      });
      latestDiagnostics = res.diagnostics;
      renderDiagnostics(el, latestDiagnostics);
      showFeedback("Switched track");
    })();
  });

  el.inputSrtFile.addEventListener("change", () => {
    const file = el.inputSrtFile.files?.[0];
    if (!file) {
      return;
    }
    void (async () => {
      const content = await file.text();
      const res = await sendToActiveTab({
        type: "load_subtitle_file",
        fileName: file.name,
        content
      });
      latestDiagnostics = res.diagnostics;
      if (latestDiagnostics) {
        currentSettings = latestDiagnostics.settings;
        applySettingsToInputs(el, currentSettings);
        showFeedback("Loaded subtitles");
      } else {
        showFeedback("Load failed");
      }
      renderDiagnostics(el, latestDiagnostics);
      el.inputSrtFile.value = "";
    })();
  });

  el.btnPreviewPinyin.addEventListener("click", () => {
    void (async () => {
      const res = await sendToActiveTab({ type: "preview_pinyin" });
      latestDiagnostics = res.diagnostics;
      if (latestDiagnostics) {
        currentSettings = latestDiagnostics.settings;
        applySettingsToInputs(el, currentSettings);
      }
      renderDiagnostics(el, latestDiagnostics);
      showFeedback("Previewing 8s");
    })();
  });

  el.btnClearSrt.addEventListener("click", () => {
    void (async () => {
      const res = await sendToActiveTab({ type: "clear_subtitle_file" });
      latestDiagnostics = res.diagnostics;
      renderDiagnostics(el, latestDiagnostics);
      showFeedback("Cleared");
    })();
  });

  el.btnRecover.addEventListener("click", () => {
    void (async () => {
      const res = await sendToActiveTab({ type: "recover_now" });
      latestDiagnostics = res.diagnostics;
      renderDiagnostics(el, latestDiagnostics);
      showFeedback("Recovery nudged");
    })();
  });

  el.btnNext.addEventListener("click", () => {
    void (async () => {
      const res = await sendToActiveTab({ type: "next_episode" });
      latestDiagnostics = res.diagnostics;
      renderDiagnostics(el, latestDiagnostics);
      showFeedback("Switching episode");
    })();
  });

  el.btnCopyDebug.addEventListener("click", () => {
    void (async () => {
      const res = await sendToActiveTab({ type: "get_diagnostics" });
      latestDiagnostics = res.diagnostics ?? latestDiagnostics;
      const payload = JSON.stringify(
        latestDiagnostics ?? { status: "no_supported_tab_connected" },
        null,
        2
      );
      await navigator.clipboard.writeText(payload);
      showFeedback("Copied JSON");
    })();
  });
}

void initPopup();
