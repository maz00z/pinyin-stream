import { extractEpisodeNumberFromUrl } from "../../core/episodes";
import { resolveLanguageAnnotator } from "../../core/languages";
import type { TargetLanguage } from "../../core/schemas";
import {
  ensureRelativePosition,
  extractEpisodeFromText,
  hostnameMatches,
  isDomElementVisible,
  isHttpUrl,
  readFirstNonEmptyText
} from "./helpers";
import type { EpisodeInfo, SiteAdapter } from "./types";

export class YouTubeSiteAdapter implements SiteAdapter {
  public readonly id = "youtube";
  public readonly supportsTheater = false;
  public readonly supportsAutoplayNext = false;

  public matches(url: URL): boolean {
    return (
      hostnameMatches(url.hostname, "youtube.com") ||
      hostnameMatches(url.hostname, "youtu.be")
    );
  }

  public findVideo(doc: Document): HTMLVideoElement | null {
    return (
      doc.querySelector<HTMLVideoElement>("#movie_player video.html5-main-video") ??
      doc.querySelector<HTMLVideoElement>("video")
    );
  }

  public findOverlayHost(doc: Document, video: HTMLVideoElement): HTMLElement | null {
    const player = doc.querySelector<HTMLElement>("#movie_player");
    if (player && player.contains(video)) {
      return ensureRelativePosition(doc, player);
    }
    if (player) {
      return ensureRelativePosition(doc, player);
    }
    const parent = video.parentElement;
    return parent ? ensureRelativePosition(doc, parent) : null;
  }

  public extractTitle(doc: Document, _url: URL): string {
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

  public extractEpisodeInfo(doc: Document, url: URL): EpisodeInfo {
    const fromUrl = extractEpisodeNumberFromUrl(url.href);
    const title = this.extractTitle(doc, url);
    return {
      current: fromUrl ?? extractEpisodeFromText(title),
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
    if (hostnameMatches(url.hostname, "youtu.be")) {
      const shortId = url.pathname.replace(/^\/+/, "").split("/")[0]?.trim() ?? "";
      return shortId.length > 0
        ? `https://www.youtube.com/watch?v=${encodeURIComponent(shortId)}`
        : null;
    }
    if (url.pathname === "/watch" || url.pathname.startsWith("/watch/")) {
      const videoId = url.searchParams.get("v")?.trim() ?? "";
      return videoId.length > 0
        ? `https://www.youtube.com/watch?v=${encodeURIComponent(videoId)}`
        : null;
    }
    const shortsMatch = /^\/shorts\/([^/?#]+)/.exec(url.pathname);
    if (shortsMatch?.[1]) {
      return `https://www.youtube.com/shorts/${encodeURIComponent(shortsMatch[1])}`;
    }
    return null;
  }

  public readDomCaption(doc: Document, targetLanguage: TargetLanguage = "zh"): string | null {
    const player = doc.querySelector<HTMLElement>("#movie_player");
    if (!player) {
      return null;
    }
    const visualLines = Array.from(
      player.querySelectorAll<HTMLElement>(".caption-visual-line")
    );
    let joined = "";
    if (visualLines.length > 0) {
      const lines: string[] = [];
      for (const lineEl of visualLines) {
        if (!isDomElementVisible(doc, lineEl)) {
          continue;
        }
        const segments = Array.from(
          lineEl.querySelectorAll<HTMLElement>(".ytp-caption-segment")
        )
          .filter((seg) => isDomElementVisible(doc, seg))
          .map((seg) => seg.textContent?.trim() ?? "")
          .filter((text) => text.length > 0);
        if (segments.length > 0) {
          lines.push(segments.join(" "));
        }
      }
      joined = lines.join("\n").trim();
    } else {
      const segments = Array.from(
        player.querySelectorAll<HTMLElement>(".ytp-caption-segment")
      )
        .filter((seg) => isDomElementVisible(doc, seg))
        .map((seg) => seg.textContent?.trim() ?? "")
        .filter((text) => text.length > 0);
      joined = segments.join(" ").trim();
    }
    return joined.length > 0 && resolveLanguageAnnotator(targetLanguage).containsTargetScript(joined)
      ? joined
      : null;
  }

  public setNativeCaptionsHidden(doc: Document, hidden: boolean): void {
    doc.documentElement.classList.toggle("kkx-hide-yt-captions", hidden);
  }
}
