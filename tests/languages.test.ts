import fc from "fast-check";
import { JSDOM } from "jsdom";
import { describe, expect, it } from "vitest";
import { MandarinSubtitleOverlay } from "../src/content/subtitles";
import {
  downsampleFloat32ToInt16Pcm,
  encodeInt16PcmToBase64,
  TabAudioStreamer,
  TARGET_PCM_SAMPLE_RATE
} from "../src/content/tab-audio";
import {
  CantoneseAnnotator,
  JapaneseAnnotator,
  KoreanAnnotator,
  MandarinAnnotator,
  resolveLanguageAnnotator,
  romanizeKorean,
  romanizeKoreanSyllable,
  TARGET_LANGUAGES
} from "../src/core/languages";
import {
  BackgroundRequestSchema,
  DEFAULT_SETTINGS,
  TargetLanguageSchema,
  UserSettingsSchema
} from "../src/core/schemas";
import {
  annotateMandarin,
  containsChinese,
  formatAnnotatedPinyin
} from "../src/core/subtitles";

describe("Pluggable LanguageAnnotator architecture", () => {
  it("exposes all four target languages and resolves annotators by code", () => {
    expect(TARGET_LANGUAGES.map((info) => info.code)).toEqual(["zh", "ja", "ko", "yue"]);
    expect(resolveLanguageAnnotator("zh")).toBeInstanceOf(MandarinAnnotator);
    expect(resolveLanguageAnnotator("ja")).toBeInstanceOf(JapaneseAnnotator);
    expect(resolveLanguageAnnotator("ko")).toBeInstanceOf(KoreanAnnotator);
    expect(resolveLanguageAnnotator("yue")).toBeInstanceOf(CantoneseAnnotator);
  });

  it("preserves identical Mandarin behavior in MandarinAnnotator", () => {
    const zh = resolveLanguageAnnotator("zh");
    expect(zh.info.supportsToneColors).toBe(true);
    expect(zh.info.supportsPinyinMode).toBe(true);
    expect(zh.info.supportsOfflineDict).toBe(true);

    const sample = "今天没时间喝手冲咖啡。";
    expect(zh.containsTargetScript(sample)).toBe(containsChinese(sample));
    expect(zh.containsTargetScript("hello world")).toBe(false);
    expect(zh.annotate(sample)).toEqual(annotateMandarin(sample));
    expect(zh.formatReading(sample)).toBe(formatAnnotatedPinyin(sample));
  });

  it("detects and tokenizes Japanese Hiragana, Katakana, and Kanji cleanly", () => {
    const ja = resolveLanguageAnnotator("ja");
    expect(ja.info.code).toBe("ja");
    expect(ja.info.label).toBe("Japanese (ja) — Furigana + JMdict");
    expect(ja.info.supportsToneColors).toBe(false);
    expect(ja.info.supportsPinyinMode).toBe(true);
    expect(ja.info.supportsOfflineDict).toBe(true);

    expect(ja.containsTargetScript("こんにちは")).toBe(true);
    expect(ja.containsTargetScript("コーヒー")).toBe(true);
    expect(ja.containsTargetScript("東京")).toBe(true);
    expect(ja.containsTargetScript("안녕하세요")).toBe(false);
    expect(ja.containsTargetScript("Hello 123")).toBe(false);

    const text = "今日は、コーヒー！";
    const tokens = ja.annotate(text);
    expect(tokens.map((t) => t.origin).join("")).toBe(text);
    const targetTokens = tokens.filter((t) => t.isZh);
    expect(targetTokens.map((t) => t.origin)).toEqual(["今", "日", "は", "コ", "ー", "ヒ", "ー"]);
    const punctTokens = tokens.filter((t) => !t.isZh);
    expect(punctTokens.map((t) => t.origin)).toEqual(["、", "！"]);
    expect(ja.formatReading(text)).toBe("");
    expect(ja.annotate("   ")).toEqual([]);
  });

  it("detects, tokenizes, and romanizes Korean Hangul words with Revised Romanization", () => {
    const ko = resolveLanguageAnnotator("ko");
    expect(ko.info.code).toBe("ko");
    expect(ko.info.label).toBe("Korean (ko) — Romanization + KengDic");
    expect(ko.info.supportsToneColors).toBe(false);
    expect(ko.info.supportsPinyinMode).toBe(true);
    expect(ko.info.supportsOfflineDict).toBe(true);

    expect(ko.containsTargetScript("안녕하세요")).toBe(true);
    expect(ko.containsTargetScript("ㅋㅋㅋ")).toBe(true);
    expect(ko.containsTargetScript("こんにちは")).toBe(false);
    expect(ko.containsTargetScript("Hello")).toBe(false);

    const text = "안녕, 세상!";
    const tokens = ko.annotate(text);
    expect(tokens.map((t) => t.origin).join("")).toBe(text);
    expect(tokens.filter((t) => t.isZh).map((t) => ({ origin: t.origin, pinyin: t.pinyin }))).toEqual([
      { origin: "안녕", pinyin: "annyeong" },
      { origin: "세상", pinyin: "sesang" }
    ]);
    expect(tokens.filter((t) => !t.isZh).map((t) => t.origin)).toEqual([", ", "!"]);
    expect(ko.formatReading(text)).toBe("annyeong, sesang!");
  });

  it("romanizes Korean phrases accurately including intervocalic liaison", () => {
    expect(romanizeKorean("안녕하세요")).toBe("annyeonghaseyo");
    expect(romanizeKorean("한국어")).toBe("hangugeo");
    expect(romanizeKorean("사랑해요")).toBe("saranghaeyo");
    expect(romanizeKorean("먹었어요")).toBe("meogeosseoyo");
    expect(romanizeKorean("친구")).toBe("chingu");
    expect(romanizeKoreanSyllable("한")).toBe("han");
    expect(romanizeKoreanSyllable("국")).toBe("guk");
    expect(romanizeKoreanSyllable("!")).toBe("!");
    expect(romanizeKorean("")).toBe("");
  });

  it("applies Revised Romanization liquid assimilation across adjacent Hangul syllables", () => {
    expect(romanizeKorean("몰랐어요")).toBe("mollasseoyo");
    expect(romanizeKorean("빨라요")).toBe("ppallayo");
    expect(romanizeKorean("신라")).toBe("silla");
    expect(romanizeKorean("설날")).toBe("seollal");
  });

  it("applies Revised Romanization nasalization, palatalization, aspiration, and NFC normalization", () => {
    expect(romanizeKorean("국물")).toBe("gungmul");
    expect(romanizeKorean("학년")).toBe("hangnyeon");
    expect(romanizeKorean("국민")).toBe("gungmin");
    expect(romanizeKorean("밥물")).toBe("bammul");
    expect(romanizeKorean("있는")).toBe("inneun");
    expect(romanizeKorean("합니다")).toBe("hamnida");

    expect(romanizeKorean("같이")).toBe("gachi");
    expect(romanizeKorean("굳이")).toBe("guji");

    expect(romanizeKorean("좋다")).toBe("jota");
    expect(romanizeKorean("축하")).toBe("chuka");
    expect(romanizeKorean("많다")).toBe("manta");
    expect(romanizeKorean("싫다")).toBe("silta");
    expect(romanizeKorean("입학")).toBe("ipak");

    expect(romanizeKorean("한국어".normalize("NFD"))).toBe("hangugeo");
    expect(romanizeKorean("국물".normalize("NFD"))).toBe("gungmul");
    expect(romanizeKorean("같이".normalize("NFD"))).toBe("gachi");
    expect(romanizeKorean("좋다".normalize("NFD"))).toBe("jota");
    expect(romanizeKoreanSyllable("한".normalize("NFD"))).toBe("han");
  });

  it("produces clean ASCII romanization invariant under NFC/NFD for arbitrary Hangul syllable strings", () => {
    const hangulCharArb = fc
      .integer({ min: 0xac00, max: 0xd7a3 })
      .map((cp) => String.fromCodePoint(cp));
    const hangulStringArb = fc
      .array(hangulCharArb, { minLength: 1, maxLength: 32 })
      .map((chars) => chars.join(""));

    fc.assert(
      fc.property(hangulStringArb, (hangul) => {
        const romanized = romanizeKorean(hangul);
        expect(romanized.length).toBeGreaterThan(0);
        expect(/^[a-z]+$/.test(romanized)).toBe(true);
        expect(romanizeKorean(hangul.normalize("NFD"))).toBe(romanized);
      }),
      { numRuns: 200 }
    );
  });

  it("detects and tokenizes Cantonese Hanzi cleanly", () => {
    const yue = resolveLanguageAnnotator("yue");
    expect(yue.info.code).toBe("yue");
    expect(yue.info.supportsToneColors).toBe(false);
    expect(yue.info.supportsPinyinMode).toBe(false);
    expect(yue.info.supportsOfflineDict).toBe(false);

    expect(yue.containsTargetScript("你食咗飯未呀")).toBe(true);
    expect(yue.containsTargetScript("hello")).toBe(false);

    const text = "你食咗飯未？";
    const tokens = yue.annotate(text);
    expect(tokens.map((t) => t.origin).join("")).toBe(text);
    expect(tokens.filter((t) => t.isZh)).toHaveLength(5);
    expect(yue.formatReading(text)).toBe("");
  });
});

describe("TargetLanguageSchema and tab audio request schemas", () => {
  it("defaults targetLanguage to zh in UserSettingsSchema and validates all enum codes", () => {
    expect(DEFAULT_SETTINGS.targetLanguage).toBe("zh");
    expect(UserSettingsSchema.parse({}).targetLanguage).toBe("zh");
    expect(UserSettingsSchema.parse({ targetLanguage: "ja" }).targetLanguage).toBe("ja");
    expect(TargetLanguageSchema.safeParse("ko").success).toBe(true);
    expect(TargetLanguageSchema.safeParse("yue").success).toBe(true);
    expect(TargetLanguageSchema.safeParse("fr").success).toBe(false);
  });

  it("validates sync_playback language default and tab_audio_control / tab_audio_pcm", () => {
    const syncDefault = BackgroundRequestSchema.parse({
      type: "sync_playback",
      episodeKey: "/watch?v=abc",
      videoUrl: "https://example.com/v.mp4",
      currentTime: 10,
      duration: 120,
      pageOrigin: "https://example.com"
    });
    expect(syncDefault.type).toBe("sync_playback");
    if (syncDefault.type === "sync_playback") {
      expect(syncDefault.language).toBe("zh");
    }

    const ctrl = BackgroundRequestSchema.parse({
      type: "tab_audio_control",
      active: true,
      language: "ja"
    });
    expect(ctrl).toEqual({ type: "tab_audio_control", active: true, language: "ja" });

    const ctrlDefault = BackgroundRequestSchema.parse({
      type: "tab_audio_control",
      active: false
    });
    expect(ctrlDefault).toEqual({ type: "tab_audio_control", active: false, language: "zh" });

    const pcm = BackgroundRequestSchema.parse({
      type: "tab_audio_pcm",
      pcmBase64: "AAAA"
    });
    expect(pcm).toEqual({ type: "tab_audio_pcm", pcmBase64: "AAAA" });

    expect(
      BackgroundRequestSchema.safeParse({ type: "tab_audio_pcm", pcmBase64: "" }).success
    ).toBe(false);
  });
});

describe("MandarinSubtitleOverlay multi-language rendering and Karaoke spotlight", () => {
  it("renders Japanese Furigana <ruby><rt> when cached in dictClient with Karaoke spotlight and popover", () => {
    const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="host"><video></video></div></body></html>`);
    const { document } = dom.window;
    const host = document.getElementById("host");
    const video = document.querySelector("video");
    if (!host || !video) {
      throw new Error("Expected fixture elements");
    }
    Object.defineProperty(video, "currentTime", { value: 5.1, writable: true });

    const overlay = new MandarinSubtitleOverlay();
    overlay.dictClient.setCached(
      "今日は元気！",
      {
        text: "今日は元気！",
        available: true,
        segments: [
          {
            word: "今日",
            traditional: null,
            pinyin: "",
            reading: "きょう",
            romanization: "kyou",
            lemma: "今日",
            definitions: ["today", "this day"],
            hsk: null,
            levelLabel: "JLPT N5",
            startIdx: 0,
            endIdx: 2
          },
          {
            word: "は",
            traditional: null,
            pinyin: "",
            reading: "",
            romanization: "wa",
            lemma: "は",
            definitions: ["topic marker"],
            hsk: null,
            levelLabel: null,
            startIdx: 2,
            endIdx: 3
          },
          {
            word: "元気",
            traditional: null,
            pinyin: "",
            reading: "げんき",
            romanization: "genki",
            lemma: "元気",
            definitions: ["lively", "healthy"],
            hsk: null,
            levelLabel: "JLPT N5",
            startIdx: 3,
            endIdx: 5
          }
        ]
      },
      "ja"
    );

    overlay.mergeLookaheadCues("ep-ja", 0, 30, 30, [
      {
        startSec: 5.0,
        endSec: 6.2,
        text: "今日は元気！",
        tokens: [
          { text: "今日", startSec: 5.0, endSec: 5.4 },
          { text: "は", startSec: 5.4, endSec: 5.6 },
          { text: "元気", startSec: 5.6, endSec: 6.2 }
        ]
      }
    ]);

    overlay.render(
      document,
      video,
      {
        enabled: true,
        targetLanguage: "ja",
        mode: "pinyin_hanzi",
        toneColors: true,
        offsetSec: 0,
        liveAsrEnabled: true,
        liveAudioFallbackEnabled: false,
        hoverPauseEnabled: true,
        hoverDictEnabled: true,
        karaokeEnabled: true
      },
      host
    );

    const overlayEl = host.querySelector<HTMLElement>("#kkx-sub-overlay");
    expect(overlayEl?.hidden).toBe(false);
    expect(overlayEl?.dataset["lang"]).toBe("ja");
    expect(overlayEl?.dataset["toneColors"]).toBe("false");
    expect(overlayEl?.dataset["mode"]).toBe("pinyin_hanzi");

    const rubies = host.querySelectorAll<HTMLElement>("ruby.kkx-sub-ruby.kkx-zh-tok.kkx-ja-tok");
    expect(rubies).toHaveLength(2);
    expect(rubies[0]?.firstChild?.textContent).toBe("今日");
    expect(rubies[0]?.querySelector("rt.kkx-sub-rt")?.textContent).toBe("きょう");
    expect(rubies[1]?.firstChild?.textContent).toBe("元気");
    expect(rubies[1]?.querySelector("rt.kkx-sub-rt")?.textContent).toBe("げんき");

    const kanaSpans = host.querySelectorAll<HTMLElement>("span.kkx-sub-hz-only.kkx-zh-tok.kkx-ja-tok");
    expect(kanaSpans).toHaveLength(1);
    expect(kanaSpans[0]?.textContent).toBe("は");

    expect(rubies[0]?.classList.contains("kkx-tok-active")).toBe(true);
    expect(rubies[1]?.classList.contains("kkx-tok-active")).toBe(false);

    overlay.updateKaraokeHighlight(5.95, 0, true);
    expect(rubies[0]?.classList.contains("kkx-tok-spoken")).toBe(true);
    expect(kanaSpans[0]?.classList.contains("kkx-tok-spoken")).toBe(true);
    expect(rubies[1]?.classList.contains("kkx-tok-active")).toBe(true);

    const clip = overlay.getActiveClipContext(video);
    expect(clip).toEqual({
      zhText: "今日は元気！",
      pinyin: "きょう は げんき",
      enText: "",
      startSec: 5.0,
      endSec: 6.2
    });

    rubies[0]?.dispatchEvent(new dom.window.MouseEvent("mouseover", { bubbles: true }));
    const popover = host.querySelector<HTMLElement>(".kkx-dict-popover");
    expect(popover?.hidden).toBe(false);
    expect(popover?.querySelector(".kkx-dict-pinyin")?.textContent).toBe("きょう");
    expect(popover?.querySelector(".kkx-dict-romaji")?.textContent).toBe("kyou");
    expect(popover?.querySelector(".kkx-hsk-badge")?.textContent).toBe("JLPT N5");

    overlay.render(
      document,
      video,
      {
        enabled: true,
        targetLanguage: "ja",
        mode: "pinyin_only",
        toneColors: true,
        offsetSec: 0,
        liveAsrEnabled: true,
        liveAudioFallbackEnabled: false,
        hoverPauseEnabled: true,
        hoverDictEnabled: true,
        karaokeEnabled: false
      },
      host
    );
    const readingOnly = Array.from(
      host.querySelectorAll<HTMLElement>("span.kkx-sub-py-only.kkx-zh-tok.kkx-ja-tok")
    ).map((el) => el.textContent);
    expect(readingOnly).toEqual(["きょう", "wa", "げんき"]);
  });

  it("renders Korean Hangul + Revised Romanization <ruby><rt>, modes, Karaoke, and KengDic popover", () => {
    const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="host"><video></video></div></body></html>`);
    const { document } = dom.window;
    const host = document.getElementById("host");
    const video = document.querySelector("video");
    if (!host || !video) {
      throw new Error("Expected fixture elements");
    }
    Object.defineProperty(video, "currentTime", { value: 2.1, writable: true });

    const overlay = new MandarinSubtitleOverlay();
    overlay.dictClient.setCached(
      "한국어 먹었어요",
      {
        text: "한국어 먹었어요",
        available: true,
        segments: [
          {
            word: "한국어",
            traditional: null,
            pinyin: "",
            reading: "",
            romanization: "hangugeo",
            lemma: "한국어",
            definitions: ["Korean language"],
            hsk: null,
            levelLabel: "TOPIK 1",
            startIdx: 0,
            endIdx: 3
          },
          {
            word: "먹었어요",
            traditional: null,
            pinyin: "",
            reading: "",
            romanization: "meogeosseoyo",
            lemma: "먹다",
            definitions: ["ate", "to eat"],
            hsk: null,
            levelLabel: "TOPIK 1",
            startIdx: 4,
            endIdx: 8
          }
        ]
      },
      "ko"
    );

    overlay.mergeLookaheadCues("ep-ko", 0, 20, 20, [
      {
        startSec: 2.0,
        endSec: 3.0,
        text: "한국어 먹었어요",
        tokens: [
          { text: "한국어", startSec: 2.0, endSec: 2.4 },
          { text: "먹었어요", startSec: 2.5, endSec: 3.0 }
        ]
      }
    ]);

    overlay.render(
      document,
      video,
      {
        enabled: true,
        targetLanguage: "ko",
        mode: "pinyin_hanzi",
        toneColors: true,
        offsetSec: 0,
        liveAsrEnabled: true,
        liveAudioFallbackEnabled: false,
        hoverPauseEnabled: true,
        hoverDictEnabled: true,
        karaokeEnabled: true
      },
      host
    );

    const overlayEl = host.querySelector<HTMLElement>("#kkx-sub-overlay");
    expect(overlayEl?.dataset["lang"]).toBe("ko");
    expect(overlayEl?.dataset["mode"]).toBe("pinyin_hanzi");

    const rubies = host.querySelectorAll<HTMLElement>("ruby.kkx-sub-ruby.kkx-zh-tok.kkx-ko-tok");
    expect(rubies).toHaveLength(2);
    expect(rubies[0]?.firstChild?.textContent).toBe("한국어");
    expect(rubies[0]?.querySelector("rt.kkx-sub-rt")?.textContent).toBe("hangugeo");
    expect(rubies[1]?.firstChild?.textContent).toBe("먹었어요");
    expect(rubies[1]?.querySelector("rt.kkx-sub-rt")?.textContent).toBe("meogeosseoyo");
    expect(rubies[0]?.classList.contains("kkx-tok-active")).toBe(true);

    overlay.updateKaraokeHighlight(2.8, 0, true);
    expect(rubies[0]?.classList.contains("kkx-tok-spoken")).toBe(true);
    expect(rubies[1]?.classList.contains("kkx-tok-active")).toBe(true);

    rubies[1]?.dispatchEvent(new dom.window.MouseEvent("mouseover", { bubbles: true }));
    const popover = host.querySelector<HTMLElement>(".kkx-dict-popover");
    expect(popover?.hidden).toBe(false);
    expect(popover?.querySelector(".kkx-dict-lemma")?.textContent).toBe("→ 먹다");
    expect(popover?.querySelector(".kkx-dict-pinyin")?.textContent).toBe("meogeosseoyo");
    expect(popover?.querySelector(".kkx-hsk-badge")?.textContent).toBe("TOPIK 1");

    overlay.render(
      document,
      video,
      {
        enabled: true,
        targetLanguage: "ko",
        mode: "pinyin_only",
        toneColors: true,
        offsetSec: 0,
        liveAsrEnabled: true,
        liveAudioFallbackEnabled: false,
        hoverPauseEnabled: true,
        hoverDictEnabled: false,
        karaokeEnabled: false
      },
      host
    );
    const romOnly = Array.from(
      host.querySelectorAll<HTMLElement>("span.kkx-sub-py-only.kkx-zh-tok.kkx-ko-tok")
    ).map((el) => el.textContent);
    expect(romOnly).toEqual(["hangugeo", "meogeosseoyo"]);

    overlay.render(
      document,
      video,
      {
        enabled: true,
        targetLanguage: "ko",
        mode: "hanzi_only",
        toneColors: true,
        offsetSec: 0,
        liveAsrEnabled: true,
        liveAudioFallbackEnabled: false,
        hoverPauseEnabled: true,
        hoverDictEnabled: false,
        karaokeEnabled: false
      },
      host
    );
    const hangulOnly = Array.from(
      host.querySelectorAll<HTMLElement>("span.kkx-sub-hz-only.kkx-zh-tok.kkx-ko-tok")
    ).map((el) => el.textContent);
    expect(hangulOnly).toEqual(["한국어", "먹었어요"]);
  });
});

describe("TabAudioStreamer PCM downsampling and graceful DRM fallback", () => {
  it("downsamples 48kHz Float32 audio cleanly to 16kHz Int16 PCM with clamping", () => {
    const input = new Float32Array(4800);
    input.fill(0.5);
    const pcm = downsampleFloat32ToInt16Pcm(input, 48_000, TARGET_PCM_SAMPLE_RATE);
    expect(pcm.length).toBe(1600);
    expect(pcm[0]).toBe(Math.round(0.5 * 0x7fff));
    expect(pcm[1599]).toBe(Math.round(0.5 * 0x7fff));

    const extremes = new Float32Array([-2.0, -1.0, 0.0, 1.0, 2.5, Number.NaN]);
    const direct = downsampleFloat32ToInt16Pcm(extremes, 16_000, 16_000);
    expect(Array.from(direct)).toEqual([-32768, -32768, 0, 32767, 32767, 0]);

    expect(downsampleFloat32ToInt16Pcm(new Float32Array(0), 48_000).length).toBe(0);
    expect(downsampleFloat32ToInt16Pcm(input, 0).length).toBe(0);
  });

  it("encodes Int16 PCM little-endian bytes to base64 accurately", () => {
    const pcm = new Int16Array([0, 1, -1, 32767, -32768]);
    const b64 = encodeInt16PcmToBase64(pcm);
    const decoded = Buffer.from(b64, "base64");
    expect(decoded.byteLength).toBe(pcm.length * 2);
    for (let i = 0; i < pcm.length; i += 1) {
      expect(decoded.readInt16LE(i * 2)).toBe(pcm[i]);
    }
  });

  it("satisfies output length and range invariants across arbitrary sample rates", () => {
    fc.assert(
      fc.property(
        fc.integer({ min: 8_000, max: 96_000 }),
        fc.array(fc.float({ min: -2, max: 2, noNaN: true }), { minLength: 16, maxLength: 512 }),
        (sampleRate, samples) => {
          const input = Float32Array.from(samples);
          const out = downsampleFloat32ToInt16Pcm(input, sampleRate, TARGET_PCM_SAMPLE_RATE);
          const expectedLen =
            sampleRate === TARGET_PCM_SAMPLE_RATE
              ? input.length
              : Math.floor(input.length / (sampleRate / TARGET_PCM_SAMPLE_RATE));
          expect(out.length).toBe(expectedLen);
          for (let i = 0; i < out.length; i += 1) {
            const val = out[i] ?? 0;
            expect(val).toBeGreaterThanOrEqual(-32768);
            expect(val).toBeLessThanOrEqual(32767);
          }
        }
      ),
      { numRuns: 100 }
    );
  });

  it("fails gracefully on DRM-protected or unsupported video elements without throwing", () => {
    const dom = new JSDOM(`<!DOCTYPE html><html><body><video></video></body></html>`);
    const video = dom.window.document.querySelector("video");
    if (!video) {
      throw new Error("Expected video element");
    }

    const streamer = new TabAudioStreamer();
    const noApiRes = streamer.start(video, { onPcmFrame: () => undefined });
    expect(noApiRes.ok).toBe(false);
    expect(streamer.isActive()).toBe(false);

    Object.defineProperty(video, "mediaKeys", { value: {}, configurable: true });
    const drmRes = streamer.start(video, { onPcmFrame: () => undefined });
    expect(drmRes.ok).toBe(false);
    if (!drmRes.ok) {
      expect(drmRes.reason).toContain("DRM");
    }
    expect(streamer.isActive()).toBe(false);
  });
});
