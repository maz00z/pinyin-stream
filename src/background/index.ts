import { loadSettings } from "../content/storage";
import {
  BackgroundRequestSchema,
  parseSidecarClipResponse,
  parseSidecarDictResponse,
  type BackgroundResponse,
  type ClipSaveRequestPayload,
  type TargetLanguage
} from "../core/schemas";
import { addAsyncMessageListener, webext, type WebExtMessageSender } from "../core/webext";
import {
  fetchVerifiedCaptionUrl,
  runCaptionSearchPipeline
} from "./caption-providers";
import { LiveAsrBridge } from "./live-asr-bridge";

const liveAsrBridge = new LiveAsrBridge();

const settingsInitPromise: Promise<void> = loadSettings()
  .then((settings) => {
    liveAsrBridge.configure(
      settings.liveAsrEnabled,
      settings.liveAudioFallbackEnabled,
      settings.sidecarUrl
    );
  })
  .catch(() => undefined);

webext.runtime.onConnect.addListener((port) => {
  if (port.name === "kkx-live-asr") {
    liveAsrBridge.attachPort(port);
  }
});

async function handleLookupDict(
  text: string,
  language: TargetLanguage
): Promise<BackgroundResponse> {
  const baseUrl = liveAsrBridge.getHttpBaseUrl();
  const url = `${baseUrl}/dict?text=${encodeURIComponent(text)}&lang=${encodeURIComponent(language)}`;
  try {
    const response = await fetch(url, {
      cache: "no-store",
      signal: AbortSignal.timeout(2_500)
    });
    if (!response.ok) {
      return { ok: false, error: `Dictionary endpoint returned HTTP ${response.status}` };
    }
    const raw: unknown = await response.json();
    const dictResult = parseSidecarDictResponse(raw, text);
    if (!dictResult) {
      return { ok: false, error: "Invalid dictionary response from sidecar" };
    }
    return { ok: true, dictResult };
  } catch {
    return { ok: false, error: `Start sidecar (${baseUrl}) for offline dictionary` };
  }
}

async function handleSaveClip(
  clip: ClipSaveRequestPayload,
  windowId?: number
): Promise<BackgroundResponse> {
  const baseUrl = liveAsrBridge.getHttpBaseUrl();
  const capturePromise =
    windowId !== undefined
      ? webext.tabs.captureVisibleTab(windowId, { format: "jpeg", quality: 75 })
      : webext.tabs.captureVisibleTab({ format: "jpeg", quality: 75 });
  const thumbnailDataUrl = await capturePromise.catch(() => null);

  const payload = {
    show_title: clip.showTitle,
    episode: clip.episode,
    start_sec: clip.startSec,
    end_sec: clip.endSec,
    zh_text: clip.zhText,
    pinyin: clip.pinyin,
    en_text: clip.enText,
    video_url: clip.videoUrl,
    page_origin: clip.pageOrigin,
    thumbnail_data_url: thumbnailDataUrl,
    send_to_anki: clip.sendToAnki,
    anki_deck: clip.ankiDeck
  };

  try {
    const response = await fetch(`${baseUrl}/clip`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(15_000)
    });
    if (!response.ok) {
      return { ok: false, error: `Sidecar /clip returned HTTP ${response.status}` };
    }
    const raw: unknown = await response.json();
    const clipResult = parseSidecarClipResponse(raw);
    if (!clipResult) {
      return { ok: false, error: "Sidecar rejected clip payload" };
    }
    return { ok: true, clipResult };
  } catch {
    return { ok: false, error: `Start sidecar (${baseUrl}) to save clips` };
  }
}

addAsyncMessageListener<BackgroundResponse>(
  (
    rawMessage: unknown,
    sender: WebExtMessageSender
  ): Promise<BackgroundResponse> | undefined => {
    const parsed = BackgroundRequestSchema.safeParse(rawMessage);
    if (!parsed.success) {
      return undefined;
    }

    const request = parsed.data;
    const senderWindowId = sender.tab?.windowId;
    return (async (): Promise<BackgroundResponse> => {
      try {
        await settingsInitPromise;
        switch (request.type) {
          case "search_captions": {
            const searchResult = await runCaptionSearchPipeline({
              dramaTitle: request.dramaTitle,
              season: request.season,
              episode: request.episode,
              wyzieApiKey: request.wyzieApiKey,
              allowTranslated: request.allowTranslated
            });
            return { ok: true, searchResult };
          }
          case "fetch_caption_url": {
            const captionContent = await fetchVerifiedCaptionUrl(request.url);
            if (!captionContent) {
              return { ok: false, error: "Subtitle failed Chinese content verification" };
            }
            return { ok: true, captionContent };
          }
          case "configure_live_asr": {
            const liveAsrState = liveAsrBridge.configure(
              request.enabled,
              request.liveAudioFallback,
              request.sidecarUrl
            );
            return { ok: true, liveAsrState };
          }
          case "get_live_asr_status": {
            return { ok: true, liveAsrState: liveAsrBridge.getState() };
          }
          case "sync_playback": {
            liveAsrBridge.syncPlayback({
              episodeKey: request.episodeKey,
              videoUrl: request.videoUrl,
              currentTime: request.currentTime,
              duration: request.duration,
              pageOrigin: request.pageOrigin,
              glossary: request.glossary,
              language: request.language
            });
            return { ok: true, liveAsrState: liveAsrBridge.getState() };
          }
          case "tab_audio_control": {
            liveAsrBridge.sendTabAudioControl(request.active, request.language);
            return { ok: true, liveAsrState: liveAsrBridge.getState() };
          }
          case "tab_audio_pcm": {
            liveAsrBridge.sendTabAudioPcmBase64(request.pcmBase64);
            return { ok: true };
          }
          case "lookup_dict": {
            return handleLookupDict(request.text, request.language);
          }
          case "save_clip": {
            return handleSaveClip(request.clip, senderWindowId);
          }
        }
      } catch (err) {
        const message = err instanceof Error ? err.message : "Background request failed";
        return { ok: false, error: message };
      }
    })();
  }
);
