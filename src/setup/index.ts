import { z } from "zod";
import {
  buildSidecarAuthHeaders,
  DEFAULT_SETTINGS,
  normalizeSidecarUrls,
  type UserSettings
} from "../core/schemas";
import { loadSettings, saveSettings } from "../content/storage";

const SIDECAR_CLI_CMD =
  'uvx --from "git+https://github.com/maz00z/pinyin-stream#subdirectory=asr-sidecar" pinyin-stream';

const SetupStatusSchema = z.object({
  ok: z.boolean(),
  version: z.string().default("3.0.0"),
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
  native_host_registered: z.boolean().default(false),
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

const RegisterHostResponseSchema = z.object({
  ok: z.boolean(),
  manifest_path: z.string().optional(),
  error: z.string().optional()
});

type SetupStatus = z.infer<typeof SetupStatusSchema>;

interface SetupElements {
  readonly statusPill: HTMLElement;
  readonly statusDot: HTMLElement;
  readonly statusLabel: HTMLElement;
  readonly stepEngine: HTMLElement;
  readonly badgeEngine: HTMLElement;
  readonly stateEngine: HTMLElement;
  readonly detailEngine: HTMLElement;
  readonly btnDownloadApp: HTMLAnchorElement;
  readonly btnCheckNow: HTMLButtonElement;
  readonly cliLaunchCmd: HTMLElement;
  readonly btnCopyCli: HTMLButtonElement;
  readonly stepNativeHost: HTMLElement;
  readonly badgeNativeHost: HTMLElement;
  readonly stateNativeHost: HTMLElement;
  readonly detailNativeHost: HTMLElement;
  readonly btnRegisterHost: HTMLButtonElement;
  readonly registerMsg: HTMLElement;
  readonly stepExtension: HTMLElement;
  readonly badgeExtension: HTMLElement;
  readonly stateExtension: HTMLElement;
  readonly detailExtension: HTMLElement;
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
    btnDownloadApp: requireElement("btn-download-app", HTMLAnchorElement),
    btnCheckNow: requireElement("btn-check-now", HTMLButtonElement),
    cliLaunchCmd: requireElement("cli-launch-cmd", HTMLElement),
    btnCopyCli: requireElement("btn-copy-cli", HTMLButtonElement),
    stepNativeHost: requireElement("step-native-host", HTMLElement),
    badgeNativeHost: requireElement("badge-native-host", HTMLElement),
    stateNativeHost: requireElement("state-native-host", HTMLElement),
    detailNativeHost: requireElement("detail-native-host", HTMLElement),
    btnRegisterHost: requireElement("btn-register-host", HTMLButtonElement),
    registerMsg: requireElement("register-msg", HTMLElement),
    stepExtension: requireElement("step-extension", HTMLElement),
    badgeExtension: requireElement("badge-extension", HTMLElement),
    stateExtension: requireElement("state-extension", HTMLElement),
    detailExtension: requireElement("detail-extension", HTMLElement),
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
  el.statusLabel.textContent = "Companion offline";

  setStepDone(el.stepEngine, el.badgeEngine, el.stateEngine, 1, false, "Connected", "Offline");
  el.btnDownloadApp.classList.add("btn-primary");
  el.btnRegisterHost.classList.remove("btn-primary");
  el.detailEngine.textContent =
    "Download the free desktop app for macOS, Windows, or Linux. Once open, this page detects it automatically.";

  setStepDone(
    el.stepNativeHost,
    el.badgeNativeHost,
    el.stateNativeHost,
    2,
    false,
    "Registered",
    "Waiting for companion"
  );
  el.detailNativeHost.textContent =
    "Available once the local companion is running. Enables silent auto-start when you open a video.";
  el.btnRegisterHost.disabled = true;

  setStepDone(
    el.stepExtension,
    el.badgeExtension,
    el.stateExtension,
    3,
    false,
    "Connected",
    "Waiting"
  );
  el.detailExtension.textContent =
    "Play any video on YouTube, Netflix, Kisskh, Bilibili, Viki, or iQIYI — this step turns green as soon as the extension connects.";

  setStepDone(el.stepAnki, el.badgeAnki, el.stateAnki, 4, false, "Connected", "Not detected");

  el.telemetryLine.textContent = `Listening for ${baseUrl} · checks every 2s`;
}

function renderOnline(el: SetupElements, data: SetupStatus, baseUrl: string): void {
  el.statusPill.dataset["state"] = "online";
  el.statusDot.dataset["state"] = "online";
  const osLabel = data.os?.system ? ` · ${data.os.system}` : "";
  el.statusLabel.textContent = `v${data.version}${osLabel}`;

  const zhCount = data.dictionaries?.["zh"]?.entries ?? 0;
  const jaCount = data.dictionaries?.["ja"]?.entries ?? 0;
  const koCount = data.dictionaries?.["ko"]?.entries ?? 0;

  setStepDone(el.stepEngine, el.badgeEngine, el.stateEngine, 1, true, "Running", "Offline");
  el.btnDownloadApp.classList.remove("btn-primary");
  el.detailEngine.textContent = `Local companion connected at ${baseUrl} with ZH (${zhCount.toLocaleString()}), JA (${jaCount.toLocaleString()}), and KO (${koCount.toLocaleString()}) offline dictionaries.`;

  const hostDone = data.native_host_registered;
  el.btnRegisterHost.classList.toggle("btn-primary", !hostDone);
  setStepDone(
    el.stepNativeHost,
    el.badgeNativeHost,
    el.stateNativeHost,
    2,
    hostDone,
    "Registered",
    "Not registered"
  );
  el.detailNativeHost.textContent = hostDone
    ? "Browser native host is registered for automatic startup."
    : "Click Register browser so the companion starts quietly when needed.";
  el.btnRegisterHost.disabled = false;

  const clients = data.extension_connected_clients;
  setStepDone(
    el.stepExtension,
    el.badgeExtension,
    el.stateExtension,
    3,
    clients > 0,
    `${clients} tab${clients === 1 ? "" : "s"} live`,
    "Waiting"
  );
  el.detailExtension.textContent =
    clients > 0
      ? `Extension connected on ${clients} active video tab${clients === 1 ? "" : "s"}.`
      : "Open any video on YouTube, Netflix, Kisskh, Bilibili, Viki, or iQIYI to verify the connection.";

  const ankiReady = data.anki?.reachable ?? false;
  setStepDone(el.stepAnki, el.badgeAnki, el.stateAnki, 4, ankiReady, "Connected", "Not detected");
  if (data.anki?.detail) {
    el.detailAnki.textContent = data.anki.detail;
  }

  const parts = [
    data.engine?.name ? `Engine: ${data.engine.name}` : "Engine ready",
    data.gpu?.detail ?? "Local CPU",
    `${clients} active client${clients === 1 ? "" : "s"}`
  ];
  el.telemetryLine.textContent = parts.join(" · ");
}

async function fetchSetupStatus(baseUrl: string, token: string): Promise<SetupStatus | null> {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), 1_500);
  try {
    const resp = await fetch(`${baseUrl}/api/setup/status`, {
      cache: "no-store",
      headers: buildSidecarAuthHeaders(token),
      signal: controller.signal
    });
    if (!resp.ok) {
      return null;
    }
    const raw: unknown = await resp.json();
    const parsed = SetupStatusSchema.safeParse(raw);
    return parsed.success && parsed.data.ok ? parsed.data : null;
  } catch {
    return null;
  } finally {
    window.clearTimeout(timer);
  }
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

  const poll = async (): Promise<void> => {
    const status = await fetchSetupStatus(baseUrl, settings.sidecarToken);
    if (status) {
      renderOnline(el, status, baseUrl);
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
        el.btnCheckNow.textContent = "Check again";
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

  el.btnRegisterHost.addEventListener("click", () => {
    void (async () => {
      el.btnRegisterHost.disabled = true;
      el.registerMsg.dataset["state"] = "";
      el.registerMsg.textContent = "Registering…";
      try {
        const resp = await fetch(`${baseUrl}/api/setup/register-browsers`, {
          method: "POST",
          headers: buildSidecarAuthHeaders(settings.sidecarToken)
        });
        const raw: unknown = await resp.json();
        const parsed = RegisterHostResponseSchema.safeParse(raw);
        if (parsed.success && parsed.data.ok) {
          el.registerMsg.dataset["state"] = "ok";
          el.registerMsg.textContent = "Browser native host registered.";
        } else {
          el.registerMsg.dataset["state"] = "err";
          el.registerMsg.textContent = parsed.success
            ? (parsed.data.error ?? "Registration failed")
            : "Unexpected response from companion";
        }
      } catch {
        el.registerMsg.dataset["state"] = "err";
        el.registerMsg.textContent = "Could not reach local companion.";
      } finally {
        await poll();
      }
    })();
  });

  el.btnSaveUrl.addEventListener("click", () => {
    void (async () => {
      baseUrl = normalizeSidecarUrls(el.inputServerUrl.value).httpBaseUrl;
      el.inputServerUrl.value = baseUrl;
      settings = { ...settings, sidecarUrl: baseUrl };
      try {
        await saveSettings(settings);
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
