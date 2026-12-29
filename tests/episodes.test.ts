import { describe, expect, it } from "vitest";
import {
  buildEpisodeKey,
  extractEpisodeNumberFromUrl,
  parseEpisodeNumber,
  resolveNextEpisode,
  type EpisodeCandidate
} from "../src/core/episodes";

describe("episode parsing and resolution", () => {
  it("parses integer, decimal, and prefixed episode labels", () => {
    expect(parseEpisodeNumber(" 12 ")).toBe(12);
    expect(parseEpisodeNumber("EP 3.5")).toBe(3.5);
    expect(parseEpisodeNumber("Episode 7")).toBe(7);
    expect(parseEpisodeNumber("Trailer")).toBeNull();
  });

  it("resolves next episode in Kisskh descending button list", () => {
    const descending: EpisodeCandidate[] = [
      { index: 0, label: "16", isActive: false, disabled: false },
      { index: 1, label: "15", isActive: false, disabled: false },
      { index: 2, label: "14", isActive: true, disabled: false },
      { index: 3, label: "13", isActive: false, disabled: false }
    ];

    const resolved = resolveNextEpisode(descending, null);
    expect(resolved.currentNumber).toBe(14);
    expect(resolved.nextCandidate?.episodeNumber).toBe(15);
    expect(resolved.nextCandidate?.index).toBe(1);
    expect(resolved.totalNumeric).toBe(4);
  });

  it("returns null nextCandidate on the final episode", () => {
    const list: EpisodeCandidate[] = [
      { index: 0, label: "16", isActive: true, disabled: false },
      { index: 1, label: "15", isActive: false, disabled: false }
    ];
    const resolved = resolveNextEpisode(list, null);
    expect(resolved.currentNumber).toBe(16);
    expect(resolved.nextCandidate).toBeNull();
  });

  it("falls back to URL episode number when no active button is marked", () => {
    const ep = extractEpisodeNumberFromUrl(
      "https://kisskh.co/Drama/One-More-Happy-Ending/Episode-3?id=8598&ep=147463"
    );
    expect(ep).toBe(3);

    const list: EpisodeCandidate[] = [
      { index: 0, label: "4", isActive: false, disabled: false },
      { index: 1, label: "3", isActive: false, disabled: false },
      { index: 2, label: "2", isActive: false, disabled: false }
    ];
    const resolved = resolveNextEpisode(list, ep);
    expect(resolved.currentNumber).toBe(3);
    expect(resolved.nextCandidate?.episodeNumber).toBe(4);
  });

  it("normalizes origin-scoped episode keys cleanly and prevents cross-origin collisions", () => {
    expect(
      buildEpisodeKey("https://kisskh.co/Drama/Show-Name/Episode-2?id=8598&ep=147462&foo=bar")
    ).toBe("https://kisskh.co/drama/show-name/episode-2|id=8598|ep=147462");
    expect(buildEpisodeKey("https://www.youtube.com/watch?v=abc123&t=45")).toBe(
      "https://www.youtube.com/watch|id=|ep=|v=abc123"
    );

    const hostA = buildEpisodeKey("https://site-a.example/watch?v=same123&ep=1");
    const hostB = buildEpisodeKey("https://site-b.example/watch?v=same123&ep=1");
    expect(hostA).not.toBe(hostB);

    const httpKey = buildEpisodeKey("http://localhost:8080/watch?v=same123");
    const httpsKey = buildEpisodeKey("https://localhost:8080/watch?v=same123");
    const otherPortKey = buildEpisodeKey("http://localhost:8081/watch?v=same123");
    expect(httpKey).not.toBe(httpsKey);
    expect(httpKey).not.toBe(otherPortKey);

    expect(buildEpisodeKey("HTTPS://Example.COM:443/Watch/?v=abc")).toBe(
      "https://example.com/watch|id=|ep=|v=abc"
    );
  });
});
