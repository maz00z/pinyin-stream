import { JSDOM } from "jsdom";
import { describe, expect, it, vi } from "vitest";
import {
  GenericSiteAdapter,
  KisskhSiteAdapter,
  NetflixSiteAdapter,
  YouTubeSiteAdapter,
  queryAllDeep,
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
  it("routes Kisskh, YouTube, Netflix, and generic sites to the right SiteAdapter", () => {
    expect(resolveSiteAdapter(new URL("https://kisskh.co/Drama/Show/Episode-1")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://www.kisskh.ovh/Drama/Show")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://kisskh.do/")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://kisskh.la/")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://kisskh.me/")).id).toBe("kisskh");
    expect(resolveSiteAdapter(new URL("https://www.youtube.com/watch?v=abc")).id).toBe("youtube");
    expect(resolveSiteAdapter(new URL("https://youtu.be/abc123")).id).toBe("youtube");
    expect(resolveSiteAdapter(new URL("https://www.netflix.com/watch/81234567")).id).toBe("netflix");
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

  it("YouTubeSiteAdapter resolves blob watch/shorts URLs, reads Chinese DOM captions, and toggles caption hiding", () => {
    const dom = new JSDOM(`
      <!DOCTYPE html>
      <html>
        <head><title>Mandarin Vlog EP 3 - YouTube</title></head>
        <body>
          <div id="movie_player">
            <div class="html5-video-container">
              <video class="html5-main-video"></video>
            </div>
            <div class="ytp-caption-window-container">
              <span class="caption-visual-line">
                <span class="ytp-caption-segment">今天天气</span>
                <span class="ytp-caption-segment">真不错</span>
              </span>
            </div>
          </div>
          <ytd-watch-metadata>
            <h1><yt-formatted-string>北京咖啡馆日常 EP 3</yt-formatted-string></h1>
          </ytd-watch-metadata>
        </body>
      </html>
    `);
    const { document } = dom.window;
    const watchUrl = new URL("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s");
    const shortsUrl = new URL("https://www.youtube.com/shorts/abcXYZ123?feature=share");
    const adapter = new YouTubeSiteAdapter();

    expect(adapter.matches(watchUrl)).toBe(true);
    expect(adapter.matches(new URL("https://youtu.be/dQw4w9WgXcQ"))).toBe(true);

    const video = adapter.findVideo(document);
    expect(video?.classList.contains("html5-main-video")).toBe(true);

    const host = adapter.findOverlayHost(document, video!);
    expect(host?.id).toBe("movie_player");
    expect(host?.classList.contains("kkx-overlay-host")).toBe(true);
    expect(adapter.extractTitle(document, watchUrl)).toBe("北京咖啡馆日常 EP 3");
    expect(adapter.extractEpisodeInfo(document, watchUrl)).toEqual({
      current: 3,
      next: null,
      total: 0
    });

    Object.defineProperty(video!, "currentSrc", {
      value: "blob:https://www.youtube.com/550e8400-e29b",
      configurable: true
    });
    expect(adapter.resolveLookaheadUrl(document, video!, watchUrl)).toBe(
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    );
    expect(adapter.resolveLookaheadUrl(document, video!, shortsUrl)).toBe(
      "https://www.youtube.com/shorts/abcXYZ123"
    );

    Object.defineProperty(video!, "currentSrc", {
      value: "https://rr1---sn-example.googlevideo.com/videoplayback",
      configurable: true
    });
    expect(adapter.resolveLookaheadUrl(document, video!, watchUrl)).toBe(
      "https://rr1---sn-example.googlevideo.com/videoplayback"
    );

    expect(adapter.readDomCaption(document)).toBe("今天天气 真不错");

    adapter.setNativeCaptionsHidden(document, true);
    expect(document.documentElement.classList.contains("kkx-hide-yt-captions")).toBe(true);
    adapter.setNativeCaptionsHidden(document, false);
    expect(document.documentElement.classList.contains("kkx-hide-yt-captions")).toBe(false);

    const segments = document.querySelectorAll(".ytp-caption-segment");
    segments.forEach((seg) => {
      seg.textContent = "English only caption";
    });
    expect(adapter.readDomCaption(document)).toBeNull();
  });

  it("NetflixSiteAdapter reads Chinese timedtext captions, ignores English, hides native captions, and blocks lookahead", () => {
    const dom = new JSDOM(`
      <!DOCTYPE html>
      <html>
        <head><title>Hidden Love - Netflix</title></head>
        <body>
          <div class="watch-video">
            <div class="watch-video--player-view">
              <video></video>
              <div data-uia="video-title"><h4>偷偷藏不住</h4><span>E7</span><span>悄悄喜欢</span></div>
              <div class="player-timedtext">
                <div class="player-timedtext-text-container">
                  <span><span>你今天怎么来这么早？</span></span>
                </div>
              </div>
            </div>
          </div>
        </body>
      </html>
    `);
    const { document } = dom.window;
    const url = new URL("https://www.netflix.com/watch/81687312");
    const adapter = new NetflixSiteAdapter();

    expect(adapter.matches(url)).toBe(true);
    const video = adapter.findVideo(document);
    expect(video).not.toBeNull();
    const host = adapter.findOverlayHost(document, video!);
    expect(host?.classList.contains("watch-video--player-view")).toBe(true);
    expect(adapter.extractTitle(document, url)).toBe("偷偷藏不住");
    expect(adapter.extractEpisodeInfo(document, url).current).toBe(7);

    Object.defineProperty(video!, "currentSrc", {
      value: "blob:https://www.netflix.com/drm-stream",
      configurable: true
    });
    expect(adapter.resolveLookaheadUrl(document, video!, url)).toBeNull();

    expect(adapter.readDomCaption(document)).toBe("你今天怎么来这么早？");

    adapter.setNativeCaptionsHidden(document, true);
    expect(document.documentElement.classList.contains("kkx-hide-netflix-captions")).toBe(true);
    adapter.setNativeCaptionsHidden(document, false);
    expect(document.documentElement.classList.contains("kkx-hide-netflix-captions")).toBe(false);

    const span = document.querySelector(".player-timedtext-text-container span span");
    if (span) {
      span.textContent = "Why are you here so early?";
    }
    expect(adapter.readDomCaption(document)).toBeNull();
  });

  it("GenericSiteAdapter resolves blob lookahead URLs for Bilibili, Vimeo, and Twitch VODs", () => {
    const dom = new JSDOM(`<!DOCTYPE html><html><body><video></video></body></html>`);
    const { document } = dom.window;
    const video = document.querySelector("video")!;
    Object.defineProperty(video, "currentSrc", {
      value: "blob:https://www.bilibili.com/stream-1",
      configurable: true
    });
    const adapter = new GenericSiteAdapter();

    const biliUrl = new URL("https://www.bilibili.com/video/BV1xx411c7mD");
    const vimeoUrl = new URL("https://vimeo.com/123456789");
    const twitchVodUrl = new URL("https://www.twitch.tv/videos/987654321");
    const twitchLiveUrl = new URL("https://www.twitch.tv/some_live_channel");

    expect(adapter.resolveLookaheadUrl(document, video, biliUrl)).toBe(biliUrl.href);
    expect(adapter.resolveLookaheadUrl(document, video, vimeoUrl)).toBe(vimeoUrl.href);
    expect(adapter.resolveLookaheadUrl(document, video, twitchVodUrl)).toBe(twitchVodUrl.href);
    expect(adapter.resolveLookaheadUrl(document, video, twitchLiveUrl)).toBeNull();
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

  it("queryAllDeep traverses 1-level and 2-level nested open Shadow Roots", () => {
    const dom = new JSDOM(`<!DOCTYPE html><html><body><div id="outer-host"></div></body></html>`);
    const { document } = dom.window;

    const outerHost = document.getElementById("outer-host")!;
    const shadow1 = outerHost.attachShadow({ mode: "open" });
    const v1 = document.createElement("video");
    v1.id = "v-level-1";
    const innerHost = document.createElement("div");
    shadow1.appendChild(v1);
    shadow1.appendChild(innerHost);

    const shadow2 = innerHost.attachShadow({ mode: "open" });
    const v2 = document.createElement("video");
    v2.id = "v-level-2";
    shadow2.appendChild(v2);

    const found = queryAllDeep<HTMLVideoElement>(document, "video");
    expect(found.map((v) => v.id)).toEqual(["v-level-1", "v-level-2"]);
  });

  it("GenericSiteAdapter finds Shadow DOM video and resolves overlay host safely when parentElement is null", () => {
    const dom = new JSDOM(
      `<!DOCTYPE html><html><body><div id="stage"><custom-player></custom-player></div></body></html>`
    );
    const { document } = dom.window;
    const playerEl = document.querySelector("custom-player")!;
    const shadow = playerEl.attachShadow({ mode: "open" });
    const video = document.createElement("video");
    video.src = "https://cdn.example.com/drama.mp4";
    shadow.appendChild(video);

    expect(video.parentElement).toBeNull();

    const adapter = new GenericSiteAdapter();
    const found = adapter.findVideo(document);
    expect(found).toBe(video);

    const host = adapter.findOverlayHost(document, video);
    expect(host).not.toBeNull();
    expect(host?.id).toBe("stage");
    expect(host?.classList.contains("kkx-overlay-host")).toBe(true);
    expect(host?.style.position).toBe("relative");
  });

  it("GenericSiteAdapter reads ZH, JA, and KO captions from standard custom players and ignores English", () => {
    const adapter = new GenericSiteAdapter();

    const vjsDom = new JSDOM(`
      <!DOCTYPE html><html><body>
        <div class="vjs-text-track-display"><div>今天我们去喝咖啡吧</div></div>
      </body></html>
    `);
    expect(adapter.readDomCaption(vjsDom.window.document, "zh")).toBe("今天我们去喝咖啡吧");
    expect(adapter.readDomCaption(vjsDom.window.document, "ko")).toBeNull();

    const jwDom = new JSDOM(`
      <!DOCTYPE html><html><body>
        <div class="jw-captions"><span>今日はいい天気ですね</span></div>
      </body></html>
    `);
    expect(adapter.readDomCaption(jwDom.window.document, "ja")).toBe("今日はいい天気ですね");

    const plyrDom = new JSDOM(`
      <!DOCTYPE html><html><body>
        <div class="plyr__captions"><span class="plyr__caption">오늘 날씨가 정말 좋아요</span></div>
      </body></html>
    `);
    expect(adapter.readDomCaption(plyrDom.window.document, "ko")).toBe("오늘 날씨가 정말 좋아요");
    expect(adapter.readDomCaption(plyrDom.window.document, "zh")).toBeNull();

    const artDom = new JSDOM(`
      <!DOCTYPE html><html><body>
        <div class="art-subtitle"><p>第一行字幕</p><p>第二行字幕</p></div>
      </body></html>
    `);
    expect(adapter.readDomCaption(artDom.window.document, "zh")).toBe("第一行字幕\n第二行字幕");

    const englishDom = new JSDOM(`
      <!DOCTYPE html><html><body>
        <div class="vjs-text-track-display"><div>English subtitles only</div></div>
        <div class="shaka-text-container"><span>Still only English</span></div>
        <div class="dplayer-subtitle"><p>No CJK here</p></div>
      </body></html>
    `);
    expect(adapter.readDomCaption(englishDom.window.document, "zh")).toBeNull();
    expect(adapter.readDomCaption(englishDom.window.document, "ja")).toBeNull();
    expect(adapter.readDomCaption(englishDom.window.document, "ko")).toBeNull();

    const shadowCaptionDom = new JSDOM(`<!DOCTYPE html><html><body><div id="p"></div></body></html>`);
    const shadow = shadowCaptionDom.window.document.getElementById("p")!.attachShadow({ mode: "open" });
    const shaka = shadowCaptionDom.window.document.createElement("div");
    shaka.className = "shaka-text-container";
    shaka.textContent = "影子DOM里的中文字幕";
    shadow.appendChild(shaka);
    expect(adapter.readDomCaption(shadowCaptionDom.window.document, "zh")).toBe("影子DOM里的中文字幕");

    adapter.setNativeCaptionsHidden(vjsDom.window.document, true);
    expect(vjsDom.window.document.documentElement.classList.contains("kkx-hide-custom-captions")).toBe(
      true
    );
    adapter.setNativeCaptionsHidden(vjsDom.window.document, false);
    expect(vjsDom.window.document.documentElement.classList.contains("kkx-hide-custom-captions")).toBe(
      false
    );
  });

  it("YouTube and Netflix readDomCaption honor targetLanguage for Japanese and Korean", () => {
    const ytDom = new JSDOM(`
      <!DOCTYPE html><html><body>
        <div id="movie_player">
          <div class="ytp-caption-window-container">
            <span class="caption-visual-line"><span class="ytp-caption-segment">ありがとうございます</span></span>
          </div>
        </div>
      </body></html>
    `);
    const yt = new YouTubeSiteAdapter();
    expect(yt.readDomCaption(ytDom.window.document, "ja")).toBe("ありがとうございます");
    expect(yt.readDomCaption(ytDom.window.document, "zh")).toBeNull();

    const nfDom = new JSDOM(`
      <!DOCTYPE html><html><body>
        <div class="player-timedtext">
          <div class="player-timedtext-text-container"><span>안녕하세요</span></div>
        </div>
      </body></html>
    `);
    const nf = new NetflixSiteAdapter();
    expect(nf.readDomCaption(nfDom.window.document, "ko")).toBe("안녕하세요");
    expect(nf.readDomCaption(nfDom.window.document, "zh")).toBeNull();
  });
});
