import type { EpisodeCandidate } from "../core/episodes";
import type { BufferedRange } from "../core/watchdog";

export interface DramaLayoutElements {
  readonly appDrama: Element;
  readonly row: Element | null;
  readonly playerCol: Element | null;
  readonly sidebarCol: Element | null;
}

export interface EpisodeButtonEntry {
  readonly button: HTMLButtonElement;
  readonly candidate: EpisodeCandidate;
}

const THEATER_BTN_ATTR = "data-kkx-theater-btn";

export function findDramaLayout(doc: Document): DramaLayoutElements | null {
  const appDrama = doc.querySelector<HTMLElement>("app-drama");
  if (!appDrama) {
    return null;
  }

  const videoHost = appDrama.querySelector<HTMLElement>("mat-video") ?? appDrama.querySelector<HTMLElement>("video");
  const row =
    appDrama.querySelector<HTMLElement>(":scope > .row") ??
    videoHost?.closest<HTMLElement>(".row") ??
    null;

  let playerCol: Element | null = null;
  let sidebarCol: Element | null = null;

  if (row) {
    for (const child of Array.from(row.children)) {
      if (child.querySelector("mat-video, video")) {
        playerCol = child;
      } else if (child.querySelector("mat-card, mat-card-footer")) {
        sidebarCol = child;
      }
    }
  }

  if (!playerCol && videoHost) {
    playerCol = videoHost.parentElement;
  }

  return { appDrama, row, playerCol, sidebarCol };
}

export function tagDramaLayout(doc: Document): DramaLayoutElements | null {
  const layout = findDramaLayout(doc);
  if (!layout) {
    return null;
  }

  layout.row?.classList.add("kkx-drama-row");
  layout.playerCol?.classList.add("kkx-player-col");
  layout.sidebarCol?.classList.add("kkx-sidebar-col");

  return layout;
}

export function applyTheaterClasses(
  doc: Document,
  theaterEnabled: boolean,
  hideSidebar: boolean
): boolean {
  const layout = tagDramaLayout(doc);
  const root = doc.documentElement;
  const active = theaterEnabled && layout !== null;
  root.classList.toggle("kkx-theater", active);
  root.classList.toggle("kkx-hide-sidebar", active && hideSidebar);

  const btn = doc.querySelector<HTMLButtonElement>(`button[${THEATER_BTN_ATTR}="true"]`);
  if (btn) {
    btn.dataset["active"] = String(active);
    btn.title = active ? "Exit Theater Mode (T)" : "Theater Mode (T)";
    btn.setAttribute("aria-pressed", String(active));
  }

  return active;
}

export function ensureTheaterHeaderButton(
  doc: Document,
  theaterEnabled: boolean,
  onToggle: () => void
): boolean {
  const matVideo = doc.querySelector<HTMLElement>("app-drama mat-video");
  if (!matVideo) {
    return false;
  }

  const existing = matVideo.querySelector<HTMLButtonElement>(`button[${THEATER_BTN_ATTR}="true"]`);
  if (existing) {
    existing.dataset["active"] = String(theaterEnabled);
    existing.setAttribute("aria-pressed", String(theaterEnabled));
    return true;
  }

  const controlsSlot =
    matVideo.querySelector<HTMLElement>(".header .col-4:last-child") ??
    matVideo.querySelector<HTMLElement>(".header");
  if (!controlsSlot) {
    return false;
  }

  const button = doc.createElement("button");
  button.type = "button";
  button.className = "kkx-header-btn";
  button.setAttribute(THEATER_BTN_ATTR, "true");
  button.dataset["active"] = String(theaterEnabled);
  button.title = theaterEnabled ? "Exit Theater Mode (T)" : "Theater Mode (T)";
  button.setAttribute("aria-label", "Toggle Theater Mode");
  button.setAttribute("aria-pressed", String(theaterEnabled));

  const svgNs = "http://www.w3.org/2000/svg";
  const svg = doc.createElementNS(svgNs, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "22");
  svg.setAttribute("height", "22");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");

  const rect = doc.createElementNS(svgNs, "rect");
  rect.setAttribute("x", "2");
  rect.setAttribute("y", "5");
  rect.setAttribute("width", "20");
  rect.setAttribute("height", "14");
  rect.setAttribute("rx", "2");
  svg.appendChild(rect);

  button.appendChild(svg);
  button.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    onToggle();
  });

  controlsSlot.prepend(button);
  return true;
}

export function findPrimaryVideo(doc: Document): HTMLVideoElement | null {
  return (
    doc.querySelector<HTMLVideoElement>("app-drama mat-video video") ??
    doc.querySelector<HTMLVideoElement>("app-drama video") ??
    doc.querySelector<HTMLVideoElement>("video")
  );
}

export function readBufferedRanges(video: HTMLVideoElement): readonly BufferedRange[] {
  const ranges: BufferedRange[] = [];
  const { buffered } = video;
  for (let i = 0; i < buffered.length; i += 1) {
    const start = buffered.start(i);
    const end = buffered.end(i);
    if (Number.isFinite(start) && Number.isFinite(end) && end >= start) {
      ranges.push({ start, end });
    }
  }
  return ranges;
}

export function collectEpisodeButtons(doc: Document): readonly EpisodeButtonEntry[] {
  const primaryButtons = Array.from(
    doc.querySelectorAll<HTMLButtonElement>(
      'app-drama button[routerlinkactive="mat-accent"]'
    )
  );

  const buttons =
    primaryButtons.length > 0
      ? primaryButtons
      : Array.from(
          doc.querySelectorAll<HTMLButtonElement>("app-drama mat-card button.mat-raised-button")
        );

  return buttons.map((button, index) => {
    const labelNode = button.querySelector<HTMLElement>(".mat-button-wrapper");
    const label = (labelNode?.textContent ?? button.textContent ?? "").trim();
    const isActive =
      button.classList.contains("mat-accent") ||
      button.getAttribute("aria-current") === "page";
    return {
      button,
      candidate: {
        index,
        label,
        isActive,
        disabled: button.disabled
      }
    };
  });
}

export function extractDramaCardTitle(doc: Document): string | null {
  const cardTitle = doc.querySelector<HTMLElement>("app-drama mat-card-header mat-card-title");
  const text = cardTitle?.textContent?.trim() ?? "";
  return text.length > 0 ? text : null;
}

export function extractEpisodeNumberFromHeader(doc: Document): number | null {
  const matVideo = doc.querySelector<HTMLElement>("app-drama mat-video");
  const titleAttr = matVideo?.getAttribute("title") ?? "";
  const headerText =
    matVideo?.querySelector<HTMLElement>(".header .col-4:nth-child(2)")?.textContent ?? "";
  const combined = `${titleAttr} ${headerText}`;
  const match = /episode\s*(\d+(?:\.\d+)?)/i.exec(combined);
  if (match?.[1] !== undefined) {
    const num = Number(match[1]);
    return Number.isFinite(num) ? num : null;
  }
  return null;
}

export function isEditableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  const tag = target.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    target.isContentEditable
  );
}
