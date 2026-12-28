import { extractEpisodeNumberFromUrl } from "../../core/episodes";
import type { EpisodeInfo, SiteAdapter } from "./types";

function hostnameMatches(hostname: string, domain: string): boolean {
  const lower = hostname.toLowerCase();
  return lower === domain || lower.endsWith(`.${domain}`);
}

function readFirstNonEmptyText(doc: Document, selectors: readonly string[]): string {
  for (const selector of selectors) {
    const el = doc.querySelector<HTMLElement>(selector);
    const text = el?.textContent?.trim() ?? "";
    if (text.length > 0) {
      return text;
    }
  }
  return "";
}

function ensureRelativePosition(doc: Document, host: HTMLElement): HTMLElement {
  host.classList.add("kkx-overlay-host");
  const computedPosition = doc.defaultView?.getComputedStyle(host).position ?? "";
  if (
    host.style.position.length === 0 &&
    (computedPosition.length === 0 || computedPosition === "static")
  ) {
    host.style.position = "relative";
  }
  return host;
}

function scoreVideoElement(video: HTMLVideoElement): number {
  let score = 0;
  if (video.currentSrc.length > 0 || video.src.length > 0) {
    score += 100;
  }
  if (video.readyState > 0) {
    score += 50;
  }
  if (!video.paused && !video.ended) {
    score += 80;
  }
  const rect = video.getBoundingClientRect();
  const area = Math.max(0, rect.width) * Math.max(0, rect.height);
  if (area > 0) {
    score += Math.min(1000, Math.round(area / 1000));
  }
  return score;
}

function extractEpisodeFromText(text: string): number | null {
  const patterns = [
    /\b(?:ep|episode)\.?\s*(\d+(?:\.\d+)?)\b/i,
    /\bs\d{1,2}\s*e(\d+(?:\.\d+)?)\b/i,
    /第\s*(\d+)\s*[集话話期]/
  ];
  for (const pattern of patterns) {
    const match = pattern.exec(text);
    if (match?.[1] !== undefined) {
      const num = Number(match[1]);
      if (Number.isFinite(num) && num > 0) {
        return num;
      }
    }
  }
  return null;
}

export class GenericSiteAdapter implements SiteAdapter {
  public readonly id = "generic";
  public readonly supportsTheater = false;
  public readonly supportsAutoplayNext = false;

  public matches(_url: URL): boolean {
    return true;
  }

  public findVideo(doc: Document): HTMLVideoElement | null {
    const preferredSelectors = [
      "#movie_player video.html5-main-video",
      ".bpx-player-video-wrap video",
      ".bilibili-player-video video",
      ".vjs-tech",
      ".videoplayer video"
    ];
    for (const selector of preferredSelectors) {
      const found = doc.querySelector<HTMLVideoElement>(selector);
      if (found) {
        return found;
      }
    }

    const videos = Array.from(doc.querySelectorAll<HTMLVideoElement>("video"));
    if (videos.length === 0) {
      return null;
    }
    if (videos.length === 1) {
      return videos[0] ?? null;
    }

    let best: HTMLVideoElement | null = null;
    let bestScore = -1;
    for (const video of videos) {
      const score = scoreVideoElement(video);
      if (score > bestScore) {
        bestScore = score;
        best = video;
      }
    }
    return best;
  }

  public findOverlayHost(doc: Document, video: HTMLVideoElement): HTMLElement | null {
    const hostSelectors = [
      "#movie_player",
      ".bpx-player-video-area",
      ".bilibili-player-video-wrap",
      ".videoplayer"
    ];

    for (const selector of hostSelectors) {
      const candidate = doc.querySelector<HTMLElement>(selector);
      if (candidate && candidate.contains(video)) {
        return ensureRelativePosition(doc, candidate);
      }
    }

    const parent = video.parentElement;
    if (!parent) {
      return null;
    }
    return ensureRelativePosition(doc, parent);
  }

  public extractTitle(doc: Document, url: URL): string {
    const host = url.hostname;

    if (hostnameMatches(host, "youtube.com")) {
      const ytTitle = readFirstNonEmptyText(doc, [
        "ytd-watch-metadata h1 yt-formatted-string",
        "ytd-watch-metadata h1",
        "#title h1"
      ]);
      if (ytTitle.length > 0) {
        return ytTitle;
      }
      return doc.title.replace(/\s*-\s*YouTube\s*$/i, "").trim();
    }

    if (hostnameMatches(host, "bilibili.com")) {
      const biliTitle = readFirstNonEmptyText(doc, [
        "h1.video-title",
        ".video-title",
        ".media-title"
      ]);
      if (biliTitle.length > 0) {
        return biliTitle;
      }
      return doc.title.replace(/_哔哩哔哩_bilibili\s*$/i, "").trim();
    }

    if (hostnameMatches(host, "viki.com")) {
      const vikiTitle = readFirstNonEmptyText(doc, [
        'h1[data-testid="video-title"]',
        "h1"
      ]);
      if (vikiTitle.length > 0) {
        return vikiTitle;
      }
      return doc.title.replace(/\s*\|\s*Rakuten Viki\s*$/i, "").trim();
    }

    if (hostnameMatches(host, "iq.com") || hostnameMatches(host, "iqiyi.com")) {
      const iqTitle = readFirstNonEmptyText(doc, [
        ".player-title",
        "h1"
      ]);
      if (iqTitle.length > 0) {
        return iqTitle;
      }
      return doc.title.replace(/\s*-\s*iQIYI.*$/i, "").trim();
    }

    const genericHeading = readFirstNonEmptyText(doc, ["h1"]);
    if (genericHeading.length > 0) {
      return genericHeading;
    }

    const ogTitle = doc
      .querySelector<HTMLMetaElement>('meta[property="og:title"]')
      ?.content?.trim();
    if (ogTitle && ogTitle.length > 0) {
      return ogTitle;
    }

    return doc.title.trim();
  }

  public extractEpisodeInfo(doc: Document, url: URL): EpisodeInfo {
    const fromUrl = extractEpisodeNumberFromUrl(url.href);
    const title = this.extractTitle(doc, url);
    const current = fromUrl ?? extractEpisodeFromText(title);
    return {
      current,
      next: null,
      total: 0
    };
  }
}
