import { extractEpisodeNumberFromUrl } from "../../core/episodes";
import { resolveLanguageAnnotator } from "../../core/languages";
import type { TargetLanguage } from "../../core/schemas";
import {
  ensureRelativePosition,
  extractEpisodeFromText,
  hostnameMatches,
  isDomElementVisible,
  readFirstNonEmptyText
} from "./helpers";
import type { EpisodeInfo, SiteAdapter } from "./types";

function extractNetflixEpisodeFromTitleBlock(text: string): number | null {
  const standard = extractEpisodeFromText(text);
  if (standard !== null) {
    return standard;
  }
  const shortMatch = /\bE(\d+(?:\.\d+)?)\b/i.exec(text);
  if (shortMatch?.[1] !== undefined) {
    const num = Number(shortMatch[1]);
    if (Number.isFinite(num) && num > 0) {
      return num;
    }
  }
  return null;
}

export class NetflixSiteAdapter implements SiteAdapter {
  public readonly id = "netflix";
  public readonly supportsTheater = false;
  public readonly supportsAutoplayNext = false;

  public matches(url: URL): boolean {
    return hostnameMatches(url.hostname, "netflix.com");
  }

  public findVideo(doc: Document): HTMLVideoElement | null {
    return (
      doc.querySelector<HTMLVideoElement>(".watch-video video") ??
      doc.querySelector<HTMLVideoElement>("video")
    );
  }

  public findOverlayHost(doc: Document, video: HTMLVideoElement): HTMLElement | null {
    const selectors = [".watch-video--player-view", ".watch-video"];
    for (const selector of selectors) {
      const candidate = doc.querySelector<HTMLElement>(selector);
      if (candidate && candidate.contains(video)) {
        return ensureRelativePosition(doc, candidate);
      }
    }
    for (const selector of selectors) {
      const candidate = doc.querySelector<HTMLElement>(selector);
      if (candidate) {
        return ensureRelativePosition(doc, candidate);
      }
    }
    const parent = video.parentElement;
    return parent ? ensureRelativePosition(doc, parent) : null;
  }

  public extractTitle(doc: Document, _url: URL): string {
    const playerTitle = readFirstNonEmptyText(doc, [
      '[data-uia="video-title"] h4',
      '[data-uia="video-title"]'
    ]);
    if (playerTitle.length > 0) {
      return playerTitle;
    }
    return doc.title.replace(/\s*[-–|]\s*Netflix\s*$/i, "").trim();
  }

  public extractEpisodeInfo(doc: Document, url: URL): EpisodeInfo {
    const titleBlockText =
      doc.querySelector<HTMLElement>('[data-uia="video-title"]')?.textContent?.trim() ?? "";
    const fromTitleBlock =
      titleBlockText.length > 0 ? extractNetflixEpisodeFromTitleBlock(titleBlockText) : null;
    const fromUrl = extractEpisodeNumberFromUrl(url.href);
    return {
      current: fromTitleBlock ?? fromUrl,
      next: null,
      total: 0
    };
  }

  public resolveLookaheadUrl(
    _doc: Document,
    _video: HTMLVideoElement,
    _url: URL
  ): string | null {
    return null;
  }

  public readDomCaption(doc: Document, targetLanguage: TargetLanguage = "zh"): string | null {
    const timedText = doc.querySelector<HTMLElement>(".player-timedtext");
    if (!timedText || !isDomElementVisible(doc, timedText)) {
      return null;
    }

    const containers = Array.from(
      timedText.querySelectorAll<HTMLElement>(".player-timedtext-text-container")
    );
    const lines: string[] = [];

    if (containers.length > 0) {
      for (const container of containers) {
        if (!isDomElementVisible(doc, container)) {
          continue;
        }
        const leafSpans = Array.from(container.querySelectorAll<HTMLElement>("span")).filter(
          (span) => span.querySelector("span") === null && isDomElementVisible(doc, span)
        );
        if (leafSpans.length > 0) {
          const text = leafSpans
            .map((span) => span.textContent?.trim() ?? "")
            .filter((t) => t.length > 0)
            .join("\n");
          if (text.length > 0) {
            lines.push(text);
          }
        } else {
          const text = container.textContent?.trim() ?? "";
          if (text.length > 0) {
            lines.push(text);
          }
        }
      }
    } else {
      const leafSpans = Array.from(timedText.querySelectorAll<HTMLElement>("span")).filter(
        (span) => span.querySelector("span") === null && isDomElementVisible(doc, span)
      );
      for (const span of leafSpans) {
        const text = span.textContent?.trim() ?? "";
        if (text.length > 0) {
          lines.push(text);
        }
      }
    }

    const joined = lines.join("\n").trim();
    return joined.length > 0 && resolveLanguageAnnotator(targetLanguage).containsTargetScript(joined)
      ? joined
      : null;
  }

  public setNativeCaptionsHidden(doc: Document, hidden: boolean): void {
    doc.documentElement.classList.toggle("kkx-hide-netflix-captions", hidden);
  }
}
