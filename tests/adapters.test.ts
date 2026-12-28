import { JSDOM } from "jsdom";
import { describe, expect, it, vi } from "vitest";
import {
  GenericSiteAdapter,
  KisskhSiteAdapter,
  resolveSiteAdapter
} from "../src/content/adapters";

const KISSKH_HTML = `
<!DOCTYPE html>
<html>
  <body>
    <app-drama>
      <div class="row">
        <div class="col-xl-7">
          <mat-video title="Episode 5">
            <div class="videoplayer">
              <div class="header"><div class="col-4"></div><div class="col-4">Episode 5</div><div class="col-4"></div></div>
              <video></video>
            </div>
          </mat-video>
        </div>
        <div class="col-xl">
          <mat-card>
            <mat-card-header><mat-card-title>When I Fly Towards You</mat-card-title></mat-card-header>
            <mat-card-footer>
              <button routerlinkactive="mat-accent"><span class="mat-button-wrapper">6</span></button>
              <button routerlinkactive="mat-accent" class="mat-accent"><span class="mat-button-wrapper">5</span></button>
              <button routerlinkactive="mat-accent"><span class="mat-button-wrapper">4</span></button>
            </mat-card-footer>
          </mat-card>
        </div>
      </div>
    </app-drama>
  </body>
</html>
`;

describe("SiteAdapter resolution and implementations", () => {
  it("routes Kisskh domains to KisskhSiteAdapter and other sites to GenericSiteAdapter", () => {
    expect(resolveSiteAdapter(new URL("https://kisskh.co/Drama/Show/Episode-1")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://www.kisskh.ovh/Drama/Show")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://kisskh.do/")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://kisskh.la/")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://kisskh.me/")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://www.youtube.com/watch?v=abc")).id).toBe("generic");
    expect(resolveSiteAdapter(new URL("https://www.bilibili.com/video/BV1xx411c7mD")).id).toBe("generic");
    expect(resolveSiteAdapter(new URL("http://localhost:8096/web/index.html")).id).toBe("generic");
  });

  it("KisskhSiteAdapter extracts title, episodes, applies theater layout, and clicks next episode", () => {
    const dom = new JSDOM(KISSKH_HTML);
    const { document } = dom.window;
    const url = new URL("https://kisskh.co/Drama/When-I-Fly-Towards-You/Episode-5?id=10&ep=50");
    const adapter = new KisskhSiteAdapter();

    const video = adapter.findVideo(document);
    expect(video).not.toBeNull();
    expect(adapter.findOverlayHost(document, video!)?.classList.contains("videoplayer")).toBe(true);
    expect(adapter.extractTitle(document, url)).toBe("When I Fly Towards You");
    expect(adapter.extractEpisodeInfo(document, url)).toEqual({
      current: 5,
      next: 6,
      total: 3
    });

    const toggleFn = vi.fn();
    const layoutRes = adapter.applyLayout(document, true, false, toggleFn);
    expect(layoutRes).toEqual({ theaterApplied: true, sidebarFound: true });

    const nextBtn = document.querySelectorAll('button[routerlinkactive="mat-accent"]')[0];
    const clickSpy = vi.fn();
    nextBtn?.addEventListener("click", clickSpy);
    expect(adapter.clickNextEpisode(document, url)).toBe(true);
    expect(clickSpy).toHaveBeenCalledTimes(1);
  });

  it("GenericSiteAdapter handles YouTube metadata and #movie_player host", () => {
    const dom = new JSDOM(`
      <!DOCTYPE html>
      <html>
        <head><title>Mandarin Vlog EP 3 - YouTube</title></head>
        <body>
          <div id="movie_player">
            <div class="html5-video-container">
              <video class="html5-main-video"></video>
            </div>
          </div>
          <ytd-watch-metadata>
            <h1><yt-formatted-string>北京咖啡馆日常 EP 3</yt-formatted-string></h1>
          </ytd-watch-metadata>
        </body>
      </html>
    `);
    const { document } = dom.window;
    const url = new URL("https://www.youtube.com/watch?v=dQw4w9WgXcQ");
    const adapter = new GenericSiteAdapter();

    const video = adapter.findVideo(document);
    expect(video?.classList.contains("html5-main-video")).toBe(true);

    const host = adapter.findOverlayHost(document, video!);
    expect(host?.id).toBe("movie_player");
    expect(host?.classList.contains("kkx-overlay-host")).toBe(true);
    expect(adapter.extractTitle(document, url)).toBe("北京咖啡馆日常 EP 3");
    expect(adapter.extractEpisodeInfo(document, url)).toEqual({
      current: 3,
      next: null,
      total: 0
    });
  });

  it("GenericSiteAdapter handles Bilibili video area and title", () => {
    const dom = new JSDOM(`
      <!DOCTYPE html>
      <html>
        <head><title>Fallback_哔哩哔哩_bilibili</title></head>
        <body>
          <h1 class="video-title">当我们飞奔向你 第6集</h1>
          <div class="bpx-player-video-area">
            <div class="bpx-player-video-wrap">
              <video></video>
            </div>
          </div>
        </body>
      </html>
    `);
    const { document } = dom.window;
    const url = new URL("https://www.bilibili.com/video/BV1test");
    const adapter = new GenericSiteAdapter();

    const video = adapter.findVideo(document);
    expect(video).not.toBeNull();
    const host = adapter.findOverlayHost(document, video!);
    expect(host?.classList.contains("bpx-player-video-area")).toBe(true);
    expect(adapter.extractTitle(document, url)).toBe("当我们飞奔向你 第6集");
    expect(adapter.extractEpisodeInfo(document, url).current).toBe(6);
  });

  it("GenericSiteAdapter ensures relative positioning on generic localhost video parents", () => {
    const dom = new JSDOM(`
      <!DOCTYPE html>
      <html>
        <head><title>Local Jellyfin Stream</title></head>
        <body>
          <div id="player-wrap">
            <video src="http://127.0.0.1:8096/video.mp4"></video>
          </div>
        </body>
      </html>
    `);
    const { document } = dom.window;
    const url = new URL("http://127.0.0.1:8096/watch");
    const adapter = new GenericSiteAdapter();

    const video = adapter.findVideo(document);
    expect(video).not.toBeNull();
    const host = adapter.findOverlayHost(document, video!);
    expect(host?.id).toBe("player-wrap");
    expect(host?.style.position).toBe("relative");
    expect(adapter.extractTitle(document, url)).toBe("Local Jellyfin Stream");
  });
});
