import {
  BackgroundResponseSchema,
  ContentResponseSchema,
  DEFAULT_SETTINGS,
  normalizeSidecarUrls,
  PinyinDisplayModeSchema,
  TargetLanguageSchema,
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
  readonly enableSiteCard: HTMLElement;
  readonly enableSiteTitle: HTMLElement;
  readonly enableSiteHint: HTMLElement;
  readonly btnEnableSite: HTMLButtonElement;
  readonly sidecarSetupCard: HTMLElement;
  readonly btnSetupFromCard: HTMLButtonElement;
  readonly btnReconnectSidecar: HTMLButtonElement;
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
  readonly toggleTabAudio: HTMLInputElement;
  readonly toggleLiveSpeakerAudio: HTMLInputElement;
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
  readonly selectTargetLanguage: HTMLSelectElement;
  readonly selectPinyinMode: HTMLSelectElement;
  readonly rangeOverlayBottom: HTMLInputElement;
  readonly valueOverlayBottom: HTMLElement;
  readonly rangeFsOverlayBottom: HTMLInputElement;
  readonly valueFsOverlayBottom: HTMLElement;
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
  readonly inputSidecarToken: HTMLInputElement;
  readonly btnSaveSidecarToken: HTMLButtonElement;
  readonly inputWyzieKey: HTMLInputElement;
  readonly btnSaveWyzie: HTMLButtonElement;
  readonly btnRecover: HTMLButtonElement;
  readonly btnNext: HTMLButtonElement;
  readonly btnOpenSetup: HTMLButtonElement;
  readonly btnCopyDebug: HTMLButtonElement;
  readonly btnDisableSite: HTMLButtonElement;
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
    enableSiteCard: requireElement("enable-site-card", HTMLElement),
    enableSiteTitle: requireElement("enable-site-title", HTMLElement),
    enableSiteHint: requireElement("enable-site-hint", HTMLElement),
    btnEnableSite: requireElement("btn-enable-site", HTMLButtonElement),
    sidecarSetupCard: requireElement("sidecar-setup-card", HTMLElement),
    btnSetupFromCard: requireElement("btn-setup-from-card", HTMLButtonElement),
    btnReconnectSidecar: requireElement("btn-reconnect-sidecar", HTMLButtonElement),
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
    toggleTabAudio: requireElement("toggle-tab-audio", HTMLInputElement),
    toggleLiveSpeakerAudio: requireElement("toggle-live-speaker-audio", HTMLInputElement),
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
    selectTargetLanguage: requireElement("select-target-language", HTMLSelectElement),
    selectPinyinMode: requireElement("select-pinyin-mode", HTMLSelectElement),
    rangeOverlayBottom: requireElement("range-overlay-bottom", HTMLInputElement),
    valueOverlayBottom: requireElement("value-overlay-bottom", HTMLElement),
    rangeFsOverlayBottom: requireElement("range-fs-overlay-bottom", HTMLInputElement),
    valueFsOverlayBottom: requireElement("value-fs-overlay-bottom", HTMLElement),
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
    inputSidecarToken: requireElement("input-sidecar-token", HTMLInputElement),
    btnSaveSidecarToken: requireElement("btn-save-sidecar-token", HTMLButtonElement),
    inputWyzieKey: requireElement("input-wyzie-key", HTMLInputElement),
    btnSaveWyzie: requireElement("btn-save-wyzie", HTMLButtonElement),
    btnRecover: requireElement("btn-recover", HTMLButtonElement),
    btnNext: requireElement("btn-next", HTMLButtonElement),
    btnOpenSetup: requireElement("btn-open-setup", HTMLButtonElement),
    btnCopyDebug: requireElement("btn-copy-debug", HTMLButtonElement),
    btnDisableSite: requireElement("btn-disable-site", HTMLButtonElement),
    feedback: requireElement("feedback", HTMLElement)
  };
}

interface ActiveTabInfo {
  readonly tabId: number;
  readonly url: URL | null;
}

async function getActiveTabInfo(): Promise<ActiveTabInfo | null> {
  const tabs = await webext.tabs.query({ active: true, currentWindow: true });
  const tab = tabs[0];
  if (tab?.id === undefined) {
    return null;
  }
  let parsedUrl: URL | null = null;
  if (
    typeof tab.url === "string" &&
    (tab.url.startsWith("http://") || tab.url.startsWith("https://"))
  ) {
    try {
      parsedUrl = new URL(tab.url);
    } catch {
      parsedUrl = null;
    }
  }
  return { tabId: tab.id, url: parsedUrl };
}

async function getActiveTabId(): Promise<number | null> {
  const info = await getActiveTabInfo();
  return info?.tabId ?? null;
}

let cachedVideoFrameId: number | null = null;

function probeFrameHasVideo(): boolean {
  const visited = new Set<Node>();
  const hasVideoIn = (root: Document | ShadowRoot | Element, depth: number): boolean => {
    if (depth > 10 || visited.has(root)) {
      return false;
    }
    visited.add(root);
    if (root.querySelector("video") !== null) {
      return true;
    }
    const descendants = root.querySelectorAll("*");
    for (let i = 0; i < descendants.length; i += 1) {
      const el = descendants[i];
      if (el?.shadowRoot && hasVideoIn(el.shadowRoot, depth + 1)) {
        return true;
      }
    }
    return false;
  };
  return hasVideoIn(document, 0);
}

async function findVideoFrameId(tabId: number): Promise<number | null> {
  try {
    const results = await webext.scripting.executeScript({
      target: { tabId, allFrames: true },
      func: probeFrameHasVideo
    });
    let fallbackFrameId: number | null = null;
    for (const entry of results) {
      if (entry.result === true) {
        if (entry.frameId !== 0) {
          return entry.frameId;
        }
        fallbackFrameId = entry.frameId;
      }
    }
    return fallbackFrameId;
  } catch {
    return null;
  }
}

async function sendMessageToTabFrame(
  tabId: number,
  request: ContentRequest,
  frameId?: number
): Promise<{
  readonly ok: boolean;
  readonly diagnostics: DiagnosticsSnapshot | null;
  readonly message: string;
} | null> {
  try {
    const raw =
      frameId !== undefined
        ? await webext.tabs.sendMessage(tabId, request, { frameId })
        : await webext.tabs.sendMessage(tabId, request);
    const parsed = ContentResponseSchema.safeParse(raw);
    if (!parsed.success) {
      return null;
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
    return null;
  }
}

async function sendToActiveTab(
  request: ContentRequest
): Promise<{ readonly ok: boolean; readonly diagnostics: DiagnosticsSnapshot | null; readonly message: string }> {
  const tabId = await getActiveTabId();
  if (tabId === null) {
    return { ok: false, diagnostics: null, message: "" };
  }

  if (cachedVideoFrameId !== null) {
    const targeted = await sendMessageToTabFrame(tabId, request, cachedVideoFrameId);
    if (targeted !== null) {
      if (request.type === "update_settings" && cachedVideoFrameId !== 0) {
        void sendMessageToTabFrame(tabId, request, 0);
      }
      return targeted;
    }
    cachedVideoFrameId = null;
  }

  const primary = await sendMessageToTabFrame(tabId, request);
  if (primary !== null && (!primary.diagnostics || primary.diagnostics.hasVideo)) {
    return primary;
  }

  const videoFrameId = await findVideoFrameId(tabId);
  if (videoFrameId !== null) {
    const childResult = await sendMessageToTabFrame(tabId, request, videoFrameId);
    if (childResult !== null) {
      cachedVideoFrameId = videoFrameId;
      if (request.type === "update_settings" && videoFrameId !== 0) {
        void sendMessageToTabFrame(tabId, request, 0);
      }
      return childResult;
    }
  }

  return primary ?? { ok: false, diagnostics: null, message: "" };
}

async function loadRegisteredCustomOrigins(): Promise<string[]> {
  try {
    const raw: unknown = await webext.runtime.sendMessage({
      type: "list_custom_origins"
    } satisfies BackgroundRequest);
    const parsed = BackgroundResponseSchema.safeParse(raw);
    if (parsed.success && parsed.data.ok && parsed.data.customOrigins) {
      return parsed.data.customOrigins;
    }
  } catch {
    return [];
  }
  return [];
}

function isCustomOriginEnabled(url: URL | null, customOrigins: readonly string[]): boolean {
  if (!url) {
    return false;
  }
  return customOrigins.includes(`${url.origin}/*`);
}

function applySettingsToInputs(el: PopupElements, settings: UserSettings): void {
  el.toggleTheater.checked = settings.theaterMode;
  el.toggleHideSidebar.checked = settings.hideSidebar;
  el.toggleWatchdog.checked = settings.stallRecovery;
  el.toggleAutoplay.checked = settings.autoplayNext;
  el.toggleResume.checked = settings.autoResume;
  el.toggleLiveAsr.checked = settings.liveAsrEnabled;
  el.toggleTabAudio.checked = settings.tabAudioEnabled;
  el.toggleLiveSpeakerAudio.checked = settings.liveSpeakerAudioEnabled;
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
  el.selectTargetLanguage.value = settings.targetLanguage;
  el.selectPinyinMode.value = settings.pinyinMode;
  el.rangeOverlayBottom.value = String(Math.round(settings.overlayBottomPct));
  el.valueOverlayBottom.textContent = `${Math.round(settings.overlayBottomPct)}%`;
  el.rangeFsOverlayBottom.value = String(Math.round(settings.fullscreenOverlayBottomPct));
  el.valueFsOverlayBottom.textContent = `${Math.round(settings.fullscreenOverlayBottomPct)}%`;
  el.inputSidecarUrl.value = settings.sidecarUrl;
  el.inputSidecarToken.value = settings.sidecarToken;
  el.inputWyzieKey.value = settings.wyzieApiKey;
}

function readSettingsFromInputs(el: PopupElements, current: UserSettings): UserSettings {
  const langParsed = TargetLanguageSchema.safeParse(el.selectTargetLanguage.value);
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
    liveSpeakerAudioEnabled: el.toggleLiveSpeakerAudio.checked,
    tabAudioEnabled: el.toggleTabAudio.checked,
    sidecarUrl,
    sidecarToken: el.inputSidecarToken.value.trim(),
    pinyinEnabled: el.togglePinyin.checked,
    targetLanguage: langParsed.success ? langParsed.data : current.targetLanguage,
    autoSearchCaptions: el.toggleAutoSearch.checked,
    allowTranslatedCaptions: current.allowTranslatedCaptions,
    toneColors: el.toggleToneColors.checked,
    pinyinMode: modeParsed.success ? modeParsed.data : current.pinyinMode,
    subtitleOffsetSec: current.subtitleOffsetSec,
    overlayBottomPct: Math.max(2, Math.min(85, Math.round(Number(el.rangeOverlayBottom.value) || 14))),
    fullscreenOverlayBottomPct: Math.max(2, Math.min(85, Math.round(Number(el.rangeFsOverlayBottom.value) || 24))),
    wyzieApiKey: el.inputWyzieKey.value.trim(),
    hoverPauseEnabled: el.toggleHoverPause.checked,
    hoverDictEnabled: el.toggleHoverDict.checked,
    blurEnglish: el.toggleBlurEnglish.checked,
    karaokeEnabled: el.toggleKaraoke.checked,
    ankiEnabled: el.toggleAnki.checked,
    ankiDeck: deck.length > 0 ? deck : "Mandarin::Drama Mining",
    glossary: el.inputGlossary.value.trim(),
    customOrigins: current.customOrigins
  };
}

function formatSiteLabel(adapterId: string): string {
  switch (adapterId) {
    case "kisskh":
      return "Kisskh";
    case "youtube":
      return "YouTube";
    case "netflix":
      return "Netflix";
    default:
      return "Video";
  }
}

function renderDiagnostics(
  el: PopupElements,
  diag: DiagnosticsSnapshot | null,
  activeTabUrl: URL | null,
  isCustomSite: boolean
): void {
  el.btnDisableSite.hidden = !isCustomSite;
  if (!diag) {
    el.statusDot.dataset["state"] = "idle";
    el.statusText.textContent = activeTabUrl
      ? `Not yet active on ${activeTabUrl.hostname}`
      : "Open YouTube, Netflix, Kisskh, Bilibili, Viki, iQIYI, or any video site";
    el.enableSiteCard.hidden = activeTabUrl === null;
    if (activeTabUrl) {
      el.enableSiteTitle.textContent = `Enable on ${activeTabUrl.hostname}`;
      el.enableSiteHint.textContent =
        "Grant permission for this site to enable Pinyin overlay, hover dictionary, and clip saving.";
    }
    el.sidecarSetupCard.hidden = true;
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

  el.enableSiteCard.hidden = true;
  const usingNativeCaptions =
    diag.subtitles.activeSource === "dom_caption" ||
    diag.subtitles.activeSource === "custom_srt" ||
    diag.subtitles.activeSource === "native_zh_track";
  el.sidecarSetupCard.hidden =
    !diag.settings.liveAsrEnabled || diag.liveAsr.connected || usingNativeCaptions;

  el.metricsPanel.hidden = false;
  el.btnRecover.disabled = !diag.hasVideo;
  el.btnNext.disabled = !diag.supportsAutoplayNext || diag.nextEpisode === null;
  el.btnSaveClip.disabled = !diag.hasVideo;
  el.btnPreviewPinyin.disabled = !diag.hasVideo;
  el.btnFindSubs.disabled = !diag.hasVideo || diag.subtitles.pipelineStatus === "searching";
  el.btnFindSubs.textContent =
    diag.subtitles.pipelineStatus === "searching" ? "Searching..." : "Find .srt";

  const isStalled = diag.watchdog.stalledMs >= 3_000;
  const siteLabel = formatSiteLabel(diag.siteAdapterId);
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
    if (diag.liveAsr.transportMode === "http_readonly") {
      el.liveAsrHint.textContent = `HTTP receive-only fallback (${diag.liveAsr.modelName ?? "SenseVoice"})`;
    } else if (diag.liveAsr.lookahead.state === "ready" && diag.liveAsr.lookahead.detail.length > 0) {
      el.liveAsrHint.textContent = `Lookahead: ${diag.liveAsr.lookahead.detail}`;
    } else if (diag.liveAsr.lookahead.state === "fetching") {
      el.liveAsrHint.textContent = diag.liveAsr.lookahead.detail || "Pre-transcribing ahead...";
    } else {
      const lat = diag.liveAsr.lastLatencyMs !== null ? ` • ${diag.liveAsr.lastLatencyMs}ms` : "";
      el.liveAsrHint.textContent = `Connected: ${diag.liveAsr.modelName ?? "SenseVoice"}${lat}`;
    }
  } else {
    el.liveAsrHint.textContent =
      diag.liveAsr.lastError ?? "Offline — open Guided setup to connect";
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

  if (diag.subtitles.activeSource === "dom_caption") {
    el.subStatus.textContent = "Site DOM captions active • 0ms";
  } else if (diag.subtitles.activeSource === "lookahead") {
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
      : "Open Guided setup for 0ms AI captions, or load an .srt file";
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
  const tabButtons = Array.from(document.querySelectorAll<HTMLButtonElement>(".tab-btn[data-tab]"));
  const tabPanels = Array.from(document.querySelectorAll<HTMLElement>(".tab-panel[data-panel]"));
  const activateTab = (tabName: string): void => {
    for (const btn of tabButtons) {
      const active = btn.dataset["tab"] === tabName;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
    }
    for (const panel of tabPanels) {
      panel.hidden = panel.dataset["panel"] !== tabName;
    }
  };
  for (const btn of tabButtons) {
    btn.addEventListener("click", () => {
      const target = btn.dataset["tab"];
      if (target) {
        activateTab(target);
      }
    });
  }

  const el = getElements();
  let latestDiagnostics: DiagnosticsSnapshot | null = null;
  let currentSettings: UserSettings = DEFAULT_SETTINGS;
  const tabInfo = await getActiveTabInfo();
  const activeTabUrl = tabInfo?.url ?? null;
  let customOrigins = await loadRegisteredCustomOrigins();

  try {
    currentSettings = await loadSettings();
  } catch {
    currentSettings = DEFAULT_SETTINGS;
  }
  if (customOrigins.length === 0 && currentSettings.customOrigins.length > 0) {
    customOrigins = [...currentSettings.customOrigins];
  }
  applySettingsToInputs(el, currentSettings);

  const initialRes = await sendToActiveTab({ type: "get_diagnostics" });
  latestDiagnostics = initialRes.diagnostics;
  if (latestDiagnostics) {
    currentSettings = latestDiagnostics.settings;
    applySettingsToInputs(el, currentSettings);
  }
  const refreshView = (url: URL | null = activeTabUrl): void => {
    renderDiagnostics(el, latestDiagnostics, url, isCustomOriginEnabled(url, customOrigins));
  };
  refreshView();

  const showFeedback = (msg: string): void => {
    el.feedback.textContent = msg;
    window.setTimeout(() => {
      if (el.feedback.textContent === msg) {
        el.feedback.textContent = "";
      }
    }, 2_600);
  };

  const configureLiveAsrInBackground = async (settings: UserSettings): Promise<void> => {
    const bgReq: BackgroundRequest = {
      type: "configure_live_asr",
      enabled: settings.liveAsrEnabled && settings.pinyinEnabled,
      liveSpeakerAudio:
        settings.liveAsrEnabled &&
        settings.pinyinEnabled &&
        settings.liveSpeakerAudioEnabled,
      tabAudioEnabled:
        settings.liveAsrEnabled &&
        settings.pinyinEnabled &&
        settings.tabAudioEnabled,
      sidecarUrl: settings.sidecarUrl,
      sidecarToken: settings.sidecarToken
    };
    await webext.runtime.sendMessage(bgReq).catch(() => undefined);
  };

  const onSettingChange = async (): Promise<void> => {
    currentSettings = readSettingsFromInputs(el, currentSettings);
    await saveSettings(currentSettings);
    await configureLiveAsrInBackground(currentSettings);
    const res = await sendToActiveTab({
      type: "update_settings",
      settings: currentSettings
    });
    if (res.diagnostics) {
      latestDiagnostics = res.diagnostics;
    }
    refreshView();
  };

  el.btnEnableSite.addEventListener("click", () => {
    void (async () => {
      const info = await getActiveTabInfo();
      if (!info || !info.url) {
        showFeedback("Unsupported page");
        return;
      }
      const originPattern = `${info.url.origin}/*`;
      el.btnEnableSite.disabled = true;
      el.btnEnableSite.textContent = "Enabling...";
      try {
        const granted = await webext.permissions.request({ origins: [originPattern] });
        if (!granted) {
          showFeedback("Permission declined");
          return;
        }
        const regRaw: unknown = await webext.runtime
          .sendMessage({
            type: "register_custom_origin",
            originPattern
          } satisfies BackgroundRequest)
          .catch(() => null);
        const regParsed = BackgroundResponseSchema.safeParse(regRaw);
        if (regParsed.success && regParsed.data.ok && regParsed.data.customOrigins) {
          customOrigins = regParsed.data.customOrigins;
          currentSettings = { ...currentSettings, customOrigins };
        }

        await webext.scripting.insertCSS({
          target: { tabId: info.tabId, allFrames: true },
          files: ["content.css"]
        });
        await webext.scripting.executeScript({
          target: { tabId: info.tabId, allFrames: true },
          files: ["content.js"]
        });

        cachedVideoFrameId = null;
        let diag: DiagnosticsSnapshot | null = null;
        for (let attempt = 0; attempt < 5; attempt += 1) {
          await new Promise<void>((resolve) => {
            window.setTimeout(resolve, 120);
          });
          const res = await sendToActiveTab({ type: "get_diagnostics" });
          if (res.diagnostics) {
            diag = res.diagnostics;
            break;
          }
        }
        if (diag) {
          latestDiagnostics = diag;
          currentSettings = { ...diag.settings, customOrigins };
          applySettingsToInputs(el, currentSettings);
          showFeedback(`Enabled on ${info.url.hostname}`);
        } else {
          showFeedback("Injected on this tab");
        }
        refreshView(info.url);
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Enable failed";
        showFeedback(msg.slice(0, 48));
      } finally {
        el.btnEnableSite.disabled = false;
        el.btnEnableSite.textContent = "Enable on This Site";
      }
    })();
  });

  el.btnDisableSite.addEventListener("click", () => {
    void (async () => {
      const info = await getActiveTabInfo();
      if (!info || !info.url) {
        return;
      }
      const originPattern = `${info.url.origin}/*`;
      el.btnDisableSite.disabled = true;
      try {
        const raw: unknown = await webext.runtime.sendMessage({
          type: "unregister_custom_origin",
          originPattern,
          removePermission: true
        } satisfies BackgroundRequest);
        const parsed = BackgroundResponseSchema.safeParse(raw);
        if (parsed.success && parsed.data.ok && parsed.data.customOrigins) {
          customOrigins = parsed.data.customOrigins;
        } else {
          customOrigins = customOrigins.filter((item) => item !== originPattern);
        }
        currentSettings = { ...currentSettings, customOrigins };
        cachedVideoFrameId = null;
        refreshView(info.url);
        showFeedback("Removed site — reload tab");
      } catch {
        showFeedback("Remove failed");
      } finally {
        el.btnDisableSite.disabled = false;
      }
    })();
  });

  const openGuidedSetup = (): void => {
    void webext.tabs.create({ url: webext.runtime.getURL("setup.html") });
  };

  el.btnSetupFromCard.addEventListener("click", openGuidedSetup);

  el.btnReconnectSidecar.addEventListener("click", () => {
    void (async () => {
      el.btnReconnectSidecar.disabled = true;
      el.btnReconnectSidecar.textContent = "Reconnecting...";
      try {
        await configureLiveAsrInBackground(currentSettings);
        await new Promise<void>((resolve) => {
          window.setTimeout(resolve, 500);
        });
        const res = await sendToActiveTab({ type: "get_diagnostics" });
        if (res.diagnostics) {
          latestDiagnostics = res.diagnostics;
        }
        refreshView();
        showFeedback(latestDiagnostics?.liveAsr.connected ? "Connected!" : "Still offline");
      } finally {
        el.btnReconnectSidecar.disabled = false;
        el.btnReconnectSidecar.textContent = "Reconnect";
      }
    })();
  });

  for (const control of [
    el.toggleTheater,
    el.toggleHideSidebar,
    el.toggleWatchdog,
    el.toggleAutoplay,
    el.toggleResume,
    el.toggleLiveAsr,
    el.toggleTabAudio,
    el.toggleLiveSpeakerAudio,
    el.togglePinyin,
    el.toggleAutoSearch,
    el.toggleToneColors,
    el.toggleKaraoke,
    el.toggleHoverPause,
    el.toggleHoverDict,
    el.toggleBlurEnglish,
    el.toggleAnki,
    el.selectTargetLanguage,
    el.selectPinyinMode
  ]) {
    control.addEventListener("change", () => {
      void onSettingChange();
    });
  }

  for (const slider of [
    { input: el.rangeOverlayBottom, label: el.valueOverlayBottom },
    { input: el.rangeFsOverlayBottom, label: el.valueFsOverlayBottom }
  ]) {
    slider.input.addEventListener("input", () => {
      slider.label.textContent = `${Math.round(Number(slider.input.value))}%`;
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
      showFeedback("Sidecar URL saved");
    })();
  });

  el.btnSaveSidecarToken.addEventListener("click", () => {
    void (async () => {
      await onSettingChange();
      el.inputSidecarToken.value = currentSettings.sidecarToken;
      showFeedback(currentSettings.sidecarToken.length > 0 ? "Token saved" : "Token cleared");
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
      refreshView();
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
      refreshView();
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
      refreshView();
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
      refreshView();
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
      refreshView();
      showFeedback("Previewing 8s");
    })();
  });

  el.btnClearSrt.addEventListener("click", () => {
    void (async () => {
      const res = await sendToActiveTab({ type: "clear_subtitle_file" });
      latestDiagnostics = res.diagnostics;
      refreshView();
      showFeedback("Cleared");
    })();
  });

  el.btnRecover.addEventListener("click", () => {
    void (async () => {
      const res = await sendToActiveTab({ type: "recover_now" });
      latestDiagnostics = res.diagnostics;
      refreshView();
      showFeedback("Recovery nudged");
    })();
  });

  el.btnNext.addEventListener("click", () => {
    void (async () => {
      const res = await sendToActiveTab({ type: "next_episode" });
      latestDiagnostics = res.diagnostics;
      refreshView();
      showFeedback("Switching episode");
    })();
  });

  el.btnOpenSetup.addEventListener("click", openGuidedSetup);

  el.btnCopyDebug.addEventListener("click", () => {
    void (async () => {
      const res = await sendToActiveTab({ type: "get_diagnostics" });
      latestDiagnostics = res.diagnostics ?? latestDiagnostics;
      const sanitized =
        latestDiagnostics !== null
          ? {
              ...latestDiagnostics,
              settings: {
                ...latestDiagnostics.settings,
                sidecarToken: latestDiagnostics.settings.sidecarToken.length > 0 ? "[redacted]" : "",
                wyzieApiKey: latestDiagnostics.settings.wyzieApiKey.length > 0 ? "[redacted]" : ""
              }
            }
          : { status: "no_supported_tab_connected" };
      const payload = JSON.stringify(sanitized, null, 2);
      await navigator.clipboard.writeText(payload);
      showFeedback("Copied JSON");
    })();
  });
}

void initPopup();
