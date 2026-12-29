import { z } from "zod";

export const PinyinDisplayModeSchema = z.enum([
  "pinyin_hanzi_en",
  "pinyin_only",
  "pinyin_hanzi",
  "hanzi_only"
]);

export type PinyinDisplayMode = z.infer<typeof PinyinDisplayModeSchema>;

export const TargetLanguageSchema = z.enum(["zh", "ja", "ko", "yue"]);

export type TargetLanguage = z.infer<typeof TargetLanguageSchema>;

export const DEFAULT_SIDECAR_URL = "http://127.0.0.1:8766";
export const DEFAULT_SIDECAR_WS_URL = "ws://127.0.0.1:8766";

export interface NormalizedSidecarUrls {
  readonly httpBaseUrl: string;
  readonly wsUrl: string;
}

const DEFAULT_NORMALIZED_SIDECAR_URLS: NormalizedSidecarUrls = {
  httpBaseUrl: DEFAULT_SIDECAR_URL,
  wsUrl: DEFAULT_SIDECAR_WS_URL
};

const SUPPORTED_SIDECAR_SCHEME_RE = /^(https?|wss?):\/\//i;
const ANY_SCHEME_RE = /^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//;
const DISALLOWED_URL_CHARS_RE = /[\s\\\u0000-\u001f\u007f]/;

export function normalizeSidecarUrls(rawUrl: string): NormalizedSidecarUrls {
  const trimmed = rawUrl.trim();
  if (trimmed.length === 0 || DISALLOWED_URL_CHARS_RE.test(trimmed)) {
    return DEFAULT_NORMALIZED_SIDECAR_URLS;
  }

  let candidate: string;
  if (SUPPORTED_SIDECAR_SCHEME_RE.test(trimmed)) {
    candidate = trimmed;
  } else if (ANY_SCHEME_RE.test(trimmed)) {
    return DEFAULT_NORMALIZED_SIDECAR_URLS;
  } else {
    if (
      trimmed.startsWith("/") ||
      trimmed.startsWith("?") ||
      trimmed.startsWith("#") ||
      trimmed.startsWith("@") ||
      trimmed.startsWith(":")
    ) {
      return DEFAULT_NORMALIZED_SIDECAR_URLS;
    }
    candidate = `http://${trimmed}`;
  }

  try {
    const parsed = new URL(candidate);
    if (
      parsed.protocol !== "http:" &&
      parsed.protocol !== "https:" &&
      parsed.protocol !== "ws:" &&
      parsed.protocol !== "wss:"
    ) {
      return DEFAULT_NORMALIZED_SIDECAR_URLS;
    }
    if (
      parsed.username.length > 0 ||
      parsed.password.length > 0 ||
      parsed.hostname.length === 0 ||
      parsed.host.length === 0
    ) {
      return DEFAULT_NORMALIZED_SIDECAR_URLS;
    }

    const isSecure = parsed.protocol === "https:" || parsed.protocol === "wss:";
    const httpProtocol = isSecure ? "https:" : "http:";
    const wsProtocol = isSecure ? "wss:" : "ws:";
    const cleanPath = parsed.pathname.replace(/\/+$/, "");

    const httpBaseUrl = `${httpProtocol}//${parsed.host}${cleanPath}`;
    const wsUrl = `${wsProtocol}//${parsed.host}${cleanPath}`;

    if (httpBaseUrl.endsWith("/") || wsUrl.endsWith("/")) {
      return DEFAULT_NORMALIZED_SIDECAR_URLS;
    }

    new URL(httpBaseUrl);
    new URL(wsUrl);
    return { httpBaseUrl, wsUrl };
  } catch {
    return DEFAULT_NORMALIZED_SIDECAR_URLS;
  }
}

export function buildTicketedWsUrl(wsBaseUrl: string, ticket: string | null): string {
  const cleanBase = wsBaseUrl.replace(/\/+$/, "");
  const wsEndpoint = cleanBase.endsWith("/ws") ? cleanBase : `${cleanBase}/ws`;
  const trimmedTicket = ticket?.trim() ?? "";
  if (trimmedTicket.length === 0) {
    return wsEndpoint;
  }
  const separator = wsEndpoint.includes("?") ? "&" : "?";
  return `${wsEndpoint}${separator}ticket=${encodeURIComponent(trimmedTicket)}`;
}

export function buildSidecarAuthHeaders(token: string): Record<string, string> {
  const trimmed = token.trim();
  return trimmed.length > 0 ? { Authorization: `Bearer ${trimmed}` } : {};
}

export const WsTicketResponseSchema = z.object({
  ok: z.boolean().optional(),
  ticket: z.string().min(1)
});

export const SidecarHealthResponseSchema = z.object({
  ok: z.boolean(),
  auth_required: z.boolean().optional(),
  version: z.string().optional(),
  service: z.string().optional(),
  engine: z.string().optional()
});

export type SidecarHealthResponse = z.infer<typeof SidecarHealthResponseSchema>;

export const CUSTOM_ORIGIN_SCRIPT_PREFIX = "kkx-custom-origin-";

function fnv1aHex(input: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < input.length; i += 1) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

export function customOriginScriptId(originPattern: string): string {
  const normalized = originPattern.trim().toLowerCase();
  const slug = normalized
    .replace(/^https?:\/\//, "")
    .replace(/\/\*$/, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 32);
  const suffix = fnv1aHex(normalized);
  return slug.length > 0
    ? `${CUSTOM_ORIGIN_SCRIPT_PREFIX}${slug}-${suffix}`
    : `${CUSTOM_ORIGIN_SCRIPT_PREFIX}${suffix}`;
}

const OriginPatternSchema = z
  .string()
  .min(1)
  .refine(
    (val) => /^https?:\/\/[^/\s]+\/\*$/.test(val.trim()),
    "Origin pattern must match http(s)://<host>/*"
  );

export const UserSettingsSchema = z.object({
  theaterMode: z.boolean().default(true),
  hideSidebar: z.boolean().default(false),
  stallRecovery: z.boolean().default(true),
  autoplayNext: z.boolean().default(true),
  autoResume: z.boolean().default(true),
  pinyinEnabled: z.boolean().default(true),
  targetLanguage: TargetLanguageSchema.default("zh"),
  pinyinMode: PinyinDisplayModeSchema.default("pinyin_hanzi"),
  toneColors: z.boolean().default(true),
  subtitleOffsetSec: z.number().finite().min(-30).max(30).default(0),
  overlayBottomPct: z.number().finite().min(2).max(85).default(14),
  fullscreenOverlayBottomPct: z.number().finite().min(2).max(85).default(24),
  autoSearchCaptions: z.boolean().default(false),
  allowTranslatedCaptions: z.boolean().default(false),
  liveAsrEnabled: z.boolean().default(true),
  liveSpeakerAudioEnabled: z.boolean().default(false),
  tabAudioEnabled: z.boolean().default(false),
  sidecarUrl: z.string().default(DEFAULT_SIDECAR_URL),
  sidecarToken: z.string().default(""),
  wyzieApiKey: z.string().default(""),
  hoverPauseEnabled: z.boolean().default(true),
  hoverDictEnabled: z.boolean().default(true),
  blurEnglish: z.boolean().default(false),
  karaokeEnabled: z.boolean().default(true),
  ankiEnabled: z.boolean().default(false),
  ankiDeck: z.string().default("Mandarin::Drama Mining"),
  glossary: z.string().default(""),
  customOrigins: z.array(z.string()).default([])
});

export type UserSettings = z.infer<typeof UserSettingsSchema>;

export const DEFAULT_SETTINGS: UserSettings = UserSettingsSchema.parse({});

export const TimedTokenSpanSchema = z.object({
  text: z.string().min(1),
  startSec: z.number().finite().nonnegative(),
  endSec: z.number().finite().nonnegative()
});

export type TimedTokenSpan = z.infer<typeof TimedTokenSpanSchema>;

export const TimedCueSchema = z.object({
  startSec: z.number().finite().nonnegative(),
  endSec: z.number().finite().nonnegative(),
  text: z.string().min(1),
  tokens: z.array(TimedTokenSpanSchema).optional()
});

export type TimedCue = z.infer<typeof TimedCueSchema>;

export const LookaheadStateSchema = z.object({
  episodeKey: z.string(),
  state: z.enum(["idle", "fetching", "ready", "error"]),
  coveredUntilSec: z.number().finite().nonnegative(),
  totalCues: z.number().int().nonnegative(),
  detail: z.string()
});

export type LookaheadState = z.infer<typeof LookaheadStateSchema>;

export const DEFAULT_LOOKAHEAD_STATE: LookaheadState = {
  episodeKey: "",
  state: "idle",
  coveredUntilSec: 0,
  totalCues: 0,
  detail: ""
};

export const LiveAsrTransportModeSchema = z.enum(["none", "ws", "http_readonly"]);

export type LiveAsrTransportMode = z.infer<typeof LiveAsrTransportModeSchema>;

export const LiveAsrStateSchema = z.object({
  enabled: z.boolean(),
  connected: z.boolean(),
  transportMode: LiveAsrTransportModeSchema.default("none"),
  wsUrl: z.string(),
  modelName: z.string().nullable(),
  deviceName: z.string().nullable(),
  lastLatencyMs: z.number().int().nonnegative().nullable(),
  lastError: z.string().nullable(),
  lookahead: LookaheadStateSchema.default(DEFAULT_LOOKAHEAD_STATE)
});

export type LiveAsrState = z.infer<typeof LiveAsrStateSchema>;

export const DEFAULT_LIVE_ASR_STATE: LiveAsrState = {
  enabled: false,
  connected: false,
  transportMode: "none",
  wsUrl: "ws://127.0.0.1:8766",
  modelName: null,
  deviceName: null,
  lastLatencyMs: null,
  lastError: null,
  lookahead: DEFAULT_LOOKAHEAD_STATE
};

export const DictSegmentSchema = z.object({
  word: z.string().min(1),
  traditional: z.string().nullable().default(null),
  pinyin: z.string().default(""),
  reading: z.string().default(""),
  romanization: z.string().default(""),
  lemma: z.string().nullable().default(null),
  definitions: z.array(z.string()).default([]),
  hsk: z.number().int().min(1).max(9).nullable().default(null),
  levelLabel: z.string().nullable().default(null),
  startIdx: z.number().int().nonnegative().optional(),
  endIdx: z.number().int().nonnegative().optional()
});

export type DictSegment = z.infer<typeof DictSegmentSchema>;

export const DictLookupResultSchema = z.object({
  text: z.string(),
  segments: z.array(DictSegmentSchema),
  available: z.boolean().default(true)
});

export type DictLookupResult = z.infer<typeof DictLookupResultSchema>;

const WireDictSegmentSchema = z.object({
  word: z.string().min(1).optional(),
  simplified: z.string().min(1).optional(),
  text: z.string().min(1).optional(),
  traditional: z.string().nullable().optional(),
  pinyin: z.string().nullable().optional(),
  reading: z.string().nullable().optional(),
  furigana: z.string().nullable().optional(),
  kana: z.string().nullable().optional(),
  romanization: z.string().nullable().optional(),
  romaji: z.string().nullable().optional(),
  lemma: z.string().nullable().optional(),
  dictionary_form: z.string().nullable().optional(),
  definitions: z.union([z.array(z.string()), z.string()]).optional(),
  glosses: z.union([z.array(z.string()), z.string()]).optional(),
  english: z.union([z.array(z.string()), z.string()]).optional(),
  hsk: z.number().int().min(1).max(9).nullable().optional(),
  hsk_level: z.number().int().min(1).max(9).nullable().optional(),
  level_label: z.string().nullable().optional(),
  levelLabel: z.string().nullable().optional(),
  start_idx: z.number().int().nonnegative().optional(),
  end_idx: z.number().int().nonnegative().optional(),
  start: z.number().int().nonnegative().optional(),
  end: z.number().int().nonnegative().optional()
});

const WireDictResponseSchema = z.object({
  text: z.string().optional(),
  available: z.boolean().optional(),
  segments: z.array(WireDictSegmentSchema).optional(),
  entries: z.array(WireDictSegmentSchema).optional(),
  words: z.array(WireDictSegmentSchema).optional(),
  tokens: z.array(WireDictSegmentSchema).optional()
});

function normalizeDefinitions(raw: string | readonly string[] | undefined): string[] {
  if (raw === undefined) {
    return [];
  }
  if (typeof raw === "string") {
    return raw
      .split("/")
      .map((s) => s.trim())
      .filter((s) => s.length > 0);
  }
  return raw.map((s) => s.trim()).filter((s) => s.length > 0);
}

export function parseSidecarDictResponse(
  raw: unknown,
  fallbackText: string
): DictLookupResult | null {
  const parsed = WireDictResponseSchema.safeParse(raw);
  if (!parsed.success) {
    return null;
  }
  const rawList =
    parsed.data.segments ??
    parsed.data.entries ??
    parsed.data.words ??
    parsed.data.tokens ??
    [];

  const segments: DictSegment[] = [];
  for (const item of rawList) {
    const word = item.word ?? item.simplified ?? item.text;
    if (!word) {
      continue;
    }
    const defs = normalizeDefinitions(item.definitions ?? item.glosses ?? item.english);
    const startIdx = item.start_idx ?? item.start;
    const endIdx = item.end_idx ?? item.end;
    const hsk = item.hsk ?? item.hsk_level ?? null;
    const rawLevelLabel = item.level_label ?? item.levelLabel ?? null;
    const trimmedLevelLabel =
      rawLevelLabel !== null && rawLevelLabel.trim().length > 0 ? rawLevelLabel.trim() : null;
    const levelLabel = trimmedLevelLabel ?? (hsk !== null ? `HSK ${hsk}` : null);
    const base: DictSegment = {
      word,
      traditional: item.traditional ?? null,
      pinyin: item.pinyin ?? "",
      reading: item.reading ?? item.furigana ?? item.kana ?? "",
      romanization: item.romanization ?? item.romaji ?? "",
      lemma: item.lemma ?? item.dictionary_form ?? null,
      definitions: defs,
      hsk,
      levelLabel
    };
    if (startIdx !== undefined && endIdx !== undefined) {
      segments.push({ ...base, startIdx, endIdx });
    } else {
      segments.push(base);
    }
  }

  return {
    text: parsed.data.text ?? fallbackText,
    segments,
    available: parsed.data.available ?? true
  };
}

export const ClipSaveRequestPayloadSchema = z.object({
  showTitle: z.string(),
  episode: z.number().nullable(),
  startSec: z.number().finite().nonnegative(),
  endSec: z.number().finite().nonnegative(),
  zhText: z.string().min(1),
  pinyin: z.string(),
  enText: z.string().default(""),
  videoUrl: z.string(),
  pageOrigin: z.string(),
  sendToAnki: z.boolean().default(false),
  ankiDeck: z.string().default("Mandarin::Drama Mining")
});

export type ClipSaveRequestPayload = z.infer<typeof ClipSaveRequestPayloadSchema>;

export const WireClipRequestSchema = z
  .object({
    show_title: z.string(),
    episode: z.string(),
    start_sec: z.number().finite().nonnegative(),
    end_sec: z.number().finite().nonnegative(),
    zh_text: z.string().min(1),
    pinyin: z.string(),
    en_text: z.string(),
    video_url: z.string(),
    page_origin: z.string(),
    frame_data_url: z.string().nullable(),
    send_to_anki: z.boolean(),
    anki_deck: z.string()
  })
  .strict();

export type WireClipRequest = z.infer<typeof WireClipRequestSchema>;

export function buildSidecarClipPayload(
  clip: ClipSaveRequestPayload,
  frameDataUrl: string | null
): WireClipRequest {
  return WireClipRequestSchema.parse({
    show_title: clip.showTitle,
    episode: clip.episode !== null ? `EP${clip.episode}` : "",
    start_sec: clip.startSec,
    end_sec: clip.endSec,
    zh_text: clip.zhText,
    pinyin: clip.pinyin,
    en_text: clip.enText,
    video_url: clip.videoUrl,
    page_origin: clip.pageOrigin,
    frame_data_url: frameDataUrl,
    send_to_anki: clip.sendToAnki,
    anki_deck: clip.ankiDeck
  });
}

export const ClipSaveResultSchema = z.object({
  clipId: z.string(),
  clipNumber: z.number().int().nonnegative().nullable().default(null),
  vaultCount: z.number().int().nonnegative().nullable().default(null),
  ankiSent: z.boolean().default(false),
  ankiStatus: z.string().nullable().default(null),
  ankiNoteId: z.number().int().nullable().default(null),
  ankiError: z.string().nullable().default(null),
  audioPath: z.string().nullable().default(null),
  imagePath: z.string().nullable().default(null),
  message: z.string().default("")
});

export type ClipSaveResult = z.infer<typeof ClipSaveResultSchema>;

export const WireClipResponseSchema = z.object({
  ok: z.boolean().optional(),
  clip_id: z.string().optional(),
  id: z.string().optional(),
  vault_count: z.number().int().nonnegative().nullable().optional(),
  clip_number: z.number().int().nonnegative().nullable().optional(),
  total_clips: z.number().int().nonnegative().nullable().optional(),
  count: z.number().int().nonnegative().nullable().optional(),
  anki_status: z.string().nullable().optional(),
  anki_sent: z.boolean().optional(),
  anki_note_id: z.number().int().nullable().optional(),
  anki_error: z.string().nullable().optional(),
  audio_path: z.string().nullable().optional(),
  image_path: z.string().nullable().optional(),
  message: z.string().optional(),
  detail: z.string().optional(),
  error: z.string().optional()
});

export function parseSidecarClipResponse(raw: unknown): ClipSaveResult | null {
  const parsed = WireClipResponseSchema.safeParse(raw);
  if (!parsed.success) {
    return null;
  }
  const d = parsed.data;
  if (d.ok === false) {
    return null;
  }
  const vaultCount = d.vault_count ?? d.clip_number ?? d.total_clips ?? d.count ?? null;
  const clipNumber = d.clip_number ?? d.vault_count ?? d.total_clips ?? d.count ?? null;
  const ankiStatus = d.anki_status ?? null;
  const ankiSent =
    d.anki_sent ??
    ((d.anki_note_id !== null && d.anki_note_id !== undefined) ||
      ankiStatus === "added" ||
      ankiStatus === "sent");
  const ankiError =
    d.anki_error ??
    (ankiStatus !== null &&
    (ankiStatus === "anki_offline" || ankiStatus.startsWith("anki_error"))
      ? ankiStatus
      : null);
  const audioPath =
    d.audio_path !== undefined && d.audio_path !== null && d.audio_path.length > 0
      ? d.audio_path
      : null;
  const imagePath =
    d.image_path !== undefined && d.image_path !== null && d.image_path.length > 0
      ? d.image_path
      : null;
  return {
    clipId: d.clip_id ?? d.id ?? `clip-${Date.now()}`,
    clipNumber,
    vaultCount,
    ankiSent,
    ankiStatus,
    ankiNoteId: d.anki_note_id ?? null,
    ankiError,
    audioPath,
    imagePath,
    message: d.message ?? d.detail ?? ""
  };
}

export const ResumeRecordSchema = z.object({
  episodeKey: z.string().min(1),
  currentTime: z.number().finite().nonnegative(),
  duration: z.number().finite().nonnegative(),
  updatedAtMs: z.number().int().nonnegative(),
  reloadRecovery: z.boolean().default(false)
});

export type ResumeRecord = z.infer<typeof ResumeRecordSchema>;

export const ResumeStoreSchema = z.record(z.string(), ResumeRecordSchema);
export type ResumeStore = z.infer<typeof ResumeStoreSchema>;

export const ReloadBudgetSchema = z.object({
  timestamps: z.array(z.number().int().nonnegative())
});

export type ReloadBudget = z.infer<typeof ReloadBudgetSchema>;

export const CaptionProviderSchema = z.enum(["opensubtitles", "subtitlecat", "wyzie"]);

export const CaptionCandidateSchema = z.object({
  id: z.string().min(1),
  provider: CaptionProviderSchema,
  label: z.string(),
  languageTag: z.string(),
  isTranslated: z.boolean(),
  url: z.string().url(),
  score: z.number().int(),
  cuesCount: z.number().int().nonnegative(),
  cjkRatio: z.number().min(0).max(1),
  sampleLine: z.string()
});

export type CaptionCandidate = z.infer<typeof CaptionCandidateSchema>;

export const CachedCaptionEntrySchema = z.object({
  episodeKey: z.string().min(1),
  label: z.string(),
  provider: CaptionProviderSchema,
  isTranslated: z.boolean(),
  content: z.string().min(1),
  updatedAtMs: z.number().int().nonnegative()
});

export type CachedCaptionEntry = z.infer<typeof CachedCaptionEntrySchema>;

export const CachedCaptionStoreSchema = z.record(z.string(), CachedCaptionEntrySchema);

export const BufferedRangeSchema = z.object({
  start: z.number().finite().nonnegative(),
  end: z.number().finite().nonnegative()
});

export const MediaEventEntrySchema = z.object({
  tSec: z.number().finite().nonnegative(),
  at: z.string(),
  kind: z.string(),
  detail: z.string().optional()
});

export type MediaEventEntry = z.infer<typeof MediaEventEntrySchema>;

export const ResourceTimingEntrySchema = z.object({
  host: z.string(),
  pathTail: z.string(),
  initiatorType: z.string(),
  durationMs: z.number().int().nonnegative(),
  transferSize: z.number().int().nonnegative(),
  responseStatus: z.number().int().nonnegative().nullable()
});

export type ResourceTimingEntry = z.infer<typeof ResourceTimingEntrySchema>;

export const TextTrackDiagnosticsSchema = z.object({
  label: z.string(),
  language: z.string(),
  kind: z.string(),
  mode: z.string(),
  cuesCount: z.number().int().nonnegative(),
  role: z.enum(["zh", "ja", "ko", "en", "other"])
});

export type TextTrackDiagnostics = z.infer<typeof TextTrackDiagnosticsSchema>;

export const VideoDiagnosticsSchema = z.object({
  currentTime: z.number().finite().nonnegative(),
  duration: z.number().finite().nonnegative(),
  paused: z.boolean(),
  ended: z.boolean(),
  readyState: z.number().int().nonnegative(),
  networkState: z.number().int().nonnegative(),
  bufferedAheadSec: z.number().finite().nonnegative(),
  bufferedRanges: z.array(BufferedRangeSchema),
  hasError: z.boolean(),
  errorCode: z.number().int().nullable(),
  errorMessage: z.string().nullable(),
  srcPresent: z.boolean(),
  srcType: z.enum(["blob", "direct", "empty"]),
  srcHost: z.string().nullable(),
  droppedFrames: z.number().int().nonnegative().nullable(),
  totalFrames: z.number().int().nonnegative().nullable()
});

export type VideoDiagnostics = z.infer<typeof VideoDiagnosticsSchema>;

export const DiagnosticsSnapshotSchema = z.object({
  url: z.string(),
  siteAdapterId: z.string(),
  supportsTheater: z.boolean(),
  supportsAutoplayNext: z.boolean(),
  dramaTitle: z.string(),
  hasAppDrama: z.boolean(),
  hasVideo: z.boolean(),
  video: VideoDiagnosticsSchema.nullable(),
  currentEpisode: z.number().nullable(),
  nextEpisode: z.number().nullable(),
  totalEpisodes: z.number().int().nonnegative(),
  theaterApplied: z.boolean(),
  sidebarFound: z.boolean(),
  hlsHooked: z.boolean(),
  textTracks: z.array(TextTrackDiagnosticsSchema),
  liveAsr: LiveAsrStateSchema,
  subtitles: z.object({
    customCuesCount: z.number().int().nonnegative(),
    customFileName: z.string().nullable(),
    lookaheadCuesCount: z.number().int().nonnegative(),
    lookaheadCoveredUntilSec: z.number().finite().nonnegative(),
    activeSource: z.enum([
      "custom_srt",
      "native_zh_track",
      "dom_caption",
      "lookahead",
      "live_asr",
      "preview",
      "none"
    ]),
    pipelineStatus: z.enum(["idle", "searching", "found", "not_found", "error"]),
    pipelineMessage: z.string(),
    candidates: z.array(CaptionCandidateSchema),
    selectedCandidateId: z.string().nullable()
  }),
  watchdog: z.object({
    stalledMs: z.number().int().nonnegative(),
    tier: z.number().int().min(0).max(3),
    recoveriesCount: z.number().int().nonnegative(),
    hardReloadsInWindow: z.number().int().nonnegative(),
    userPaused: z.boolean(),
    recoveryBaselineTime: z.number().nullable()
  }),
  recentEvents: z.array(MediaEventEntrySchema),
  recentMediaRequests: z.array(ResourceTimingEntrySchema),
  settings: UserSettingsSchema
});

export type DiagnosticsSnapshot = z.infer<typeof DiagnosticsSnapshotSchema>;

export const BackgroundRequestSchema = z.discriminatedUnion("type", [
  z.object({
    type: z.literal("search_captions"),
    dramaTitle: z.string().min(1),
    season: z.number().int().min(1).max(20),
    episode: z.number().positive(),
    wyzieApiKey: z.string().default(""),
    allowTranslated: z.boolean().default(false)
  }),
  z.object({
    type: z.literal("fetch_caption_url"),
    url: z.string().url()
  }),
  z.object({
    type: z.literal("configure_live_asr"),
    enabled: z.boolean(),
    liveSpeakerAudio: z.boolean().default(false),
    tabAudioEnabled: z.boolean().default(false),
    sidecarUrl: z.string().default(DEFAULT_SIDECAR_URL),
    sidecarToken: z.string().default("")
  }),
  z.object({
    type: z.literal("get_live_asr_status")
  }),
  z.object({
    type: z.literal("sync_playback"),
    episodeKey: z.string().min(1),
    videoUrl: z.string().url(),
    currentTime: z.number().finite().nonnegative(),
    duration: z.number().finite().nonnegative(),
    pageOrigin: z.string().min(1),
    glossary: z.string().default(""),
    language: TargetLanguageSchema.default("zh")
  }),
  z.object({
    type: z.literal("tab_audio_control"),
    active: z.boolean(),
    language: TargetLanguageSchema.default("zh")
  }),
  z.object({
    type: z.literal("tab_audio_pcm"),
    pcmBase64: z.string().min(1)
  }),
  z.object({
    type: z.literal("lookup_dict"),
    text: z.string().min(1),
    language: TargetLanguageSchema.default("zh")
  }),
  z.object({
    type: z.literal("save_clip"),
    clip: ClipSaveRequestPayloadSchema
  }),
  z.object({
    type: z.literal("register_custom_origin"),
    originPattern: OriginPatternSchema
  }),
  z.object({
    type: z.literal("unregister_custom_origin"),
    originPattern: OriginPatternSchema,
    removePermission: z.boolean().default(true)
  }),
  z.object({
    type: z.literal("list_custom_origins")
  })
]);

export type BackgroundRequest = z.infer<typeof BackgroundRequestSchema>;

export const BackgroundSearchResultSchema = z.object({
  imdbId: z.string().nullable(),
  candidates: z.array(CaptionCandidateSchema),
  bestContent: z.string().nullable(),
  bestCandidateId: z.string().nullable(),
  rejectedCount: z.number().int().nonnegative(),
  notes: z.array(z.string())
});

export type BackgroundSearchResult = z.infer<typeof BackgroundSearchResultSchema>;

export const BackgroundResponseSchema = z.discriminatedUnion("ok", [
  z.object({
    ok: z.literal(true),
    searchResult: BackgroundSearchResultSchema.optional(),
    captionContent: z.string().optional(),
    liveAsrState: LiveAsrStateSchema.optional(),
    dictResult: DictLookupResultSchema.optional(),
    clipResult: ClipSaveResultSchema.optional(),
    customOrigins: z.array(z.string()).optional()
  }),
  z.object({
    ok: z.literal(false),
    error: z.string()
  })
]);

export type BackgroundResponse = z.infer<typeof BackgroundResponseSchema>;

export const ContentRequestSchema = z.discriminatedUnion("type", [
  z.object({ type: z.literal("get_diagnostics") }),
  z.object({ type: z.literal("update_settings"), settings: UserSettingsSchema }),
  z.object({ type: z.literal("recover_now") }),
  z.object({ type: z.literal("next_episode") }),
  z.object({ type: z.literal("preview_pinyin") }),
  z.object({ type: z.literal("save_clip_now") }),
  z.object({
    type: z.literal("load_subtitle_file"),
    fileName: z.string().min(1),
    content: z.string().min(1)
  }),
  z.object({ type: z.literal("clear_subtitle_file") }),
  z.object({ type: z.literal("search_captions_now") }),
  z.object({ type: z.literal("select_caption_candidate"), candidateId: z.string().min(1) }),
  z.object({
    type: z.literal("live_asr_caption"),
    text: z.string().min(1),
    isFinal: z.boolean(),
    latencyMs: z.number().int().nonnegative(),
    timestampMs: z.number().int().nonnegative(),
    source: z.enum(["tab_audio", "live_audio"]).optional(),
    sessionId: z.string().optional()
  }),
  z.object({
    type: z.literal("live_asr_status"),
    state: LiveAsrStateSchema
  }),
  z.object({
    type: z.literal("lookahead_cues"),
    episodeKey: z.string().min(1),
    chunkStartSec: z.number().finite().nonnegative(),
    chunkEndSec: z.number().finite().nonnegative(),
    coveredUntilSec: z.number().finite().nonnegative(),
    cues: z.array(TimedCueSchema),
    decodeMs: z.number().int().nonnegative()
  })
]);

export type ContentRequest = z.infer<typeof ContentRequestSchema>;

export const ContentResponseSchema = z.discriminatedUnion("ok", [
  z.object({
    ok: z.literal(true),
    diagnostics: DiagnosticsSnapshotSchema.optional(),
    message: z.string().optional()
  }),
  z.object({
    ok: z.literal(false),
    error: z.string()
  })
]);

export type ContentResponse = z.infer<typeof ContentResponseSchema>;
