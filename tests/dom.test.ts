import { JSDOM } from "jsdom";
import { describe, expect, it, vi } from "vitest";
import {
  applyTheaterClasses,
  collectEpisodeButtons,
  ensureTheaterHeaderButton,
  extractEpisodeNumberFromHeader,
  findDramaLayout,
  findPrimaryVideo
} from "../src/content/dom";
import { resolveNextEpisode } from "../src/core/episodes";

const KISSKH_FIXTURE_HTML = `
<!DOCTYPE html>
<html lang="en">
  <body>
    <main>
      <app-drama>
        <div class="row d-flex justify-content-center m-md-0">
          <div class="col-12 col-xl-7 p-0" style="z-index: 1;">
            <mat-video title="Episode 2" color="warn">
              <div class="videoplayer show-mouse">
                <div class="header w-100 p-0 visible">
                  <div class="row w-100">
                    <div class="col-4"></div>
                    <div class="col-4"> Episode 2 </div>
                    <div class="col-4 d-flex justify-content-center">
                      <button aria-label="setting">more_vert</button>
                    </div>
                  </div>
                </div>
                <video class="video"></video>
              </div>
            </mat-video>
          </div>
          <div class="col-12 col-xl px-md-0" style="max-height: calc(-64px + 100vh); overflow: auto;">
            <mat-card class="mat-card">
              <mat-card-footer class="mat-card-footer mb-4">
                <div class="d-flex justify-content-center flex-wrap">
                  <button routerlinkactive="mat-accent" mat-raised-button class="mat-raised-button">
                    <span class="mat-button-wrapper"> 4 </span>
                  </button>
                  <button routerlinkactive="mat-accent" mat-raised-button class="mat-raised-button">
                    <span class="mat-button-wrapper"> 3 </span>
                  </button>
                  <button routerlinkactive="mat-accent" mat-raised-button class="mat-raised-button mat-accent">
                    <span class="mat-button-wrapper"> 2 </span>
                  </button>
                  <button routerlinkactive="mat-accent" mat-raised-button class="mat-raised-button">
                    <span class="mat-button-wrapper"> 1 </span>
                  </button>
                </div>
              </mat-card-footer>
            </mat-card>
          </div>
        </div>
      </app-drama>
    </main>
  </body>
</html>
`;

describe("Kisskh live DOM adapter", () => {
  it("tags player and sidebar columns and applies theater classes", () => {
    const dom = new JSDOM(KISSKH_FIXTURE_HTML);
    const { document } = dom.window;

    const layout = findDramaLayout(document);
    expect(layout).not.toBeNull();
    expect(layout?.playerCol?.classList.contains("col-xl-7")).toBe(true);
    expect(layout?.sidebarCol?.classList.contains("col-xl")).toBe(true);

    const active = applyTheaterClasses(document, true, true);
    expect(active).toBe(true);
    expect(document.documentElement.classList.contains("kkx-theater")).toBe(true);
    expect(document.documentElement.classList.contains("kkx-hide-sidebar")).toBe(true);
    expect(layout?.playerCol?.classList.contains("kkx-player-col")).toBe(true);
    expect(layout?.sidebarCol?.classList.contains("kkx-sidebar-col")).toBe(true);
  });

  it("injects theater button into mat-video header idempotently", () => {
    const dom = new JSDOM(KISSKH_FIXTURE_HTML);
    const { document } = dom.window;
    const onToggle = vi.fn();

    expect(ensureTheaterHeaderButton(document, true, onToggle)).toBe(true);
    expect(ensureTheaterHeaderButton(document, false, onToggle)).toBe(true);

    const buttons = document.querySelectorAll('button[data-kkx-theater-btn="true"]');
    expect(buttons).toHaveLength(1);
    const btn = buttons[0];
    expect(btn?.getAttribute("aria-pressed")).toBe("false");
    btn?.dispatchEvent(new dom.window.MouseEvent("click", { bubbles: true }));
    expect(onToggle).toHaveBeenCalledTimes(1);
  });

  it("finds primary video, extracts episode header, and clicks next episode", () => {
    const dom = new JSDOM(KISSKH_FIXTURE_HTML);
    const { document } = dom.window;

    expect(findPrimaryVideo(document)).not.toBeNull();
    expect(extractEpisodeNumberFromHeader(document)).toBe(2);

    const entries = collectEpisodeButtons(document);
    const resolved = resolveNextEpisode(
      entries.map((entry) => entry.candidate),
      null
    );
    expect(resolved.currentNumber).toBe(2);
    expect(resolved.nextCandidate?.episodeNumber).toBe(3);

    const nextEntry = resolved.nextCandidate ? entries[resolved.nextCandidate.index] : undefined;
    expect(nextEntry?.button.textContent?.trim()).toBe("3");
  });
});
