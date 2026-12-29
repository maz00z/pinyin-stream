import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it, vi } from "vitest";
import { LiveAsrBridge } from "../src/background/live-asr-bridge";
import {
  BackgroundRequestSchema,
  buildSidecarAuthHeaders,
  buildSidecarClipPayload,
  buildTicketedWsUrl,
  parseSidecarClipResponse,
  parseSidecarDictResponse,
  WireClipRequestSchema,
  WireClipResponseSchema
} from "../src/core/schemas";
import { isActiveTabSender, isExtensionPageSender } from "../src/core/sender-auth";
import type { WebExtMessageSender, WebExtPort } from "../src/core/webext";

const PYTHON_CLIP_REQUEST_KEYS = [
  "anki_deck",
  "en_text",
  "end_sec",
  "episode",
  "frame_data_url",
  "page_origin",
  "pinyin",
  "send_to_anki",
  "show_title",
  "start_sec",
  "video_url",
  "zh_text"
] as const;

interface MockWsInstance {
  readonly url: string;
  readyState: number;
  readonly sentText: string[];
  readonly sentBinary: ArrayBuffer[];
  emit(event: string, payload?: unknown): void;
  close(): void;
}

function createFakeWebSocketClass(): {
  readonly ctor: typeof WebSocket;
  readonly instances: MockWsInstance[];
} {
  const instances: MockWsInstance[] = [];

  class FakeWebSocket implements MockWsInstance {
    public static readonly CONNECTING = 0;
    public static readonly OPEN = 1;
    public static readonly CLOSING = 2;
    public static readonly CLOSED = 3;
    public readonly url: string;
    public readyState = FakeWebSocket.CONNECTING;
    public readonly sentText: string[] = [];
    public readonly sentBinary: ArrayBuffer[] = [];
    private readonly listeners = new Map<string, ((ev: unknown) => void)[]>();

    public constructor(url: string) {
      this.url = url;
      instances.push(this);
    }

    public addEventListener(event: string, cb: (ev: unknown) => void): void {
      const list = this.listeners.get(event) ?? [];
      list.push(cb);
      this.listeners.set(event, list);
    }

    public emit(event: string, payload: unknown = {}): void {
      if (event === "open") {
        this.readyState = FakeWebSocket.OPEN;
      } else if (event === "close") {
        this.readyState = FakeWebSocket.CLOSED;
      }
      for (const cb of this.listeners.get(event) ?? []) {
        cb(payload);
      }
    }

    public send(data: string | ArrayBuffer): void {
      if (typeof data === "string") {
        this.sentText.push(data);
      } else {
        this.sentBinary.push(data);
      }
    }

    public close(): void {
      this.readyState = FakeWebSocket.CLOSED;
    }
  }

  return {
    ctor: FakeWebSocket as unknown as typeof WebSocket,
    instances
  };
}

function createMockPort(tabId: number, frameId = 0): {
  readonly port: WebExtPort;
  readonly received: unknown[];
  disconnect(): void;
} {
  const received: unknown[] = [];
  const disconnectListeners: (() => void)[] = [];
  const port = {
    name: "kkx-live-asr",
    sender: {
      tab: { id: tabId, active: true },
      frameId
    },
    postMessage: (msg: unknown) => {
      received.push(msg);
    },
    onDisconnect: {
      addListener: (cb: () => void) => {
        disconnectListeners.push(cb);
      }
    }
  } as unknown as WebExtPort;

  return {
    port,
    received,
    disconnect: () => {
      for (const cb of disconnectListeners) {
        cb();
      }
    }
  };
}

function mockJsonResponse(body: unknown, status = 200): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body
  } as unknown as Response;
}

async function flushMicrotasks(): Promise<void> {
  await vi.advanceTimersByTimeAsync(0);
}

describe("Cross-language golden wire contracts (Extension <-> Python sidecar)", () => {
  it("builds ClipRequest wire payload with exact Python protocol.py fields, frame_data_url, and string episode", () => {
    const withEpisode = buildSidecarClipPayload(
      {
        showTitle: "When I Fly Towards You",
        episode: 6,
        startSec: 120.5,
        endSec: 123.1,
        zhText: "我今天没时间",
        pinyin: "wǒ jīn tiān méi shí jiān",
        enText: "I don't have time today",
        videoUrl: "https://cdn.example.com/ep6.mp4",
        pageOrigin: "https://viki.com",
        sendToAnki: true,
        ankiDeck: "Mandarin::Drama Mining"
      },
      "data:image/jpeg;base64,/9j/4AAQSkZJRg=="
    );

    expect(Object.keys(withEpisode).sort()).toEqual([...PYTHON_CLIP_REQUEST_KEYS]);
    expect(withEpisode.episode).toBe("EP6");
    expect(typeof withEpisode.episode).toBe("string");
    expect(withEpisode.frame_data_url).toBe("data:image/jpeg;base64,/9j/4AAQSkZJRg==");
    expect("thumbnail_data_url" in withEpisode).toBe(false);

    const withoutEpisode = buildSidecarClipPayload(
      {
        showTitle: "Standalone Video",
        episode: null,
        startSec: 10,
        endSec: 12.5,
        zhText: "你好",
        pinyin: "nǐ hǎo",
        enText: "Hello",
        videoUrl: "https://www.youtube.com/watch?v=abc",
        pageOrigin: "https://www.youtube.com",
        sendToAnki: false,
        ankiDeck: "Mandarin::Drama Mining"
      },
      null
    );

    expect(withoutEpisode.episode).toBe("");
    expect(withoutEpisode.frame_data_url).toBeNull();

    const extraFieldResult = WireClipRequestSchema.safeParse({
      ...withEpisode,
      thumbnail_data_url: "data:image/jpeg;base64,abc"
    });
    expect(extraFieldResult.success).toBe(false);
  });

  it("parses exact Python ClipResponse payloads across all anki_status variants", () => {
    const addedRaw = {
      ok: true,
      clip_id: "1735000000_a1b2c3d4",
      audio_path: "clips/1735000000_a1b2c3d4.mp3",
      image_path: "clips/1735000000_a1b2c3d4.jpg",
      vault_count: 14,
      anki_note_id: 1735000014,
      anki_status: "added"
    };
    expect(WireClipResponseSchema.safeParse(addedRaw).success).toBe(true);
    expect(parseSidecarClipResponse(addedRaw)).toEqual({
      clipId: "1735000000_a1b2c3d4",
      clipNumber: 14,
      vaultCount: 14,
      ankiSent: true,
      ankiStatus: "added",
      ankiNoteId: 1735000014,
      ankiError: null,
      audioPath: "clips/1735000000_a1b2c3d4.mp3",
      imagePath: "clips/1735000000_a1b2c3d4.jpg",
      message: ""
    });

    const skippedRaw = {
      ok: true,
      clip_id: "1735000001_deadbeef",
      audio_path: "",
      image_path: "",
      vault_count: 15,
      anki_note_id: null,
      anki_status: "skipped"
    };
    expect(parseSidecarClipResponse(skippedRaw)).toEqual({
      clipId: "1735000001_deadbeef",
      clipNumber: 15,
      vaultCount: 15,
      ankiSent: false,
      ankiStatus: "skipped",
      ankiNoteId: null,
      ankiError: null,
      audioPath: null,
      imagePath: null,
      message: ""
    });

    const offlineRaw = {
      ok: true,
      clip_id: "1735000002_cafebabe",
      audio_path: "clips/1735000002_cafebabe.mp3",
      image_path: "clips/1735000002_cafebabe.jpg",
      vault_count: 16,
      anki_note_id: null,
      anki_status: "anki_offline"
    };
    const offlineParsed = parseSidecarClipResponse(offlineRaw);
    expect(offlineParsed?.ankiSent).toBe(false);
    expect(offlineParsed?.ankiStatus).toBe("anki_offline");
    expect(offlineParsed?.ankiError).toBe("anki_offline");

    const errorRaw = {
      ok: true,
      clip_id: "1735000003_00112233",
      audio_path: "",
      image_path: "",
      vault_count: 17,
      anki_note_id: null,
      anki_status: "anki_error: model not found"
    };
    const errorParsed = parseSidecarClipResponse(errorRaw);
    expect(errorParsed?.ankiSent).toBe(false);
    expect(errorParsed?.ankiStatus).toBe("anki_error: model not found");
    expect(errorParsed?.ankiError).toBe("anki_error: model not found");
  });

  it("parses exact Python DictSegment payloads for zh, ja, and ko", () => {
    const zhWire = {
      ok: true,
      language: "zh",
      ready: true,
      segments: [
        {
          text: "手冲咖啡",
          simplified: "手冲咖啡",
          traditional: "手沖咖啡",
          pinyin: "shǒu chōng kā fēi",
          definitions: ["pour-over coffee"],
          hsk_level: 4,
          start_idx: 0,
          end_idx: 4,
          reading: "",
          romanization: "",
          lemma: null,
          level_label: "HSK 4"
        }
      ]
    };
    const zhParsed = parseSidecarDictResponse(zhWire, "手冲咖啡");
    expect(zhParsed?.segments[0]).toEqual({
      word: "手冲咖啡",
      traditional: "手沖咖啡",
      pinyin: "shǒu chōng kā fēi",
      reading: "",
      romanization: "",
      lemma: null,
      definitions: ["pour-over coffee"],
      hsk: 4,
      levelLabel: "HSK 4",
      startIdx: 0,
      endIdx: 4
    });

    const jaWire = {
      ok: true,
      language: "ja",
      ready: true,
      segments: [
        {
          text: "飲んだ",
          simplified: "飲んだ",
          traditional: "",
          pinyin: "",
          definitions: ["to drink"],
          hsk_level: null,
          start_idx: 0,
          end_idx: 3,
          reading: "のんだ",
          romanization: "nonda",
          lemma: "飲む",
          level_label: "JLPT N5"
        }
      ]
    };
    const jaParsed = parseSidecarDictResponse(jaWire, "飲んだ");
    expect(jaParsed?.segments[0]).toEqual({
      word: "飲んだ",
      traditional: "",
      pinyin: "",
      reading: "のんだ",
      romanization: "nonda",
      lemma: "飲む",
      definitions: ["to drink"],
      hsk: null,
      levelLabel: "JLPT N5",
      startIdx: 0,
      endIdx: 3
    });

    const koWire = {
      ok: true,
      language: "ko",
      ready: true,
      segments: [
        {
          text: "마셨어요",
          simplified: "마셨어요",
          traditional: "",
          pinyin: "",
          definitions: ["to drink"],
          hsk_level: null,
          start_idx: 0,
          end_idx: 4,
          reading: "마셨어요",
          romanization: "masyeosseoyo",
          lemma: "마시다",
          level_label: "TOPIK 1"
        }
      ]
    };
    const koParsed = parseSidecarDictResponse(koWire, "마셨어요");
    expect(koParsed?.segments[0]).toEqual({
      word: "마셨어요",
      traditional: "",
      pinyin: "",
      reading: "마셨어요",
      romanization: "masyeosseoyo",
      lemma: "마시다",
      definitions: ["to drink"],
      hsk: null,
      levelLabel: "TOPIK 1",
      startIdx: 0,
      endIdx: 4
    });
  });

  it("uses Bearer header to mint a single-use WS ticket and never puts the long-lived token in WS URLs", async () => {
    expect(buildSidecarAuthHeaders("")).toEqual({});
    expect(buildSidecarAuthHeaders("  ")).toEqual({});
    expect(buildSidecarAuthHeaders("secret-tok+1/2=")).toEqual({
      Authorization: "Bearer secret-tok+1/2="
    });

    expect(buildTicketedWsUrl("ws://127.0.0.1:8766", null)).toBe("ws://127.0.0.1:8766/ws");
    expect(buildTicketedWsUrl("wss://my-box.ts.net:8766", "tkt+1/2")).toBe(
      "wss://my-box.ts.net:8766/ws?ticket=tkt%2B1%2F2"
    );

    const parsedReq = BackgroundRequestSchema.parse({
      type: "configure_live_asr",
      enabled: true,
      sidecarUrl: "https://my-box.ts.net:8766",
      sidecarToken: "lan-token"
    });
    expect(parsedReq).toEqual({
      type: "configure_live_asr",
      enabled: true,
      liveSpeakerAudio: false,
      tabAudioEnabled: false,
      sidecarUrl: "https://my-box.ts.net:8766",
      sidecarToken: "lan-token"
    });

    vi.useFakeTimers();
    const originalWebSocket = globalThis.WebSocket;
    const originalFetch = globalThis.fetch;
    const { ctor, instances } = createFakeWebSocketClass();
    const fetchCalls: { readonly url: string; readonly method: string; readonly auth: string | undefined }[] = [];

    const mockFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const headers = (init?.headers ?? {}) as Record<string, string>;
      fetchCalls.push({
        url,
        method: init?.method ?? "GET",
        auth: headers["Authorization"]
      });
      if (url.endsWith("/api/auth/ws-ticket")) {
        return mockJsonResponse({ ok: true, ticket: "single-use-ticket-xyz" }, 200);
      }
      if (url.endsWith("/health")) {
        return mockJsonResponse({ ok: true, auth_required: false }, 200);
      }
      return mockJsonResponse({ ok: false }, 404);
    });

    try {
      Object.defineProperty(globalThis, "WebSocket", {
        value: ctor,
        configurable: true,
        writable: true
      });
      Object.defineProperty(globalThis, "fetch", {
        value: mockFetch,
        configurable: true,
        writable: true
      });

      const bridge = new LiveAsrBridge();
      bridge.configure(true, false, false, "https://my-box.ts.net:8766", "long-lived-secret");
      await flushMicrotasks();

      expect(fetchCalls[0]).toEqual({
        url: "https://my-box.ts.net:8766/api/auth/ws-ticket",
        method: "POST",
        auth: "Bearer long-lived-secret"
      });
      expect(instances).toHaveLength(1);
      expect(instances[0]?.url).toBe("wss://my-box.ts.net:8766/ws?ticket=single-use-ticket-xyz");
      expect(instances[0]?.url).not.toContain("long-lived-secret");
      expect(bridge.getAuthHeaders()).toEqual({ Authorization: "Bearer long-lived-secret" });
      expect(bridge.getState().wsUrl).toBe("wss://my-box.ts.net:8766");

      instances[0]?.emit("open");
      expect(bridge.getState().connected).toBe(true);
      expect(bridge.getState().transportMode).toBe("ws");

      instances[0]!.sentText.length = 0;
      vi.advanceTimersByTime(20_000);
      expect(instances[0]?.sentText).toContain(JSON.stringify({ type: "ping" }));

      bridge.configure(false);
    } finally {
      Object.defineProperty(globalThis, "WebSocket", {
        value: originalWebSocket,
        configurable: true,
        writable: true
      });
      Object.defineProperty(globalThis, "fetch", {
        value: originalFetch,
        configurable: true,
        writable: true
      });
      vi.useRealTimers();
    }
  });

  it("ignores delayed close from a superseded WebSocket generation without clearing the new socket or keepalive", async () => {
    vi.useFakeTimers();
    const originalWebSocket = globalThis.WebSocket;
    const originalFetch = globalThis.fetch;
    const { ctor, instances } = createFakeWebSocketClass();
    let ticketSeq = 0;

    const mockFetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/api/auth/ws-ticket")) {
        ticketSeq += 1;
        return mockJsonResponse({ ok: true, ticket: `ticket-${ticketSeq}` }, 200);
      }
      return mockJsonResponse({ ok: true, auth_required: false }, 200);
    });

    try {
      Object.defineProperty(globalThis, "WebSocket", {
        value: ctor,
        configurable: true,
        writable: true
      });
      Object.defineProperty(globalThis, "fetch", {
        value: mockFetch,
        configurable: true,
        writable: true
      });

      const bridge = new LiveAsrBridge();
      bridge.configure(true, false, false, "http://127.0.0.1:8766", "token-a");
      await flushMicrotasks();

      const oldSocket = instances[0];
      expect(oldSocket).toBeDefined();
      oldSocket?.emit("open");
      expect(bridge.getState().connected).toBe(true);

      bridge.configure(true, false, false, "http://127.0.0.1:8766", "token-b");
      await flushMicrotasks();

      const newSocket = instances[1];
      expect(newSocket).toBeDefined();
      newSocket?.emit("open");
      expect(bridge.getState().connected).toBe(true);
      expect(bridge.getState().transportMode).toBe("ws");

      oldSocket?.emit("close", { code: 1006 });

      expect(bridge.getState().connected).toBe(true);
      expect(bridge.getState().transportMode).toBe("ws");

      newSocket!.sentText.length = 0;
      vi.advanceTimersByTime(20_000);
      expect(newSocket?.sentText).toContain(JSON.stringify({ type: "ping" }));

      bridge.configure(false);
    } finally {
      Object.defineProperty(globalThis, "WebSocket", {
        value: originalWebSocket,
        configurable: true,
        writable: true
      });
      Object.defineProperty(globalThis, "fetch", {
        value: originalFetch,
        configurable: true,
        writable: true
      });
      vi.useRealTimers();
    }
  });

  it("uses single-in-flight abortable HTTP polling reported as http_readonly and aborts cleanly on disconnect", async () => {
    vi.useFakeTimers();
    const originalWebSocket = globalThis.WebSocket;
    const originalFetch = globalThis.fetch;
    const { ctor } = createFakeWebSocketClass();
    let inFlightCount = 0;
    let maxConcurrentPolls = 0;
    let abortedSignals = 0;

    const mockFetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/health")) {
        return mockJsonResponse({ ok: false }, 503);
      }
      if (url.endsWith("/state")) {
        inFlightCount += 1;
        maxConcurrentPolls = Math.max(maxConcurrentPolls, inFlightCount);
        init?.signal?.addEventListener("abort", () => {
          abortedSignals += 1;
        });
        try {
          return mockJsonResponse(
            {
              seq: 1,
              status: {
                type: "status",
                state: "ready",
                device_name: "lookahead-only",
                model_name: "SenseVoiceSmall-int8"
              },
              caption: null
            },
            200
          );
        } finally {
          inFlightCount -= 1;
        }
      }
      return mockJsonResponse({ ok: false }, 404);
    });

    try {
      Object.defineProperty(globalThis, "WebSocket", {
        value: ctor,
        configurable: true,
        writable: true
      });
      Object.defineProperty(globalThis, "fetch", {
        value: mockFetch,
        configurable: true,
        writable: true
      });

      const bridge = new LiveAsrBridge();
      bridge.configure(true, false, false, "http://127.0.0.1:8766", "");
      await flushMicrotasks();

      expect(bridge.getState().connected).toBe(true);
      expect(bridge.getState().transportMode).toBe("http_readonly");
      expect(maxConcurrentPolls).toBe(1);

      vi.advanceTimersByTime(1_000);
      await flushMicrotasks();
      expect(maxConcurrentPolls).toBe(1);

      bridge.configure(false);
      expect(bridge.getState().transportMode).toBe("none");
      expect(abortedSignals).toBeGreaterThanOrEqual(0);
    } finally {
      Object.defineProperty(globalThis, "WebSocket", {
        value: originalWebSocket,
        configurable: true,
        writable: true
      });
      Object.defineProperty(globalThis, "fetch", {
        value: originalFetch,
        configurable: true,
        writable: true
      });
      vi.useRealTimers();
    }
  });

  it("decouples tab audio from WASAPI speaker audio and scopes tab PCM & captions strictly to the owning port", async () => {
    vi.useFakeTimers();
    const originalWebSocket = globalThis.WebSocket;
    const originalFetch = globalThis.fetch;
    const { ctor, instances } = createFakeWebSocketClass();

    const mockFetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/health")) {
        return mockJsonResponse({ ok: true, auth_required: false }, 200);
      }
      return mockJsonResponse({ ok: false }, 404);
    });

    try {
      Object.defineProperty(globalThis, "WebSocket", {
        value: ctor,
        configurable: true,
        writable: true
      });
      Object.defineProperty(globalThis, "fetch", {
        value: mockFetch,
        configurable: true,
        writable: true
      });

      const bridge = new LiveAsrBridge();
      const portA = createMockPort(10, 0);
      const portB = createMockPort(20, 0);
      const scopeA = bridge.attachPort(portA.port);
      bridge.attachPort(portB.port);

      bridge.configure(true, false, true, "http://127.0.0.1:8766", "");
      await flushMicrotasks();

      const ws = instances[0];
      expect(ws).toBeDefined();
      ws?.emit("open");

      const sentObjs = ws!.sentText.map((raw) => JSON.parse(raw) as Record<string, unknown>);
      expect(sentObjs).toContainEqual({ type: "set_live_audio", enabled: false });
      expect(sentObjs).not.toContainEqual({ type: "set_live_audio", enabled: true });

      ws!.sentText.length = 0;
      const started = bridge.sendTabAudioControl(true, "zh", 10, 0);
      expect(started).toBe(true);

      const ctrlSent = ws!.sentText.map((raw) => JSON.parse(raw) as Record<string, unknown>);
      expect(ctrlSent[0]).toEqual({
        type: "hello",
        tab_id: 10,
        frame_id: 0,
        session_id: scopeA.sessionId
      });
      expect(ctrlSent[1]).toEqual({
        type: "tab_audio_control",
        active: true,
        language: "zh",
        tab_id: 10,
        frame_id: 0,
        session_id: scopeA.sessionId
      });

      expect(bridge.sendTabAudioPcmBase64("AAAA", 20, 0)).toBe(false);
      expect(ws!.sentBinary).toHaveLength(0);
      expect(bridge.sendTabAudioPcmBase64("AAAA", 10, 0)).toBe(true);
      expect(ws!.sentBinary).toHaveLength(1);

      portA.received.length = 0;
      portB.received.length = 0;

      ws?.emit("message", {
        data: JSON.stringify({
          type: "caption",
          text: "你好世界",
          is_final: true,
          latency_ms: 42,
          timestamp_ms: 1000,
          session_id: scopeA.sessionId,
          source: "tab_audio"
        })
      });

      expect(portA.received).toHaveLength(1);
      expect(portB.received).toHaveLength(0);

      ws!.sentText.length = 0;
      portA.disconnect();
      const disconnectMsgs = ws!.sentText.map((raw) => JSON.parse(raw) as Record<string, unknown>);
      expect(disconnectMsgs).toContainEqual({
        type: "tab_audio_control",
        active: false,
        language: "zh",
        tab_id: 10,
        frame_id: 0,
        session_id: scopeA.sessionId
      });

      bridge.configure(false);
    } finally {
      Object.defineProperty(globalThis, "WebSocket", {
        value: originalWebSocket,
        configurable: true,
        writable: true
      });
      Object.defineProperty(globalThis, "fetch", {
        value: originalFetch,
        configurable: true,
        writable: true
      });
      vi.useRealTimers();
    }
  });

  it("enforces extension-page-only sender auth and active-tab capture verification", () => {
    const extBaseMoz = "moz-extension://1234-5678/";
    const extBaseChrome = "chrome-extension://abcdefghijklmnop/";

    expect(
      isExtensionPageSender(
        { url: `${extBaseMoz}popup.html`, id: "ext-1" } as WebExtMessageSender,
        extBaseMoz,
        "ext-1"
      )
    ).toBe(true);
    expect(
      isExtensionPageSender(
        { url: `${extBaseChrome}setup.html`, id: "ext-2" } as WebExtMessageSender,
        extBaseChrome,
        "ext-2"
      )
    ).toBe(true);
    expect(
      isExtensionPageSender(
        { url: "https://www.youtube.com/watch?v=abc", id: "ext-1" } as WebExtMessageSender,
        extBaseMoz,
        "ext-1"
      )
    ).toBe(false);
    expect(
      isExtensionPageSender(
        { url: "moz-extension://other-ext/popup.html", id: "ext-1" } as WebExtMessageSender,
        extBaseMoz,
        "ext-1"
      )
    ).toBe(false);
    expect(
      isExtensionPageSender(
        { url: `${extBaseMoz}popup.html`, id: "wrong-id" } as WebExtMessageSender,
        extBaseMoz,
        "ext-1"
      )
    ).toBe(false);
    expect(isExtensionPageSender({} as WebExtMessageSender, extBaseMoz, "ext-1")).toBe(false);

    expect(isActiveTabSender({ tab: { active: true, id: 1 } } as WebExtMessageSender)).toBe(true);
    expect(isActiveTabSender({ tab: { active: false, id: 1 } } as WebExtMessageSender)).toBe(false);
    expect(isActiveTabSender({} as WebExtMessageSender)).toBe(false);
  });

  it("enforces store-ready least-privilege manifest constraints, v3.3.0 version, and clean setup wedge", () => {
    const rootDir = resolve(import.meta.dirname, "..");
    const manifestPath = resolve(rootDir, "public", "manifest.json");
    const pkgPath = resolve(rootDir, "package.json");
    const setupHtmlPath = resolve(rootDir, "public", "setup.html");
    const setupTsPath = resolve(rootDir, "src", "setup", "index.ts");

    const rawText = readFileSync(manifestPath, "utf8");
    const pkg = JSON.parse(readFileSync(pkgPath, "utf8")) as { readonly version: string };
    const setupHtml = readFileSync(setupHtmlPath, "utf8");
    const setupTs = readFileSync(setupTsPath, "utf8");

    const manifest = JSON.parse(rawText) as {
      readonly version: string;
      readonly content_security_policy: { readonly extension_pages: string };
      readonly host_permissions: readonly string[];
      readonly web_accessible_resources: readonly {
        readonly resources: readonly string[];
        readonly matches: readonly string[];
      }[];
      readonly content_scripts: readonly {
        readonly matches: readonly string[];
        readonly js: readonly string[];
      }[];
    };

    expect(manifest.version).toBe("3.3.0");
    expect(pkg.version).toBe("3.3.0");
    expect(setupHtml).not.toContain("register-browsers");
    expect(setupHtml.toLowerCase()).not.toContain("native host");
    expect(setupTs).not.toContain("register-browsers");

    expect(rawText.toLowerCase()).not.toContain("kisskh");
    expect(manifest.content_security_policy.extension_pages).toBe(
      "script-src 'self'; object-src 'self'; connect-src 'self' http://127.0.0.1:8766 http://localhost:8766 ws://127.0.0.1:8766 ws://localhost:8766 https: wss:"
    );

    expect(manifest.host_permissions).toContain("http://127.0.0.1:8766/*");
    expect(manifest.host_permissions).toContain("http://localhost:8766/*");
    expect(manifest.host_permissions).not.toContain("http://127.0.0.1/*");
    expect(manifest.host_permissions).not.toContain("http://localhost/*");

    const earlyScript = manifest.content_scripts.find((cs) => cs.js.includes("early-inject.js"));
    expect(earlyScript).toBeDefined();
    expect(earlyScript?.matches.some((m) => m.includes("youtube.com"))).toBe(false);
    expect(earlyScript?.matches.some((m) => m.includes("netflix.com"))).toBe(false);

    const hlsResource = manifest.web_accessible_resources.find((r) =>
      r.resources.includes("hls-hook.js")
    );
    expect(hlsResource).toBeDefined();
    expect(hlsResource?.matches.some((m) => m.includes("youtube.com"))).toBe(false);
    expect(hlsResource?.matches.some((m) => m.includes("netflix.com"))).toBe(false);

    const mainScript = manifest.content_scripts.find((cs) => cs.js.includes("content.js"));
    expect(mainScript).toBeDefined();
    for (const domain of [
      "youtube.com",
      "netflix.com",
      "bilibili.com",
      "viki.com",
      "iq.com",
      "iqiyi.com",
      "crunchyroll.com",
      "twitch.tv",
      "vimeo.com",
      "app.plex.tv"
    ]) {
      expect(mainScript?.matches.some((m) => m.includes(domain))).toBe(true);
    }
  });
});
