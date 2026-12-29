import { JSDOM } from "jsdom";
import { describe, expect, it, vi } from "vitest";
import { MandarinSubtitleOverlay } from "../src/content/subtitles";
import {
  alignAnnotatedTokensToTimings,
  annotateMandarin,
  classifyKaraokeTokenState,
  classifyTrackLanguage,
  containsChinese,
  findActiveCue,
  findActiveCueWithLinger,
  formatAnnotatedPinyin,
  parseSubtitleText
} from "../src/core/subtitles";

describe("Mandarin subtitle parser and pinyin annotator", () => {
  it("parses SRT and WebVTT formats cleanly", () => {
    const srt = `1
00:00:01,500 --> 00:00:04,200
<i>你好</i>，今天没时间。

2
00:00:05,000 --> 00:00:08,000
{\\an8}我想喝手冲咖啡。
`;
    const cues = parseSubtitleText(srt);
    expect(cues).toHaveLength(2);
    expect(cues[0]).toEqual({
      startSec: 1.5,
      endSec: 4.2,
      text: "你好，今天没时间。"
    });
    expect(cues[1]?.text).toBe("我想喝手冲咖啡。");

    const vtt = `WEBVTT

01:02.250 --> 01:05.000 align:center
可以吗？
`;
    const vttCues = parseSubtitleText(vtt);
    expect(vttCues).toHaveLength(1);
    expect(vttCues[0]?.startSec).toBeCloseTo(62.25, 2);
    expect(vttCues[0]?.text).toBe("可以吗？");
  });

  it("finds active cue with sync offset", () => {
    const cues = parseSubtitleText(`1
00:00:10,000 --> 00:00:13,000
第一句

2
00:00:15,000 --> 00:00:18,000
第二句
`);
    expect(findActiveCue(cues, 11.2, 0)?.text).toBe("第一句");
    expect(findActiveCue(cues, 14.0, 0)).toBeNull();
    expect(findActiveCue(cues, 14.0, 1.5)?.text).toBe("第一句");
    expect(findActiveCueWithLinger(cues, 13.3, 0, 0.45)?.text).toBe("第一句");
    expect(findActiveCueWithLinger(cues, 13.8, 0, 0.45)).toBeNull();
    expect(findActiveCueWithLinger(cues, 15.1, 0, 0.45)?.text).toBe("第二句");
  });

  it("annotates Mandarin with accurate tones and polyphone resolution", () => {
    const tokens = annotateMandarin("今天没时间。");
    const zhTokens = tokens.filter((t) => t.isZh);
    expect(zhTokens.map((t) => t.pinyin)).toEqual(["jīn", "tiān", "méi", "shí", "jiān"]);
    expect(zhTokens.map((t) => t.tone)).toEqual([1, 1, 2, 2, 1]);
    expect(formatAnnotatedPinyin("今天没时间。")).toBe("jīn tiān méi shí jiān");
    expect(containsChinese("今天")).toBe(true);
    expect(containsChinese("hello")).toBe(false);
  });

  it("classifies subtitle track languages reliably", () => {
    expect(classifyTrackLanguage("Chinese (Simplified)", "zh-CN")).toBe("zh");
    expect(classifyTrackLanguage("中文", "")).toBe("zh");
    expect(classifyTrackLanguage("Japanese", "ja")).toBe("ja");
    expect(classifyTrackLanguage("日本語", "jpn")).toBe("ja");
    expect(classifyTrackLanguage("Japanese CC", "ja-JP")).toBe("ja");
    expect(classifyTrackLanguage("Korean", "ko")).toBe("ko");
    expect(classifyTrackLanguage("한국어", "kor")).toBe("ko");
    expect(classifyTrackLanguage("Korean [CC]", "ko-KR")).toBe("ko");
    expect(classifyTrackLanguage("English", "en")).toBe("en");
    expect(classifyTrackLanguage("Indonesian", "id")).toBe("other");
  });

  it("selects native <track> matching the user's targetLanguage (zh, ja, ko)", () => {
    const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="host"><video></video></div></body></html>`);
    const { document } = dom.window;
    const host = document.getElementById("host");
    const video = document.querySelector("video");
    if (!host || !video) {
      throw new Error("Expected fixture host and video elements");
    }

    const fakeTracks = [
      {
        label: "English",
        language: "en",
        kind: "subtitles",
        mode: "hidden",
        cues: [{ startTime: 0, endTime: 10, text: "Hello" }],
        activeCues: [{ startTime: 0, endTime: 10, text: "Hello" }]
      },
      {
        label: "日本語",
        language: "ja",
        kind: "subtitles",
        mode: "showing",
        cues: [{ startTime: 0, endTime: 10, text: "こんにちは" }],
        activeCues: [{ startTime: 0, endTime: 10, text: "こんにちは" }]
      },
      {
        label: "한국어",
        language: "ko",
        kind: "subtitles",
        mode: "showing",
        cues: [{ startTime: 0, endTime: 10, text: "안녕하세요" }],
        activeCues: [{ startTime: 0, endTime: 10, text: "안녕하세요" }]
      }
    ];
    Object.defineProperty(video, "textTracks", { value: fakeTracks, configurable: true });
    Object.defineProperty(video, "currentTime", { value: 2.0, writable: true });

    const overlay = new MandarinSubtitleOverlay();
    expect(overlay.inspectTextTracks(video).map((t) => t.role)).toEqual(["en", "ja", "ko"]);

    const baseConfig = {
      enabled: true,
      mode: "pinyin_hanzi" as const,
      toneColors: false,
      offsetSec: 0,
      liveAsrEnabled: false,
      liveAudioFallbackEnabled: false,
      hoverPauseEnabled: false,
      hoverDictEnabled: false,
      karaokeEnabled: false
    };

    overlay.render(document, video, { ...baseConfig, targetLanguage: "ja" }, host);
    expect(overlay.getStatus(video, false, false, null, "ja").activeSource).toBe("native_zh_track");
    expect(host.querySelector("#kkx-sub-overlay")?.textContent).toContain("こんにちは");

    overlay.render(document, video, { ...baseConfig, targetLanguage: "ko" }, host);
    expect(overlay.getStatus(video, false, false, null, "ko").activeSource).toBe("native_zh_track");
    expect(host.querySelector("#kkx-sub-overlay")?.textContent).toContain("안녕하세요");

    expect(overlay.getStatus(video, false, false, null, "zh").activeSource).toBe("none");
  });

  it("classifies karaoke token states and aligns per-character timings", () => {
    expect(classifyKaraokeTokenState(10.0, 10.4, 9.8, 0)).toBe("upcoming");
    expect(classifyKaraokeTokenState(10.0, 10.4, 10.2, 0)).toBe("active");
    expect(classifyKaraokeTokenState(10.0, 10.4, 10.6, 0)).toBe("spoken");
    expect(classifyKaraokeTokenState(10.0, 10.4, 10.8, 0.5)).toBe("active");

    const annotated = annotateMandarin("你好，世界！");
    const aligned = alignAnnotatedTokensToTimings(annotated, [
      { text: "你好", startSec: 1.0, endSec: 1.6 },
      { text: "世", startSec: 1.7, endSec: 2.0 },
      { text: "界", startSec: 2.0, endSec: 2.3 }
    ]);

    expect(aligned[0]?.startSec).toBeCloseTo(1.0, 2);
    expect(aligned[0]?.endSec).toBeCloseTo(1.3, 2);
    expect(aligned[1]?.startSec).toBeCloseTo(1.3, 2);
    expect(aligned[1]?.endSec).toBeCloseTo(1.6, 2);
    expect(aligned[2]).toBeNull();
    expect(aligned[3]?.startSec).toBeCloseTo(1.7, 2);
    expect(aligned[4]?.endSec).toBeCloseTo(2.3, 2);
  });

  it("renders karaoke token spans and updates active/spoken classes smoothly", () => {
    const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="host"><video></video></div></body></html>`);
    const { document } = dom.window;
    const host = document.getElementById("host");
    const video = document.querySelector("video");
    if (!host || !video) {
      throw new Error("Expected fixture host and video elements");
    }
    Object.defineProperty(video, "currentTime", { value: 10.1, writable: true });

    const overlay = new MandarinSubtitleOverlay();
    overlay.mergeLookaheadCues("ep-1", 0, 60, 60, [
      {
        startSec: 10.0,
        endSec: 11.2,
        text: "你好",
        tokens: [
          { text: "你", startSec: 10.0, endSec: 10.5 },
          { text: "好", startSec: 10.5, endSec: 11.2 }
        ]
      }
    ]);

    overlay.render(
      document,
      video,
      {
        enabled: true,
        mode: "pinyin_hanzi",
        toneColors: true,
        offsetSec: 0,
        liveAsrEnabled: true,
        liveAudioFallbackEnabled: false,
        hoverPauseEnabled: true,
        hoverDictEnabled: false,
        karaokeEnabled: true
      },
      host
    );

    const rubies = host.querySelectorAll<HTMLElement>("ruby.kkx-sub-ruby");
    expect(rubies).toHaveLength(2);
    expect(rubies[0]?.dataset["start"]).toBe("10.000");
    expect(rubies[0]?.classList.contains("kkx-tok-active")).toBe(true);
    expect(rubies[1]?.classList.contains("kkx-tok-active")).toBe(false);

    overlay.updateKaraokeHighlight(10.8, 0, true);
    expect(rubies[0]?.classList.contains("kkx-tok-spoken")).toBe(true);
    expect(rubies[0]?.classList.contains("kkx-tok-active")).toBe(false);
    expect(rubies[1]?.classList.contains("kkx-tok-active")).toBe(true);
  });

  it("pauses video on subtitle box hover, freezes overlay while hovered, and debounces leave", () => {
    vi.useFakeTimers();
    try {
      const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="host"><video></video></div></body></html>`);
      const { document } = dom.window;
      const host = document.getElementById("host");
      const video = document.querySelector("video");
      if (!host || !video) {
        throw new Error("Expected fixture host and video elements");
      }

      let isPaused = false;
      let pauseCalls = 0;
      let playCalls = 0;
      let currentTime = 11.95;
      Object.defineProperty(video, "currentTime", {
        get: () => currentTime,
        set: (v: number) => {
          currentTime = v;
        }
      });
      Object.defineProperty(video, "paused", { get: () => isPaused });
      Object.defineProperty(video, "ended", { get: () => false });
      video.pause = () => {
        pauseCalls += 1;
        isPaused = true;
      };
      video.play = () => {
        playCalls += 1;
        isPaused = false;
        return Promise.resolve();
      };

      const overlay = new MandarinSubtitleOverlay();
      overlay.mergeLookaheadCues("ep-hover", 0, 60, 60, [
        { startSec: 10.0, endSec: 12.0, text: "你好" }
      ]);
      const baseConfig = {
        enabled: true,
        mode: "pinyin_hanzi" as const,
        toneColors: true,
        offsetSec: 0,
        liveAsrEnabled: true,
        liveAudioFallbackEnabled: false,
        hoverPauseEnabled: true,
        hoverDictEnabled: false,
        karaokeEnabled: false
      };
      overlay.render(document, video, baseConfig, host);

      const overlayEl = host.querySelector<HTMLElement>("#kkx-sub-overlay");
      const box = host.querySelector<HTMLElement>(".kkx-sub-box");
      expect(box).not.toBeNull();
      expect(overlayEl?.hidden).toBe(false);

      box?.dispatchEvent(new dom.window.MouseEvent("mouseenter", { bubbles: false }));
      expect(pauseCalls).toBe(1);
      expect(overlay.isPausedByHover()).toBe(true);

      currentTime = 18.0;
      overlay.render(document, video, baseConfig, host);
      expect(overlayEl?.hidden).toBe(false);

      box?.dispatchEvent(new dom.window.MouseEvent("mouseleave", { bubbles: false }));
      expect(playCalls).toBe(0);
      vi.advanceTimersByTime(260);
      expect(playCalls).toBe(1);
      expect(overlay.isPausedByHover()).toBe(false);

      isPaused = true;
      currentTime = 10.5;
      overlay.render(document, video, baseConfig, host);
      box?.dispatchEvent(new dom.window.MouseEvent("mouseenter", { bubbles: false }));
      expect(pauseCalls).toBe(1);
      expect(overlay.isPausedByHover()).toBe(false);
      box?.dispatchEvent(new dom.window.MouseEvent("mouseleave", { bubbles: false }));
      vi.advanceTimersByTime(260);
      expect(playCalls).toBe(1);

      overlay.clearLookahead();
      overlay.setLiveCaption("测试现场音频", true, 50, 10.5);
      overlay.render(document, video, baseConfig, host);
      expect(overlayEl?.hidden).toBe(true);
      overlay.render(document, video, { ...baseConfig, liveAudioFallbackEnabled: true }, host);
      expect(overlayEl?.hidden).toBe(false);
      expect(host.querySelector(".kkx-sub-header-row")).toBeNull();
      expect(host.querySelector(".kkx-sub-badge")).toBeNull();

      overlay.renderHealth(document, host, true, {
        tone: "ok",
        label: "0ms Lookahead • +84s • 110 cues"
      });
      const pill = host.querySelector<HTMLElement>("#kkx-health-pill");
      expect(pill).not.toBeNull();
      expect(pill?.hidden).toBe(false);
      expect(pill?.dataset["tone"]).toBe("ok");
      expect(pill?.textContent).toContain("0ms Lookahead");

      overlay.renderHealth(document, host, false, { tone: "offline", label: "Offline" });
      expect(pill?.hidden).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });

  it("renders domZhCaption with activeSource dom_caption and respects source priority", () => {
    const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="host"><video></video></div></body></html>`);
    const { document } = dom.window;
    const host = document.getElementById("host");
    const video = document.querySelector("video");
    if (!host || !video) {
      throw new Error("Expected fixture host and video elements");
    }
    Object.defineProperty(video, "currentTime", { value: 25.0, writable: true });

    const overlay = new MandarinSubtitleOverlay();
    overlay.mergeLookaheadCues("ep-dom", 0, 60, 60, [
      { startSec: 20.0, endSec: 30.0, text: "来自预转录" }
    ]);

    const baseConfig = {
      enabled: true,
      mode: "pinyin_hanzi" as const,
      toneColors: true,
      offsetSec: 0,
      liveAsrEnabled: true,
      liveAudioFallbackEnabled: false,
      hoverPauseEnabled: false,
      hoverDictEnabled: false,
      karaokeEnabled: false
    };

    overlay.render(document, video, { ...baseConfig, domZhCaption: "你好世界" }, host);
    const status = overlay.getStatus(video, true, false);
    expect(status.activeSource).toBe("dom_caption");

    const overlayEl = host.querySelector<HTMLElement>("#kkx-sub-overlay");
    expect(overlayEl?.hidden).toBe(false);
    const rubies = host.querySelectorAll<HTMLElement>("ruby.kkx-sub-ruby");
    expect(rubies).toHaveLength(4);
    expect(rubies[0]?.dataset["hanzi"]).toBe("你");

    overlay.render(document, video, { ...baseConfig, domZhCaption: null }, host);
    expect(overlay.getStatus(video, true, false).activeSource).toBe("lookahead");

    overlay.loadSubtitleFile("manual.srt", "1\n00:00:20,000 --> 00:00:30,000\n手动字幕\n");
    overlay.render(document, video, { ...baseConfig, domZhCaption: "你好世界" }, host);
    expect(overlay.getStatus(video, true, false).activeSource).toBe("custom_srt");
  });

  it("ignores untrusted synthetic DOM click events on the clip bookmark button", () => {
    const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="host"><video></video></div></body></html>`);
    const { document } = dom.window;
    const host = document.getElementById("host");
    const video = document.querySelector("video");
    if (!host || !video) {
      throw new Error("Expected fixture host and video elements");
    }
    Object.defineProperty(video, "currentTime", { value: 5.0, writable: true });

    const onClipRequested = vi.fn();
    const overlay = new MandarinSubtitleOverlay();
    overlay.setCallbacks({ onClipRequested });
    overlay.loadSubtitleFile("clip.srt", "1\n00:00:01,000 --> 00:00:10,000\n你好世界\n");
    overlay.render(
      document,
      video,
      {
        enabled: true,
        mode: "pinyin_hanzi",
        toneColors: true,
        offsetSec: 0,
        liveAsrEnabled: false,
        liveSpeakerAudioEnabled: false,
        tabAudioEnabled: false,
        hoverPauseEnabled: false,
        hoverDictEnabled: false,
        karaokeEnabled: false
      },
      host
    );

    const clipBtn = host.querySelector<HTMLButtonElement>(".kkx-clip-btn");
    expect(clipBtn).not.toBeNull();
    clipBtn?.dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true }));
    expect(onClipRequested).not.toHaveBeenCalled();
  });
});
