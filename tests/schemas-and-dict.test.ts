import { describe, expect, it } from "vitest";
import { DictionaryClient, resolveSegmentAtCharIndex } from "../src/content/dictionary";
import {
  BackgroundRequestSchema,
  CUSTOM_ORIGIN_SCRIPT_PREFIX,
  customOriginScriptId,
  DEFAULT_LIVE_ASR_STATE,
  DEFAULT_SETTINGS,
  parseSidecarClipResponse,
  parseSidecarDictResponse,
  TimedCueSchema,
  UserSettingsSchema
} from "../src/core/schemas";

describe("Tier 1 + Tier 2 schemas and dictionary helpers", () => {
  it("migrates default sidecar port to 8766 and sets Tier 1 settings defaults", () => {
    expect(DEFAULT_LIVE_ASR_STATE.wsUrl).toBe("ws://127.0.0.1:8766");
    expect(DEFAULT_LIVE_ASR_STATE.transportMode).toBe("none");
    const parsed = UserSettingsSchema.parse({});
    expect(parsed).toEqual(DEFAULT_SETTINGS);
    expect(parsed.autoSearchCaptions).toBe(false);
    expect(parsed.hoverPauseEnabled).toBe(true);
    expect(parsed.hoverDictEnabled).toBe(true);
    expect(parsed.liveSpeakerAudioEnabled).toBe(false);
    expect(parsed.tabAudioEnabled).toBe(false);
    expect(parsed.sidecarUrl).toBe("http://127.0.0.1:8766");
    expect(parsed.sidecarToken).toBe("");
    expect(parsed.blurEnglish).toBe(false);
    expect(parsed.karaokeEnabled).toBe(true);
    expect(parsed.ankiEnabled).toBe(false);
    expect(parsed.ankiDeck).toBe("Mandarin::Drama Mining");
    expect(parsed.glossary).toBe("");
    expect(parsed.customOrigins).toEqual([]);
  });

  it("validates TimedCueSchema with optional karaoke tokens", () => {
    const plain = TimedCueSchema.parse({
      startSec: 1.0,
      endSec: 3.0,
      text: "你好"
    });
    expect(plain.tokens).toBeUndefined();

    const withTokens = TimedCueSchema.parse({
      startSec: 1.0,
      endSec: 2.0,
      text: "你好",
      tokens: [
        { text: "你", startSec: 1.0, endSec: 1.4 },
        { text: "好", startSec: 1.4, endSec: 2.0 }
      ]
    });
    expect(withTokens.tokens).toHaveLength(2);
    expect(withTokens.tokens?.[1]?.text).toBe("好");
  });

  it("validates sidecar /dict wire responses and resolves hovered multi-char words", () => {
    const dict = parseSidecarDictResponse(
      {
        text: "今天没时间",
        segments: [
          {
            word: "今天",
            traditional: "今天",
            pinyin: "jīn tiān",
            definitions: ["today", "at the present"],
            hsk: 1
          },
          {
            simplified: "没",
            traditional: "沒",
            pinyin: "méi",
            english: "not have/there is not",
            hsk_level: 1
          },
          {
            word: "时间",
            traditional: "時間",
            pinyin: "shí jiān",
            definitions: ["time", "period"],
            hsk: 1
          }
        ]
      },
      "今天没时间"
    );

    expect(dict).not.toBeNull();
    expect(dict?.segments).toHaveLength(3);
    expect(dict?.segments[0]?.levelLabel).toBe("HSK 1");
    expect(dict?.segments[1]?.definitions).toEqual(["not have", "there is not"]);
    expect(dict?.segments[1]?.levelLabel).toBe("HSK 1");
    expect(dict?.segments[2]?.traditional).toBe("時間");

    const hit0 = resolveSegmentAtCharIndex(dict!.segments, "今天没时间", 1);
    expect(hit0?.segment.word).toBe("今天");
    expect(hit0?.startIdx).toBe(0);
    expect(hit0?.endIdx).toBe(2);

    const hit2 = resolveSegmentAtCharIndex(dict!.segments, "今天没时间", 4);
    expect(hit2?.segment.word).toBe("时间");
    expect(hit2?.startIdx).toBe(3);
    expect(hit2?.endIdx).toBe(5);
  });

  it("parses Japanese and Korean multi-language /dict payloads cleanly", () => {
    const jaDict = parseSidecarDictResponse(
      {
        text: "食べました",
        segments: [
          {
            word: "食べました",
            reading: "たべました",
            romanization: "tabemashita",
            lemma: "食べる",
            definitions: ["to eat"],
            level_label: "JLPT N5",
            start_idx: 0,
            end_idx: 5
          }
        ]
      },
      "食べました"
    );
    expect(jaDict?.segments[0]).toEqual({
      word: "食べました",
      traditional: null,
      pinyin: "",
      reading: "たべました",
      romanization: "tabemashita",
      lemma: "食べる",
      definitions: ["to eat"],
      hsk: null,
      levelLabel: "JLPT N5",
      startIdx: 0,
      endIdx: 5
    });

    const koDict = parseSidecarDictResponse(
      {
        text: "먹었어요",
        segments: [
          {
            word: "먹었어요",
            romanization: "meogeosseoyo",
            lemma: "먹다",
            definitions: ["to eat"],
            level_label: "TOPIK 1"
          }
        ]
      },
      "먹었어요"
    );
    expect(koDict?.segments[0]).toEqual({
      word: "먹었어요",
      traditional: null,
      pinyin: "",
      reading: "",
      romanization: "meogeosseoyo",
      lemma: "먹다",
      definitions: ["to eat"],
      hsk: null,
      levelLabel: "TOPIK 1"
    });

    const client = new DictionaryClient();
    client.setCached("今日", { text: "今日", available: true, segments: [] }, "zh");
    client.setCached("今日", jaDict!, "ja");
    expect(client.getCached("今日", "zh")?.segments).toHaveLength(0);
    expect(client.getCached("今日", "ja")?.segments).toHaveLength(1);
    expect(client.getCached("今日", "ko")).toBeNull();
  });

  it("validates sidecar /clip wire responses and rejects failed payloads", () => {
    const okClip = parseSidecarClipResponse({
      ok: true,
      clip_id: "clip_001",
      clip_number: 12,
      anki_sent: true,
      anki_note_id: 1735000012,
      audio_path: "clips/clip_001.mp3"
    });
    expect(okClip).toEqual({
      clipId: "clip_001",
      clipNumber: 12,
      vaultCount: 12,
      ankiSent: true,
      ankiStatus: null,
      ankiNoteId: 1735000012,
      ankiError: null,
      audioPath: "clips/clip_001.mp3",
      imagePath: null,
      message: ""
    });

    expect(parseSidecarClipResponse({ ok: false, error: "ffmpeg failed" })).toBeNull();
  });

  it("validates sync_playback with glossary, lookup_dict, and save_clip requests", () => {
    const syncReq = BackgroundRequestSchema.parse({
      type: "sync_playback",
      episodeKey: "/drama/test|id=1|ep=2",
      videoUrl: "https://cdn.example.com/ep2.mp4",
      currentTime: 42.5,
      duration: 2400,
      pageOrigin: "https://kisskh.co",
      glossary: "苏在在, 张陆让, 张龙曼=>张陆让"
    });
    expect(syncReq.type).toBe("sync_playback");

    const liveAsrReq = BackgroundRequestSchema.parse({
      type: "configure_live_asr",
      enabled: true
    });
    expect(liveAsrReq.type).toBe("configure_live_asr");
    if (liveAsrReq.type === "configure_live_asr") {
      expect(liveAsrReq.liveSpeakerAudio).toBe(false);
      expect(liveAsrReq.tabAudioEnabled).toBe(false);
      expect(liveAsrReq.sidecarUrl).toBe("http://127.0.0.1:8766");
      expect(liveAsrReq.sidecarToken).toBe("");
    }

    const dictReq = BackgroundRequestSchema.parse({
      type: "lookup_dict",
      text: "手冲咖啡"
    });
    expect(dictReq).toEqual({ type: "lookup_dict", text: "手冲咖啡", language: "zh" });

    const jaDictReq = BackgroundRequestSchema.parse({
      type: "lookup_dict",
      text: "食べる",
      language: "ja"
    });
    expect(jaDictReq).toEqual({ type: "lookup_dict", text: "食べる", language: "ja" });

    const clipReq = BackgroundRequestSchema.parse({
      type: "save_clip",
      clip: {
        showTitle: "When I Fly Towards You",
        episode: 6,
        startSec: 120.5,
        endSec: 123.1,
        zhText: "我今天没时间",
        pinyin: "wǒ jīn tiān méi shí jiān",
        enText: "I don't have time today",
        videoUrl: "https://cdn.example.com/ep6.mp4",
        pageOrigin: "https://kisskh.co",
        sendToAnki: true,
        ankiDeck: "Mandarin::Drama Mining"
      }
    });
    expect(clipReq.type).toBe("save_clip");
  });

  it("generates deterministic collision-resistant customOriginScriptId and validates origin requests", () => {
    const idA1 = customOriginScriptId("https://drama.example.com/*");
    const idA2 = customOriginScriptId("  HTTPS://Drama.Example.com/*  ");
    const idHttp = customOriginScriptId("http://drama.example.com/*");
    const idPort = customOriginScriptId("http://localhost:8096/*");

    expect(idA1).toBe(idA2);
    expect(idA1).not.toBe(idHttp);
    expect(idA1).not.toBe(idPort);
    expect(idA1.startsWith(CUSTOM_ORIGIN_SCRIPT_PREFIX)).toBe(true);
    expect(idA1).toMatch(/^[a-z0-9-]+$/);
    expect(idPort.startsWith(CUSTOM_ORIGIN_SCRIPT_PREFIX)).toBe(true);

    const reg = BackgroundRequestSchema.parse({
      type: "register_custom_origin",
      originPattern: "https://drama.example.com/*"
    });
    expect(reg).toEqual({
      type: "register_custom_origin",
      originPattern: "https://drama.example.com/*"
    });

    const unregDefault = BackgroundRequestSchema.parse({
      type: "unregister_custom_origin",
      originPattern: "http://localhost:8096/*"
    });
    expect(unregDefault).toEqual({
      type: "unregister_custom_origin",
      originPattern: "http://localhost:8096/*",
      removePermission: true
    });

    const unregKeepPerm = BackgroundRequestSchema.parse({
      type: "unregister_custom_origin",
      originPattern: "https://drama.example.com/*",
      removePermission: false
    });
    expect(unregKeepPerm).toEqual({
      type: "unregister_custom_origin",
      originPattern: "https://drama.example.com/*",
      removePermission: false
    });

    const listReq = BackgroundRequestSchema.parse({ type: "list_custom_origins" });
    expect(listReq).toEqual({ type: "list_custom_origins" });

    expect(
      BackgroundRequestSchema.safeParse({
        type: "register_custom_origin",
        originPattern: ""
      }).success
    ).toBe(false);
    expect(
      BackgroundRequestSchema.safeParse({
        type: "register_custom_origin",
        originPattern: "javascript:alert(1)"
      }).success
    ).toBe(false);
    expect(
      BackgroundRequestSchema.safeParse({
        type: "unregister_custom_origin",
        originPattern: "https://drama.example.com/watch"
      }).success
    ).toBe(false);
  });
});
