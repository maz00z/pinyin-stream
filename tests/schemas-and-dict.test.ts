import { describe, expect, it } from "vitest";
import { resolveSegmentAtCharIndex } from "../src/content/dictionary";
import {
  BackgroundRequestSchema,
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
    const parsed = UserSettingsSchema.parse({});
    expect(parsed).toEqual(DEFAULT_SETTINGS);
    expect(parsed.hoverPauseEnabled).toBe(true);
    expect(parsed.hoverDictEnabled).toBe(true);
    expect(parsed.liveAudioFallbackEnabled).toBe(false);
    expect(parsed.sidecarUrl).toBe("http://127.0.0.1:8766");
    expect(parsed.blurEnglish).toBe(false);
    expect(parsed.karaokeEnabled).toBe(true);
    expect(parsed.ankiEnabled).toBe(false);
    expect(parsed.ankiDeck).toBe("Mandarin::Drama Mining");
    expect(parsed.glossary).toBe("");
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
    expect(dict?.segments[1]?.definitions).toEqual(["not have", "there is not"]);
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
      ankiSent: true,
      ankiNoteId: 1735000012,
      ankiError: null,
      audioPath: "clips/clip_001.mp3",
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
      expect(liveAsrReq.liveAudioFallback).toBe(false);
      expect(liveAsrReq.sidecarUrl).toBe("http://127.0.0.1:8766");
    }

    const dictReq = BackgroundRequestSchema.parse({
      type: "lookup_dict",
      text: "手冲咖啡"
    });
    expect(dictReq.type).toBe("lookup_dict");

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
});
