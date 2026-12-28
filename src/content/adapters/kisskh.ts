import { extractDramaMeta } from "../../core/caption-pipeline";
import { extractEpisodeNumberFromUrl, resolveNextEpisode } from "../../core/episodes";
import {
  applyTheaterClasses,
  collectEpisodeButtons,
  ensureTheaterHeaderButton,
  extractDramaCardTitle,
  extractEpisodeNumberFromHeader,
  findDramaLayout,
  findPrimaryVideo
} from "../dom";
import type { EpisodeInfo, LayoutApplyResult, SiteAdapter } from "./types";

const KISSKH_DOMAINS = ["kisskh.co", "kisskh.do", "kisskh.ovh", "kisskh.la", "kisskh.me"] as const;

export function isKisskhHostname(hostname: string): boolean {
  const lower = hostname.toLowerCase();
  return KISSKH_DOMAINS.some((domain) => lower === domain || lower.endsWith(`.${domain}`));
}

export class KisskhSiteAdapter implements SiteAdapter {
  public readonly id = "kisskh";
  public readonly supportsTheater = true;
  public readonly supportsAutoplayNext = true;

  public matches(url: URL): boolean {
    return isKisskhHostname(url.hostname);
  }

  public findVideo(doc: Document): HTMLVideoElement | null {
    return findPrimaryVideo(doc);
  }

  public findOverlayHost(doc: Document, video: HTMLVideoElement): HTMLElement | null {
    return (
      doc.querySelector<HTMLElement>("app-drama mat-video .videoplayer") ??
      video.parentElement
    );
  }

  public extractTitle(doc: Document, url: URL): string {
    const meta = extractDramaMeta(extractDramaCardTitle(doc), url.href, null);
    return meta.dramaTitle;
  }

  public extractEpisodeInfo(doc: Document, url: URL): EpisodeInfo {
    const entries = collectEpisodeButtons(doc);
    const fallbackEp =
      extractEpisodeNumberFromUrl(url.href) ?? extractEpisodeNumberFromHeader(doc);
    const resolved = resolveNextEpisode(
      entries.map((entry) => entry.candidate),
      fallbackEp
    );
    return {
      current: resolved.currentNumber,
      next: resolved.nextCandidate?.episodeNumber ?? null,
      total: resolved.totalNumeric
    };
  }

  public applyLayout(
    doc: Document,
    theaterEnabled: boolean,
    hideSidebar: boolean,
    onToggleTheater: () => void
  ): LayoutApplyResult {
    const theaterApplied = applyTheaterClasses(doc, theaterEnabled, hideSidebar);
    ensureTheaterHeaderButton(doc, theaterEnabled, onToggleTheater);
    const layout = findDramaLayout(doc);
    return {
      theaterApplied,
      sidebarFound: layout !== null && layout.sidebarCol !== null
    };
  }

  public clickNextEpisode(doc: Document, url: URL): boolean {
    const entries = collectEpisodeButtons(doc);
    const fallbackEp =
      extractEpisodeNumberFromUrl(url.href) ?? extractEpisodeNumberFromHeader(doc);
    const resolved = resolveNextEpisode(
      entries.map((entry) => entry.candidate),
      fallbackEp
    );
    if (!resolved.nextCandidate) {
      return false;
    }
    const target = entries[resolved.nextCandidate.index];
    if (!target) {
      return false;
    }
    target.button.click();
    return true;
  }
}
