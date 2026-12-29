import { z } from "zod";
import { loadSettings, saveSettings } from "../content/storage";
import {
  buildSidecarAuthHeaders,
  DEFAULT_SETTINGS,
  normalizeSidecarUrls,
  SidecarHealthResponseSchema,
  type BackgroundRequest,
  type SidecarHealthResponse,
  type UserSettings
} from "../core/schemas";
import { webext } from "../core/webext";

const SIDECAR_CLI_CMD =
  'uvx --python 3.12 --from "https://github.com/maz00z/pinyin-stream/archive/refs/tags/v3.3.0.tar.gz#subdirectory=asr-sidecar" pinyin-stream';

const SetupStatusSchema = z.object({
  ok: z.boolean(),
  version: z.string().default("3.3.0"),
  os: z
    .object({
      system: z.string().default(""),
      machine: z.string().default("")
    })
    .optional(),
  engine: z
    .object({
      ready: z.boolean().default(true),
      name: z.string().default("sensevoice"),
      host: z.string().default("127.0.0.1"),
      port: z.number().default(8766)
    })
    .optional(),
  dictionaries: z
    .record(
      z.string(),
      z.object({
        name: z.string(),
        ready: z.boolean().default(false),
        full_loaded: z.boolean().default(false),
        entries: z.number().default(0)
      })
    )
    .optional(),
  extension_connected_clients: z.number().default(0),
  anki: z
    .object({
      reachable: z.boolean().default(false),
      detail: z.string().default("")
    })
    .optional(),
  gpu: z
    .object({
      detail: z.string().default("")
    })
    .optional()
});

type SetupStatus = z.infer<typeof SetupStatusSchema>;

interface ProbeOutcome {
  readonly reachable: boolean;
  readonly health: SidecarHealthResponse | null;
  readonly status: SetupStatus | null;
  readonly authFailed: boolean;
}

interface SetupElements {
  readonly statusPill: HTMLElement;
  readonly statusDot: HTMLElement;
  readonly statusLabel: HTMLElement;
  readonly stepEngine: HTMLElement;
  readonly badgeEngine: HTMLElement;
  readonly stateEngine: HTMLElement;
  readonly detailEngine: HTMLElement;
  readonly btnCheckNow: HTMLButtonElement;
  readonly cliLaunchCmd: HTMLElement;
  readonly btnCopyCli: HTMLButtonElement;
  readonly stepPairing: HTMLElement;
  readonly badgePairing: HTMLElement;
  readonly statePairing: HTMLElement;
  readonly detailPairing: HTMLElement;
  readonly inputPairingToken: HTMLInputElement;
  readonly btnSaveToken: HTMLButtonElement;
  readonly pairMsg: HTMLElement;
  readonly stepAnki: HTMLElement;
  readonly badgeAnki: HTMLElement;
  readonly stateAnki: HTMLElement;
  readonly detailAnki: HTMLElement;
  readonly telemetryLine: HTMLElement;
  readonly inputServerUrl: HTMLInputElement;
  readonly btnSaveUrl: HTMLButtonElement;
}

function requireElement<T extends HTMLElement>(id: string, ctor: new () => T): T {
  const el = document.getElementById(id);
  if (!(el instanceof ctor)) {
    throw new Error(`Missing required setup element #${id}`);
  }
  return el;
}

function getElements(): SetupElements {
  return {
    statusPill: requireElement("engine-status-pill", HTMLElement),
    statusDot: requireElement("engine-status-dot", HTMLElement),
    statusLabel: requireElement("engine-status-label", HTMLElement),
    stepEngine: requireElement("step-engine", HTMLElement),
    badgeEngine: requireElement("badge-engine", HTMLElement),
    stateEngine: requireElement("state-engine", HTMLElement),
    detailEngine: requireElement("detail-engine", HTMLElement),
    btnCheckNow: requireElement("btn-check-now", HTMLButtonElement),
    cliLaunchCmd: requireElement("cli-launch-cmd", HTMLElement),
    btnCopyCli: requireElement("btn-copy-cli", HTMLButtonElement),
    stepPairing: requireElement("step-pairing", HTMLElement),
    badgePairing: requireElement("badge-pairing", HTMLElement),
    statePairing: requireElement("state-pairing", HTMLElement),
    detailPairing: requireElement("detail-pairing", HTMLElement),
    inputPairingToken: requireElement("input-pairing-token", HTMLInputElement),
    btnSaveToken: requireElement("btn-save-token", HTMLButtonElement),
    pairMsg: requireElement("pair-msg", HTMLElement),
    stepAnki: requireElement("step-anki", HTMLElement),
    badgeAnki: requireElement("badge-anki", HTMLElement),
    stateAnki: requireElement("state-anki", HTMLElement),
    detailAnki: requireElement("detail-anki", HTMLElement),
    telemetryLine: requireElement("telemetry-line", HTMLElement),
    inputServerUrl: requireElement("input-server-url", HTMLInputElement),
    btnSaveUrl: requireElement("btn-save-url", HTMLButtonElement)
  };
}

function setStepDone(
  stepEl: HTMLElement,
  badgeEl: HTMLElement,
  stateEl: HTMLElement,
  stepNum: number,
  done: boolean,
  doneLabel: string,
  pendingLabel: string
): void {
  stepEl.classList.toggle("is-done", done);
  badgeEl.textContent = done ? "✓" : String(stepNum);
  stateEl.textContent = done ? doneLabel : pendingLabel;
}

function renderOffline(el: SetupElements, baseUrl: string): void {
  el.statusPill.dataset["state"] = "offline";
  el.statusDot.dataset["state"] = "offline";
  el.statusLabel.textContent = "Companion optional · offline";

  setStepDone(el.stepEngine, el.badgeEngine, el.stateEngine, 2, false, "Ready", "Offline");
  el.detailEngine.textContent =
    "Optional: install PinyinStream Desktop or launch via uv to unlock 0ms AI captions for uncaptioned videos and offline CJK dictionaries.";

  setStepDone(
    el.stepPairing,
    el.badgePairing,
    el.statePairing,
    3,
    false,
    "Verified",
    "Waiting"
  );
  el.pairMsg.dataset["state"] = "";
  el.pairMsg.textContent = "";

  setStepDone(el.stepAnki, el.badgeAnki, el.stateAnki, 4, false, "Connected", "Not detected");

  el.telemetryLine.textContent = `Listening for ${baseUrl}/health · checks every 2s`;
}

function renderOnline(
  el: SetupElements,
  outcome: ProbeOutcome,
  baseUrl: string,
  hasToken: boolean
): void {
  const version = outcome.status?.version ?? outcome.health?.version ?? "3.3.0";
  const osLabel = outcome.status?.os?.system ? ` · ${outcome.status.os.system}` : "";
  const authRequired = outcome.health?.auth_required ?? outcome.authFailed;
  const pairedOk = !outcome.authFailed && (!authRequired || hasToken);

  el.statusPill.dataset["state"] = pairedOk ? "online" : "offline";
  el.statusDot.dataset["state"] = pairedOk ? "online" : "offline";
  el.statusLabel.textContent = pairedOk ? `v${version}${osLabel}` : "Pairing token required";

  setStepDone(el.stepEngine, el.badgeEngine, el.stateEngine, 2, true, "Running", "Offline");

  if (outcome.status) {
    const zhCount = outcome.status.dictionaries?.["zh"]?.entries ?? 0;
    const jaCount = outcome.status.dictionaries?.["ja"]?.entries ?? 0;
    const koCount = outcome.status.dictionaries?.["ko"]?.entries ?? 0;
    el.detailEngine.textContent = `Local companion connected at ${baseUrl} with ZH (${zhCount.toLocaleString()}), JA (${jaCount.toLocaleString()}), and KO (${koCount.toLocaleString()}) offline dictionaries.`;
  } else {
    el.detailEngine.textContent = `Local companion reachable at ${baseUrl}/health.`;
  }

  setStepDone(
    el.stepPairing,
    el.badgePairing,
    el.statePairing,
    3,
    pairedOk,
    authRequired ? "Bearer verified" : "Open local mode",
    "Token required"
  );

  if (outcome.authFailed) {
    el.pairMsg.dataset["state"] = "err";
    el.pairMsg.textContent = "Invalid or missing Pairing Token.";
  } else if (pairedOk) {
    el.pairMsg.dataset["state"] = "ok";
    el.pairMsg.textContent = authRequired
      ? "/health verified with Bearer token."
      : "/health ready (auth_required: false).";
  } else {
    el.pairMsg.dataset["state"] = "";
    el.pairMsg.textContent = "Paste Pairing Token to finish connecting.";
  }

  const ankiReady = outcome.status?.anki?.reachable ?? false;
  setStepDone(el.stepAnki, el.badgeAnki, el.stateAnki, 4, ankiReady, "Connected", "Not detected");
  if (outcome.status?.anki?.detail) {
    el.detailAnki.textContent = outcome.status.anki.detail;
  }

  const clients = outcome.status?.extension_connected_clients ?? 0;
  const parts = [
    outcome.status?.engine?.name ? `Engine: ${outcome.status.engine.name}` : "Health OK",
    outcome.status?.gpu?.detail ?? "Local runtime",
    `${clients} active client${clients === 1 ? "" : "s"}`
  ];
  el.telemetryLine.textContent = parts.join(" · ");
}

async function fetchJsonWithTimeout(
  url: string,
  headers: Record<string, string>
): Promise<{ readonly status: number; readonly body: unknown } | null> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 1_500);
  try {
    const resp = await fetch(url, {
      cache: "no-store",
      headers,
      signal: controller.signal
    });
    let body: unknown = null;
    try {
      body = await resp.json();
    } catch {
      body = null;
    }
    return { status: resp.status, body };
  } catch {
    return null;
  } finally {
    window.clearTimeout(timer);
  }
}

async function probeCompanion(baseUrl: string, token: string): Promise<ProbeOutcome> {
  const headers = buildSidecarAuthHeaders(token);
  const healthRes = await fetchJsonWithTimeout(`${baseUrl}/health`, headers);
  if (!healthRes) {
    return { reachable: false, health: null, status: null, authFailed: false };
  }

  const healthParsed = SidecarHealthResponseSchema.safeParse(healthRes.body);
  const health = healthParsed.success && healthParsed.data.ok ? healthParsed.data : null;

  const statusRes = await fetchJsonWithTimeout(`${baseUrl}/api/setup/status`, headers);
  if (statusRes && (statusRes.status === 401 || statusRes.status === 403)) {
    return { reachable: true, health, status: null, authFailed: true };
  }

  const statusParsed =
    statusRes && statusRes.status >= 200 && statusRes.status < 300
      ? SetupStatusSchema.safeParse(statusRes.body)
      : null;
  const status = statusParsed?.success && statusParsed.data.ok ? statusParsed.data : null;

  if (health === null && status === null) {
    const isAuthErr = healthRes.status === 401 || healthRes.status === 403;
    return {
      reachable: isAuthErr,
      health: null,
      status: null,
      authFailed: isAuthErr
    };
  }

  return { reachable: true, health, status, authFailed: false };
}

async function pushLiveAsrConfig(settings: UserSettings): Promise<void> {
  const req: BackgroundRequest = {
    type: "configure_live_asr",
    enabled: settings.liveAsrEnabled && settings.pinyinEnabled,
    liveSpeakerAudio:
      settings.liveAsrEnabled &&
      settings.pinyinEnabled &&
      settings.liveSpeakerAudioEnabled,
    tabAudioEnabled:
      settings.liveAsrEnabled &&
      settings.pinyinEnabled &&
      settings.tabAudioEnabled,
    sidecarUrl: settings.sidecarUrl,
    sidecarToken: settings.sidecarToken
  };
  await webext.runtime.sendMessage(req).catch(() => undefined);
}

async function initSetup(): Promise<void> {
  const el = getElements();
  el.cliLaunchCmd.textContent = SIDECAR_CLI_CMD;

  let settings: UserSettings = DEFAULT_SETTINGS;
  try {
    settings = await loadSettings();
  } catch {
    settings = DEFAULT_SETTINGS;
  }

  let baseUrl = normalizeSidecarUrls(settings.sidecarUrl).httpBaseUrl;
  el.inputServerUrl.value = baseUrl;
  el.inputPairingToken.value = settings.sidecarToken;

  const poll = async (): Promise<void> => {
    const outcome = await probeCompanion(baseUrl, settings.sidecarToken);
    if (outcome.reachable) {
      renderOnline(el, outcome, baseUrl, settings.sidecarToken.trim().length > 0);
    } else {
      renderOffline(el, baseUrl);
    }
  };

  el.btnCheckNow.addEventListener("click", () => {
    void (async () => {
      el.btnCheckNow.disabled = true;
      el.btnCheckNow.textContent = "Checking…";
      try {
        await poll();
      } finally {
        el.btnCheckNow.disabled = false;
        el.btnCheckNow.textContent = "Check readiness";
      }
    })();
  });

  el.btnCopyCli.addEventListener("click", () => {
    void (async () => {
      try {
        await navigator.clipboard.writeText(SIDECAR_CLI_CMD);
        el.btnCopyCli.textContent = "Copied";
        window.setTimeout(() => {
          el.btnCopyCli.textContent = "Copy";
        }, 1_800);
      } catch {
        el.btnCopyCli.textContent = "Failed";
      }
    })();
  });

  el.btnSaveToken.addEventListener("click", () => {
    void (async () => {
      const nextToken = el.inputPairingToken.value.trim();
      el.inputPairingToken.value = nextToken;
      settings = { ...settings, sidecarToken: nextToken };
      try {
        await saveSettings(settings);
        await pushLiveAsrConfig(settings);
      } catch {
        el.pairMsg.dataset["state"] = "err";
        el.pairMsg.textContent = "Could not save token";
        return;
      }
      el.btnSaveToken.textContent = "Saved";
      window.setTimeout(() => {
        el.btnSaveToken.textContent = "Save";
      }, 1_600);
      await poll();
    })();
  });

  el.btnSaveUrl.addEventListener("click", () => {
    void (async () => {
      baseUrl = normalizeSidecarUrls(el.inputServerUrl.value).httpBaseUrl;
      el.inputServerUrl.value = baseUrl;
      settings = { ...settings, sidecarUrl: baseUrl };
      try {
        await saveSettings(settings);
        await pushLiveAsrConfig(settings);
      } catch {
        el.inputServerUrl.value = baseUrl;
      }
      el.btnSaveUrl.textContent = "Saved";
      window.setTimeout(() => {
        el.btnSaveUrl.textContent = "Save";
      }, 1_600);
      await poll();
    })();
  });

  await poll();
  window.setInterval(() => {
    void poll();
  }, 2_000);
}

void initSetup();
