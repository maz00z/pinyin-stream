import { extractSeasonNumber } from "../core/caption-pipeline";
import { buildEpisodeKey } from "../core/episodes";
import {
  BackgroundResponseSchema,
  ContentRequestSchema,
  DEFAULT_LIVE_ASR_STATE,
  DEFAULT_SETTINGS,
  type BackgroundRequest,
  type CaptionCandidate,
  type ContentResponse,
  type DiagnosticsSnapshot,
  type LiveAsrState,
  type MediaEventEntry,
  type ResourceTimingEntry,
  type TargetLanguage,
  type UserSettings
} from "../core/schemas";
import {
  computeBufferedAheadSec,
  createWatchdogState,
  DEFAULT_WATCHDOG_CONFIG,
  stepWatchdog,
  type WatchdogState
} from "../core/watchdog";
import { addAsyncMessageListener, webext, type WebExtPort } from "../core/webext";
import { resolveSiteAdapter, type SiteAdapter } from "./adapters";
import { findDramaLayout, isEditableTarget, readBufferedRanges } from "./dom";
import {
  loadCachedCaption,
  loadReloadTimestamps,
  loadResumeRecord,
  loadSettings,
  saveCachedCaption,
  saveReloadTimestamps,
  saveResumeRecord,
  saveSettings
} from "./storage";
import { MandarinSubtitleOverlay } from "./subtitles";
import { TabAudioStreamer } from "./tab-audio";
import { ToastManager } from "./toast";

const MAX_EVENT_LOG = 30;
const MAX_MEDIA_REQUESTS = 15;
const KARAOKE_TICK_MS = 120;

function formatClock(seconds: number): string {
  const total = Math.max(0, Math.floor(seconds));
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const pad = (n: number): string => String(n).padStart(2, "0");
  return hrs > 0 ? `${hrs}:${pad(mins)}:${pad(secs)}` : `${mins}:${pad(secs)}`;
}

function classifySource(rawSrc: string): {
  readonly srcType: "blob" | "direct" | "empty";
  readonly srcHost: string | null;
} {
  if (rawSrc.length === 0) {
    return { srcType: "empty", srcHost: null };
  }
  if (rawSrc.startsWith("blob:")) {
    return { srcType: "blob", srcHost: "blob" };
  }
  try {
    const parsed = new URL(rawSrc);
    return { srcType: "direct", srcHost: parsed.host };
  } catch {
    return { srcType: "direct", srcHost: null };
  }
}

function collectRecentMediaRequests(): ResourceTimingEntry[] {
  const entries = performance.getEntriesByType("resource");
  const filtered: ResourceTimingEntry[] = [];

  for (const entry of entries) {
    if (!(entry instanceof PerformanceResourceTiming)) {
      continue;
    }
    const lower = entry.name.toLowerCase();
    const isMediaLike =
      entry.initiatorType === "video" ||
      entry.initiatorType === "xmlhttprequest" ||
      entry.initiatorType === "fetch" ||
      lower.includes(".m3u8") ||
      lower.includes(".ts") ||
      lower.includes(".m4s") ||
      lower.includes(".mp4") ||
      lower.includes("stream") ||
      lower.includes("video");

    if (!isMediaLike) {
      continue;
    }

    try {
      const parsed = new URL(entry.name);
      const segments = parsed.pathname.split("/").filter((s) => s.length > 0);
      const pathTail = segments.slice(-2).join("/") || "/";
      const statusCandidate = "responseStatus" in entry ? entry.responseStatus : null;
      const responseStatus =
        typeof statusCandidate === "number" &&
        Number.isFinite(statusCandidate) &&
        statusCandidate >= 0
          ? Math.trunc(statusCandidate)
          : null;

      filtered.push({
        host: parsed.host,
        pathTail: pathTail.slice(0, 80),
        initiatorType: entry.initiatorType,
        durationMs: Math.max(0, Math.round(entry.duration)),
        transferSize: Math.max(0, Math.round(entry.transferSize)),
        responseStatus
      });
    } catch {
      continue;
    }
  }

  return filtered.slice(-MAX_MEDIA_REQUESTS);
}

function parseCurrentUrl(): URL {
  return new URL(window.location.href);
}

function detectChildFrame(): boolean {
  try {
    return window.self !== window.top;
  } catch {
    return true;
  }
}

interface WindowWithControllerFlag {
  __kkxPinyinStreamActive?: boolean;
}

function isOwnUiNode(node: Node): boolean {
  const el = node instanceof Element ? node : node.parentElement;
  if (!el) {
    return false;
  }
  return (
    el.closest("#kkx-sub-overlay") !== null ||
    el.closest("#kkx-health-pill") !== null ||
    el.closest(".kkx-toast-host") !== null
  );
}

class PinyinStreamController {
  private readonly isChildFrame = detectChildFrame();
  private activated = false;
  private dormantObserver: MutationObserver | null = null;
  private adapter: SiteAdapter = resolveSiteAdapter(parseCurrentUrl());
  private settings: UserSettings = DEFAULT_SETTINGS;
  private watchdogState: WatchdogState = createWatchdogState();
  private liveAsrState: LiveAsrState = DEFAULT_LIVE_ASR_STATE;
  private readonly toast = new ToastManager();
  private readonly subtitles = new MandarinSubtitleOverlay();
  private readonly tabAudio = new TabAudioStreamer();
  private readonly tabAudioBlockedVideos = new WeakSet<HTMLVideoElement>();
  private tabAudioControlActive = false;
  private tabAudioControlLanguage: TargetLanguage = "zh";
  private readonly eventLog: MediaEventEntry[] = [];

  private boundVideo: HTMLVideoElement | null = null;
  private videoBindingController: AbortController | null = null;
  private hlsHooked = false;
  private lastUrl = window.location.href;
  private lastUserInteractionMs = 0;
  private userPaused = false;
  private hoverPaused = false;
  private lastProgressSavedMs = 0;
  private lastLookaheadSyncMs = 0;
  private resumedEpisodeKey: string | null = null;
  private pendingAutoPlayNextEpisode = false;
  private nextCountdownTimer: number | null = null;
  private nextCountdownRemaining = 0;
  private endedTriggeredForKey: string | null = null;
  private theaterApplied = false;
  private sidebarFound = false;
  private clipInFlight = false;

  private pipelineStatus: "idle" | "searching" | "found" | "not_found" | "error" = "idle";
  private pipelineMessage = "";
  private pipelineCandidates: readonly CaptionCandidate[] = [];
  private selectedCandidateId: string | null = null;
  private autoSearchedEpisodeKey: string | null = null;
  private liveAsrPort: WebExtPort | null = null;
  private captionRenderRafId: number | null = null;

  public async start(): Promise<void> {
    if (this.isChildFrame) {
      if (this.adapter.findVideo(document) !== null) {
        await this.activate();
        return;
      }
      this.watchForChildFrameVideo();
      return;
    }
    await this.activate();
  }

  private watchForChildFrameVideo(): void {
    const check = (): void => {
      if (this.activated) {
        return;
      }
      if (this.adapter.findVideo(document) !== null) {
        if (this.dormantObserver !== null) {
          this.dormantObserver.disconnect();
          this.dormantObserver = null;
        }
        void this.activate();
      }
    };

    const observer = new MutationObserver(() => {
      check();
    });
    const root = document.documentElement ?? document.body;
    if (root) {
      observer.observe(root, { childList: true, subtree: true });
      this.dormantObserver = observer;
    }
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", check, { once: true });
    }
    window.addEventListener("load", check, { once: true });
  }

  private async activate(): Promise<void> {
    if (this.activated) {
      return;
    }
    this.activated = true;
    if (this.dormantObserver !== null) {
      this.dormantObserver.disconnect();
      this.dormantObserver = null;
    }

    this.settings = await loadSettings();
    const reloadTimestamps = await loadReloadTimestamps();
    this.watchdogState = createWatchdogState(reloadTimestamps);

    this.subtitles.setCallbacks({
      onHoverPauseChange: (paused) => {
        this.hoverPaused = paused;
      },
      onClipRequested: () => {
        void this.saveCurrentClip();
      },
      onOverlayBottomPctChange: (isFullscreen, bottomPct) => {
        this.settings = isFullscreen
          ? { ...this.settings, fullscreenOverlayBottomPct: bottomPct }
          : { ...this.settings, overlayBottomPct: bottomPct };
        void saveSettings(this.settings);
      }
    });

    this.applyEnglishBlurClass();
    this.attachGlobalListeners();
    this.registerMessageHandler();
    this.syncDomAndVideo();
    await this.syncLiveAsrBridge();

    const observer = new MutationObserver((records) => {
      const hasExternalMutation = records.some((record) => !isOwnUiNode(record.target));
      if (!hasExternalMutation) {
        return;
      }
      this.syncDomAndVideo();
      if (this.adapter.readDomCaption && this.captionRenderRafId === null) {
        this.captionRenderRafId = window.requestAnimationFrame(() => {
          this.captionRenderRafId = null;
          this.renderSubtitles();
        });
      }
    });
    if (document.body) {
      observer.observe(document.body, {
        childList: true,
        subtree: true,
        characterData: true
      });
    }

    window.setInterval(() => {
      this.onTick();
    }, 1_000);

    window.setInterval(() => {
      this.onKaraokeTick();
    }, KARAOKE_TICK_MS);
  }

  private onKaraokeTick(): void {
    const video = this.boundVideo;
    if (
      !video ||
      video.paused ||
      !this.settings.pinyinEnabled ||
      !this.settings.karaokeEnabled
    ) {
      return;
    }
    this.subtitles.updateKaraokeHighlight(
      video.currentTime,
      this.settings.subtitleOffsetSec,
      this.settings.karaokeEnabled
    );
  }

  private applyEnglishBlurClass(): void {
    document.documentElement.classList.toggle("kkx-blur-en", this.settings.blurEnglish);
  }

  private async syncLiveAsrBridge(): Promise<void> {
    this.ensureLiveAsrPort();
    await this.refreshLiveAsrStatus();
  }

  private ensureLiveAsrPort(): void {
    if (this.liveAsrPort !== null) {
      return;
    }
    try {
      const port = webext.runtime.connect({ name: "kkx-live-asr" });
      this.liveAsrPort = port;
      port.onMessage.addListener((rawMessage: unknown) => {
        const parsed = ContentRequestSchema.safeParse(rawMessage);
        if (parsed.success) {
          void this.handleRequest(parsed.data);
        }
      });
      port.onDisconnect.addListener(() => {
        this.liveAsrPort = null;
      });
    } catch {
      this.liveAsrPort = null;
    }
  }

  private logEvent(kind: string, detail?: string): void {
    const tSec =
      this.boundVideo && Number.isFinite(this.boundVideo.currentTime)
        ? Math.round(this.boundVideo.currentTime * 10) / 10
        : 0;
    const entry: MediaEventEntry =
      detail !== undefined
        ? { tSec, at: new Date().toISOString().slice(11, 19), kind, detail }
        : { tSec, at: new Date().toISOString().slice(11, 19), kind };
    this.eventLog.push(entry);
    if (this.eventLog.length > MAX_EVENT_LOG) {
      this.eventLog.splice(0, this.eventLog.length - MAX_EVENT_LOG);
    }
  }

  private attachGlobalListeners(): void {
    window.addEventListener("message", (event) => {
      if (event.source !== window || typeof event.data !== "object" || event.data === null) {
        return;
      }
      if (!("source" in event.data) || event.data.source !== "kkx-hls-hook") {
        return;
      }
      const msgType = "type" in event.data ? event.data.type : undefined;
      if (msgType === "hls_created") {
        this.hlsHooked = true;
        const version = "version" in event.data ? String(event.data.version ?? "unknown") : "unknown";
        this.logEvent("hls_hooked", version);
      } else if (msgType === "hls_recovered") {
        this.logEvent("hls_recovered");
      }
    });

    document.addEventListener(
      "pointerdown",
      (event) => {
        if (event.target instanceof Node) {
          const host =
            this.boundVideo !== null
              ? this.adapter.findOverlayHost(document, this.boundVideo)
              : null;
          if (
            (host && host.contains(event.target)) ||
            (this.boundVideo && this.boundVideo.contains(event.target))
          ) {
            this.lastUserInteractionMs = Date.now();
          }
        }
      },
      true
    );

    document.addEventListener("keydown", (event) => {
      if (isEditableTarget(event.target)) {
        return;
      }

      if (
        event.key === " " ||
        event.key === "k" ||
        event.key === "K" ||
        event.key === "MediaPlayPause"
      ) {
        this.lastUserInteractionMs = Date.now();
        return;
      }

      if (event.ctrlKey || event.altKey || event.metaKey) {
        return;
      }

      if ((event.key === "t" || event.key === "T") && this.adapter.supportsTheater) {
        event.preventDefault();
        void this.toggleTheaterMode();
      } else if (event.key === "p" || event.key === "P") {
        event.preventDefault();
        void this.togglePinyinOverlay();
      } else if (event.key === "e" || event.key === "E") {
        event.preventDefault();
        void this.toggleBlurEnglish();
      } else if (event.key === "s" || event.key === "S") {
        if (event.isTrusted && this.boundVideo) {
          event.preventDefault();
          void this.saveCurrentClip();
        }
      } else if (event.key === "r" || event.key === "R") {
        const cueStart = this.subtitles.getLastCueStartSec();
        if (cueStart !== null && this.boundVideo) {
          event.preventDefault();
          this.boundVideo.currentTime = Math.max(0, cueStart);
          void this.boundVideo.play().catch(() => undefined);
          this.toast.show({
            id: "sub-replay",
            text: `Replaying line (${formatClock(cueStart)})`,
            tone: "info",
            durationMs: 1_200
          });
        }
      } else if (event.key === "[" || event.key === "]") {
        const delta = event.key === "[" ? -0.25 : 0.25;
        event.preventDefault();
        void this.nudgeSubtitleOffset(delta);
      }
    });
    window.addEventListener("pagehide", () => {
      this.stopTabAudio("pagehide");
      this.unbindVideo();
    });
  }

  private registerMessageHandler(): void {
    addAsyncMessageListener<ContentResponse>(
      (rawMessage: unknown): Promise<ContentResponse> | undefined => {
        const parsed = ContentRequestSchema.safeParse(rawMessage);
        if (!parsed.success) {
          return undefined;
        }
        if (
          this.isChildFrame &&
          !this.boundVideo &&
          this.adapter.findVideo(document) === null &&
          parsed.data.type !== "update_settings" &&
          parsed.data.type !== "live_asr_status"
        ) {
          return undefined;
        }
        return this.handleRequest(parsed.data);
      }
    );
  }

  private async handleRequest(
    request: ReturnType<typeof ContentRequestSchema.parse>
  ): Promise<ContentResponse> {
    switch (request.type) {
      case "get_diagnostics":
        await this.refreshLiveAsrStatus();
        return { ok: true, diagnostics: this.buildDiagnostics() };
      case "update_settings": {
        const glossaryChanged = request.settings.glossary !== this.settings.glossary;
        const languageChanged = request.settings.targetLanguage !== this.settings.targetLanguage;
        this.settings = request.settings;
        await saveSettings(this.settings);
        this.applyEnglishBlurClass();
        this.applyLayout();
        await this.syncLiveAsrBridge();
        if (
          !this.settings.liveAsrEnabled ||
          (!this.settings.liveSpeakerAudioEnabled && !this.settings.tabAudioEnabled)
        ) {
          this.subtitles.clearLiveCaption();
        }
        if (!this.settings.liveAsrEnabled || !this.settings.tabAudioEnabled) {
          this.stopTabAudio("toggle_off");
        }
        if ((glossaryChanged || languageChanged) && this.boundVideo) {
          if (languageChanged) {
            this.subtitles.clearLookahead();
          }
          void this.syncPlaybackToLookahead(this.boundVideo, true);
        }
        this.syncTabAudioStreamer();
        this.renderSubtitles();
        return { ok: true, diagnostics: this.buildDiagnostics() };
      }
      case "recover_now":
        await this.triggerManualRecovery();
        return { ok: true, diagnostics: this.buildDiagnostics(), message: "Recovery triggered" };
      case "next_episode": {
        const moved = this.navigateToNextEpisode();
        return moved
          ? { ok: true, diagnostics: this.buildDiagnostics(), message: "Loading next episode" }
          : { ok: false, error: "No next episode found on this page" };
      }
      case "preview_pinyin":
        this.settings = { ...this.settings, pinyinEnabled: true };
        await saveSettings(this.settings);
        this.subtitles.triggerPreview(8_000);
        this.renderSubtitles();
        return { ok: true, diagnostics: this.buildDiagnostics(), message: "Showing Pinyin preview" };
      case "save_clip_now": {
        const saved = await this.saveCurrentClip();
        return saved.ok
          ? { ok: true, diagnostics: this.buildDiagnostics(), message: saved.message }
          : { ok: false, error: saved.message };
      }
      case "load_subtitle_file": {
        const loaded = this.subtitles.loadSubtitleFile(request.fileName, request.content);
        if (loaded.loadedCount === 0) {
          return { ok: false, error: "No valid SRT/VTT cues found in file" };
        }
        this.settings = { ...this.settings, pinyinEnabled: true };
        await saveSettings(this.settings);
        this.pipelineStatus = "found";
        this.pipelineMessage = `Manual file: ${request.fileName} (${loaded.loadedCount} cues)`;
        this.selectedCandidateId = null;
        this.renderSubtitles();
        this.toast.show({
          id: "sub-loaded",
          text: `Loaded ${loaded.loadedCount} cues from ${request.fileName}`,
          tone: "ok",
          durationMs: 3_000
        });
        return {
          ok: true,
          diagnostics: this.buildDiagnostics(),
          message: `Loaded ${loaded.loadedCount} cues`
        };
      }
      case "clear_subtitle_file":
        this.subtitles.clearSubtitleFile();
        this.subtitles.clearLiveCaption();
        this.selectedCandidateId = null;
        this.pipelineStatus = "idle";
        this.pipelineMessage = "";
        this.renderSubtitles();
        return {
          ok: true,
          diagnostics: this.buildDiagnostics(),
          message: "Cleared subtitles"
        };
      case "search_captions_now":
        await this.runCaptionSearch(true);
        return {
          ok: true,
          diagnostics: this.buildDiagnostics(),
          message: this.pipelineMessage
        };
      case "select_caption_candidate": {
        const ok = await this.selectCaptionCandidate(request.candidateId);
        return ok
          ? { ok: true, diagnostics: this.buildDiagnostics(), message: this.pipelineMessage }
          : { ok: false, error: "Failed to load selected caption track" };
      }
      case "live_asr_status":
        this.liveAsrState = request.state;
        this.renderHealthIndicator();
        return { ok: true };
      case "lookahead_cues": {
        const currentKey = buildEpisodeKey(window.location.href);
        if (request.episodeKey === currentKey) {
          this.subtitles.mergeLookaheadCues(
            request.episodeKey,
            request.chunkStartSec,
            request.chunkEndSec,
            request.coveredUntilSec,
            request.cues
          );
          this.renderSubtitles();
        }
        return { ok: true };
      }
      case "live_asr_caption": {
        const allowSource =
          request.source === "tab_audio"
            ? this.settings.tabAudioEnabled
            : request.source === "live_audio"
              ? this.settings.liveSpeakerAudioEnabled
              : this.settings.tabAudioEnabled || this.settings.liveSpeakerAudioEnabled;
        if (this.settings.liveAsrEnabled && allowSource && this.settings.pinyinEnabled) {
          const videoTime = this.boundVideo ? this.boundVideo.currentTime : null;
          this.subtitles.setLiveCaption(
            request.text,
            request.isFinal,
            request.latencyMs,
            videoTime
          );
          this.renderSubtitles();
        }
        return { ok: true };
      }
    }
  }

  private async saveCurrentClip(): Promise<{ readonly ok: boolean; readonly message: string }> {
    if (this.clipInFlight) {
      return { ok: false, message: "Clip save already in progress" };
    }
    const video = this.boundVideo;
    if (!video) {
      this.toast.show({
        id: "clip-save",
        text: "No active video found to clip",
        tone: "warn",
        durationMs: 2_500
      });
      return { ok: false, message: "No active video found" };
    }

    const activeClip = this.subtitles.getActiveClipContext(video);
    if (!activeClip) {
      this.toast.show({
        id: "clip-save",
        text: "Wait for a Mandarin caption line before clipping (S)",
        tone: "warn",
        durationMs: 2_500
      });
      return { ok: false, message: "No active Mandarin cue to clip" };
    }

    this.clipInFlight = true;
    try {
      const url = parseCurrentUrl();
      const showTitle = this.adapter.extractTitle(document, url) || document.title || "Untitled";
      const epInfo = this.adapter.extractEpisodeInfo(document, url);
      const resolvedUrl = this.adapter.resolveLookaheadUrl
        ? this.adapter.resolveLookaheadUrl(document, video, url)
        : null;
      const videoUrl = resolvedUrl ?? (video.currentSrc || video.src || window.location.href);

      const req: BackgroundRequest = {
        type: "save_clip",
        clip: {
          showTitle,
          episode: epInfo.current,
          startSec: activeClip.startSec,
          endSec: activeClip.endSec,
          zhText: activeClip.zhText,
          pinyin: activeClip.pinyin,
          enText: activeClip.enText,
          videoUrl,
          pageOrigin: window.location.origin,
          sendToAnki: this.settings.ankiEnabled,
          ankiDeck: this.settings.ankiDeck
        }
      };

      const raw: unknown = await webext.runtime.sendMessage(req);
      const parsed = BackgroundResponseSchema.safeParse(raw);
      if (!parsed.success || !parsed.data.ok || !parsed.data.clipResult) {
        const errMsg =
          parsed.success && !parsed.data.ok
            ? parsed.data.error
            : "Start local sidecar (port 8766) to save clips";
        this.toast.show({
          id: "clip-save",
          text: errMsg,
          tone: "warn",
          durationMs: 3_200
        });
        this.logEvent("clip:error", errMsg);
        return { ok: false, message: errMsg };
      }

      const result = parsed.data.clipResult;
      const numLabel = result.clipNumber !== null ? ` (#${result.clipNumber})` : "";
      const toastText = result.ankiSent
        ? `Clipped${numLabel} + Sent to Anki!`
        : `Clipped to Drama Vault${numLabel}`;

      this.toast.show({
        id: "clip-save",
        text: toastText,
        tone: "ok",
        durationMs: 3_000
      });
      this.logEvent("clip:saved", `${activeClip.zhText.slice(0, 24)}${numLabel}`);
      return { ok: true, message: toastText };
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "Clip save failed";
      this.toast.show({
        id: "clip-save",
        text: errMsg,
        tone: "warn",
        durationMs: 3_000
      });
      return { ok: false, message: errMsg };
    } finally {
      this.clipInFlight = false;
    }
  }

  private async refreshLiveAsrStatus(): Promise<void> {
    try {
      const raw: unknown = await webext.runtime.sendMessage({
        type: "get_live_asr_status"
      } satisfies BackgroundRequest);
      const parsed = BackgroundResponseSchema.safeParse(raw);
      if (parsed.success && parsed.data.ok && parsed.data.liveAsrState) {
        this.liveAsrState = parsed.data.liveAsrState;
      }
    } catch {
      return;
    }
  }

  private getCurrentMeta() {
    const url = parseCurrentUrl();
    const dramaTitle = this.adapter.extractTitle(document, url);
    const epInfo = this.adapter.extractEpisodeInfo(document, url);
    const season = extractSeasonNumber(dramaTitle, url.href);
    return { dramaTitle, season, epInfo };
  }

  private async maybeAutoSearchCaptions(): Promise<void> {
    if (!this.settings.autoSearchCaptions || !this.settings.pinyinEnabled) {
      return;
    }

    const video = this.boundVideo;
    if (!video) {
      return;
    }

    const episodeKey = buildEpisodeKey(window.location.href);
    if (this.autoSearchedEpisodeKey === episodeKey) {
      return;
    }

    const { dramaTitle, epInfo } = this.getCurrentMeta();
    if (dramaTitle.length === 0 || epInfo.current === null) {
      return;
    }

    const status = this.subtitles.getStatus(
      video,
      this.settings.liveAsrEnabled,
      this.settings.liveSpeakerAudioEnabled || this.settings.tabAudioEnabled,
      undefined,
      this.settings.targetLanguage
    );
    if (
      status.activeSource === "native_zh_track" ||
      status.activeSource === "dom_caption" ||
      status.customCuesCount > 0
    ) {
      this.autoSearchedEpisodeKey = episodeKey;
      return;
    }

    this.autoSearchedEpisodeKey = episodeKey;

    const cached = await loadCachedCaption(episodeKey);
    if (cached && (!cached.isTranslated || this.settings.allowTranslatedCaptions)) {
      const loaded = this.subtitles.loadSubtitleFile(cached.label, cached.content);
      if (loaded.loadedCount > 0) {
        this.pipelineStatus = "found";
        this.pipelineMessage = `Cached (${cached.provider}): ${cached.label}`;
        this.renderSubtitles();
        return;
      }
    }

    await this.runCaptionSearch(false);
  }

  private async runCaptionSearch(force: boolean): Promise<void> {
    if (this.pipelineStatus === "searching") {
      return;
    }

    const { dramaTitle, season, epInfo } = this.getCurrentMeta();

    if (dramaTitle.length === 0 || epInfo.current === null) {
      this.pipelineStatus = "error";
      this.pipelineMessage = "Open a drama episode first so title & episode number are visible";
      return;
    }

    const episodeKey = buildEpisodeKey(window.location.href);
    this.autoSearchedEpisodeKey = episodeKey;
    this.pipelineStatus = "searching";
    this.pipelineMessage = `Searching native Chinese subs for ${dramaTitle} E${epInfo.current}...`;
    this.logEvent("caption_search:start", `${dramaTitle} S${season}E${epInfo.current}`);

    const bgRequest: BackgroundRequest = {
      type: "search_captions",
      dramaTitle,
      season,
      episode: epInfo.current,
      wyzieApiKey: this.settings.wyzieApiKey,
      allowTranslated: this.settings.allowTranslatedCaptions
    };

    try {
      const raw: unknown = await webext.runtime.sendMessage(bgRequest);
      const parsed = BackgroundResponseSchema.safeParse(raw);
      if (!parsed.success || !parsed.data.ok || !parsed.data.searchResult) {
        this.pipelineStatus = "error";
        this.pipelineMessage =
          parsed.success && !parsed.data.ok ? parsed.data.error : "Background search failed";
        this.logEvent("caption_search:error", this.pipelineMessage);
        return;
      }

      const result = parsed.data.searchResult;
      this.pipelineCandidates = result.candidates;
      this.selectedCandidateId = result.bestCandidateId;

      if (result.bestContent && result.bestCandidateId) {
        const bestMeta = result.candidates.find((c) => c.id === result.bestCandidateId);
        const label = bestMeta?.label ?? `${dramaTitle} E${epInfo.current}`;
        const loaded = this.subtitles.loadSubtitleFile(label, result.bestContent);
        this.pipelineStatus = "found";
        this.pipelineMessage = `Loaded ${loaded.loadedCount} cues (${bestMeta?.provider ?? "auto"}${bestMeta?.isTranslated ? ", translated" : ", native"})`;
        this.logEvent("caption_search:found", `${label} (${loaded.loadedCount} cues)`);

        if (bestMeta) {
          await saveCachedCaption({
            episodeKey,
            label,
            provider: bestMeta.provider,
            isTranslated: bestMeta.isTranslated,
            content: result.bestContent,
            updatedAtMs: Date.now()
          });
        }

        this.renderSubtitles();
        this.toast.show({
          id: "sub-search",
          text: `Native Chinese + Pinyin loaded (${loaded.loadedCount} cues)`,
          tone: "ok",
          durationMs: 3_500
        });
        return;
      }

      this.pipelineStatus = "not_found";
      this.pipelineMessage = this.liveAsrState.connected
        ? "No native .srt found — using Live Mandarin Audio ASR"
        : "No native .srt found — start Live ASR sidecar (start-asr.ps1) for verbatim Mandarin";
      this.logEvent("caption_search:not_found", this.pipelineMessage);
      if (force) {
        this.toast.show({
          id: "sub-search",
          text: this.liveAsrState.connected
            ? "No native .srt — Live Mandarin ASR active"
            : "No native .srt — run start-asr.ps1 for live Mandarin",
          tone: "info",
          durationMs: 3_500
        });
      }
    } catch (err) {
      this.pipelineStatus = "error";
      this.pipelineMessage = err instanceof Error ? err.message : "Search error";
      this.logEvent("caption_search:exception", this.pipelineMessage);
    }
  }

  private async selectCaptionCandidate(candidateId: string): Promise<boolean> {
    const candidate = this.pipelineCandidates.find((c) => c.id === candidateId);
    if (!candidate) {
      return false;
    }
    const bgRequest: BackgroundRequest = {
      type: "fetch_caption_url",
      url: candidate.url
    };
    const raw: unknown = await webext.runtime.sendMessage(bgRequest);
    const parsed = BackgroundResponseSchema.safeParse(raw);
    if (!parsed.success || !parsed.data.ok || !parsed.data.captionContent) {
      return false;
    }

    const loaded = this.subtitles.loadSubtitleFile(candidate.label, parsed.data.captionContent);
    if (loaded.loadedCount === 0) {
      return false;
    }

    this.selectedCandidateId = candidate.id;
    this.pipelineStatus = "found";
    this.pipelineMessage = `Switched to ${candidate.label} (${loaded.loadedCount} cues)`;
    await saveCachedCaption({
      episodeKey: buildEpisodeKey(window.location.href),
      label: candidate.label,
      provider: candidate.provider,
      isTranslated: candidate.isTranslated,
      content: parsed.data.captionContent,
      updatedAtMs: Date.now()
    });
    this.renderSubtitles();
    return true;
  }

  private async toggleTheaterMode(): Promise<void> {
    if (!this.adapter.supportsTheater) {
      return;
    }
    this.settings = { ...this.settings, theaterMode: !this.settings.theaterMode };
    await saveSettings(this.settings);
    this.applyLayout();
    this.toast.show({
      id: "theater-toggle",
      text: this.settings.theaterMode ? "Theater Mode ON (T)" : "Theater Mode OFF (T)",
      tone: "info",
      durationMs: 1_800
    });
  }

  private async togglePinyinOverlay(): Promise<void> {
    this.settings = { ...this.settings, pinyinEnabled: !this.settings.pinyinEnabled };
    await saveSettings(this.settings);
    await this.syncLiveAsrBridge();
    this.syncTabAudioStreamer();
    this.renderSubtitles();
    this.toast.show({
      id: "pinyin-toggle",
      text: this.settings.pinyinEnabled ? "Pinyin Overlay ON (P)" : "Pinyin Overlay OFF (P)",
      tone: "info",
      durationMs: 1_800
    });
  }

  private async toggleBlurEnglish(): Promise<void> {
    this.settings = { ...this.settings, blurEnglish: !this.settings.blurEnglish };
    await saveSettings(this.settings);
    this.applyEnglishBlurClass();
    this.toast.show({
      id: "blur-en-toggle",
      text: this.settings.blurEnglish ? "English Blur ON (E — hover to peek)" : "English Blur OFF (E)",
      tone: "info",
      durationMs: 1_800
    });
  }

  private async nudgeSubtitleOffset(deltaSec: number): Promise<void> {
    const next = Math.max(
      -30,
      Math.min(30, Math.round((this.settings.subtitleOffsetSec + deltaSec) * 100) / 100)
    );
    this.settings = { ...this.settings, subtitleOffsetSec: next };
    await saveSettings(this.settings);
    this.renderSubtitles();
    this.toast.show({
      id: "sub-offset",
      text: `Subtitle sync offset: ${next >= 0 ? "+" : ""}${next.toFixed(2)}s`,
      tone: "info",
      durationMs: 1_600
    });
  }

  private applyLayout(): void {
    if (this.adapter.applyLayout) {
      const res = this.adapter.applyLayout(
        document,
        this.settings.theaterMode,
        this.settings.hideSidebar,
        () => {
          void this.toggleTheaterMode();
        }
      );
      this.theaterApplied = res.theaterApplied;
      this.sidebarFound = res.sidebarFound;
    } else {
      this.theaterApplied = false;
      this.sidebarFound = false;
    }

    const dropHost =
      this.boundVideo !== null
        ? this.adapter.findOverlayHost(document, this.boundVideo)
        : null;
    this.subtitles.bindDragAndDrop(dropHost, (fileName, count) => {
      this.pipelineStatus = count > 0 ? "found" : "error";
      this.pipelineMessage =
        count > 0 ? `Dropped file: ${fileName} (${count} cues)` : `Invalid file: ${fileName}`;
      this.selectedCandidateId = null;
      this.toast.show({
        id: "sub-loaded",
        text:
          count > 0
            ? `Loaded ${count} Mandarin cues (${fileName})`
            : `No valid SRT/VTT cues found in ${fileName}`,
        tone: count > 0 ? "ok" : "warn",
        durationMs: 3_500
      });
      this.renderSubtitles();
    });
  }

  private renderSubtitles(): void {
    const host =
      this.boundVideo !== null
        ? this.adapter.findOverlayHost(document, this.boundVideo)
        : null;
    const domZh = this.adapter.readDomCaption?.(document, this.settings.targetLanguage) ?? null;
    this.adapter.setNativeCaptionsHidden?.(
      document,
      this.settings.pinyinEnabled && domZh !== null
    );
    this.subtitles.render(
      document,
      this.boundVideo,
      {
        enabled: this.settings.pinyinEnabled,
        targetLanguage: this.settings.targetLanguage,
        mode: this.settings.pinyinMode,
        toneColors: this.settings.toneColors,
        offsetSec: this.settings.subtitleOffsetSec,
        liveAsrEnabled: this.settings.liveAsrEnabled,
        liveSpeakerAudioEnabled: this.settings.liveSpeakerAudioEnabled,
        tabAudioEnabled: this.settings.tabAudioEnabled,
        hoverPauseEnabled: this.settings.hoverPauseEnabled,
        hoverDictEnabled: this.settings.hoverDictEnabled,
        karaokeEnabled: this.settings.karaokeEnabled,
        overlayBottomPct: this.settings.overlayBottomPct,
        fullscreenOverlayBottomPct: this.settings.fullscreenOverlayBottomPct,
        domZhCaption: domZh
      },
      host
    );
    this.renderHealthIndicator();
  }

  private renderHealthIndicator(): void {
    const video = this.boundVideo;
    const host = video !== null ? this.adapter.findOverlayHost(document, video) : null;
    if (!host) {
      return;
    }

    const status = this.subtitles.getStatus(
      video,
      this.settings.liveAsrEnabled,
      this.settings.liveSpeakerAudioEnabled || this.settings.tabAudioEnabled,
      undefined,
      this.settings.targetLanguage
    );

    let tone: "ok" | "warming" | "live" | "offline" | "idle" = "idle";
    let label = "PinyinStream idle";

    if (status.customCuesCount > 0) {
      tone = "ok";
      label = `Native .srt • ${status.customCuesCount} cues`;
    } else if (status.activeSource === "native_zh_track") {
      tone = "ok";
      label = "Site Chinese track active";
    } else if (status.activeSource === "dom_caption") {
      tone = "ok";
      label = "Site DOM captions • 0ms";
    } else if (!this.settings.liveAsrEnabled) {
      tone = "idle";
      label = "VOD Lookahead paused";
    } else if (!this.liveAsrState.connected) {
      tone = "offline";
      label = this.liveAsrState.lastError
        ? `Sidecar offline — ${this.liveAsrState.lastError}`
        : "Sidecar offline (port 8766)";
    } else if (this.liveAsrState.lookahead.state === "error") {
      tone = "offline";
      label = this.liveAsrState.lookahead.detail || "Lookahead error";
    } else if (this.liveAsrState.lookahead.state === "fetching") {
      tone = "warming";
      const ahead =
        video && Number.isFinite(video.currentTime)
          ? Math.max(0, Math.round(status.lookaheadCoveredUntilSec - video.currentTime))
          : 0;
      label =
        ahead > 0
          ? `Lookahead +${ahead}s • fetching next chunk...`
          : "Lookahead transcribing...";
    } else if (status.lookaheadCuesCount > 0) {
      const ahead =
        video && Number.isFinite(video.currentTime)
          ? Math.max(0, Math.round(status.lookaheadCoveredUntilSec - video.currentTime))
          : 0;
      tone = ahead > 0 || status.activeSource === "lookahead" ? "ok" : "warming";
      label =
        ahead > 0
          ? `0ms Lookahead • +${ahead}s • ${status.lookaheadCuesCount} cues`
          : `Lookahead ready • ${status.lookaheadCuesCount} cues`;
    } else if (this.liveAsrState.transportMode === "http_readonly") {
      tone = "warming";
      label = `HTTP receive-only fallback (${this.liveAsrState.modelName ?? "SenseVoice"})`;
    } else if (this.settings.tabAudioEnabled) {
      tone = "live";
      const lat =
        this.liveAsrState.lastLatencyMs !== null
          ? ` • ${this.liveAsrState.lastLatencyMs}ms`
          : "";
      label = `Tab Audio Capture${lat}`;
    } else if (this.settings.liveSpeakerAudioEnabled) {
      tone = "live";
      const lat =
        this.liveAsrState.lastLatencyMs !== null
          ? ` • ${this.liveAsrState.lastLatencyMs}ms`
          : "";
      label = `Live Speaker Audio${lat}`;
    } else {
      tone = "ok";
      label = `Sidecar ready (${this.liveAsrState.modelName ?? "SenseVoice"})`;
    }

    this.subtitles.renderHealth(document, host, this.settings.pinyinEnabled, { tone, label });
  }

  private syncDomAndVideo(): void {
    if (window.location.href !== this.lastUrl) {
      this.onRouteChanged(window.location.href);
    }

    const video = this.adapter.findVideo(document);
    if (video && video !== this.boundVideo) {
      this.bindVideo(video);
    } else if (this.boundVideo && !this.boundVideo.isConnected) {
      this.stopTabAudio("video_disconnected");
      this.unbindVideo();
    }

    this.applyLayout();
  }

  private unbindVideo(): void {
    if (this.videoBindingController !== null) {
      this.videoBindingController.abort();
      this.videoBindingController = null;
    }
    this.boundVideo = null;
  }

  private onRouteChanged(newUrl: string): void {
    this.stopTabAudio("route_change");
    this.unbindVideo();
    this.adapter.setNativeCaptionsHidden?.(document, false);
    this.lastUrl = newUrl;
    this.adapter = resolveSiteAdapter(parseCurrentUrl());
    this.cancelNextCountdown();
    this.endedTriggeredForKey = null;
    this.resumedEpisodeKey = null;
    this.userPaused = false;
    this.hoverPaused = false;
    this.subtitles.clearHoverPause();
    this.watchdogState = createWatchdogState(this.watchdogState.hardReloadTimestamps);
    this.subtitles.clearSubtitleFile();
    this.subtitles.clearLookahead();
    this.subtitles.clearLiveCaption();
    this.pipelineStatus = "idle";
    this.pipelineMessage = "";
    this.pipelineCandidates = [];
    this.selectedCandidateId = null;
    this.autoSearchedEpisodeKey = null;
    this.logEvent("route_change", this.adapter.id);
  }

  private bindVideo(video: HTMLVideoElement): void {
    this.unbindVideo();
    const controller = new AbortController();
    const { signal } = controller;
    this.videoBindingController = controller;
    this.boundVideo = video;
    this.userPaused = false;
    this.hoverPaused = false;
    this.subtitles.clearHoverPause();

    if (video.preload !== "auto") {
      video.preload = "auto";
    }

    this.logEvent("video_bound", classifySource(video.currentSrc || video.src).srcType);

    const isStale = (): boolean => signal.aborted || this.boundVideo !== video;

    video.addEventListener(
      "timeupdate",
      () => {
        if (isStale()) {
          return;
        }
        this.renderSubtitles();
        if (this.settings.pinyinEnabled && this.settings.karaokeEnabled) {
          this.subtitles.updateKaraokeHighlight(
            video.currentTime,
            this.settings.subtitleOffsetSec,
            this.settings.karaokeEnabled
          );
        }
      },
      { signal }
    );

    video.addEventListener(
      "play",
      () => {
        if (isStale()) {
          return;
        }
        this.userPaused = false;
        this.hoverPaused = false;
        this.subtitles.clearHoverPause();
        this.logEvent("video:play");
        void this.syncPlaybackToLookahead(video, true);
        this.syncTabAudioStreamer();
      },
      { signal }
    );

    video.addEventListener(
      "playing",
      () => {
        if (isStale()) {
          return;
        }
        this.userPaused = false;
        this.hoverPaused = false;
        this.toast.dismiss("stall-status");
        this.toast.dismiss("resume-click");
        this.logEvent("video:playing");
      },
      { signal }
    );

    video.addEventListener(
      "waiting",
      () => {
        if (isStale()) {
          return;
        }
        this.logEvent("video:waiting", `rs=${video.readyState} ns=${video.networkState}`);
      },
      { signal }
    );

    video.addEventListener(
      "stalled",
      () => {
        if (isStale()) {
          return;
        }
        this.logEvent("video:stalled", `rs=${video.readyState} ns=${video.networkState}`);
      },
      { signal }
    );

    video.addEventListener(
      "error",
      () => {
        if (isStale()) {
          return;
        }
        this.logEvent(
          "video:error",
          video.error ? `code=${video.error.code} ${video.error.message}` : "unknown"
        );
      },
      { signal }
    );

    video.addEventListener(
      "pause",
      () => {
        if (isStale()) {
          return;
        }
        const recentInteraction = Date.now() - this.lastUserInteractionMs <= 1_400;
        if (this.hoverPaused || this.subtitles.isPausedByHover()) {
          this.logEvent("video:pause", "hover");
          return;
        }
        if (recentInteraction && !video.ended && video.error === null) {
          this.userPaused = true;
        }
        this.logEvent("video:pause", this.userPaused ? "user" : "non-user");
      },
      { signal }
    );

    video.addEventListener(
      "loadedmetadata",
      () => {
        if (isStale()) {
          return;
        }
        this.logEvent("video:loadedmetadata", classifySource(video.currentSrc || video.src).srcType);
        void this.maybeAutoResumeOrPlay(video);
        void this.maybeAutoSearchCaptions();
        void this.syncPlaybackToLookahead(video, true);
      },
      { signal }
    );

    video.addEventListener(
      "seeked",
      () => {
        if (isStale()) {
          return;
        }
        void this.syncPlaybackToLookahead(video, true);
      },
      { signal }
    );

    video.addEventListener(
      "ended",
      () => {
        if (isStale()) {
          return;
        }
        this.stopTabAudio("video_ended");
        this.logEvent("video:ended");
        this.handleVideoEnded();
      },
      { signal }
    );

    if (video.readyState >= 1) {
      void this.maybeAutoResumeOrPlay(video);
    }
    this.renderSubtitles();
  }

  private async syncPlaybackToLookahead(
    video: HTMLVideoElement,
    force: boolean
  ): Promise<void> {
    if (!this.settings.liveAsrEnabled || !this.settings.pinyinEnabled) {
      return;
    }
    const resolvedUrl = this.adapter.resolveLookaheadUrl
      ? this.adapter.resolveLookaheadUrl(document, video, parseCurrentUrl())
      : video.currentSrc || video.src;
    if (
      resolvedUrl === null ||
      (!resolvedUrl.startsWith("http://") && !resolvedUrl.startsWith("https://"))
    ) {
      return;
    }
    const now = Date.now();
    if (!force && now - this.lastLookaheadSyncMs < 5_000) {
      return;
    }
    this.lastLookaheadSyncMs = now;
    const req: BackgroundRequest = {
      type: "sync_playback",
      episodeKey: buildEpisodeKey(window.location.href),
      videoUrl: resolvedUrl,
      currentTime: Number.isFinite(video.currentTime) ? Math.max(0, video.currentTime) : 0,
      duration: Number.isFinite(video.duration) ? Math.max(0, video.duration) : 0,
      pageOrigin: window.location.origin,
      glossary: this.settings.glossary,
      language: this.settings.targetLanguage
    };
    try {
      await webext.runtime.sendMessage(req);
    } catch {
      return;
    }
  }

  private sendTabAudioControl(active: boolean): void {
    if (!active && !this.tabAudioControlActive) {
      return;
    }
    this.tabAudioControlActive = active;
    this.tabAudioControlLanguage = this.settings.targetLanguage;
    const req: BackgroundRequest = {
      type: "tab_audio_control",
      active,
      language: this.settings.targetLanguage
    };
    void webext.runtime.sendMessage(req).catch(() => undefined);
  }

  private stopTabAudio(reason?: string): void {
    const wasActive = this.tabAudio.isActive() || this.tabAudioControlActive;
    this.tabAudio.stop();
    if (wasActive) {
      this.sendTabAudioControl(false);
      if (reason) {
        this.logEvent("tab_audio:stop", reason);
      }
    }
  }

  private syncTabAudioStreamer(): void {
    const video = this.boundVideo;
    if (
      !this.settings.pinyinEnabled ||
      !this.settings.liveAsrEnabled ||
      !this.settings.tabAudioEnabled ||
      !video ||
      !video.isConnected ||
      video.ended ||
      video.readyState < 1 ||
      this.tabAudioBlockedVideos.has(video)
    ) {
      this.stopTabAudio("inactive");
      return;
    }

    const domZh = this.adapter.readDomCaption?.(document, this.settings.targetLanguage) ?? null;
    const status = this.subtitles.getStatus(
      video,
      this.settings.liveAsrEnabled,
      this.settings.tabAudioEnabled,
      domZh,
      this.settings.targetLanguage
    );
    const hasNativeOrCustom =
      status.customCuesCount > 0 ||
      status.activeSource === "native_zh_track" ||
      status.activeSource === "dom_caption";
    const resolvedLookaheadUrl = this.adapter.resolveLookaheadUrl
      ? this.adapter.resolveLookaheadUrl(document, video, parseCurrentUrl())
      : video.currentSrc || video.src;
    const hasDirectLookaheadUrl =
      resolvedLookaheadUrl !== null &&
      (resolvedLookaheadUrl.startsWith("http://") ||
        resolvedLookaheadUrl.startsWith("https://")) &&
      this.liveAsrState.lookahead.state !== "error";
    const hasLookaheadCoverage =
      status.lookaheadCuesCount > 0 &&
      this.subtitles.isTimeCoveredByLookahead(video.currentTime);

    if (hasNativeOrCustom || hasDirectLookaheadUrl || hasLookaheadCoverage) {
      this.stopTabAudio("superseded");
      return;
    }

    if (this.tabAudio.isActive() && this.tabAudio.getBoundVideo() === video) {
      if (this.tabAudioControlLanguage !== this.settings.targetLanguage) {
        this.sendTabAudioControl(true);
      }
      return;
    }

    const res = this.tabAudio.start(video, {
      onPcmFrame: (pcmBase64) => {
        const req: BackgroundRequest = {
          type: "tab_audio_pcm",
          pcmBase64
        };
        void webext.runtime.sendMessage(req).catch(() => undefined);
      },
      onAutoStop: (reason) => {
        this.tabAudioBlockedVideos.add(video);
        this.sendTabAudioControl(false);
        this.logEvent("tab_audio:autostop", reason);
      }
    });

    if (!res.ok) {
      this.tabAudioBlockedVideos.add(video);
      this.stopTabAudio();
      this.logEvent("tab_audio:unavailable", res.reason);
      return;
    }

    this.sendTabAudioControl(true);
    this.logEvent("tab_audio:start", this.settings.targetLanguage);
  }

  private async maybeAutoResumeOrPlay(video: HTMLVideoElement): Promise<void> {
    const episodeKey = buildEpisodeKey(window.location.href);
    if (this.resumedEpisodeKey === episodeKey) {
      return;
    }

    if (this.pendingAutoPlayNextEpisode) {
      this.pendingAutoPlayNextEpisode = false;
      this.resumedEpisodeKey = episodeKey;
      await this.tryPlay(video, "Next episode ready — click to play");
      return;
    }

    if (!this.settings.autoResume) {
      return;
    }

    const record = await loadResumeRecord(episodeKey);
    if (!record) {
      return;
    }

    const nearEnd = record.duration > 30 && record.currentTime >= record.duration - 15;
    if (nearEnd || record.currentTime < 3) {
      return;
    }

    this.resumedEpisodeKey = episodeKey;
    const clampedTarget =
      Number.isFinite(video.duration) && video.duration > 1
        ? Math.min(record.currentTime, video.duration - 1)
        : record.currentTime;

    video.currentTime = clampedTarget;
    this.logEvent("auto_resume", `to=${clampedTarget.toFixed(1)}s`);

    if (record.reloadRecovery) {
      await saveResumeRecord({ ...record, reloadRecovery: false, updatedAtMs: Date.now() });
      this.toast.show({
        id: "stall-status",
        text: `Stream recovered at ${formatClock(clampedTarget)}`,
        tone: "ok",
        durationMs: 3_500
      });
      await this.tryPlay(video, `Recovered at ${formatClock(clampedTarget)} — click to play`);
    }
  }

  private async tryPlay(video: HTMLVideoElement, blockedMessage: string): Promise<void> {
    try {
      await video.play();
    } catch {
      this.logEvent("play_blocked");
      this.toast.show({
        id: "resume-click",
        text: blockedMessage,
        tone: "warn",
        actions: [
          {
            label: "Play",
            primary: true,
            onClick: () => {
              void video.play().catch(() => undefined);
            }
          }
        ]
      });
    }
  }

  private onTick(): void {
    this.syncDomAndVideo();
    if (this.settings.liveAsrEnabled && this.settings.pinyinEnabled) {
      this.ensureLiveAsrPort();
      if (this.boundVideo) {
        void this.syncPlaybackToLookahead(this.boundVideo, false);
      }
    }
    this.syncTabAudioStreamer();
    this.renderSubtitles();
    void this.maybeAutoSearchCaptions();

    const video = this.boundVideo;
    if (!video || !video.isConnected) {
      return;
    }

    const nowMs = Date.now();
    const duration = Number.isFinite(video.duration) ? video.duration : 0;
    const currentTime = Number.isFinite(video.currentTime) ? video.currentTime : 0;
    const srcInfo = classifySource(video.currentSrc || video.src);

    if (
      this.settings.autoResume &&
      currentTime >= 3 &&
      !video.ended &&
      nowMs - this.lastProgressSavedMs >= 3_000
    ) {
      this.lastProgressSavedMs = nowMs;
      void saveResumeRecord({
        episodeKey: buildEpisodeKey(window.location.href),
        currentTime,
        duration,
        updatedAtMs: nowMs,
        reloadRecovery: false
      });
    }

    if (
      this.adapter.supportsAutoplayNext &&
      this.settings.autoplayNext &&
      duration > 60 &&
      currentTime >= duration - 1.0 &&
      !video.paused
    ) {
      this.handleVideoEnded();
    }

    const result = stepWatchdog(
      this.watchdogState,
      {
        nowMs,
        currentTime,
        duration,
        paused: video.paused,
        ended: video.ended,
        readyState: video.readyState,
        networkState: video.networkState,
        bufferedRanges: readBufferedRanges(video),
        hasError: video.error !== null,
        userPaused: this.userPaused || this.hoverPaused || this.subtitles.isPausedByHover(),
        enabled: this.settings.stallRecovery,
        isBlobSource: srcInfo.srcType === "blob"
      },
      DEFAULT_WATCHDOG_CONFIG
    );

    this.watchdogState = result.state;
    void this.executeWatchdogAction(video, result.action);
  }

  private async executeWatchdogAction(
    video: HTMLVideoElement,
    action: ReturnType<typeof stepWatchdog>["action"]
  ): Promise<void> {
    switch (action.type) {
      case "none":
        return;
      case "micro_seek":
        this.logEvent("watchdog:micro_seek", `target=${action.targetTime.toFixed(2)}`);
        this.toast.show({
          id: "stall-status",
          text: "Stream stalled — nudging buffer (1/3)...",
          tone: "warn",
          durationMs: 4_500
        });
        video.currentTime = action.targetTime;
        void video.play().catch(() => undefined);
        return;
      case "rekick_play":
        if (action.softReloadVideo) {
          this.logEvent("watchdog:soft_reload", `resume=${action.targetTime.toFixed(2)}`);
          this.toast.show({
            id: "stall-status",
            text: "Still stalled — reconnecting video stream (2/3)...",
            tone: "warn",
            durationMs: 4_500
          });
          this.softReloadDirectVideo(video, action.targetTime);
          return;
        }
        this.logEvent("watchdog:rekick_play", `target=${action.targetTime.toFixed(2)}`);
        this.toast.show({
          id: "stall-status",
          text: "Still stalled — resyncing HLS stream (2/3)...",
          tone: "warn",
          durationMs: 4_500
        });
        if (this.hlsHooked) {
          window.dispatchEvent(new CustomEvent("kkx:hls-recover"));
        }
        video.currentTime = action.targetTime;
        void video.play().catch(() => undefined);
        return;
      case "hard_reload":
        this.logEvent("watchdog:hard_reload", `resume=${action.resumeTime.toFixed(2)}`);
        await this.performHardReloadRecovery(action.resumeTime, video.duration);
        return;
      case "budget_exhausted":
        this.logEvent("watchdog:budget_exhausted", `reloads=${action.reloadsInWindow}`);
        this.toast.show({
          id: "stall-status",
          text: "Stream dropped repeatedly — check connection or reload.",
          tone: "warn",
          actions: [
            {
              label: "Reload Now",
              primary: true,
              onClick: () => {
                void this.performHardReloadRecovery(video.currentTime, video.duration);
              }
            }
          ]
        });
        return;
    }
  }

  private softReloadDirectVideo(video: HTMLVideoElement, resumeTime: number): void {
    const signal = this.boundVideo === video ? this.videoBindingController?.signal : undefined;
    const onLoaded = (): void => {
      if (signal?.aborted) {
        return;
      }
      video.removeEventListener("loadedmetadata", onLoaded);
      const clamped =
        Number.isFinite(video.duration) && video.duration > 1
          ? Math.min(resumeTime, video.duration - 1)
          : resumeTime;
      video.currentTime = clamped;
      void video.play().catch(() => undefined);
    };
    const options: AddEventListenerOptions =
      signal !== undefined ? { once: true, signal } : { once: true };
    video.addEventListener("loadedmetadata", onLoaded, options);
    video.load();
  }

  private async performHardReloadRecovery(resumeTime: number, rawDuration: number): Promise<void> {
    const duration = Number.isFinite(rawDuration) ? rawDuration : 0;
    await saveReloadTimestamps(this.watchdogState.hardReloadTimestamps);
    await saveResumeRecord({
      episodeKey: buildEpisodeKey(window.location.href),
      currentTime: Math.max(0, resumeTime),
      duration,
      updatedAtMs: Date.now(),
      reloadRecovery: true
    });
    this.toast.show({
      id: "stall-status",
      text: `Reloading stream at ${formatClock(resumeTime)} (3/3)...`,
      tone: "warn",
      durationMs: 2_500
    });
    window.location.reload();
  }

  private async triggerManualRecovery(): Promise<void> {
    const video = this.boundVideo ?? this.adapter.findVideo(document);
    if (!video) {
      return;
    }
    const srcInfo = classifySource(video.currentSrc || video.src);
    const currentTime = Number.isFinite(video.currentTime) ? video.currentTime : 0;
    const duration = Number.isFinite(video.duration) ? video.duration : 0;
    const bufferedAhead = computeBufferedAheadSec(currentTime, readBufferedRanges(video));

    if (video.error !== null || (srcInfo.srcType === "blob" && bufferedAhead < 0.2)) {
      if (this.hlsHooked) {
        window.dispatchEvent(new CustomEvent("kkx:hls-recover"));
      }
      await this.performHardReloadRecovery(currentTime, duration);
      return;
    }

    if (srcInfo.srcType === "direct") {
      this.toast.show({
        id: "stall-status",
        text: "Reconnecting direct stream...",
        tone: "info",
        durationMs: 2_000
      });
      this.softReloadDirectVideo(video, currentTime);
      return;
    }

    const target = duration > 1 ? Math.min(currentTime + 0.4, duration - 0.5) : currentTime + 0.4;
    video.currentTime = target;
    this.toast.show({
      id: "stall-status",
      text: "Manual stream nudge sent",
      tone: "info",
      durationMs: 2_000
    });
    await this.tryPlay(video, "Click Play to resume");
  }

  private handleVideoEnded(): void {
    if (!this.adapter.supportsAutoplayNext || !this.settings.autoplayNext) {
      return;
    }
    const key = buildEpisodeKey(window.location.href);
    if (this.endedTriggeredForKey === key) {
      return;
    }

    const epInfo = this.adapter.extractEpisodeInfo(document, parseCurrentUrl());
    if (epInfo.next === null) {
      return;
    }

    this.endedTriggeredForKey = key;
    this.startNextEpisodeCountdown(epInfo.next);
  }

  private startNextEpisodeCountdown(nextEpisodeNum: number): void {
    this.cancelNextCountdown();
    this.nextCountdownRemaining = 3;

    const render = (): void => {
      this.toast.show({
        id: "next-episode",
        text: `Next: Episode ${nextEpisodeNum} in ${this.nextCountdownRemaining}s`,
        tone: "info",
        actions: [
          {
            label: "Cancel",
            onClick: () => {
              this.cancelNextCountdown();
            }
          },
          {
            label: "Play Now",
            primary: true,
            onClick: () => {
              this.cancelNextCountdown();
              this.navigateToNextEpisode();
            }
          }
        ]
      });
    };

    render();
    this.nextCountdownTimer = window.setInterval(() => {
      this.nextCountdownRemaining -= 1;
      if (this.nextCountdownRemaining <= 0) {
        this.cancelNextCountdown();
        this.navigateToNextEpisode();
        return;
      }
      render();
    }, 1_000);
  }

  private cancelNextCountdown(): void {
    if (this.nextCountdownTimer !== null) {
      window.clearInterval(this.nextCountdownTimer);
      this.nextCountdownTimer = null;
    }
    this.toast.dismiss("next-episode");
  }

  private navigateToNextEpisode(): boolean {
    if (!this.adapter.clickNextEpisode) {
      return false;
    }
    const clicked = this.adapter.clickNextEpisode(document, parseCurrentUrl());
    if (clicked) {
      this.pendingAutoPlayNextEpisode = true;
    }
    return clicked;
  }

  private buildDiagnostics(): DiagnosticsSnapshot {
    const url = parseCurrentUrl();
    const layout = findDramaLayout(document);
    const video = this.boundVideo ?? this.adapter.findVideo(document);
    const dramaTitle = this.adapter.extractTitle(document, url);
    const epInfo = this.adapter.extractEpisodeInfo(document, url);

    const videoDiag = video
      ? (() => {
          const currentTime = Number.isFinite(video.currentTime) ? video.currentTime : 0;
          const ranges = readBufferedRanges(video);
          const srcInfo = classifySource(video.currentSrc || video.src);
          const quality =
            typeof video.getVideoPlaybackQuality === "function"
              ? video.getVideoPlaybackQuality()
              : null;

          return {
            currentTime: Math.round(currentTime * 100) / 100,
            duration: Number.isFinite(video.duration) ? Math.round(video.duration * 100) / 100 : 0,
            paused: video.paused,
            ended: video.ended,
            readyState: video.readyState,
            networkState: video.networkState,
            bufferedAheadSec:
              Math.round(computeBufferedAheadSec(currentTime, ranges) * 100) / 100,
            bufferedRanges: ranges.map((r) => ({
              start: Math.round(r.start * 100) / 100,
              end: Math.round(r.end * 100) / 100
            })),
            hasError: video.error !== null,
            errorCode: video.error ? video.error.code : null,
            errorMessage: video.error ? video.error.message : null,
            srcPresent: srcInfo.srcType !== "empty",
            srcType: srcInfo.srcType,
            srcHost: srcInfo.srcHost,
            droppedFrames: quality ? quality.droppedVideoFrames : null,
            totalFrames: quality ? quality.totalVideoFrames : null
          };
        })()
      : null;

    const stalledMs =
      this.watchdogState.stalledSinceMs !== null
        ? Math.max(0, Date.now() - this.watchdogState.stalledSinceMs)
        : 0;

    const subStatus = this.subtitles.getStatus(
      video,
      this.settings.liveAsrEnabled,
      this.settings.liveSpeakerAudioEnabled || this.settings.tabAudioEnabled,
      undefined,
      this.settings.targetLanguage
    );

    return {
      url: window.location.href,
      siteAdapterId: this.adapter.id,
      supportsTheater: this.adapter.supportsTheater,
      supportsAutoplayNext: this.adapter.supportsAutoplayNext,
      dramaTitle,
      hasAppDrama: layout !== null,
      hasVideo: video !== null,
      video: videoDiag,
      currentEpisode: epInfo.current,
      nextEpisode: epInfo.next,
      totalEpisodes: epInfo.total,
      theaterApplied: this.theaterApplied,
      sidebarFound: this.sidebarFound,
      hlsHooked: this.hlsHooked,
      textTracks: this.subtitles.inspectTextTracks(video),
      liveAsr: this.liveAsrState,
      subtitles: {
        ...subStatus,
        pipelineStatus: this.pipelineStatus,
        pipelineMessage: this.pipelineMessage,
        candidates: [...this.pipelineCandidates],
        selectedCandidateId: this.selectedCandidateId
      },
      watchdog: {
        stalledMs,
        tier: this.watchdogState.tier,
        recoveriesCount: this.watchdogState.recoveriesCount,
        hardReloadsInWindow: this.watchdogState.hardReloadTimestamps.length,
        userPaused: this.userPaused || this.hoverPaused,
        recoveryBaselineTime: this.watchdogState.recoveryBaselineTime
      },
      recentEvents: [...this.eventLog],
      recentMediaRequests: collectRecentMediaRequests(),
      settings: this.settings
    };
  }
}

const winFlag = window as unknown as WindowWithControllerFlag;
if (!winFlag.__kkxPinyinStreamActive) {
  winFlag.__kkxPinyinStreamActive = true;
  const controller = new PinyinStreamController();
  void controller.start();
}
