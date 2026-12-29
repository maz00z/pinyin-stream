import { z } from "zod";
import {
  buildSidecarAuthHeaders,
  buildTicketedWsUrl,
  DEFAULT_LOOKAHEAD_STATE,
  DEFAULT_SIDECAR_URL,
  DEFAULT_SIDECAR_WS_URL,
  normalizeSidecarUrls,
  SidecarHealthResponseSchema,
  WsTicketResponseSchema,
  type LiveAsrState,
  type LiveAsrTransportMode,
  type LookaheadState,
  type TargetLanguage,
  type TimedCue
} from "../core/schemas";
import { webext, type WebExtPort } from "../core/webext";

const AsrCaptionWireSchema = z.object({
  type: z.literal("caption"),
  text: z.string().min(1),
  is_final: z.boolean(),
  latency_ms: z.number().int().nonnegative(),
  timestamp_ms: z.number().int().nonnegative(),
  session_id: z.string().min(1).optional(),
  tab_id: z.number().int().optional(),
  frame_id: z.number().int().optional(),
  source: z.enum(["tab_audio", "live_audio"]).optional()
});

const AsrStatusWireSchema = z.object({
  type: z.literal("status"),
  state: z.enum(["ready", "listening", "error"]),
  device_name: z.string(),
  model_name: z.string(),
  detail: z.string().optional()
});

const LookaheadTokenWireSchema = z.object({
  text: z.string().min(1),
  start_sec: z.number().finite().nonnegative(),
  end_sec: z.number().finite().nonnegative()
});

const LookaheadTimedCueWireSchema = z.object({
  start_sec: z.number().finite().nonnegative(),
  end_sec: z.number().finite().nonnegative(),
  text: z.string().min(1),
  tokens: z.array(LookaheadTokenWireSchema).optional()
});

const LookaheadCuesWireSchema = z.object({
  type: z.literal("lookahead_cues"),
  episode_key: z.string().min(1),
  chunk_start_sec: z.number().finite().nonnegative(),
  chunk_end_sec: z.number().finite().nonnegative(),
  covered_until_sec: z.number().finite().nonnegative(),
  cues: z.array(LookaheadTimedCueWireSchema),
  decode_ms: z.number().int().nonnegative()
});

const LookaheadStatusWireSchema = z.object({
  type: z.literal("lookahead_status"),
  episode_key: z.string(),
  state: z.enum(["idle", "fetching", "ready", "error"]),
  covered_until_sec: z.number().finite().nonnegative(),
  total_cues: z.number().int().nonnegative(),
  detail: z.string().optional()
});

const AsrWireMessageSchema = z.discriminatedUnion("type", [
  AsrCaptionWireSchema,
  AsrStatusWireSchema,
  LookaheadCuesWireSchema,
  LookaheadStatusWireSchema
]);

const HttpStateResponseSchema = z.object({
  seq: z.number().int().nonnegative(),
  status: AsrStatusWireSchema,
  caption: AsrCaptionWireSchema.nullable()
});

export interface PlaybackSyncPayload {
  readonly episodeKey: string;
  readonly videoUrl: string;
  readonly currentTime: number;
  readonly duration: number;
  readonly pageOrigin: string;
  readonly glossary: string;
  readonly language: TargetLanguage;
}

export interface PortScope {
  readonly tabId: number;
  readonly frameId: number;
  readonly sessionId: string;
}

interface ActiveTabAudioOwner {
  readonly port: WebExtPort;
  readonly scope: PortScope;
  readonly language: TargetLanguage;
}

type WsTargetResolution =
  | { readonly ok: true; readonly url: string }
  | { readonly ok: false; readonly authFailed: boolean; readonly reason: string };

function decodeBase64ToBytes(base64: string): Uint8Array | null {
  try {
    const binary = atob(base64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    return bytes;
  } catch {
    return null;
  }
}

export const DEFAULT_WS_URL = DEFAULT_SIDECAR_WS_URL;
export const DEFAULT_HTTP_BASE_URL = DEFAULT_SIDECAR_URL;
const RECONNECT_DELAY_MS = 3_000;
const WS_CONNECT_TIMEOUT_MS = 2_000;
const HTTP_POLL_BASE_MS = 500;
const HTTP_POLL_MAX_BACKOFF_MS = 8_000;
const HTTP_POLL_JITTER_FRAC = 0.2;
const HTTP_POLL_REQUEST_TIMEOUT_MS = 2_000;
const WS_KEEPALIVE_INTERVAL_MS = 20_000;
const WS_UPGRADE_RETRY_MS = 5_000;

const SUPPORTED_TAB_URLS = [
  "*://youtube.com/*",
  "*://*.youtube.com/*",
  "*://netflix.com/*",
  "*://*.netflix.com/*",
  "*://bilibili.com/*",
  "*://*.bilibili.com/*",
  "*://bilibili.tv/*",
  "*://*.bilibili.tv/*",
  "*://viki.com/*",
  "*://*.viki.com/*",
  "*://iq.com/*",
  "*://*.iq.com/*",
  "*://iqiyi.com/*",
  "*://*.iqiyi.com/*",
  "*://crunchyroll.com/*",
  "*://*.crunchyroll.com/*",
  "*://twitch.tv/*",
  "*://*.twitch.tv/*",
  "*://vimeo.com/*",
  "*://*.vimeo.com/*",
  "*://app.plex.tv/*",
  "http://localhost/*",
  "http://127.0.0.1/*"
];

function mapWireCue(wire: z.infer<typeof LookaheadTimedCueWireSchema>): TimedCue {
  const base: TimedCue = {
    startSec: wire.start_sec,
    endSec: wire.end_sec,
    text: wire.text
  };
  if (wire.tokens && wire.tokens.length > 0) {
    return {
      ...base,
      tokens: wire.tokens.map((t) => ({
        text: t.text,
        startSec: t.start_sec,
        endSec: t.end_sec
      }))
    };
  }
  return base;
}

function computeHttpPollDelayMs(consecutiveFailures: number): number {
  const exponent = Math.min(Math.max(0, consecutiveFailures), 4);
  const base = Math.min(HTTP_POLL_MAX_BACKOFF_MS, HTTP_POLL_BASE_MS * 2 ** exponent);
  const jitter = 1 + (Math.random() * 2 - 1) * HTTP_POLL_JITTER_FRAC;
  return Math.max(200, Math.round(base * jitter));
}

export class LiveAsrBridge {
  private enabled = false;
  private liveSpeakerAudio = false;
  private tabAudioEnabled = false;
  private connected = false;
  private transportMode: LiveAsrTransportMode = "none";
  private wsUrl = DEFAULT_WS_URL;
  private httpBaseUrl = DEFAULT_HTTP_BASE_URL;
  private sidecarToken = "";
  private socket: WebSocket | null = null;
  private connectionGen = 0;
  private wsConnectAbortController: AbortController | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private httpPollTimer: ReturnType<typeof setTimeout> | null = null;
  private httpPollAbortController: AbortController | null = null;
  private httpPollActive = false;
  private pollInFlight = false;
  private httpConsecutiveFailures = 0;
  private wsFallbackTimer: ReturnType<typeof setTimeout> | null = null;
  private wsKeepaliveTimer: ReturnType<typeof setInterval> | null = null;
  private lastHttpSeq = -1;
  private pendingSync: PlaybackSyncPayload | null = null;
  private portSeq = 0;
  private readonly portScopes = new Map<WebExtPort, PortScope>();
  private activeTabAudioOwner: ActiveTabAudioOwner | null = null;
  private modelName: string | null = null;
  private deviceName: string | null = null;
  private lastLatencyMs: number | null = null;
  private lastError: string | null = null;
  private lookahead: LookaheadState = DEFAULT_LOOKAHEAD_STATE;
  private lastWsUpgradeAttemptMs = 0;

  public getHttpBaseUrl(): string {
    return this.httpBaseUrl;
  }

  public getAuthHeaders(): Record<string, string> {
    return buildSidecarAuthHeaders(this.sidecarToken);
  }

  private getHttpStateUrl(): string {
    return `${this.httpBaseUrl}/state`;
  }

  public attachPort(port: WebExtPort): PortScope {
    const tabId = port.sender?.tab?.id ?? -1;
    const frameId = port.sender?.frameId ?? 0;
    const scope: PortScope = {
      tabId,
      frameId,
      sessionId: `tab-${tabId}-frame-${frameId}-${++this.portSeq}`
    };
    this.portScopes.set(port, scope);
    port.onDisconnect.addListener(() => {
      this.handlePortDisconnect(port);
    });
    try {
      port.postMessage({
        type: "live_asr_status",
        state: this.getState()
      });
    } catch {
      this.handlePortDisconnect(port);
    }
    return scope;
  }

  public handleTabRemoved(tabId: number): void {
    for (const [port, scope] of Array.from(this.portScopes.entries())) {
      if (scope.tabId === tabId) {
        this.handlePortDisconnect(port);
      }
    }
  }

  private handlePortDisconnect(port: WebExtPort): void {
    this.portScopes.delete(port);
    if (this.activeTabAudioOwner?.port === port) {
      this.stopActiveTabAudioOwner();
    }
  }

  private findPortByTabFrame(
    tabId: number | undefined,
    frameId: number | undefined
  ): { readonly port: WebExtPort; readonly scope: PortScope } | null {
    if (tabId === undefined || tabId < 0) {
      return null;
    }
    const targetFrame = frameId ?? 0;
    for (const [port, scope] of this.portScopes.entries()) {
      if (scope.tabId === tabId && scope.frameId === targetFrame) {
        return { port, scope };
      }
    }
    return null;
  }

  private findPortBySessionId(sessionId: string): WebExtPort | null {
    for (const [port, scope] of this.portScopes.entries()) {
      if (scope.sessionId === sessionId) {
        return port;
      }
    }
    return null;
  }

  public getState(): LiveAsrState {
    return {
      enabled: this.enabled,
      connected: this.connected,
      transportMode: this.transportMode,
      wsUrl: this.transportMode === "http_readonly" ? this.getHttpStateUrl() : this.wsUrl,
      modelName: this.modelName,
      deviceName: this.deviceName,
      lastLatencyMs: this.lastLatencyMs,
      lastError: this.lastError,
      lookahead: this.lookahead
    };
  }

  public syncPlayback(payload: PlaybackSyncPayload): void {
    this.pendingSync = payload;
    if (
      this.enabled &&
      this.wsConnectAbortController === null &&
      (this.socket === null || this.socket.readyState === WebSocket.CLOSED)
    ) {
      this.connect();
      return;
    }
    this.flushPendingSync();
  }

  public sendTabAudioControl(
    active: boolean,
    language: TargetLanguage,
    senderTabId?: number,
    senderFrameId?: number
  ): boolean {
    if (!active) {
      if (this.activeTabAudioOwner === null) {
        return false;
      }
      if (
        senderTabId !== undefined &&
        (this.activeTabAudioOwner.scope.tabId !== senderTabId ||
          this.activeTabAudioOwner.scope.frameId !== (senderFrameId ?? 0))
      ) {
        return false;
      }
      this.stopActiveTabAudioOwner();
      return true;
    }

    if (!this.enabled || !this.tabAudioEnabled) {
      return false;
    }

    const owner = this.findPortByTabFrame(senderTabId, senderFrameId);
    if (!owner) {
      return false;
    }

    if (
      this.activeTabAudioOwner !== null &&
      this.activeTabAudioOwner.port !== owner.port
    ) {
      this.stopActiveTabAudioOwner();
    }

    this.activeTabAudioOwner = {
      port: owner.port,
      scope: owner.scope,
      language
    };

    if (
      this.wsConnectAbortController === null &&
      (this.socket === null || this.socket.readyState === WebSocket.CLOSED)
    ) {
      this.connect();
      return true;
    }
    this.sendHello(owner.scope);
    this.flushActiveTabAudioControl();
    return true;
  }

  public sendTabAudioPcmBase64(
    pcmBase64: string,
    senderTabId?: number,
    senderFrameId?: number
  ): boolean {
    if (
      !this.enabled ||
      !this.tabAudioEnabled ||
      this.activeTabAudioOwner === null ||
      senderTabId === undefined ||
      this.activeTabAudioOwner.scope.tabId !== senderTabId ||
      this.activeTabAudioOwner.scope.frameId !== (senderFrameId ?? 0)
    ) {
      return false;
    }
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return false;
    }
    const bytes = decodeBase64ToBytes(pcmBase64);
    if (!bytes || bytes.byteLength === 0) {
      return false;
    }
    try {
      this.socket.send(bytes.buffer);
      return true;
    } catch {
      return false;
    }
  }

  private sendHello(scope: PortScope): void {
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return;
    }
    try {
      this.socket.send(
        JSON.stringify({
          type: "hello",
          tab_id: scope.tabId,
          frame_id: scope.frameId,
          session_id: scope.sessionId
        })
      );
    } catch {
      return;
    }
  }

  private stopActiveTabAudioOwner(): void {
    const prev = this.activeTabAudioOwner;
    this.activeTabAudioOwner = null;
    if (!prev || !this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return;
    }
    try {
      this.socket.send(
        JSON.stringify({
          type: "tab_audio_control",
          active: false,
          language: prev.language,
          tab_id: prev.scope.tabId,
          frame_id: prev.scope.frameId,
          session_id: prev.scope.sessionId
        })
      );
    } catch {
      return;
    }
  }

  private flushActiveTabAudioControl(): void {
    const owner = this.activeTabAudioOwner;
    if (!owner || !this.tabAudioEnabled || !this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return;
    }
    try {
      this.socket.send(
        JSON.stringify({
          type: "tab_audio_control",
          active: true,
          language: owner.language,
          tab_id: owner.scope.tabId,
          frame_id: owner.scope.frameId,
          session_id: owner.scope.sessionId
        })
      );
    } catch {
      return;
    }
  }

  private flushPendingSync(): void {
    if (!this.pendingSync || !this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return;
    }
    try {
      this.socket.send(
        JSON.stringify({
          type: "sync_playback",
          episode_key: this.pendingSync.episodeKey,
          video_url: this.pendingSync.videoUrl,
          current_time: this.pendingSync.currentTime,
          duration: this.pendingSync.duration,
          page_origin: this.pendingSync.pageOrigin,
          glossary: this.pendingSync.glossary,
          language: this.pendingSync.language
        })
      );
    } catch {
      return;
    }
  }

  private flushLiveAudioSetting(): void {
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return;
    }
    try {
      this.socket.send(
        JSON.stringify({
          type: "set_live_audio",
          enabled: this.liveSpeakerAudio
        })
      );
    } catch {
      return;
    }
  }

  public configure(
    enabled: boolean,
    liveSpeakerAudio = false,
    tabAudioEnabled = false,
    sidecarUrl = DEFAULT_HTTP_BASE_URL,
    sidecarToken = ""
  ): LiveAsrState {
    const normalized = normalizeSidecarUrls(sidecarUrl);
    const trimmedToken = sidecarToken.trim();
    const urlChanged =
      normalized.wsUrl !== this.wsUrl || normalized.httpBaseUrl !== this.httpBaseUrl;
    const tokenChanged = trimmedToken !== this.sidecarToken;
    const liveSpeakerChanged = liveSpeakerAudio !== this.liveSpeakerAudio;
    const tabAudioDisabled = this.tabAudioEnabled && !tabAudioEnabled;
    this.wsUrl = normalized.wsUrl;
    this.httpBaseUrl = normalized.httpBaseUrl;
    this.sidecarToken = trimmedToken;
    this.enabled = enabled;
    this.liveSpeakerAudio = liveSpeakerAudio;
    this.tabAudioEnabled = tabAudioEnabled;

    if (!enabled) {
      this.stopActiveTabAudioOwner();
      this.disconnect();
      return this.getState();
    }

    if (tabAudioDisabled) {
      this.stopActiveTabAudioOwner();
    }

    if (
      urlChanged ||
      tokenChanged ||
      (!this.connected &&
        this.socket === null &&
        this.wsConnectAbortController === null &&
        !this.httpPollActive)
    ) {
      this.disconnect();
      this.connect();
    } else if (liveSpeakerChanged) {
      this.flushLiveAudioSetting();
    }
    return this.getState();
  }

  private startWsKeepalive(gen: number, ws: WebSocket): void {
    this.stopWsKeepalive();
    this.wsKeepaliveTimer = setInterval(() => {
      if (
        gen !== this.connectionGen ||
        this.socket !== ws ||
        ws.readyState !== WebSocket.OPEN
      ) {
        this.stopWsKeepalive();
        return;
      }
      try {
        ws.send(JSON.stringify({ type: "ping" }));
      } catch {
        return;
      }
    }, WS_KEEPALIVE_INTERVAL_MS);
  }

  private stopWsKeepalive(): void {
    if (this.wsKeepaliveTimer !== null) {
      clearInterval(this.wsKeepaliveTimer);
      this.wsKeepaliveTimer = null;
    }
  }

  private stopHttpFallback(): void {
    this.httpPollActive = false;
    this.httpConsecutiveFailures = 0;
    if (this.httpPollTimer !== null) {
      clearTimeout(this.httpPollTimer);
      this.httpPollTimer = null;
    }
    if (this.httpPollAbortController !== null) {
      this.httpPollAbortController.abort();
      this.httpPollAbortController = null;
    }
  }

  private clearTimers(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.wsFallbackTimer !== null) {
      clearTimeout(this.wsFallbackTimer);
      this.wsFallbackTimer = null;
    }
    this.stopHttpFallback();
    this.stopWsKeepalive();
  }

  private disconnect(): void {
    this.connectionGen += 1;
    if (this.wsConnectAbortController !== null) {
      this.wsConnectAbortController.abort();
      this.wsConnectAbortController = null;
    }
    this.clearTimers();
    const prevSocket = this.socket;
    this.socket = null;
    if (prevSocket) {
      try {
        prevSocket.close();
      } catch {
        this.socket = null;
      }
    }
    this.connected = false;
    this.transportMode = "none";
    void this.broadcastStatus();
  }

  private scheduleReconnect(gen: number): void {
    if (!this.enabled || gen !== this.connectionGen || this.reconnectTimer !== null) {
      return;
    }
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (this.enabled && !this.connected && gen === this.connectionGen) {
        this.connect();
      }
    }, RECONNECT_DELAY_MS);
  }

  private startHttpFallback(reason: string, gen: number): void {
    if (!this.enabled || gen !== this.connectionGen || this.httpPollActive) {
      return;
    }
    this.httpPollActive = true;
    this.httpConsecutiveFailures = 0;
    this.lastError = `WS fallback (${reason}) — HTTP receive-only`;
    void this.runHttpPollIteration(gen);
  }

  private isHttpPollStillValid(gen: number): boolean {
    return (
      this.enabled &&
      this.httpPollActive &&
      this.transportMode !== "ws" &&
      gen === this.connectionGen
    );
  }

  private async runHttpPollIteration(gen: number): Promise<void> {
    if (!this.isHttpPollStillValid(gen)) {
      this.stopHttpFallback();
      return;
    }
    if (this.pollInFlight) {
      return;
    }

    this.pollInFlight = true;
    const controller = new AbortController();
    this.httpPollAbortController = controller;
    const timeoutId = setTimeout(() => {
      controller.abort();
    }, HTTP_POLL_REQUEST_TIMEOUT_MS);

    try {
      const response = await fetch(this.getHttpStateUrl(), {
        cache: "no-store",
        headers: this.getAuthHeaders(),
        signal: controller.signal
      });
      if (!this.isHttpPollStillValid(gen)) {
        return;
      }
      if (!response.ok) {
        this.httpConsecutiveFailures += 1;
        this.connected = false;
        this.transportMode = "none";
        this.lastError = `HTTP ${response.status} on ${this.httpBaseUrl}`;
        void this.broadcastStatus();
        return;
      }
      const raw: unknown = await response.json();
      if (!this.isHttpPollStillValid(gen)) {
        return;
      }
      const parsed = HttpStateResponseSchema.safeParse(raw);
      if (!parsed.success) {
        this.httpConsecutiveFailures += 1;
        this.lastError = "Invalid /state payload";
        return;
      }

      this.httpConsecutiveFailures = 0;
      const wasConnected = this.connected;
      const prevMode = this.transportMode;
      this.connected = true;
      this.transportMode = "http_readonly";
      this.modelName = parsed.data.status.model_name;
      this.deviceName = parsed.data.status.device_name;
      this.lastError =
        parsed.data.status.state === "error"
          ? (parsed.data.status.detail ?? "ASR error")
          : null;

      if (!wasConnected || prevMode !== "http_readonly") {
        void this.broadcastStatus();
      }

      if (
        this.liveSpeakerAudio &&
        parsed.data.caption &&
        parsed.data.seq !== this.lastHttpSeq
      ) {
        this.lastHttpSeq = parsed.data.seq;
        this.handleIncomingCaption(parsed.data.caption);
      }
    } catch (err) {
      if (!this.isHttpPollStillValid(gen)) {
        return;
      }
      this.httpConsecutiveFailures += 1;
      this.connected = false;
      this.transportMode = "none";
      const msg = err instanceof Error ? err.message : String(err);
      this.lastError = `Local sidecar unreachable (${msg})`;
      void this.broadcastStatus();
    } finally {
      clearTimeout(timeoutId);
      this.pollInFlight = false;
      if (this.httpPollAbortController === controller) {
        this.httpPollAbortController = null;
      }
    }

    if (!this.isHttpPollStillValid(gen)) {
      return;
    }

    const now = Date.now();
    if (
      this.socket === null &&
      this.wsConnectAbortController === null &&
      now - this.lastWsUpgradeAttemptMs >= WS_UPGRADE_RETRY_MS
    ) {
      this.stopHttpFallback();
      this.connect();
      return;
    }

    const delayMs = computeHttpPollDelayMs(this.httpConsecutiveFailures);
    this.httpPollTimer = setTimeout(() => {
      this.httpPollTimer = null;
      void this.runHttpPollIteration(gen);
    }, delayMs);
  }

  private async probeHealthAllowsOpenWs(signal: AbortSignal): Promise<{
    readonly openAllowed: boolean;
    readonly authFailed: boolean;
    readonly reason: string;
  }> {
    try {
      const resp = await fetch(`${this.httpBaseUrl}/health`, {
        cache: "no-store",
        headers: this.getAuthHeaders(),
        signal
      });
      if (resp.status === 401 || resp.status === 403) {
        return {
          openAllowed: false,
          authFailed: true,
          reason: "Pairing token required — copy from PinyinStream Desktop or auth.token"
        };
      }
      if (!resp.ok) {
        return {
          openAllowed: false,
          authFailed: false,
          reason: `Sidecar /health returned HTTP ${resp.status}`
        };
      }
      const raw: unknown = await resp.json();
      const parsed = SidecarHealthResponseSchema.safeParse(raw);
      if (!parsed.success || !parsed.data.ok) {
        return {
          openAllowed: false,
          authFailed: false,
          reason: "Invalid /health response"
        };
      }
      if (parsed.data.auth_required === false) {
        return { openAllowed: true, authFailed: false, reason: "" };
      }
      return {
        openAllowed: false,
        authFailed: parsed.data.auth_required === true,
        reason: "Pairing token required — copy from PinyinStream Desktop or auth.token"
      };
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      return {
        openAllowed: false,
        authFailed: false,
        reason: `Local sidecar unreachable (${msg})`
      };
    }
  }

  private async resolveWebSocketTarget(signal: AbortSignal): Promise<WsTargetResolution> {
    if (this.sidecarToken.length > 0) {
      try {
        const ticketResp = await fetch(`${this.httpBaseUrl}/api/auth/ws-ticket`, {
          method: "POST",
          cache: "no-store",
          headers: this.getAuthHeaders(),
          signal
        });
        if (ticketResp.status === 401 || ticketResp.status === 403) {
          return {
            ok: false,
            authFailed: true,
            reason: "Authentication failed — check Pairing Token"
          };
        }
        if (ticketResp.ok) {
          const raw: unknown = await ticketResp.json();
          const parsed = WsTicketResponseSchema.safeParse(raw);
          if (parsed.success) {
            return {
              ok: true,
              url: buildTicketedWsUrl(this.wsUrl, parsed.data.ticket)
            };
          }
          return {
            ok: false,
            authFailed: false,
            reason: "Invalid WS ticket payload"
          };
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        return {
          ok: false,
          authFailed: false,
          reason: `WS ticket fetch failed (${msg})`
        };
      }

      const health = await this.probeHealthAllowsOpenWs(signal);
      if (health.openAllowed) {
        return { ok: true, url: buildTicketedWsUrl(this.wsUrl, null) };
      }
      return {
        ok: false,
        authFailed: health.authFailed,
        reason: health.reason || "WS ticket endpoint unavailable"
      };
    }

    const health = await this.probeHealthAllowsOpenWs(signal);
    if (health.openAllowed) {
      return { ok: true, url: buildTicketedWsUrl(this.wsUrl, null) };
    }
    return {
      ok: false,
      authFailed: health.authFailed,
      reason: health.reason
    };
  }

  private connect(): void {
    if (!this.enabled) {
      return;
    }
    if (
      this.wsConnectAbortController !== null ||
      (this.socket !== null &&
        (this.socket.readyState === WebSocket.CONNECTING ||
          this.socket.readyState === WebSocket.OPEN))
    ) {
      return;
    }

    const gen = ++this.connectionGen;
    const connectController = new AbortController();
    this.wsConnectAbortController = connectController;
    this.lastWsUpgradeAttemptMs = Date.now();
    this.lastError = `Connecting to ${this.wsUrl}...`;
    void this.openWebSocketForGen(gen, connectController);
  }

  private async openWebSocketForGen(
    gen: number,
    connectController: AbortController
  ): Promise<void> {
    const handshakeTimer = setTimeout(() => {
      connectController.abort();
    }, WS_CONNECT_TIMEOUT_MS);

    let target: WsTargetResolution;
    try {
      target = await this.resolveWebSocketTarget(connectController.signal);
    } finally {
      clearTimeout(handshakeTimer);
      if (this.wsConnectAbortController === connectController) {
        this.wsConnectAbortController = null;
      }
    }

    if (gen !== this.connectionGen || !this.enabled) {
      return;
    }

    if (!target.ok) {
      this.connected = false;
      this.transportMode = "none";
      this.lastError = target.reason;
      void this.broadcastStatus();
      if (target.authFailed) {
        this.scheduleReconnect(gen);
      } else {
        this.startHttpFallback(target.reason, gen);
      }
      return;
    }

    this.wsFallbackTimer = setTimeout(() => {
      this.wsFallbackTimer = null;
      if (this.enabled && !this.connected && gen === this.connectionGen) {
        this.startHttpFallback("ws timeout", gen);
      }
    }, WS_CONNECT_TIMEOUT_MS);

    try {
      const ws = new WebSocket(target.url);
      this.socket = ws;

      ws.addEventListener("open", () => {
        if (gen !== this.connectionGen || this.socket !== ws) {
          return;
        }
        if (this.wsFallbackTimer !== null) {
          clearTimeout(this.wsFallbackTimer);
          this.wsFallbackTimer = null;
        }
        this.stopHttpFallback();
        this.connected = true;
        this.transportMode = "ws";
        this.lastError = null;
        this.startWsKeepalive(gen, ws);
        if (this.activeTabAudioOwner !== null) {
          this.sendHello(this.activeTabAudioOwner.scope);
        } else {
          const firstScope = this.portScopes.values().next().value;
          if (firstScope !== undefined) {
            this.sendHello(firstScope);
          }
        }
        this.flushLiveAudioSetting();
        this.flushPendingSync();
        this.flushActiveTabAudioControl();
        void this.broadcastStatus();
      });

      ws.addEventListener("message", (event) => {
        if (gen !== this.connectionGen || this.socket !== ws) {
          return;
        }
        if (typeof event.data !== "string") {
          return;
        }
        try {
          const json: unknown = JSON.parse(event.data);
          const parsed = AsrWireMessageSchema.safeParse(json);
          if (!parsed.success) {
            return;
          }
          switch (parsed.data.type) {
            case "status":
              this.modelName = parsed.data.model_name;
              this.deviceName = parsed.data.device_name;
              this.lastError =
                parsed.data.state === "error" ? (parsed.data.detail ?? "ASR error") : null;
              void this.broadcastStatus();
              return;
            case "lookahead_status":
              this.lookahead = {
                episodeKey: parsed.data.episode_key,
                state: parsed.data.state,
                coveredUntilSec: parsed.data.covered_until_sec,
                totalCues: parsed.data.total_cues,
                detail: parsed.data.detail ?? ""
              };
              void this.broadcastStatus();
              return;
            case "lookahead_cues":
              void this.broadcastPayload({
                type: "lookahead_cues",
                episodeKey: parsed.data.episode_key,
                chunkStartSec: parsed.data.chunk_start_sec,
                chunkEndSec: parsed.data.chunk_end_sec,
                coveredUntilSec: parsed.data.covered_until_sec,
                decodeMs: parsed.data.decode_ms,
                cues: parsed.data.cues.map(mapWireCue)
              });
              return;
            case "caption":
              this.handleIncomingCaption(parsed.data);
              return;
          }
        } catch {
          return;
        }
      });

      ws.addEventListener("error", () => {
        if (gen !== this.connectionGen || this.socket !== ws) {
          return;
        }
        this.lastError = `WS error on ${this.wsUrl}`;
        this.startHttpFallback("ws error", gen);
      });

      ws.addEventListener("close", (ev) => {
        if (gen !== this.connectionGen || this.socket !== ws) {
          return;
        }
        this.stopWsKeepalive();
        this.socket = null;
        if (this.transportMode === "ws") {
          this.connected = false;
          this.transportMode = "none";
          this.lastError = `WS closed (code=${ev.code})`;
          void this.broadcastStatus();
          this.scheduleReconnect(gen);
        } else {
          this.startHttpFallback(`ws close ${ev.code}`, gen);
        }
      });
    } catch (err) {
      if (gen !== this.connectionGen) {
        return;
      }
      const msg = err instanceof Error ? err.message : String(err);
      this.startHttpFallback(`ws throw: ${msg}`, gen);
    }
  }

  private handleIncomingCaption(caption: z.infer<typeof AsrCaptionWireSchema>): void {
    const isSessionScoped =
      caption.session_id !== undefined ||
      caption.tab_id !== undefined ||
      caption.source === "tab_audio";

    if (isSessionScoped) {
      if (!this.tabAudioEnabled) {
        return;
      }
      let targetPort: WebExtPort | null = null;
      let targetSessionId: string | undefined = caption.session_id;

      if (caption.session_id !== undefined) {
        targetPort = this.findPortBySessionId(caption.session_id);
      } else if (caption.tab_id !== undefined) {
        const matched = this.findPortByTabFrame(caption.tab_id, caption.frame_id);
        targetPort = matched?.port ?? null;
        targetSessionId = matched?.scope.sessionId;
      } else if (this.activeTabAudioOwner !== null) {
        targetPort = this.activeTabAudioOwner.port;
        targetSessionId = this.activeTabAudioOwner.scope.sessionId;
      }

      if (!targetPort) {
        return;
      }
      this.lastLatencyMs = caption.latency_ms;
      const payload: Record<string, unknown> = {
        type: "live_asr_caption",
        text: caption.text,
        isFinal: caption.is_final,
        latencyMs: caption.latency_ms,
        timestampMs: caption.timestamp_ms,
        source: "tab_audio"
      };
      if (targetSessionId !== undefined) {
        payload["sessionId"] = targetSessionId;
      }
      try {
        targetPort.postMessage(payload);
      } catch {
        this.handlePortDisconnect(targetPort);
      }
      return;
    }

    if (caption.source === "live_audio") {
      if (!this.liveSpeakerAudio) {
        return;
      }
      this.lastLatencyMs = caption.latency_ms;
      void this.broadcastCaption({
        text: caption.text,
        isFinal: caption.is_final,
        latencyMs: caption.latency_ms,
        timestampMs: caption.timestamp_ms,
        source: "live_audio"
      });
      return;
    }

    if (this.activeTabAudioOwner !== null && this.tabAudioEnabled && !this.liveSpeakerAudio) {
      this.lastLatencyMs = caption.latency_ms;
      try {
        this.activeTabAudioOwner.port.postMessage({
          type: "live_asr_caption",
          text: caption.text,
          isFinal: caption.is_final,
          latencyMs: caption.latency_ms,
          timestampMs: caption.timestamp_ms,
          source: "tab_audio",
          sessionId: this.activeTabAudioOwner.scope.sessionId
        });
      } catch {
        this.handlePortDisconnect(this.activeTabAudioOwner.port);
      }
      return;
    }

    if (!this.liveSpeakerAudio) {
      return;
    }
    this.lastLatencyMs = caption.latency_ms;
    void this.broadcastCaption({
      text: caption.text,
      isFinal: caption.is_final,
      latencyMs: caption.latency_ms,
      timestampMs: caption.timestamp_ms,
      source: "live_audio"
    });
  }

  private async broadcastPayload(payload: Record<string, unknown>): Promise<void> {
    if (this.portScopes.size > 0) {
      for (const port of Array.from(this.portScopes.keys())) {
        try {
          port.postMessage(payload);
        } catch {
          this.handlePortDisconnect(port);
        }
      }
      return;
    }

    try {
      const tabs = await webext.tabs.query({ url: SUPPORTED_TAB_URLS });
      await Promise.all(
        tabs.map((tab) =>
          tab.id !== undefined
            ? webext.tabs.sendMessage(tab.id, payload).catch(() => undefined)
            : Promise.resolve()
        )
      );
    } catch {
      return;
    }
  }

  private async broadcastStatus(): Promise<void> {
    await this.broadcastPayload({
      type: "live_asr_status",
      state: this.getState()
    });
  }

  private async broadcastCaption(caption: {
    readonly text: string;
    readonly isFinal: boolean;
    readonly latencyMs: number;
    readonly timestampMs: number;
    readonly source: "tab_audio" | "live_audio";
  }): Promise<void> {
    await this.broadcastPayload({
      type: "live_asr_caption",
      ...caption
    });
  }
}
