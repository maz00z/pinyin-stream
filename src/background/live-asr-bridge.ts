import { z } from "zod";
import {
  DEFAULT_LOOKAHEAD_STATE,
  DEFAULT_SIDECAR_URL,
  DEFAULT_SIDECAR_WS_URL,
  normalizeSidecarUrls,
  type LiveAsrState,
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
  timestamp_ms: z.number().int().nonnegative()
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
const HTTP_POLL_INTERVAL_MS = 350;

const SUPPORTED_TAB_URLS = [
  "*://kisskh.co/*",
  "*://*.kisskh.co/*",
  "*://kisskh.do/*",
  "*://*.kisskh.do/*",
  "*://kisskh.ovh/*",
  "*://*.kisskh.ovh/*",
  "*://kisskh.la/*",
  "*://*.kisskh.la/*",
  "*://kisskh.me/*",
  "*://*.kisskh.me/*",
  "*://youtube.com/*",
  "*://*.youtube.com/*",
  "*://netflix.com/*",
  "*://*.netflix.com/*",
  "*://crunchyroll.com/*",
  "*://*.crunchyroll.com/*",
  "*://hidive.com/*",
  "*://*.hidive.com/*",
  "*://animeonegai.com/*",
  "*://*.animeonegai.com/*",
  "*://bilibili.com/*",
  "*://*.bilibili.com/*",
  "*://bilibili.tv/*",
  "*://*.bilibili.tv/*",
  "*://nicovideo.jp/*",
  "*://*.nicovideo.jp/*",
  "*://abema.tv/*",
  "*://*.abema.tv/*",
  "*://tver.jp/*",
  "*://*.tver.jp/*",
  "*://viki.com/*",
  "*://*.viki.com/*",
  "*://kocowa.com/*",
  "*://*.kocowa.com/*",
  "*://iq.com/*",
  "*://*.iq.com/*",
  "*://iqiyi.com/*",
  "*://*.iqiyi.com/*",
  "*://wetv.vip/*",
  "*://*.wetv.vip/*",
  "*://v.qq.com/*",
  "*://youku.com/*",
  "*://*.youku.com/*",
  "*://youku.tv/*",
  "*://*.youku.tv/*",
  "*://mgtv.com/*",
  "*://*.mgtv.com/*",
  "*://ondemandkorea.com/*",
  "*://*.ondemandkorea.com/*",
  "*://asiancrush.com/*",
  "*://*.asiancrush.com/*",
  "*://hiyahtv.com/*",
  "*://*.hiyahtv.com/*",
  "*://tving.com/*",
  "*://*.tving.com/*",
  "*://wavve.com/*",
  "*://*.wavve.com/*",
  "*://viu.com/*",
  "*://*.viu.com/*",
  "*://linetv.tw/*",
  "*://*.linetv.tw/*",
  "*://gagaoolala.com/*",
  "*://*.gagaoolala.com/*",
  "*://disneyplus.com/*",
  "*://*.disneyplus.com/*",
  "*://primevideo.com/*",
  "*://*.primevideo.com/*",
  "*://max.com/*",
  "*://*.max.com/*",
  "*://hulu.com/*",
  "*://*.hulu.com/*",
  "*://tv.apple.com/*",
  "*://paramountplus.com/*",
  "*://*.paramountplus.com/*",
  "*://peacocktv.com/*",
  "*://*.peacocktv.com/*",
  "*://tubitv.com/*",
  "*://*.tubitv.com/*",
  "*://pluto.tv/*",
  "*://*.pluto.tv/*",
  "*://kanopy.com/*",
  "*://*.kanopy.com/*",
  "*://twitch.tv/*",
  "*://*.twitch.tv/*",
  "*://vimeo.com/*",
  "*://*.vimeo.com/*",
  "*://dailymotion.com/*",
  "*://*.dailymotion.com/*",
  "*://douyin.com/*",
  "*://*.douyin.com/*",
  "*://ixigua.com/*",
  "*://*.ixigua.com/*",
  "*://kuaishou.com/*",
  "*://*.kuaishou.com/*",
  "*://tiktok.com/*",
  "*://*.tiktok.com/*",
  "*://weibo.com/*",
  "*://*.weibo.com/*",
  "*://acfun.cn/*",
  "*://*.acfun.cn/*",
  "*://xiaohongshu.com/*",
  "*://*.xiaohongshu.com/*",
  "*://ted.com/*",
  "*://*.ted.com/*",
  "*://rumble.com/*",
  "*://*.rumble.com/*",
  "*://odysee.com/*",
  "*://*.odysee.com/*",
  "*://nebula.tv/*",
  "*://*.nebula.tv/*",
  "*://dropout.tv/*",
  "*://*.dropout.tv/*",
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

export class LiveAsrBridge {
  private enabled = false;
  private liveAudioFallback = false;
  private connected = false;
  private transport: "none" | "ws" | "http" = "none";
  private wsUrl = DEFAULT_WS_URL;
  private httpBaseUrl = DEFAULT_HTTP_BASE_URL;
  private socket: WebSocket | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private httpPollTimer: ReturnType<typeof setInterval> | null = null;
  private wsFallbackTimer: ReturnType<typeof setTimeout> | null = null;
  private lastHttpSeq = -1;
  private pendingSync: PlaybackSyncPayload | null = null;
  private pendingTabAudioControl: {
    readonly active: boolean;
    readonly language: TargetLanguage;
  } | null = null;
  private readonly ports = new Set<WebExtPort>();
  private modelName: string | null = null;
  private deviceName: string | null = null;
  private lastLatencyMs: number | null = null;
  private lastError: string | null = null;
  private lookahead: LookaheadState = DEFAULT_LOOKAHEAD_STATE;
  private lastWsUpgradeAttemptMs = 0;

  public getHttpBaseUrl(): string {
    return this.httpBaseUrl;
  }

  private getHttpStateUrl(): string {
    return `${this.httpBaseUrl}/state`;
  }

  public attachPort(port: WebExtPort): void {
    this.ports.add(port);
    port.onDisconnect.addListener(() => {
      this.ports.delete(port);
    });
    try {
      port.postMessage({
        type: "live_asr_status",
        state: this.getState()
      });
    } catch {
      this.ports.delete(port);
    }
  }

  public getState(): LiveAsrState {
    return {
      enabled: this.enabled,
      connected: this.connected,
      wsUrl: this.transport === "http" ? this.getHttpStateUrl() : this.wsUrl,
      modelName: this.modelName,
      deviceName: this.deviceName,
      lastLatencyMs: this.lastLatencyMs,
      lastError: this.lastError,
      lookahead: this.lookahead
    };
  }

  public syncPlayback(payload: PlaybackSyncPayload): void {
    this.pendingSync = payload;
    if (this.enabled && (this.socket === null || this.socket.readyState === WebSocket.CLOSED)) {
      this.connect();
      return;
    }
    this.flushPendingSync();
  }

  public sendTabAudioControl(active: boolean, language: TargetLanguage): void {
    this.pendingTabAudioControl = active ? { active, language } : null;
    if (
      active &&
      this.enabled &&
      (this.socket === null || this.socket.readyState === WebSocket.CLOSED)
    ) {
      this.connect();
      return;
    }
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return;
    }
    try {
      this.socket.send(
        JSON.stringify({
          type: "tab_audio_control",
          active,
          language
        })
      );
    } catch {
      return;
    }
  }

  public sendTabAudioPcmBase64(pcmBase64: string): void {
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) {
      return;
    }
    const bytes = decodeBase64ToBytes(pcmBase64);
    if (!bytes || bytes.byteLength === 0) {
      return;
    }
    try {
      this.socket.send(bytes.buffer);
    } catch {
      return;
    }
  }

  private flushPendingTabAudioControl(): void {
    if (
      !this.pendingTabAudioControl ||
      !this.socket ||
      this.socket.readyState !== WebSocket.OPEN
    ) {
      return;
    }
    try {
      this.socket.send(
        JSON.stringify({
          type: "tab_audio_control",
          active: this.pendingTabAudioControl.active,
          language: this.pendingTabAudioControl.language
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
          enabled: this.liveAudioFallback
        })
      );
    } catch {
      return;
    }
  }

  public configure(
    enabled: boolean,
    liveAudioFallback = false,
    sidecarUrl = DEFAULT_HTTP_BASE_URL
  ): LiveAsrState {
    const normalized = normalizeSidecarUrls(sidecarUrl);
    const urlChanged =
      normalized.wsUrl !== this.wsUrl || normalized.httpBaseUrl !== this.httpBaseUrl;
    const liveAudioChanged = liveAudioFallback !== this.liveAudioFallback;
    this.wsUrl = normalized.wsUrl;
    this.httpBaseUrl = normalized.httpBaseUrl;
    this.enabled = enabled;
    this.liveAudioFallback = liveAudioFallback;

    if (!enabled) {
      this.disconnect();
      return this.getState();
    }

    if (urlChanged || (!this.connected && this.socket === null && this.httpPollTimer === null)) {
      this.disconnect();
      this.connect();
    } else if (liveAudioChanged) {
      this.flushLiveAudioSetting();
    }
    return this.getState();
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
    if (this.httpPollTimer !== null) {
      clearInterval(this.httpPollTimer);
      this.httpPollTimer = null;
    }
  }

  private disconnect(): void {
    this.clearTimers();
    if (this.socket) {
      try {
        this.socket.close();
      } catch {
        // Ignore already-closed sockets.
      }
      this.socket = null;
    }
    this.connected = false;
    this.transport = "none";
    void this.broadcastStatus();
  }

  private scheduleReconnect(): void {
    if (!this.enabled || this.reconnectTimer !== null) {
      return;
    }
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      if (this.enabled && !this.connected) {
        this.connect();
      }
    }, RECONNECT_DELAY_MS);
  }

  private startHttpFallback(reason: string): void {
    if (!this.enabled || this.httpPollTimer !== null) {
      return;
    }
    this.lastError = `WS fallback (${reason}) — polling HTTP`;
    void this.pollHttpOnce();
    this.httpPollTimer = setInterval(() => {
      if (!this.enabled || this.transport === "ws") {
        if (this.httpPollTimer !== null) {
          clearInterval(this.httpPollTimer);
          this.httpPollTimer = null;
        }
        return;
      }
      const now = Date.now();
      if (this.socket === null && now - this.lastWsUpgradeAttemptMs >= 5_000) {
        this.lastWsUpgradeAttemptMs = now;
        this.connect();
      }
      void this.pollHttpOnce();
    }, HTTP_POLL_INTERVAL_MS);
  }

  private async pollHttpOnce(): Promise<void> {
    const stateUrl = this.getHttpStateUrl();
    try {
      const response = await fetch(stateUrl, {
        cache: "no-store",
        signal: AbortSignal.timeout(2_000)
      });
      if (!response.ok) {
        this.connected = false;
        this.lastError = `HTTP ${response.status} on ${this.httpBaseUrl}`;
        return;
      }
      const raw: unknown = await response.json();
      const parsed = HttpStateResponseSchema.safeParse(raw);
      if (!parsed.success) {
        this.lastError = "Invalid /state payload";
        return;
      }

      const wasConnected = this.connected;
      this.connected = true;
      this.transport = "http";
      this.modelName = parsed.data.status.model_name;
      this.deviceName = parsed.data.status.device_name;
      this.lastError =
        parsed.data.status.state === "error"
          ? (parsed.data.status.detail ?? "ASR error")
          : null;

      if (!wasConnected) {
        void this.broadcastStatus();
      }

      if (this.liveAudioFallback && parsed.data.caption && parsed.data.seq !== this.lastHttpSeq) {
        this.lastHttpSeq = parsed.data.seq;
        this.lastLatencyMs = parsed.data.caption.latency_ms;
        void this.broadcastCaption({
          text: parsed.data.caption.text,
          isFinal: parsed.data.caption.is_final,
          latencyMs: parsed.data.caption.latency_ms,
          timestampMs: parsed.data.caption.timestamp_ms
        });
      }
    } catch (err) {
      this.connected = false;
      this.transport = "none";
      const msg = err instanceof Error ? err.message : String(err);
      this.lastError = `Local sidecar unreachable (${msg})`;
      void this.broadcastStatus();
    }
  }

  private connect(): void {
    if (!this.enabled) {
      return;
    }
    if (
      this.socket !== null &&
      (this.socket.readyState === WebSocket.CONNECTING || this.socket.readyState === WebSocket.OPEN)
    ) {
      return;
    }
    this.lastWsUpgradeAttemptMs = Date.now();
    this.lastError = `Connecting to ${this.wsUrl}...`;
    this.wsFallbackTimer = setTimeout(() => {
      this.wsFallbackTimer = null;
      if (this.enabled && !this.connected) {
        this.startHttpFallback("ws timeout");
      }
    }, 2_000);

    try {
      const ws = new WebSocket(this.wsUrl);
      this.socket = ws;

      ws.addEventListener("open", () => {
        if (this.wsFallbackTimer !== null) {
          clearTimeout(this.wsFallbackTimer);
          this.wsFallbackTimer = null;
        }
        if (this.httpPollTimer !== null) {
          clearInterval(this.httpPollTimer);
          this.httpPollTimer = null;
        }
        this.connected = true;
        this.transport = "ws";
        this.lastError = null;
        this.flushLiveAudioSetting();
        this.flushPendingSync();
        this.flushPendingTabAudioControl();
        void this.broadcastStatus();
      });

      ws.addEventListener("message", (event) => {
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
              if (!this.liveAudioFallback) {
                return;
              }
              this.lastLatencyMs = parsed.data.latency_ms;
              void this.broadcastCaption({
                text: parsed.data.text,
                isFinal: parsed.data.is_final,
                latencyMs: parsed.data.latency_ms,
                timestampMs: parsed.data.timestamp_ms
              });
              return;
          }
        } catch {
          return;
        }
      });

      ws.addEventListener("error", () => {
        this.lastError = `WS error on ${this.wsUrl}`;
        this.startHttpFallback("ws error");
      });

      ws.addEventListener("close", (ev) => {
        this.socket = null;
        if (this.transport === "ws") {
          this.connected = false;
          this.transport = "none";
          this.lastError = `WS closed (code=${ev.code})`;
          void this.broadcastStatus();
          this.scheduleReconnect();
        } else {
          this.startHttpFallback(`ws close ${ev.code}`);
        }
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      this.startHttpFallback(`ws throw: ${msg}`);
    }
  }

  private async broadcastPayload(payload: Record<string, unknown>): Promise<void> {
    if (this.ports.size > 0) {
      for (const port of Array.from(this.ports)) {
        try {
          port.postMessage(payload);
        } catch {
          this.ports.delete(port);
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
  }): Promise<void> {
    await this.broadcastPayload({
      type: "live_asr_caption",
      ...caption
    });
  }
}
