import type { TargetLanguage } from "../../core/schemas";

export interface EpisodeInfo {
  readonly current: number | null;
  readonly next: number | null;
  readonly total: number;
}

export interface LayoutApplyResult {
  readonly theaterApplied: boolean;
  readonly sidebarFound: boolean;
}

export interface SiteAdapter {
  readonly id: string;
  matches(url: URL): boolean;
  readonly supportsTheater: boolean;
  readonly supportsAutoplayNext: boolean;
  findVideo(doc: Document): HTMLVideoElement | null;
  findOverlayHost(doc: Document, video: HTMLVideoElement): HTMLElement | null;
  extractTitle(doc: Document, url: URL): string;
  extractEpisodeInfo(doc: Document, url: URL): EpisodeInfo;
  applyLayout?(
    doc: Document,
    theaterEnabled: boolean,
    hideSidebar: boolean,
    onToggleTheater: () => void
  ): LayoutApplyResult;
  clickNextEpisode?(doc: Document, url: URL): boolean;
  resolveLookaheadUrl?(doc: Document, video: HTMLVideoElement, url: URL): string | null;
  readDomCaption?(doc: Document, targetLanguage?: TargetLanguage): string | null;
  setNativeCaptionsHidden?(doc: Document, hidden: boolean): void;
}
