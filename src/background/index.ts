import { loadSettings, saveSettings } from "../content/storage";
import {
  BackgroundRequestSchema,
  buildSidecarClipPayload,
  CUSTOM_ORIGIN_SCRIPT_PREFIX,
  customOriginScriptId,
  parseSidecarClipResponse,
  parseSidecarDictResponse,
  type BackgroundResponse,
  type ClipSaveRequestPayload,
  type TargetLanguage
} from "../core/schemas";
import { isActiveTabSender, isExtensionPageSender } from "../core/sender-auth";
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
      settings.liveSpeakerAudioEnabled,
      settings.tabAudioEnabled,
      settings.sidecarUrl,
      settings.sidecarToken
    );
  })
  .catch(() => undefined);

webext.runtime.onConnect.addListener((port) => {
  if (port.name === "kkx-live-asr") {
    liveAsrBridge.attachPort(port);
  }
});

webext.tabs.onRemoved?.addListener((tabId) => {
  liveAsrBridge.handleTabRemoved(tabId);
});

function requireExtensionPage(sender: WebExtMessageSender): boolean {
  return isExtensionPageSender(sender, webext.runtime.getURL(""), webext.runtime.id);
}

async function handleLookupDict(
  text: string,
  language: TargetLanguage
): Promise<BackgroundResponse> {
  const baseUrl = liveAsrBridge.getHttpBaseUrl();
  const url = `${baseUrl}/dict?text=${encodeURIComponent(text)}&lang=${encodeURIComponent(language)}`;
  try {
    const response = await fetch(url, {
      cache: "no-store",
      headers: liveAsrBridge.getAuthHeaders(),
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
  sender: WebExtMessageSender
): Promise<BackgroundResponse> {
  if (!isActiveTabSender(sender)) {
    return { ok: false, error: "Refused to capture inactive tab" };
  }
  const baseUrl = liveAsrBridge.getHttpBaseUrl();
  const windowId = sender.tab?.windowId;
  const capturePromise =
    windowId !== undefined
      ? webext.tabs.captureVisibleTab(windowId, { format: "jpeg", quality: 75 })
      : webext.tabs.captureVisibleTab({ format: "jpeg", quality: 75 });
  const thumbnailDataUrl = await capturePromise.catch(() => null);

  const payload = buildSidecarClipPayload(clip, thumbnailDataUrl);

  try {
    const response = await fetch(`${baseUrl}/clip`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...liveAsrBridge.getAuthHeaders()
      },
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

async function listCustomOrigins(): Promise<string[]> {
  const registered = await webext.scripting.getRegisteredContentScripts();
  const origins = new Set<string>();
  for (const script of registered) {
    if (!script.id.startsWith(CUSTOM_ORIGIN_SCRIPT_PREFIX)) {
      continue;
    }
    for (const match of script.matches ?? []) {
      if (match.length > 0) {
        origins.add(match);
      }
    }
  }
  return Array.from(origins).sort();
}

async function syncCustomOriginsToSettings(origins: readonly string[]): Promise<void> {
  try {
    const settings = await loadSettings();
    await saveSettings({ ...settings, customOrigins: [...origins] });
  } catch {
    return;
  }
}

async function registerCustomOrigin(rawOriginPattern: string): Promise<string[]> {
  const originPattern = rawOriginPattern.trim();
  const id = customOriginScriptId(originPattern);
  await webext.scripting.unregisterContentScripts({ ids: [id] }).catch(() => undefined);
  await webext.scripting.registerContentScripts([
    {
      id,
      matches: [originPattern],
      js: ["content.js"],
      css: ["content.css"],
      allFrames: true,
      persistAcrossSessions: true,
      runAt: "document_idle"
    }
  ]);
  const origins = await listCustomOrigins();
  await syncCustomOriginsToSettings(origins);
  return origins;
}

async function unregisterCustomOrigin(
  rawOriginPattern: string,
  removePermission: boolean
): Promise<string[]> {
  const originPattern = rawOriginPattern.trim();
  const id = customOriginScriptId(originPattern);
  await webext.scripting.unregisterContentScripts({ ids: [id] }).catch(() => undefined);
  if (removePermission) {
    await webext.permissions.remove({ origins: [originPattern] }).catch(() => false);
  }
  const origins = await listCustomOrigins();
  await syncCustomOriginsToSettings(origins);
  return origins;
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
    const senderTabId = sender.tab?.id;
    const senderFrameId = sender.frameId;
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
            if (!requireExtensionPage(sender)) {
              return { ok: false, error: "Forbidden: extension page required" };
            }
            const liveAsrState = liveAsrBridge.configure(
              request.enabled,
              request.liveSpeakerAudio,
              request.tabAudioEnabled,
              request.sidecarUrl,
              request.sidecarToken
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
            liveAsrBridge.sendTabAudioControl(
              request.active,
              request.language,
              senderTabId,
              senderFrameId
            );
            return { ok: true, liveAsrState: liveAsrBridge.getState() };
          }
          case "tab_audio_pcm": {
            liveAsrBridge.sendTabAudioPcmBase64(
              request.pcmBase64,
              senderTabId,
              senderFrameId
            );
            return { ok: true };
          }
          case "lookup_dict": {
            return handleLookupDict(request.text, request.language);
          }
          case "save_clip": {
            return handleSaveClip(request.clip, sender);
          }
          case "register_custom_origin": {
            if (!requireExtensionPage(sender)) {
              return { ok: false, error: "Forbidden: extension page required" };
            }
            const customOrigins = await registerCustomOrigin(request.originPattern);
            return { ok: true, customOrigins };
          }
          case "unregister_custom_origin": {
            if (!requireExtensionPage(sender)) {
              return { ok: false, error: "Forbidden: extension page required" };
            }
            const customOrigins = await unregisterCustomOrigin(
              request.originPattern,
              request.removePermission
            );
            return { ok: true, customOrigins };
          }
          case "list_custom_origins": {
            if (!requireExtensionPage(sender)) {
              return { ok: false, error: "Forbidden: extension page required" };
            }
            const customOrigins = await listCustomOrigins();
            return { ok: true, customOrigins };
          }
        }
      } catch (err) {
        const message = err instanceof Error ? err.message : "Background request failed";
        return { ok: false, error: message };
      }
    })();
  }
);
