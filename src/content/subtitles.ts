import { resolveLanguageAnnotator, romanizeKorean } from "../core/languages";
import type {
  DictSegment,
  PinyinDisplayMode,
  TargetLanguage,
  TextTrackDiagnostics,
  TimedCue,
  TimedTokenSpan
} from "../core/schemas";
import {
  alignAnnotatedTokensToTimings,
  annotateMandarin,
  classifyKaraokeTokenState,
  classifyTrackLanguage,
  findActiveCueWithLinger,
  parseSubtitleText,
  SAMPLE_MANDARIN_CUE,
  type AnnotatedToken,
  type SubtitleCue,
  type TrackLanguageRole
} from "../core/subtitles";
import { DictionaryClient, findCodePointIndex, resolveSegmentAtCharIndex } from "./dictionary";

const SAMPLE_PREVIEW_CUES: Readonly<Record<TargetLanguage, { readonly text: string; readonly en: string }>> = {
  zh: { text: SAMPLE_MANDARIN_CUE.zh, en: SAMPLE_MANDARIN_CUE.en },
  ja: { text: "今日はコーヒーを飲む時間がありません。", en: "I don't have time to drink coffee today." },
  ko: { text: "오늘은 커피를 마실 시간이 없어요.", en: "I don't have time to drink coffee today." },
  yue: { text: "我今日冇時間飲手沖咖啡。", en: "I don't have time to drink pour-over coffee today." }
};

export interface SubtitleOverlayConfig {
  readonly enabled: boolean;
  readonly targetLanguage?: TargetLanguage;
  readonly mode: PinyinDisplayMode;
  readonly toneColors: boolean;
  readonly offsetSec: number;
  readonly liveAsrEnabled: boolean;
  readonly liveAudioFallbackEnabled?: boolean;
  readonly liveSpeakerAudioEnabled?: boolean;
  readonly tabAudioEnabled?: boolean;
  readonly hoverPauseEnabled: boolean;
  readonly hoverDictEnabled: boolean;
  readonly karaokeEnabled: boolean;
  readonly overlayBottomPct?: number;
  readonly fullscreenOverlayBottomPct?: number;
  readonly domZhCaption?: string | null;
}

export interface SubtitleOverlayCallbacks {
  readonly onHoverPauseChange?: (pausedByHover: boolean) => void;
  readonly onClipRequested?: () => void;
  readonly onOverlayBottomPctChange?: (isFullscreen: boolean, bottomPct: number) => void;
}

export interface ActiveClipContext {
  readonly zhText: string;
  readonly pinyin: string;
  readonly enText: string;
  readonly startSec: number;
  readonly endSec: number;
}

export interface SubtitleOverlayStatus {
  readonly customCuesCount: number;
  readonly customFileName: string | null;
  readonly lookaheadCuesCount: number;
  readonly lookaheadCoveredUntilSec: number;
  readonly activeSource:
    | "custom_srt"
    | "native_zh_track"
    | "dom_caption"
    | "lookahead"
    | "live_asr"
    | "preview"
    | "none";
}

interface LiveCaptionSlot {
  readonly text: string;
  readonly isFinal: boolean;
  readonly receivedAtMs: number;
  readonly expiresAtMs: number;
  readonly latencyMs: number;
  readonly startSec: number;
  readonly endSec: number;
}

interface CoveredInterval {
  readonly start: number;
  readonly end: number;
}

interface KaraokeNodeRef {
  readonly el: HTMLElement;
  readonly startSec: number;
  readonly endSec: number;
}

export interface SubtitleOverlayHealth {
  readonly tone: "ok" | "warming" | "live" | "offline" | "idle";
  readonly label: string;
}

const DEFAULT_OVERLAY_BOTTOM_PCT = 14;
const DEFAULT_FULLSCREEN_OVERLAY_BOTTOM_PCT = 24;
const OVERLAY_BOTTOM_MIN_PCT = 2;
const OVERLAY_BOTTOM_MAX_PCT = 85;

function clampOverlayBottomPct(pct: number): number {
  if (!Number.isFinite(pct)) {
    return DEFAULT_OVERLAY_BOTTOM_PCT;
  }
  return Math.max(OVERLAY_BOTTOM_MIN_PCT, Math.min(OVERLAY_BOTTOM_MAX_PCT, Math.round(pct)));
}

function isDocumentFullscreen(doc: Document): boolean {
  if (doc.fullscreenElement !== null) {
    return true;
  }
  const webkitDoc = doc as Document & { readonly webkitFullscreenElement?: Element | null };
  return webkitDoc.webkitFullscreenElement !== undefined && webkitDoc.webkitFullscreenElement !== null;
}

interface OverlayDomParts {
  readonly overlay: HTMLElement;
  readonly box: HTMLElement;
  readonly dragHandle: HTMLButtonElement;
  readonly popover: HTMLElement;
  readonly clipBtn: HTMLButtonElement;
  readonly contentEl: HTMLElement;
}

interface HealthDomParts {
  readonly pill: HTMLElement;
  readonly labelEl: HTMLElement;
}

const OVERLAY_ID = "kkx-sub-overlay";
const HEALTH_PILL_ID = "kkx-health-pill";
const LIVE_CAPTION_TTL_MS = 6_500;
const CUE_LINGER_PLAYING_SEC = 0.45;
const CUE_LINGER_PAUSED_SEC = 1.2;
const HOVER_LEAVE_DEBOUNCE_MS = 240;

function readActiveCueText(
  track: TextTrack
): { readonly text: string; readonly startSec: number; readonly endSec: number } | null {
  const active = track.activeCues;
  if (!active || active.length === 0) {
    return null;
  }
  const texts: string[] = [];
  let earliestStart = Number.POSITIVE_INFINITY;
  let latestEnd = 0;
  for (let i = 0; i < active.length; i += 1) {
    const cue = active[i];
    if (!cue) {
      continue;
    }
    if (cue.startTime < earliestStart) {
      earliestStart = cue.startTime;
    }
    if (cue.endTime > latestEnd) {
      latestEnd = cue.endTime;
    }
    if ("text" in cue && typeof cue.text === "string") {
      const cleaned = cue.text.replace(/<[^>]+>/g, "").trim();
      if (cleaned.length > 0) {
        texts.push(cleaned);
      }
    }
  }
  if (texts.length === 0) {
    return null;
  }
  const startSec = Number.isFinite(earliestStart) ? Math.max(0, earliestStart) : 0;
  const endSec = Math.max(startSec + 0.5, latestEnd);
  return {
    text: texts.join("\n"),
    startSec,
    endSec
  };
}

function mergeSortedCues(
  existing: readonly SubtitleCue[],
  incoming: readonly TimedCue[]
): SubtitleCue[] {
  if (incoming.length === 0) {
    return [...existing];
  }
  const normalizedIncoming: SubtitleCue[] = incoming.map((cue) =>
    cue.tokens && cue.tokens.length > 0
      ? { startSec: cue.startSec, endSec: cue.endSec, text: cue.text, tokens: cue.tokens }
      : { startSec: cue.startSec, endSec: cue.endSec, text: cue.text }
  );
  const combined: SubtitleCue[] = [...existing, ...normalizedIncoming];
  combined.sort((a, b) => a.startSec - b.startSec || a.endSec - b.endSec);

  const deduped: SubtitleCue[] = [];
  for (const cue of combined) {
    const prev = deduped[deduped.length - 1];
    if (!prev) {
      deduped.push(cue);
      continue;
    }
    const prevMid = (prev.startSec + prev.endSec) * 0.5;
    const cueMid = (cue.startSec + cue.endSec) * 0.5;
    const overlaps = cue.startSec < prev.endSec - 0.25 && Math.abs(cueMid - prevMid) < 1.25;
    if (overlaps) {
      const incomingHasBetterTokens =
        (cue.tokens?.length ?? 0) > (prev.tokens?.length ?? 0) &&
        cue.text.length >= prev.text.length;
      if (cue.text.length > prev.text.length || incomingHasBetterTokens) {
        deduped[deduped.length - 1] = cue;
      }
    } else {
      deduped.push(cue);
    }
  }
  return deduped;
}

function renderToneColoredPinyin(
  doc: Document,
  word: string,
  fallbackPinyin: string,
  toneColors: boolean
): HTMLElement {
  const wrap = doc.createElement("span");
  wrap.className = "kkx-dict-pinyin";
  const annotated = annotateMandarin(word).filter((t) => t.isZh);
  if (annotated.length > 0) {
    for (let i = 0; i < annotated.length; i += 1) {
      const tok = annotated[i];
      if (!tok) {
        continue;
      }
      if (i > 0) {
        wrap.appendChild(doc.createTextNode(" "));
      }
      const syl = doc.createElement("span");
      syl.className = toneColors ? `kkx-tone-${tok.tone}` : "";
      syl.textContent = tok.pinyin;
      wrap.appendChild(syl);
    }
    return wrap;
  }
  wrap.textContent = fallbackPinyin;
  return wrap;
}

interface JaRenderToken {
  readonly origin: string;
  readonly reading: string;
  readonly romanization: string;
  readonly isTarget: boolean;
  readonly charIdx: number;
}

function pushTextSplitByNewline(
  lines: JaRenderToken[][],
  text: string,
  baseCharIdx: number,
  reading: string,
  romanization: string,
  isTarget: boolean
): void {
  const parts = text.split("\n");
  let offset = 0;
  for (let p = 0; p < parts.length; p += 1) {
    if (p > 0) {
      lines.push([]);
      offset += 1;
    }
    const piece = parts[p] ?? "";
    if (piece.length > 0) {
      const currentLine = lines[lines.length - 1];
      if (currentLine) {
        currentLine.push({
          origin: piece,
          reading: parts.length === 1 ? reading : "",
          romanization: parts.length === 1 ? romanization : "",
          isTarget,
          charIdx: baseCharIdx + offset
        });
      }
      offset += Array.from(piece).length;
    }
  }
}

function buildJapaneseSegmentLines(
  zhText: string,
  segments: readonly DictSegment[],
  containsJaScript: (text: string) => boolean
): readonly (readonly JaRenderToken[])[] {
  const chars = Array.from(zhText);
  const resolvedSpans: {
    readonly startIdx: number;
    readonly endIdx: number;
    readonly segment: DictSegment;
  }[] = [];

  let searchCursor = 0;
  for (const segment of segments) {
    let startIdx: number;
    let endIdx: number;
    if (
      segment.startIdx !== undefined &&
      segment.endIdx !== undefined &&
      segment.endIdx > segment.startIdx &&
      segment.endIdx <= chars.length
    ) {
      startIdx = segment.startIdx;
      endIdx = segment.endIdx;
    } else {
      const found = findCodePointIndex(zhText, segment.word, searchCursor);
      if (found === -1) {
        continue;
      }
      startIdx = found;
      endIdx = found + Array.from(segment.word).length;
    }
    searchCursor = Math.max(searchCursor, endIdx);
    resolvedSpans.push({ startIdx, endIdx, segment });
  }

  resolvedSpans.sort((a, b) => a.startIdx - b.startIdx || a.endIdx - b.endIdx);

  const lines: JaRenderToken[][] = [[]];
  let cursor = 0;

  const emitGap = (gapStart: number, gapEnd: number): void => {
    if (gapEnd <= gapStart) {
      return;
    }
    const gapText = chars.slice(gapStart, gapEnd).join("");
    pushTextSplitByNewline(lines, gapText, gapStart, "", "", containsJaScript(gapText));
  };

  for (const span of resolvedSpans) {
    if (span.startIdx < cursor) {
      continue;
    }
    emitGap(cursor, span.startIdx);
    const segText = chars.slice(span.startIdx, span.endIdx).join("");
    pushTextSplitByNewline(
      lines,
      segText,
      span.startIdx,
      span.segment.reading,
      span.segment.romanization,
      containsJaScript(segText)
    );
    cursor = span.endIdx;
  }

  emitGap(cursor, chars.length);

  return lines.filter((line) => line.some((tok) => tok.origin.trim().length > 0));
}

function asHtmlElement(doc: Document, target: EventTarget | null): HTMLElement | null {
  if (target === null || typeof target !== "object") {
    return null;
  }
  const ctor = doc.defaultView?.HTMLElement ?? globalThis.HTMLElement;
  if (typeof ctor === "function" && target instanceof ctor) {
    return target;
  }
  return null;
}

function createBookmarkIcon(doc: Document): SVGSVGElement {
  const svgNs = "http://www.w3.org/2000/svg";
  const svg = doc.createElementNS(svgNs, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "14");
  svg.setAttribute("height", "14");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  const path = doc.createElementNS(svgNs, "path");
  path.setAttribute("d", "M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z");
  svg.appendChild(path);
  return svg;
}

export class MandarinSubtitleOverlay {
  public readonly dictClient: DictionaryClient;
  private callbacks: SubtitleOverlayCallbacks = {};

  public constructor(dictClient: DictionaryClient = new DictionaryClient()) {
    this.dictClient = dictClient;
  }
  private customCues: readonly SubtitleCue[] = [];
  private customFileName: string | null = null;
  private lookaheadEpisodeKey: string | null = null;
  private lookaheadCues: readonly SubtitleCue[] = [];
  private lookaheadIntervals: CoveredInterval[] = [];
  private lookaheadCoveredUntilSec = 0;
  private liveCaption: LiveCaptionSlot | null = null;
  private previewUntilMs = 0;
  private lastCueStartSec: number | null = null;
  private lastRenderSignature = "";
  private dropBoundHost: HTMLElement | null = null;

  private activeVideo: HTMLVideoElement | null = null;
  private lastConfig: SubtitleOverlayConfig | null = null;
  private overlayParts: OverlayDomParts | null = null;
  private healthParts: HealthDomParts | null = null;
  private pausedByHover = false;
  private isPointerOverBox = false;
  private hoverLeaveTimer: ReturnType<typeof setTimeout> | null = null;
  private currentZhText = "";
  private hoveredCharIdx: number | null = null;
  private karaokeNodes: KaraokeNodeRef[] = [];
  private lastActiveClip: ActiveClipContext | null = null;
  private lastDomZhCaption: string | null = null;
  private lastDomCaptionStartSec: number | null = null;
  private fullscreenDoc: Document | null = null;
  private dragActiveBottomPct: number | null = null;
  private dragActiveFullscreen = false;

  public setCallbacks(callbacks: SubtitleOverlayCallbacks): void {
    this.callbacks = callbacks;
  }

  public isPausedByHover(): boolean {
    return this.pausedByHover;
  }

  public clearHoverPause(): void {
    if (this.hoverLeaveTimer !== null) {
      clearTimeout(this.hoverLeaveTimer);
      this.hoverLeaveTimer = null;
    }
    this.isPointerOverBox = false;
    if (this.pausedByHover) {
      this.pausedByHover = false;
      this.callbacks.onHoverPauseChange?.(false);
    }
  }

  public loadSubtitleFile(
    fileName: string,
    rawContent: string
  ): { readonly loadedCount: number } {
    const parsed = parseSubtitleText(rawContent);
    this.customCues = parsed;
    this.customFileName = parsed.length > 0 ? fileName : null;
    this.lastRenderSignature = "";
    return { loadedCount: parsed.length };
  }

  public clearSubtitleFile(): void {
    this.customCues = [];
    this.customFileName = null;
    this.lastRenderSignature = "";
  }

  public mergeLookaheadCues(
    episodeKey: string,
    chunkStartSec: number,
    chunkEndSec: number,
    coveredUntilSec: number,
    incoming: readonly TimedCue[]
  ): number {
    if (this.lookaheadEpisodeKey !== episodeKey) {
      this.lookaheadEpisodeKey = episodeKey;
      this.lookaheadCues = [];
      this.lookaheadIntervals = [];
      this.lookaheadCoveredUntilSec = 0;
    }
    this.lookaheadCues = mergeSortedCues(this.lookaheadCues, incoming);
    if (chunkEndSec > chunkStartSec) {
      this.lookaheadIntervals.push({ start: chunkStartSec, end: chunkEndSec });
    }
    this.lookaheadCoveredUntilSec = Math.max(this.lookaheadCoveredUntilSec, coveredUntilSec);
    this.lastRenderSignature = "";
    return this.lookaheadCues.length;
  }

  public clearLookahead(): void {
    this.lookaheadEpisodeKey = null;
    this.lookaheadCues = [];
    this.lookaheadIntervals = [];
    this.lookaheadCoveredUntilSec = 0;
    this.lastRenderSignature = "";
  }

  public isTimeCoveredByLookahead(timeSec: number): boolean {
    for (const iv of this.lookaheadIntervals) {
      if (timeSec >= iv.start - 0.5 && timeSec <= iv.end + 0.5) {
        return true;
      }
    }
    return false;
  }

  public setLiveCaption(
    text: string,
    isFinal: boolean,
    latencyMs: number,
    videoTimeSec: number | null
  ): void {
    const cleaned = text.trim();
    if (cleaned.length === 0) {
      return;
    }
    const now = Date.now();
    const safeTime = videoTimeSec !== null && Number.isFinite(videoTimeSec) ? videoTimeSec : 0;
    const startSec = Math.max(0, safeTime - 2.5);
    const endSec = Math.max(startSec + 1.0, safeTime + 0.5);
    this.liveCaption = {
      text: cleaned,
      isFinal,
      receivedAtMs: now,
      expiresAtMs: now + LIVE_CAPTION_TTL_MS,
      latencyMs,
      startSec,
      endSec
    };
    if (videoTimeSec !== null && Number.isFinite(videoTimeSec)) {
      this.lastCueStartSec = startSec;
    }
    this.lastRenderSignature = "";
  }

  public clearLiveCaption(): void {
    this.liveCaption = null;
    this.lastRenderSignature = "";
  }

  public triggerPreview(durationMs = 8_000): void {
    this.previewUntilMs = Date.now() + durationMs;
    this.lastRenderSignature = "";
  }

  public getLastCueStartSec(): number | null {
    return this.lastCueStartSec;
  }

  public getActiveClipContext(video: HTMLVideoElement | null): ActiveClipContext | null {
    if (video) {
      const targetLang = this.lastConfig?.targetLanguage ?? "zh";
      const { enTrack } = this.findLanguageTracks(video, targetLang);
      const activeEn = enTrack ? readActiveCueText(enTrack)?.text ?? "" : "";
      if (this.lastActiveClip) {
        return {
          ...this.lastActiveClip,
          enText: activeEn.length > 0 ? activeEn : this.lastActiveClip.enText
        };
      }
    }
    return this.lastActiveClip;
  }

  public inspectTextTracks(video: HTMLVideoElement | null): TextTrackDiagnostics[] {
    if (!video) {
      return [];
    }
    const list: TextTrackDiagnostics[] = [];
    const { textTracks } = video;
    for (let i = 0; i < textTracks.length; i += 1) {
      const track = textTracks[i];
      if (!track) {
        continue;
      }
      list.push({
        label: track.label,
        language: track.language,
        kind: track.kind,
        mode: track.mode,
        cuesCount: track.cues?.length ?? 0,
        role: classifyTrackLanguage(track.label, track.language)
      });
    }
    return list;
  }

  public getStatus(
    video: HTMLVideoElement | null,
    liveAsrEnabled: boolean,
    liveAudioFallbackEnabled = false,
    domZhCaption: string | null = this.lastDomZhCaption,
    targetLanguage: TargetLanguage = this.lastConfig?.targetLanguage ?? "zh"
  ): SubtitleOverlayStatus {
    const activeSource = this.resolveActiveSource(
      video,
      liveAsrEnabled,
      liveAudioFallbackEnabled,
      domZhCaption,
      targetLanguage
    );
    return {
      customCuesCount: this.customCues.length,
      customFileName: this.customFileName,
      lookaheadCuesCount: this.lookaheadCues.length,
      lookaheadCoveredUntilSec: this.lookaheadCoveredUntilSec,
      activeSource
    };
  }

  public bindDragAndDrop(
    host: HTMLElement | null,
    onFileLoaded: (fileName: string, count: number) => void
  ): void {
    if (!host || host === this.dropBoundHost) {
      return;
    }
    this.dropBoundHost = host;

    host.addEventListener("dragover", (event) => {
      if (event.dataTransfer?.types.includes("Files")) {
        event.preventDefault();
        host.classList.add("kkx-drop-active");
      }
    });

    host.addEventListener("dragleave", () => {
      host.classList.remove("kkx-drop-active");
    });

    host.addEventListener("drop", (event) => {
      host.classList.remove("kkx-drop-active");
      const file = event.dataTransfer?.files[0];
      if (!file) {
        return;
      }
      if (!/\.(srt|vtt|txt)$/i.test(file.name)) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      void file.text().then((content) => {
        const res = this.loadSubtitleFile(file.name, content);
        onFileLoaded(file.name, res.loadedCount);
      });
    });
  }

  public updateKaraokeHighlight(
    currentTimeSec: number,
    offsetSec: number,
    enabled: boolean
  ): void {
    if (!enabled || this.karaokeNodes.length === 0 || !Number.isFinite(currentTimeSec)) {
      return;
    }
    for (const node of this.karaokeNodes) {
      const state = classifyKaraokeTokenState(
        node.startSec,
        node.endSec,
        currentTimeSec,
        offsetSec
      );
      node.el.classList.toggle("kkx-tok-active", state === "active");
      node.el.classList.toggle("kkx-tok-spoken", state === "spoken");
    }
  }

  public render(
    doc: Document,
    video: HTMLVideoElement | null,
    config: SubtitleOverlayConfig,
    hostOverride: HTMLElement | null = null
  ): void {
    this.activeVideo = video;
    this.lastConfig = config;

    const host =
      hostOverride ??
      doc.querySelector<HTMLElement>("app-drama mat-video .videoplayer") ??
      video?.parentElement ??
      null;
    if (!host) {
      return;
    }

    const parts = this.ensureOverlayElement(doc, host);
    if (!config.enabled) {
      this.clearHoverPause();
      parts.overlay.hidden = true;
      parts.popover.hidden = true;
      parts.contentEl.textContent = "";
      this.currentZhText = "";
      this.lastDomZhCaption = null;
      this.lastDomCaptionStartSec = null;
      this.lastRenderSignature = "";
      this.karaokeNodes = [];
      return;
    }

    const rawDomZh = config.domZhCaption?.trim() ?? "";
    const normalizedDomZh = rawDomZh.length > 0 ? rawDomZh : null;
    const domZhChanged = normalizedDomZh !== this.lastDomZhCaption;
    this.lastDomZhCaption = normalizedDomZh;
    if (normalizedDomZh === null) {
      this.lastDomCaptionStartSec = null;
    } else if (domZhChanged || this.lastDomCaptionStartSec === null) {
      this.lastDomCaptionStartSec =
        video && Number.isFinite(video.currentTime) ? Math.max(0, video.currentTime) : 0;
    }

    const targetLang: TargetLanguage = config.targetLanguage ?? "zh";
    const annotator = resolveLanguageAnnotator(targetLang);

    this.ensureFullscreenListener(doc);
    this.applyOverlayVerticalPosition(doc, parts.overlay, config);

    const nowMs = Date.now();
    const isPreview = nowMs < this.previewUntilMs;

    if (this.isPointerOverBox && this.currentZhText.length > 0 && !isPreview) {
      parts.overlay.hidden = false;
      return;
    }

    let zhText: string | null = null;
    let enText: string | null = null;
    let isLivePartial = false;
    let activeTokens: readonly TimedTokenSpan[] | undefined;
    let cueStartSec = video && Number.isFinite(video.currentTime) ? Math.max(0, video.currentTime - 2) : 0;
    let cueEndSec = video && Number.isFinite(video.currentTime) ? video.currentTime + 1 : 3;

    if (isPreview) {
      const sample = SAMPLE_PREVIEW_CUES[targetLang];
      zhText = sample.text;
      enText = sample.en;
    } else if (video) {
      const lingerSec = video.paused ? CUE_LINGER_PAUSED_SEC : CUE_LINGER_PLAYING_SEC;
      const { zhTrack, enTrack } = this.findLanguageTracks(video, targetLang);
      const lookaheadCoversNow =
        config.liveAsrEnabled &&
        this.lookaheadCues.length > 0 &&
        this.isTimeCoveredByLookahead(video.currentTime);

      if (this.customCues.length > 0) {
        const cue = findActiveCueWithLinger(
          this.customCues,
          video.currentTime,
          config.offsetSec,
          lingerSec
        );
        if (cue) {
          zhText = cue.text;
          cueStartSec = Math.max(0, cue.startSec + config.offsetSec);
          cueEndSec = Math.max(cueStartSec + 0.5, cue.endSec + config.offsetSec);
          this.lastCueStartSec = cueStartSec;
          activeTokens = cue.tokens;
        }
      } else if (zhTrack) {
        if (zhTrack.mode === "disabled" || zhTrack.mode === "showing") {
          zhTrack.mode = "hidden";
        }
        const activeZh = readActiveCueText(zhTrack);
        if (activeZh) {
          zhText = activeZh.text;
          cueStartSec = activeZh.startSec;
          cueEndSec = activeZh.endSec;
          this.lastCueStartSec = activeZh.startSec;
        }
      } else if (normalizedDomZh !== null) {
        zhText = normalizedDomZh;
        cueStartSec =
          this.lastDomCaptionStartSec ??
          (Number.isFinite(video.currentTime) ? Math.max(0, video.currentTime) : 0);
        cueEndSec = Math.max(
          cueStartSec + 1.0,
          Number.isFinite(video.currentTime) ? video.currentTime + 2.0 : cueStartSec + 2.0
        );
        this.lastCueStartSec = cueStartSec;
      } else if (lookaheadCoversNow) {
        const cue = findActiveCueWithLinger(
          this.lookaheadCues,
          video.currentTime,
          config.offsetSec,
          lingerSec
        );
        if (cue) {
          zhText = cue.text;
          cueStartSec = Math.max(0, cue.startSec + config.offsetSec);
          cueEndSec = Math.max(cueStartSec + 0.5, cue.endSec + config.offsetSec);
          this.lastCueStartSec = cueStartSec;
          activeTokens = cue.tokens;
        }
      } else if (
        config.liveAsrEnabled &&
        Boolean(
          config.liveSpeakerAudioEnabled ||
            config.tabAudioEnabled ||
            config.liveAudioFallbackEnabled
        ) &&
        this.liveCaption !== null &&
        nowMs < this.liveCaption.expiresAtMs
      ) {
        zhText = this.liveCaption.text;
        cueStartSec = this.liveCaption.startSec;
        cueEndSec = this.liveCaption.endSec;
        isLivePartial = !this.liveCaption.isFinal;
      }

      if (enTrack) {
        if (enTrack.mode === "disabled" && zhText !== null && config.mode === "pinyin_hanzi_en") {
          enTrack.mode = "hidden";
        }
        const activeEn = readActiveCueText(enTrack);
        if (activeEn) {
          if (zhText === null && annotator.containsTargetScript(activeEn.text)) {
            zhText = activeEn.text;
            cueStartSec = activeEn.startSec;
            cueEndSec = activeEn.endSec;
            this.lastCueStartSec = activeEn.startSec;
          } else {
            enText = activeEn.text;
          }
        }
      }
    } else if (normalizedDomZh !== null) {
      zhText = normalizedDomZh;
    }

    const showEn = config.mode === "pinyin_hanzi_en" && enText !== null && zhText !== null;
    if (zhText === null) {
      parts.overlay.hidden = true;
      parts.popover.hidden = true;
      parts.contentEl.textContent = "";
      this.currentZhText = "";
      this.hoveredCharIdx = null;
      this.lastRenderSignature = "";
      this.karaokeNodes = [];
      return;
    }

    const cachedJa = targetLang === "ja" ? this.dictClient.getCached(zhText, "ja") : null;
    const cachedJaSegments =
      cachedJa && cachedJa.segments.length > 0 ? cachedJa.segments : null;

    if (!isPreview) {
      const clipReading =
        targetLang === "ja" && cachedJaSegments !== null
          ? cachedJaSegments.map((seg) => seg.reading || seg.word).join(" ")
          : annotator.formatReading(zhText);
      this.lastActiveClip = {
        zhText,
        pinyin: clipReading,
        enText: enText ?? "",
        startSec: cueStartSec,
        endSec: cueEndSec
      };
    }

    const effectiveToneColors = config.toneColors && annotator.info.supportsToneColors;
    const hasKaraokeTokens = config.karaokeEnabled && activeTokens !== undefined && activeTokens.length > 0;
    const jaFuriganaSig =
      targetLang === "ja"
        ? cachedJaSegments !== null
          ? `jf${cachedJaSegments.length}`
          : "j0"
        : "";
    const signature = [
      targetLang,
      config.mode,
      effectiveToneColors ? "c" : "p",
      hasKaraokeTokens ? `k${activeTokens?.length ?? 0}` : "nk",
      jaFuriganaSig,
      zhText,
      showEn ? enText : "",
      isLivePartial ? "p" : "f",
      isPreview ? "prev" : "live"
    ].join("|");

    if (signature === this.lastRenderSignature) {
      parts.overlay.hidden = false;
      if (video && hasKaraokeTokens) {
        this.updateKaraokeHighlight(video.currentTime, config.offsetSec, config.karaokeEnabled);
      }
      return;
    }
    this.lastRenderSignature = signature;
    this.currentZhText = zhText;
    this.hoveredCharIdx = null;
    parts.popover.hidden = true;

    if (targetLang === "ja" && !cachedJa && !isLivePartial) {
      const requestedText = zhText;
      void this.dictClient.lookup(requestedText, "ja").then((outcome) => {
        if (
          !outcome.ok ||
          outcome.result.segments.length === 0 ||
          this.currentZhText !== requestedText ||
          this.isPointerOverBox ||
          this.lastConfig === null
        ) {
          return;
        }
        this.render(doc, this.activeVideo, this.lastConfig, hostOverride);
      });
    } else if (
      targetLang !== "ja" &&
      config.hoverDictEnabled &&
      annotator.info.supportsOfflineDict &&
      !isLivePartial
    ) {
      void this.dictClient.lookup(zhText, targetLang);
    }

    parts.overlay.hidden = false;
    parts.overlay.dataset["lang"] = targetLang;
    parts.overlay.dataset["toneColors"] = String(effectiveToneColors);
    parts.overlay.dataset["mode"] = annotator.info.supportsPinyinMode ? config.mode : "hanzi_only";
    parts.overlay.dataset["partial"] = String(isLivePartial);
    parts.overlay.dataset["karaoke"] = String(hasKaraokeTokens);

    parts.clipBtn.hidden = isPreview;
    parts.contentEl.textContent = "";
    this.karaokeNodes = [];

    const flatTokens = activeTokens ?? [];
    let tokenSliceOffset = 0;

    if (targetLang === "ja" && cachedJaSegments !== null) {
      const jaLines = buildJapaneseSegmentLines(zhText, cachedJaSegments, (t) =>
        annotator.containsTargetScript(t)
      );
      for (const jaLine of jaLines) {
        const lineEl = doc.createElement("div");
        lineEl.className = "kkx-sub-zh-line";
        const pseudoAnnotated: AnnotatedToken[] = jaLine.map((tok) => ({
          origin: tok.origin,
          pinyin: tok.reading,
          tone: 5,
          isZh: tok.isTarget
        }));
        const remainingTimings = hasKaraokeTokens ? flatTokens.slice(tokenSliceOffset) : [];
        const aligned = hasKaraokeTokens
          ? alignAnnotatedTokensToTimings(pseudoAnnotated, remainingTimings)
          : jaLine.map(() => null);

        let matchedCountInLine = 0;

        for (let i = 0; i < jaLine.length; i += 1) {
          const tok = jaLine[i];
          if (!tok) {
            continue;
          }
          if (!tok.isTarget) {
            const plain = doc.createElement("span");
            plain.className = "kkx-sub-punct";
            plain.textContent = tok.origin;
            lineEl.appendChild(plain);
            continue;
          }

          const timing = aligned[i] ?? null;
          if (timing !== null) {
            matchedCountInLine += 1;
          }

          const hasFurigana = tok.reading.length > 0 && tok.reading !== tok.origin;
          let tokenEl: HTMLElement;

          if (config.mode === "hanzi_only") {
            const hz = doc.createElement("span");
            hz.className = "kkx-sub-hz-only kkx-zh-tok kkx-ja-tok";
            hz.textContent = tok.origin;
            tokenEl = hz;
          } else if (config.mode === "pinyin_only") {
            const py = doc.createElement("span");
            py.className = "kkx-sub-py-only kkx-zh-tok kkx-ja-tok";
            py.textContent = tok.reading || tok.romanization || tok.origin;
            tokenEl = py;
          } else if (hasFurigana) {
            const ruby = doc.createElement("ruby");
            ruby.className = "kkx-sub-ruby kkx-zh-tok kkx-ja-tok";
            ruby.appendChild(doc.createTextNode(tok.origin));
            const rt = doc.createElement("rt");
            rt.className = "kkx-sub-rt";
            rt.textContent = tok.reading;
            ruby.appendChild(rt);
            tokenEl = ruby;
          } else {
            const hz = doc.createElement("span");
            hz.className = "kkx-sub-hz-only kkx-zh-tok kkx-ja-tok";
            hz.textContent = tok.origin;
            tokenEl = hz;
          }

          tokenEl.dataset["charIdx"] = String(tok.charIdx);
          tokenEl.dataset["charLen"] = String(Array.from(tok.origin).length);
          tokenEl.dataset["hanzi"] = tok.origin;

          if (timing !== null) {
            tokenEl.dataset["start"] = timing.startSec.toFixed(3);
            tokenEl.dataset["end"] = timing.endSec.toFixed(3);
            this.karaokeNodes.push({
              el: tokenEl,
              startSec: timing.startSec,
              endSec: timing.endSec
            });
          }

          lineEl.appendChild(tokenEl);
        }

        tokenSliceOffset += matchedCountInLine;
        parts.contentEl.appendChild(lineEl);
      }
    } else {
      const zhLines = zhText.split("\n").filter((line) => line.trim().length > 0);
      const langClassSuffix =
        targetLang === "ja"
          ? " kkx-ja-tok"
          : targetLang === "ko"
            ? " kkx-ko-tok"
            : "";
      let globalCharIndex = 0;

      for (let lineIdx = 0; lineIdx < zhLines.length; lineIdx += 1) {
        const line = zhLines[lineIdx];
        if (line === undefined) {
          continue;
        }
        if (lineIdx > 0) {
          globalCharIndex += 1;
        }
        const lineEl = doc.createElement("div");
        lineEl.className = "kkx-sub-zh-line";
        const annotated = annotator.annotate(line);
        const remainingTimings =
          hasKaraokeTokens ? flatTokens.slice(tokenSliceOffset) : [];
        const aligned = hasKaraokeTokens
          ? alignAnnotatedTokensToTimings(annotated, remainingTimings)
          : annotated.map(() => null);

        let matchedCountInLine = 0;

        for (let i = 0; i < annotated.length; i += 1) {
          const token = annotated[i];
          if (!token) {
            continue;
          }
          const tokenLen = Array.from(token.origin).length;
          const charIdx = globalCharIndex;
          globalCharIndex += tokenLen;

          if (!token.isZh) {
            const plain = doc.createElement("span");
            plain.className = "kkx-sub-punct";
            plain.textContent = token.origin;
            lineEl.appendChild(plain);
            continue;
          }

          const toneClassSuffix = annotator.info.supportsToneColors
            ? ` kkx-tone-${token.tone}`
            : "";
          const timing = aligned[i] ?? null;
          if (timing !== null) {
            matchedCountInLine += 1;
          }

          let tokenEl: HTMLElement;

          if (
            !annotator.info.supportsPinyinMode ||
            config.mode === "hanzi_only" ||
            (config.mode !== "pinyin_only" && token.pinyin.length === 0)
          ) {
            const hz = doc.createElement("span");
            hz.className = `kkx-sub-hz-only kkx-zh-tok${langClassSuffix}${toneClassSuffix}`;
            hz.textContent = token.origin;
            tokenEl = hz;
          } else if (config.mode === "pinyin_only") {
            const py = doc.createElement("span");
            py.className = `kkx-sub-py-only kkx-zh-tok${langClassSuffix}${toneClassSuffix}`;
            py.textContent = token.pinyin || token.origin;
            tokenEl = py;
          } else {
            const ruby = doc.createElement("ruby");
            ruby.className = `kkx-sub-ruby kkx-zh-tok${langClassSuffix}${toneClassSuffix}`;
            ruby.appendChild(doc.createTextNode(token.origin));
            const rt = doc.createElement("rt");
            rt.className = `kkx-sub-rt${toneClassSuffix}`;
            rt.textContent = token.pinyin;
            ruby.appendChild(rt);
            tokenEl = ruby;
          }

          tokenEl.dataset["charIdx"] = String(charIdx);
          tokenEl.dataset["charLen"] = String(tokenLen);
          tokenEl.dataset["hanzi"] = token.origin;

          if (timing !== null) {
            tokenEl.dataset["start"] = timing.startSec.toFixed(3);
            tokenEl.dataset["end"] = timing.endSec.toFixed(3);
            this.karaokeNodes.push({
              el: tokenEl,
              startSec: timing.startSec,
              endSec: timing.endSec
            });
          }

          lineEl.appendChild(tokenEl);
        }

        tokenSliceOffset += matchedCountInLine;
        parts.contentEl.appendChild(lineEl);
      }
    }

    if (showEn && enText) {
      const enEl = doc.createElement("div");
      enEl.className = "kkx-sub-en-line";
      enEl.textContent = enText;
      parts.contentEl.appendChild(enEl);
    }

    if (video && hasKaraokeTokens) {
      this.updateKaraokeHighlight(video.currentTime, config.offsetSec, config.karaokeEnabled);
    }
  }

  private handleTokenHover(doc: Document, target: EventTarget | null): void {
    const config = this.lastConfig;
    const parts = this.overlayParts;
    if (!config || !config.hoverDictEnabled || !parts) {
      return;
    }
    const targetLang: TargetLanguage = config.targetLanguage ?? "zh";
    const annotator = resolveLanguageAnnotator(targetLang);
    if (!annotator.info.supportsOfflineDict) {
      return;
    }
    const targetEl = asHtmlElement(doc, target);
    if (!targetEl) {
      return;
    }
    const tokenEl = targetEl.closest<HTMLElement>("[data-char-idx]");
    if (!tokenEl) {
      return;
    }
    const rawIdx = tokenEl.dataset["charIdx"];
    const hanzi = tokenEl.dataset["hanzi"] ?? "";
    if (rawIdx === undefined || hanzi.length === 0) {
      return;
    }
    const charIdx = Number(rawIdx);
    if (!Number.isInteger(charIdx) || charIdx === this.hoveredCharIdx) {
      return;
    }
    this.hoveredCharIdx = charIdx;

    const queryText = this.currentZhText;
    const cached = this.dictClient.getCached(queryText, targetLang);
    if (cached) {
      this.renderDictResultPopover(
        doc,
        parts,
        cached.segments,
        queryText,
        charIdx,
        hanzi,
        config.toneColors,
        targetLang
      );
      return;
    }

    void this.dictClient.lookup(queryText, targetLang).then((outcome) => {
      if (this.currentZhText !== queryText || this.hoveredCharIdx !== charIdx) {
        return;
      }
      if (!outcome.ok) {
        this.highlightCharRange(parts.contentEl, charIdx, charIdx + Array.from(hanzi).length);
        this.renderOfflineDictPopover(
          doc,
          parts.popover,
          hanzi,
          config.toneColors,
          targetLang,
          outcome.error
        );
        return;
      }
      this.renderDictResultPopover(
        doc,
        parts,
        outcome.result.segments,
        queryText,
        charIdx,
        hanzi,
        config.toneColors,
        targetLang
      );
    });
  }

  private highlightCharRange(contentEl: HTMLElement, startIdx: number, endIdx: number): void {
    const tokens = contentEl.querySelectorAll<HTMLElement>("[data-char-idx]");
    for (const el of Array.from(tokens)) {
      const idx = Number(el.dataset["charIdx"]);
      const rawLen = Number(el.dataset["charLen"]);
      const len = Number.isInteger(rawLen) && rawLen > 0 ? rawLen : 1;
      const active = Number.isInteger(idx) && idx < endIdx && idx + len > startIdx;
      el.classList.toggle("kkx-word-hover", active);
    }
  }

  private clearWordHighlights(contentEl: HTMLElement): void {
    const highlighted = contentEl.querySelectorAll<HTMLElement>(".kkx-word-hover");
    for (const el of Array.from(highlighted)) {
      el.classList.remove("kkx-word-hover");
    }
  }

  private renderDictResultPopover(
    doc: Document,
    parts: OverlayDomParts,
    segments: readonly DictSegment[],
    fullText: string,
    charIdx: number,
    fallbackHanzi: string,
    toneColors: boolean,
    targetLang: TargetLanguage
  ): void {
    const resolved = resolveSegmentAtCharIndex(segments, fullText, charIdx);
    if (!resolved) {
      this.highlightCharRange(
        parts.contentEl,
        charIdx,
        charIdx + Array.from(fallbackHanzi).length
      );
      const notFoundMsg =
        targetLang === "ja"
          ? "No JMdict entry found for this word"
          : targetLang === "ko"
            ? "No KengDic entry found for this word"
            : "No CC-CEDICT entry found for this character";
      this.renderOfflineDictPopover(
        doc,
        parts.popover,
        fallbackHanzi,
        toneColors,
        targetLang,
        notFoundMsg
      );
      return;
    }

    this.highlightCharRange(parts.contentEl, resolved.startIdx, resolved.endIdx);
    const { segment } = resolved;
    const popover = parts.popover;
    popover.textContent = "";

    const header = doc.createElement("div");
    header.className = "kkx-dict-header";

    const wordWrap = doc.createElement("div");
    wordWrap.className = "kkx-dict-word-group";

    const wordEl = doc.createElement("span");
    wordEl.className = "kkx-dict-word";
    wordEl.textContent = segment.word;
    wordWrap.appendChild(wordEl);

    if (segment.traditional && segment.traditional !== segment.word) {
      const tradEl = doc.createElement("span");
      tradEl.className = "kkx-dict-trad";
      tradEl.textContent = `(${segment.traditional})`;
      wordWrap.appendChild(tradEl);
    }

    if (segment.lemma && segment.lemma !== segment.word) {
      const lemmaEl = doc.createElement("span");
      lemmaEl.className = "kkx-dict-lemma";
      lemmaEl.textContent = `→ ${segment.lemma}`;
      wordWrap.appendChild(lemmaEl);
    }

    header.appendChild(wordWrap);

    const metaWrap = doc.createElement("div");
    metaWrap.className = "kkx-dict-meta";

    if (targetLang === "ja") {
      if (segment.reading.length > 0) {
        const furiganaEl = doc.createElement("span");
        furiganaEl.className = "kkx-dict-pinyin";
        furiganaEl.textContent = segment.reading;
        metaWrap.appendChild(furiganaEl);
      }
      if (segment.romanization.length > 0) {
        const romajiEl = doc.createElement("span");
        romajiEl.className = "kkx-dict-romaji";
        romajiEl.textContent = segment.romanization;
        metaWrap.appendChild(romajiEl);
      }
    } else if (targetLang === "ko") {
      const koReading = segment.romanization || segment.reading || romanizeKorean(segment.word);
      if (koReading.length > 0) {
        const koEl = doc.createElement("span");
        koEl.className = "kkx-dict-pinyin";
        koEl.textContent = koReading;
        metaWrap.appendChild(koEl);
      }
    } else {
      metaWrap.appendChild(renderToneColoredPinyin(doc, segment.word, segment.pinyin, toneColors));
    }

    const levelBadge =
      segment.levelLabel ?? (segment.hsk !== null ? `HSK ${segment.hsk}` : null);
    if (levelBadge !== null && levelBadge.length > 0) {
      const hskEl = doc.createElement("span");
      hskEl.className = "kkx-hsk-badge";
      hskEl.textContent = levelBadge;
      metaWrap.appendChild(hskEl);
    }

    header.appendChild(metaWrap);
    popover.appendChild(header);

    const defsEl = doc.createElement("div");
    defsEl.className = "kkx-dict-defs";
    if (segment.definitions.length > 0) {
      const topDefs = segment.definitions.slice(0, 4);
      for (const def of topDefs) {
        const item = doc.createElement("div");
        item.className = "kkx-dict-def-item";
        item.textContent = `• ${def}`;
        defsEl.appendChild(item);
      }
    } else {
      const empty = doc.createElement("div");
      empty.className = "kkx-dict-offline";
      empty.textContent = "No English definition available";
      defsEl.appendChild(empty);
    }
    popover.appendChild(defsEl);
    popover.hidden = false;
  }

  private renderOfflineDictPopover(
    doc: Document,
    popover: HTMLElement,
    hanzi: string,
    toneColors: boolean,
    targetLang: TargetLanguage,
    message: string
  ): void {
    popover.textContent = "";

    const header = doc.createElement("div");
    header.className = "kkx-dict-header";

    const wordEl = doc.createElement("span");
    wordEl.className = "kkx-dict-word";
    wordEl.textContent = hanzi;
    header.appendChild(wordEl);

    if (targetLang === "ko") {
      const koEl = doc.createElement("span");
      koEl.className = "kkx-dict-pinyin";
      koEl.textContent = romanizeKorean(hanzi);
      header.appendChild(koEl);
    } else if (targetLang === "zh" || targetLang === "yue") {
      header.appendChild(renderToneColoredPinyin(doc, hanzi, "", toneColors));
    }
    popover.appendChild(header);

    const note = doc.createElement("div");
    note.className = "kkx-dict-offline";
    note.textContent = message;
    popover.appendChild(note);
    popover.hidden = false;
  }

  private resolveActiveSource(
    video: HTMLVideoElement | null,
    liveAsrEnabled: boolean,
    liveAudioFallbackEnabled: boolean,
    domZhCaption: string | null = this.lastDomZhCaption,
    targetLanguage: TargetLanguage = this.lastConfig?.targetLanguage ?? "zh"
  ): "custom_srt" | "native_zh_track" | "dom_caption" | "lookahead" | "live_asr" | "preview" | "none" {
    const now = Date.now();
    if (now < this.previewUntilMs) {
      return "preview";
    }
    if (this.customCues.length > 0) {
      return "custom_srt";
    }
    if (video && this.findLanguageTracks(video, targetLanguage).zhTrack !== null) {
      return "native_zh_track";
    }
    if (domZhCaption !== null && domZhCaption.trim().length > 0) {
      return "dom_caption";
    }
    if (
      liveAsrEnabled &&
      video &&
      this.lookaheadCues.length > 0 &&
      this.isTimeCoveredByLookahead(video.currentTime)
    ) {
      return "lookahead";
    }
    if (
      liveAsrEnabled &&
      liveAudioFallbackEnabled &&
      this.liveCaption !== null &&
      now < this.liveCaption.expiresAtMs
    ) {
      return "live_asr";
    }
    return "none";
  }

  private findLanguageTracks(
    video: HTMLVideoElement,
    targetLanguage: TargetLanguage = "zh"
  ): {
    readonly zhTrack: TextTrack | null;
    readonly enTrack: TextTrack | null;
  } {
    const targetRole: TrackLanguageRole =
      targetLanguage === "ja" ? "ja" : targetLanguage === "ko" ? "ko" : "zh";
    let zhTrack: TextTrack | null = null;
    let enTrack: TextTrack | null = null;
    const { textTracks } = video;
    for (let i = 0; i < textTracks.length; i += 1) {
      const track = textTracks[i];
      if (!track) {
        continue;
      }
      const role = classifyTrackLanguage(track.label, track.language);
      if (role === targetRole && zhTrack === null) {
        zhTrack = track;
      } else if (role === "en" && enTrack === null) {
        enTrack = track;
      }
    }
    return { zhTrack, enTrack };
  }

  public renderHealth(
    doc: Document,
    host: HTMLElement | null,
    visible: boolean,
    health: SubtitleOverlayHealth
  ): void {
    if (!host) {
      return;
    }
    const parts = this.ensureHealthElement(doc, host);
    if (!visible) {
      if (!parts.pill.hidden) {
        parts.pill.hidden = true;
      }
      return;
    }
    if (parts.pill.hidden) {
      parts.pill.hidden = false;
    }
    if (parts.pill.dataset["tone"] !== health.tone) {
      parts.pill.dataset["tone"] = health.tone;
    }
    if (parts.pill.title !== health.label) {
      parts.pill.title = health.label;
    }
    if (parts.labelEl.textContent !== health.label) {
      parts.labelEl.textContent = health.label;
    }
  }

  private ensureHealthElement(doc: Document, host: HTMLElement): HealthDomParts {
    if (this.healthParts && this.healthParts.pill.isConnected) {
      if (this.healthParts.pill.parentElement !== host) {
        host.appendChild(this.healthParts.pill);
      }
      return this.healthParts;
    }

    const existing = doc.getElementById(HEALTH_PILL_ID);
    if (existing) {
      existing.remove();
    }

    const pill = doc.createElement("div");
    pill.id = HEALTH_PILL_ID;
    pill.className = "kkx-health-pill";
    pill.hidden = true;

    const dot = doc.createElement("span");
    dot.className = "kkx-health-dot";
    pill.appendChild(dot);

    const labelEl = doc.createElement("span");
    labelEl.className = "kkx-health-label";
    pill.appendChild(labelEl);

    host.appendChild(pill);
    this.healthParts = { pill, labelEl };
    return this.healthParts;
  }

  private ensureOverlayElement(doc: Document, host: HTMLElement): OverlayDomParts {
    if (this.overlayParts && this.overlayParts.overlay.isConnected) {
      if (this.overlayParts.overlay.parentElement !== host) {
        host.appendChild(this.overlayParts.overlay);
      }
      return this.overlayParts;
    }

    const existing = doc.getElementById(OVERLAY_ID);
    if (existing) {
      existing.remove();
    }

    const overlay = doc.createElement("div");
    overlay.id = OVERLAY_ID;
    overlay.className = "kkx-sub-overlay";
    overlay.hidden = true;

    const box = doc.createElement("div");
    box.className = "kkx-sub-box";

    const dragHandle = doc.createElement("button");
    dragHandle.type = "button";
    dragHandle.className = "kkx-drag-handle";
    dragHandle.title = "Drag vertically to adjust position";
    dragHandle.setAttribute("aria-label", "Drag vertically to adjust subtitle position");
    let dragStartY = 0;
    let dragStartPct = DEFAULT_OVERLAY_BOTTOM_PCT;
    let dragHostHeight = 1;
    let dragPointerId: number | null = null;

    dragHandle.addEventListener("pointerdown", (event) => {
      if (!event.isTrusted || event.button !== 0) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      const parentRect = overlay.parentElement?.getBoundingClientRect();
      dragHostHeight = Math.max(120, parentRect?.height ?? doc.defaultView?.innerHeight ?? 720);
      dragStartY = event.clientY;
      const fs = isDocumentFullscreen(doc);
      this.dragActiveFullscreen = fs;
      dragStartPct = this.resolveConfiguredBottomPct(fs, this.lastConfig);
      this.dragActiveBottomPct = dragStartPct;
      dragPointerId = event.pointerId;
      overlay.dataset["dragging"] = "true";
      dragHandle.setPointerCapture(event.pointerId);
    });

    dragHandle.addEventListener("pointermove", (event) => {
      if (dragPointerId !== event.pointerId || this.dragActiveBottomPct === null) {
        return;
      }
      event.preventDefault();
      const deltaYPct = ((dragStartY - event.clientY) / dragHostHeight) * 100;
      const nextPct = clampOverlayBottomPct(dragStartPct + deltaYPct);
      this.dragActiveBottomPct = nextPct;
      overlay.style.bottom = `${nextPct}%`;
    });

    const finishDrag = (event: PointerEvent): void => {
      if (dragPointerId !== event.pointerId) {
        return;
      }
      const finalPct = this.dragActiveBottomPct;
      const finalFullscreen = this.dragActiveFullscreen;
      dragPointerId = null;
      this.dragActiveBottomPct = null;
      delete overlay.dataset["dragging"];
      if (dragHandle.hasPointerCapture(event.pointerId)) {
        dragHandle.releasePointerCapture(event.pointerId);
      }
      if (finalPct !== null) {
        this.callbacks.onOverlayBottomPctChange?.(finalFullscreen, finalPct);
      }
    };

    dragHandle.addEventListener("pointerup", finishDrag);
    dragHandle.addEventListener("pointercancel", finishDrag);
    box.appendChild(dragHandle);

    const popover = doc.createElement("div");
    popover.className = "kkx-dict-popover";
    popover.hidden = true;
    box.appendChild(popover);

    const clipBtn = doc.createElement("button");
    clipBtn.type = "button";
    clipBtn.className = "kkx-clip-btn";
    clipBtn.title = "Save Clip to Drama Vault (S)";
    clipBtn.setAttribute("aria-label", "Save Clip to Drama Vault");
    clipBtn.appendChild(createBookmarkIcon(doc));
    clipBtn.addEventListener("click", (event) => {
      if (!event.isTrusted) {
        return;
      }
      event.preventDefault();
      event.stopPropagation();
      this.callbacks.onClipRequested?.();
    });
    box.appendChild(clipBtn);

    const contentEl = doc.createElement("div");
    contentEl.className = "kkx-sub-content";
    box.appendChild(contentEl);

    box.addEventListener("mouseenter", () => {
      if (this.hoverLeaveTimer !== null) {
        clearTimeout(this.hoverLeaveTimer);
        this.hoverLeaveTimer = null;
      }
      this.isPointerOverBox = true;
      const video = this.activeVideo;
      if (
        this.lastConfig?.hoverPauseEnabled &&
        video &&
        !video.paused &&
        !video.ended
      ) {
        this.pausedByHover = true;
        this.callbacks.onHoverPauseChange?.(true);
        video.pause();
      }
    });

    box.addEventListener("mouseleave", () => {
      if (this.hoverLeaveTimer !== null) {
        clearTimeout(this.hoverLeaveTimer);
      }
      this.hoverLeaveTimer = setTimeout(() => {
        this.hoverLeaveTimer = null;
        this.isPointerOverBox = false;
        popover.hidden = true;
        this.hoveredCharIdx = null;
        this.clearWordHighlights(contentEl);
        if (this.pausedByHover) {
          this.pausedByHover = false;
          this.callbacks.onHoverPauseChange?.(false);
          if (this.activeVideo && this.activeVideo.paused && !this.activeVideo.ended) {
            void this.activeVideo.play().catch(() => undefined);
          }
        }
      }, HOVER_LEAVE_DEBOUNCE_MS);
    });

    contentEl.addEventListener("mouseover", (event) => {
      this.handleTokenHover(doc, event.target);
    });

    overlay.appendChild(box);
    host.appendChild(overlay);

    this.overlayParts = {
      overlay,
      box,
      dragHandle,
      popover,
      clipBtn,
      contentEl
    };
    return this.overlayParts;
  }

  private resolveConfiguredBottomPct(
    isFullscreen: boolean,
    config: SubtitleOverlayConfig | null
  ): number {
    if (isFullscreen) {
      return clampOverlayBottomPct(
        config?.fullscreenOverlayBottomPct ?? DEFAULT_FULLSCREEN_OVERLAY_BOTTOM_PCT
      );
    }
    return clampOverlayBottomPct(
      config?.overlayBottomPct ??
        (config?.mode === "pinyin_only" ? 16 : DEFAULT_OVERLAY_BOTTOM_PCT)
    );
  }

  private applyOverlayVerticalPosition(
    doc: Document,
    overlay: HTMLElement,
    config: SubtitleOverlayConfig
  ): void {
    const fs = isDocumentFullscreen(doc);
    overlay.dataset["fullscreen"] = String(fs);
    if (this.dragActiveBottomPct !== null && this.dragActiveFullscreen === fs) {
      overlay.style.bottom = `${this.dragActiveBottomPct}%`;
      return;
    }
    const pct = this.resolveConfiguredBottomPct(fs, config);
    overlay.style.bottom = `${pct}%`;
  }

  private ensureFullscreenListener(doc: Document): void {
    if (this.fullscreenDoc === doc) {
      return;
    }
    this.fullscreenDoc = doc;
    const onFullscreenChange = (): void => {
      if (this.overlayParts && this.lastConfig) {
        this.applyOverlayVerticalPosition(doc, this.overlayParts.overlay, this.lastConfig);
      }
    };
    doc.addEventListener("fullscreenchange", onFullscreenChange);
    doc.addEventListener("webkitfullscreenchange", onFullscreenChange);
  }
}
