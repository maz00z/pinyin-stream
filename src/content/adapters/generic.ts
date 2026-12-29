import { extractEpisodeNumberFromUrl } from "../../core/episodes";
import { resolveLanguageAnnotator } from "../../core/languages";
import type { TargetLanguage } from "../../core/schemas";
import {
  ensureRelativePosition,
  extractEpisodeFromText,
  hostnameMatches,
  isDomElementVisible,
  isHttpUrl,
  queryAllDeep,
  readFirstNonEmptyText,
  readVisibleElementText,
  resolveOutermostShadowHost
} from "./helpers";
import type { EpisodeInfo, SiteAdapter } from "./types";

const CUSTOM_PLAYER_CAPTION_SELECTORS = [
  ".vjs-text-track-display",
  ".jw-captions",
  ".plyr__captions",
  ".art-subtitle",
  ".shaka-text-container",
  ".dplayer-subtitle"
] as const;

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

    const videos = queryAllDeep<HTMLVideoElement>(doc, "video");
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
    const shadowHost = resolveOutermostShadowHost(video);
    const lightAnchor: Node = shadowHost ?? video;

    const hostSelectors = [
      "#movie_player",
      ".bpx-player-video-area",
      ".bilibili-player-video-wrap",
      ".videoplayer"
    ];

    for (const selector of hostSelectors) {
      const candidate = doc.querySelector<HTMLElement>(selector);
      if (candidate && candidate.contains(lightAnchor)) {
        return ensureRelativePosition(doc, candidate);
      }
    }

    if (shadowHost !== null) {
      const wrapper = shadowHost.parentElement;
      if (wrapper && wrapper !== doc.documentElement) {
        return ensureRelativePosition(doc, wrapper);
      }
      if (video.parentElement) {
        return ensureRelativePosition(doc, video.parentElement);
      }
      return ensureRelativePosition(doc, shadowHost);
    }

    const parent = video.parentElement;
    if (!parent) {
      return null;
    }
    return ensureRelativePosition(doc, parent);
  }

  public readDomCaption(doc: Document, targetLanguage: TargetLanguage = "zh"): string | null {
    const annotator = resolveLanguageAnnotator(targetLanguage);
    for (const selector of CUSTOM_PLAYER_CAPTION_SELECTORS) {
      const containers = queryAllDeep<HTMLElement>(doc, selector);
      if (containers.length === 0) {
        continue;
      }
      const chunks: string[] = [];
      for (const container of containers) {
        if (!isDomElementVisible(doc, container)) {
          continue;
        }
        const text = readVisibleElementText(doc, container);
        if (text.length > 0) {
          chunks.push(text);
        }
      }
      const joined = chunks.join("\n").trim();
      if (joined.length > 0 && annotator.containsTargetScript(joined)) {
        return joined;
      }
    }
    return null;
  }

  public setNativeCaptionsHidden(doc: Document, hidden: boolean): void {
    doc.documentElement.classList.toggle("kkx-hide-custom-captions", hidden);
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

  public resolveLookaheadUrl(
    _doc: Document,
    video: HTMLVideoElement,
    url: URL
  ): string | null {
    const src = video.currentSrc || video.src;
    if (isHttpUrl(src)) {
      return src;
    }
    if (!src.startsWith("blob:")) {
      return null;
    }
    if (
      hostnameMatches(url.hostname, "bilibili.com") ||
      hostnameMatches(url.hostname, "bilibili.tv") ||
      hostnameMatches(url.hostname, "vimeo.com") ||
      hostnameMatches(url.hostname, "nicovideo.jp") ||
      hostnameMatches(url.hostname, "dailymotion.com") ||
      hostnameMatches(url.hostname, "tiktok.com") ||
      (hostnameMatches(url.hostname, "twitch.tv") && url.pathname.startsWith("/videos/"))
    ) {
      return url.href;
    }
    return null;
  }
}
