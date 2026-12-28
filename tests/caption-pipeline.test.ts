import { describe, expect, it } from "vitest";
import {
  buildSearchQueries,
  cleanDramaTitle,
  extractDramaMeta,
  matchesEpisodeNumber,
  scoreVerifiedCandidate,
  titleMatchesDrama,
  verifyChineseSubtitleContent
} from "../src/core/caption-pipeline";

describe("caption search pipeline core", () => {
  it("extracts clean drama title and season metadata", () => {
    expect(cleanDramaTitle("When I Fly Towards You (2023) | kisskh")).toBe(
      "When I Fly Towards You"
    );
    const meta = extractDramaMeta(
      "When I Fly Towards You",
      "https://kisskh.co/Drama/When-I-Fly-Towards-You/Episode-2?id=7448&ep=123",
      2
    );
    expect(meta).toEqual({
      dramaTitle: "When I Fly Towards You",
      season: 1,
      episode: 2
    });
  });

  it("expands episode search queries across common naming schemes", () => {
    const queries = buildSearchQueries("When I Fly Towards You", 1, 2);
    expect(queries).toContain("When I Fly Towards You E02");
    expect(queries).toContain("When I Fly Towards You S01E02");
    expect(queries).toContain("When I Fly Towards You EP02");
    expect(queries).toContain("When I Fly Towards You");
  });

  it("matches exact episode numbers without false positives", () => {
    expect(matchesEpisodeNumber("When I Fly Towards You E02", 2, 1)).toBe(true);
    expect(matchesEpisodeNumber("When.I.Fly.Towards.You.S01E02.CHINESE.WEBRip", 2, 1)).toBe(true);
    expect(matchesEpisodeNumber("When I Fly Towards You EP2 _ YOUKU", 2, 1)).toBe(true);
    expect(matchesEpisodeNumber("When I Fly Towards You E12", 2, 1)).toBe(false);
    expect(matchesEpisodeNumber("When I Fly Towards You 2023 1080p", 2, 1)).toBe(false);
  });

  it("matches drama titles robustly", () => {
    expect(titleMatchesDrama("When.I.Fly.Towards.You.S01E01.NF", "When I Fly Towards You")).toBe(
      true
    );
    expect(titleMatchesDrama("Hidden Love E01", "When I Fly Towards You")).toBe(false);
  });

  it("rejects mis-tagged English SRTs and accepts verified Chinese SRTs", () => {
    const fakeEnglishSrt = Array.from(
      { length: 15 },
      (_, i) =>
        `${i + 1}\n00:00:${String(i * 2).padStart(2, "0")},000 --> 00:00:${String(i * 2 + 1).padStart(2, "0")},500\nHello world line ${i + 1}`
    ).join("\n\n");

    const englishCheck = verifyChineseSubtitleContent(fakeEnglishSrt);
    expect(englishCheck.valid).toBe(false);
    expect(englishCheck.cjkRatio).toBe(0);

    const realChineseSrt = Array.from(
      { length: 15 },
      (_, i) =>
        `${i + 1}\n00:00:${String(i * 2).padStart(2, "0")},000 --> 00:00:${String(i * 2 + 1).padStart(2, "0")},500\n今天天气很好，我想喝手冲咖啡。`
    ).join("\n\n");

    const zhCheck = verifyChineseSubtitleContent(realChineseSrt);
    expect(zhCheck.valid).toBe(true);
    expect(zhCheck.cuesCount).toBe(15);
    expect(zhCheck.cjkRatio).toBeGreaterThan(0.8);
  });

  it("ranks native Chinese releases higher than translated ones", () => {
    const nativeScore = scoreVerifiedCandidate({
      provider: "opensubtitles",
      label: "When.I.Fly.Towards.You.S01E01.WEB-DL.zh.srt",
      languageTag: "zh-CN",
      isTranslated: false,
      cuesCount: 450,
      cjkRatio: 0.9,
      exactEpisodeMatch: true
    });
    const translatedScore = scoreVerifiedCandidate({
      provider: "subtitlecat",
      label: "When I Fly Towards You E01 (zh-CN)",
      languageTag: "zh-CN",
      isTranslated: true,
      cuesCount: 450,
      cjkRatio: 0.9,
      exactEpisodeMatch: true
    });
    expect(nativeScore).toBeGreaterThan(translatedScore);
  });
});
