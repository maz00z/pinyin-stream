import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it, vi } from "vitest";
import { LiveAsrBridge } from "../src/background/live-asr-bridge";
import {
  BackgroundRequestSchema,
  buildAuthenticatedWsUrl,
  buildSidecarAuthHeaders,
  buildSidecarClipPayload,
  parseSidecarClipResponse,
  parseSidecarDictResponse,
  WireClipRequestSchema,
  WireClipResponseSchema
} from "../src/core/schemas";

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

  it("attaches bearer token to HTTP headers and WebSocket query string and sends 20s keepalive pings", () => {
    expect(buildSidecarAuthHeaders("")).toEqual({});
    expect(buildSidecarAuthHeaders("  ")).toEqual({});
    expect(buildSidecarAuthHeaders("secret-tok+1/2=")).toEqual({
      Authorization: "Bearer secret-tok+1/2="
    });

    expect(buildAuthenticatedWsUrl("ws://127.0.0.1:8766", "")).toBe("ws://127.0.0.1:8766");
    expect(buildAuthenticatedWsUrl("wss://my-box.ts.net:8766", "tok+1/2")).toBe(
      "wss://my-box.ts.net:8766?token=tok%2B1%2F2"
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
      liveAudioFallback: false,
      sidecarUrl: "https://my-box.ts.net:8766",
      sidecarToken: "lan-token"
    });

    vi.useFakeTimers();
    const originalWebSocket = globalThis.WebSocket;
    const sentMessages: string[] = [];
    let openedUrl = "";
    const listeners = new Map<string, ((event: unknown) => void)[]>();

    class FakeWebSocket {
      public static readonly CONNECTING = 0;
      public static readonly OPEN = 1;
      public static readonly CLOSING = 2;
      public static readonly CLOSED = 3;
      public readyState = FakeWebSocket.OPEN;

      public constructor(url: string) {
        openedUrl = url;
      }

      public addEventListener(event: string, cb: (ev: unknown) => void): void {
        const list = listeners.get(event) ?? [];
        list.push(cb);
        listeners.set(event, list);
      }

      public send(data: string): void {
        sentMessages.push(data);
      }

      public close(): void {
        this.readyState = FakeWebSocket.CLOSED;
      }
    }

    try {
      Object.defineProperty(globalThis, "WebSocket", {
        value: FakeWebSocket,
        configurable: true,
        writable: true
      });
      const bridge = new LiveAsrBridge();
      bridge.configure(true, false, "https://my-box.ts.net:8766", "my-secret");
      expect(openedUrl).toBe("wss://my-box.ts.net:8766?token=my-secret");
      expect(bridge.getAuthHeaders()).toEqual({ Authorization: "Bearer my-secret" });
      expect(bridge.getState().wsUrl).toBe("wss://my-box.ts.net:8766");

      for (const cb of listeners.get("open") ?? []) {
        cb({});
      }
      sentMessages.length = 0;
      vi.advanceTimersByTime(20_000);
      expect(sentMessages).toContain(JSON.stringify({ type: "ping" }));

      bridge.configure(false);
    } finally {
      Object.defineProperty(globalThis, "WebSocket", {
        value: originalWebSocket,
        configurable: true,
        writable: true
      });
      vi.useRealTimers();
    }
  });

  it("enforces store-ready least-privilege manifest constraints", () => {
    const manifestPath = resolve(import.meta.dirname, "..", "public", "manifest.json");
    const rawText = readFileSync(manifestPath, "utf8");
    const manifest = JSON.parse(rawText) as {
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
