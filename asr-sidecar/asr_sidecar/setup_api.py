from __future__ import annotations

import importlib
import importlib.util
import json
import os
import platform
import shutil
import stat
import sys
from pathlib import Path
from typing import Any

from .doctor import _probe_anki  # pyright: ignore[reportPrivateUsage]
from .models import SENSEVOICE_DIR_NAME

NATIVE_HOST_NAME = "pinyin_stream_host"
ALLOWED_FIREFOX_EXTENSIONS: tuple[str, ...] = (
    "pinyin-stream@local.dev",
    "kisskh-companion@local.dev",
)
WINDOWS_FIREFOX_REG_PATH = rf"Software\Mozilla\NativeMessagingHosts\{NATIVE_HOST_NAME}"
_FORBIDDEN_WIN_BATCH_CHARS = frozenset('"%!&|<>\r\n\x00')
_FORBIDDEN_POSIX_SH_CHARS = frozenset('"$`\r\n\x00')


def _sanitize_display_path(raw_path: str | None) -> str | None:
    if not raw_path:
        return None
    return Path(raw_path).name


def _validate_launcher_path(path_str: str, forbidden: frozenset[str]) -> str:
    if any(ch in forbidden for ch in path_str):
        raise ValueError("Path contains unsafe shell metacharacters")
    return path_str


def _first_existing(candidates: list[Path]) -> str | None:
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def detect_installed_browsers() -> list[dict[str, Any]]:
    plat = sys.platform
    specs: list[tuple[str, str, str, bool, list[Path], list[str]]]

    if plat == "win32":
        pf = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        pf86 = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        local = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        specs = [
            (
                "firefox",
                "Firefox",
                "xpi",
                True,
                [
                    pf / "Mozilla Firefox" / "firefox.exe",
                    pf86 / "Mozilla Firefox" / "firefox.exe",
                    local / "Mozilla Firefox" / "firefox.exe",
                ],
                ["firefox"],
            ),
            (
                "chrome",
                "Google Chrome",
                "crx",
                False,
                [
                    pf / "Google" / "Chrome" / "Application" / "chrome.exe",
                    pf86 / "Google" / "Chrome" / "Application" / "chrome.exe",
                    local / "Google" / "Chrome" / "Application" / "chrome.exe",
                ],
                ["chrome"],
            ),
            (
                "brave",
                "Brave",
                "crx",
                False,
                [
                    pf / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
                    pf86 / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
                    local / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
                ],
                ["brave"],
            ),
            (
                "edge",
                "Microsoft Edge",
                "crx",
                False,
                [
                    pf86 / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                    pf / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                    local / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                ],
                ["msedge"],
            ),
        ]
    elif plat == "darwin":
        apps = Path("/Applications")
        user_apps = Path.home() / "Applications"
        specs = [
            (
                "firefox",
                "Firefox",
                "xpi",
                True,
                [apps / "Firefox.app", user_apps / "Firefox.app"],
                ["firefox"],
            ),
            (
                "chrome",
                "Google Chrome",
                "crx",
                False,
                [apps / "Google Chrome.app", user_apps / "Google Chrome.app"],
                ["google-chrome"],
            ),
            (
                "brave",
                "Brave",
                "crx",
                False,
                [apps / "Brave Browser.app", user_apps / "Brave Browser.app"],
                ["brave-browser"],
            ),
            (
                "edge",
                "Microsoft Edge",
                "crx",
                False,
                [apps / "Microsoft Edge.app", user_apps / "Microsoft Edge.app"],
                ["microsoft-edge"],
            ),
        ]
    else:
        specs = [
            (
                "firefox",
                "Firefox",
                "xpi",
                True,
                [Path("/usr/bin/firefox"), Path("/snap/bin/firefox")],
                ["firefox", "firefox-esr"],
            ),
            (
                "chrome",
                "Google Chrome",
                "crx",
                False,
                [Path("/usr/bin/google-chrome"), Path("/usr/bin/chromium")],
                ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"],
            ),
            (
                "brave",
                "Brave",
                "crx",
                False,
                [Path("/usr/bin/brave-browser"), Path("/snap/bin/brave")],
                ["brave-browser", "brave"],
            ),
            (
                "edge",
                "Microsoft Edge",
                "crx",
                False,
                [Path("/usr/bin/microsoft-edge")],
                ["microsoft-edge", "microsoft-edge-stable"],
            ),
        ]

    results: list[dict[str, Any]] = []
    for browser_id, name, ext_type, native_supported, paths, binaries in specs:
        found_path = _first_existing(paths)
        if found_path is None:
            for binary in binaries:
                located = shutil.which(binary)
                if located is not None:
                    found_path = located
                    break
        results.append(
            {
                "id": browser_id,
                "name": name,
                "installed": found_path is not None,
                "path": _sanitize_display_path(found_path),
                "extension_type": ext_type,
                "native_host_supported": native_supported,
            }
        )
    return results


def _resolve_sidecar_dir(project_root: Path) -> Path:
    nested = project_root / "asr-sidecar"
    if (nested / "asr_sidecar").is_dir():
        return nested
    return project_root


def _firefox_manifest_path() -> Path:
    if sys.platform == "darwin":
        return (
            Path.home()
            / "Library"
            / "Application Support"
            / "Mozilla"
            / "NativeMessagingHosts"
            / f"{NATIVE_HOST_NAME}.json"
        )
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return local / "PinyinStream" / f"{NATIVE_HOST_NAME}.json"
    return Path.home() / ".mozilla" / "native-messaging-hosts" / f"{NATIVE_HOST_NAME}.json"


def is_firefox_native_host_registered() -> bool:
    if sys.platform == "win32":
        try:
            winreg: Any = importlib.import_module("winreg")
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WINDOWS_FIREFOX_REG_PATH) as key:
                val, _ = winreg.QueryValueEx(key, "")
            return isinstance(val, str) and bool(val.strip()) and Path(val).exists()
        except OSError:
            return False
    return _firefox_manifest_path().exists()


def register_firefox_native_host(project_root: Path) -> dict[str, Any]:
    sidecar_dir = _resolve_sidecar_dir(project_root).resolve()
    manifest_path = _firefox_manifest_path()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    if sys.platform == "win32":
        venv_python = sidecar_dir / ".venv" / "Scripts" / "python.exe"
        launcher_path = sidecar_dir / "native-host-launcher.bat"
        py_cmd = str(venv_python) if venv_python.exists() else sys.executable
        safe_dir = _validate_launcher_path(str(sidecar_dir), _FORBIDDEN_WIN_BATCH_CHARS)
        safe_py = _validate_launcher_path(py_cmd, _FORBIDDEN_WIN_BATCH_CHARS)
        bat_lines = (
            "@echo off\r\n"
            "chcp 65001 >nul\r\n"
            f'cd /d "{safe_dir}"\r\n'
            f'"{safe_py}" -m asr_sidecar.native_host %*\r\n'
        )
        launcher_path.write_text(bat_lines, encoding="utf-8")
    else:
        venv_python = sidecar_dir / ".venv" / "bin" / "python"
        launcher_path = sidecar_dir / "native-host-launcher.sh"
        py_cmd = str(venv_python) if venv_python.exists() else sys.executable
        safe_dir = _validate_launcher_path(str(sidecar_dir), _FORBIDDEN_POSIX_SH_CHARS)
        safe_py = _validate_launcher_path(py_cmd, _FORBIDDEN_POSIX_SH_CHARS)
        sh_lines = (
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            f'cd "{safe_dir}"\n'
            f'exec "{safe_py}" -m asr_sidecar.native_host "$@"\n'
        )
        launcher_path.write_text(sh_lines, encoding="utf-8")
        mode = launcher_path.stat().st_mode
        launcher_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    manifest_payload: dict[str, Any] = {
        "name": NATIVE_HOST_NAME,
        "description": "Pinyin Stream Local Multi-Language ASR Sidecar Launcher",
        "path": str(launcher_path),
        "type": "stdio",
        "allowed_extensions": list(ALLOWED_FIREFOX_EXTENSIONS),
    }
    manifest_path.write_text(
        json.dumps(manifest_payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    registry_key: str | None = None
    if sys.platform == "win32":
        winreg: Any = importlib.import_module("winreg")
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, WINDOWS_FIREFOX_REG_PATH) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest_path))
        registry_key = rf"HKCU\{WINDOWS_FIREFOX_REG_PATH}"

    return {
        "ok": True,
        "host_name": NATIVE_HOST_NAME,
        "platform": sys.platform,
        "manifest_path": str(manifest_path),
        "launcher_path": str(launcher_path),
        "registry_key": registry_key,
    }


def detect_gpu_info() -> dict[str, Any]:
    if shutil.which("nvidia-smi") is not None:
        has_whisper = importlib.util.find_spec("faster_whisper") is not None
        detail = (
            "NVIDIA GPU detected (faster-whisper CUDA ready)"
            if has_whisper
            else "NVIDIA GPU detected (optional faster-whisper CUDA extra available)"
        )
        return {"available": True, "provider": "cuda", "detail": detail}
    if sys.platform == "darwin" and platform.machine().lower() in ("arm64", "aarch64"):
        return {
            "available": True,
            "provider": "apple-silicon",
            "detail": "Apple Silicon detected (CoreML / CPU fast path)",
        }
    return {
        "available": False,
        "provider": "cpu",
        "detail": "CPU mode (SenseVoice int8 runs fast on CPU)",
    }


def build_setup_status(
    *,
    models_root: Path,
    host: str,
    port: int,
    engine_name: str,
    cedict_ready: bool,
    cedict_entries: int,
    ja_ready: bool,
    ja_entries: int,
    ko_ready: bool,
    ko_entries: int,
    extension_connected_clients: int,
    anki_url: str,
    version: str = "3.2.0",
) -> dict[str, Any]:
    sv_dir = models_root / SENSEVOICE_DIR_NAME
    sensevoice_ready = (sv_dir / "model.int8.onnx").exists() and (sv_dir / "tokens.txt").exists()
    silero_ready = (models_root / "silero_vad.onnx").exists()
    browsers = detect_installed_browsers()
    native_host_registered = is_firefox_native_host_registered()
    anki = _probe_anki(anki_url)
    gpu = detect_gpu_info()

    steps: list[dict[str, Any]] = [
        {
            "id": "engine",
            "title": "Local ASR Engine & CJK Dictionaries",
            "done": True,
            "optional": False,
            "detail": (
                f"Sidecar v{version} listening on {host}:{port} "
                f"(ZH={cedict_entries}, JA={ja_entries}, KO={ko_entries} entries)"
            ),
        },
        {
            "id": "native_host",
            "title": "Register Browser Native Host",
            "done": native_host_registered,
            "optional": False,
            "detail": (
                "Firefox native messaging host registered"
                if native_host_registered
                else "Click Register Browser Native Host for 1-click auto-start"
            ),
        },
        {
            "id": "extension",
            "title": "Connect Browser Extension",
            "done": extension_connected_clients > 0,
            "optional": False,
            "detail": (
                f"{extension_connected_clients} active extension client(s) connected"
                if extension_connected_clients > 0
                else "Open any supported drama/video page with the PinyinStream extension installed"
            ),
        },
        {
            "id": "anki",
            "title": "Connect AnkiConnect (Optional)",
            "done": bool(anki["reachable"]),
            "optional": True,
            "detail": str(anki["detail"]),
        },
    ]

    return {
        "ok": True,
        "version": version,
        "os": {
            "platform": sys.platform,
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "engine": {
            "ready": True,
            "name": engine_name,
            "host": host,
            "port": port,
            "sensevoice_ready": sensevoice_ready,
            "silero_vad_ready": silero_ready,
        },
        "dictionaries": {
            "zh": {
                "name": "CC-CEDICT",
                "ready": True,
                "full_loaded": cedict_ready,
                "entries": cedict_entries,
            },
            "ja": {
                "name": "JMdict",
                "ready": True,
                "full_loaded": ja_ready,
                "entries": ja_entries,
            },
            "ko": {
                "name": "KengDic",
                "ready": True,
                "full_loaded": ko_ready,
                "entries": ko_entries,
            },
        },
        "browsers": browsers,
        "native_host_registered": native_host_registered,
        "extension_connected_clients": extension_connected_clients,
        "anki": anki,
        "gpu": gpu,
        "steps": steps,
    }


def render_setup_html() -> str:
    return """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>PinyinStream v3.2 — Live Guided Setup</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #0b0f17;
      --card: #121927;
      --border: #233049;
      --text: #e8eefc;
      --muted: #93a4c3;
      --ok: #22c55e;
      --warn: #f59e0b;
      --accent: #38bdf8;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: radial-gradient(circle at top, #132038 0%, var(--bg) 60%);
      color: var(--text);
      min-height: 100vh;
      padding: 32px 16px;
    }
    .wrap { max-width: 780px; margin: 0 auto; }
    header {
      display: flex; justify-content: space-between; align-items: center;
      gap: 12px; margin-bottom: 24px;
    }
    h1 { margin: 0; font-size: 1.5rem; letter-spacing: -0.02em; }
    .pill {
      display: inline-flex; align-items: center; gap: 8px;
      padding: 6px 12px; border-radius: 999px; font-size: 0.82rem;
      background: rgba(56, 189, 248, 0.12); border: 1px solid rgba(56, 189, 248, 0.35);
      color: var(--accent);
    }
    .grid { display: grid; gap: 14px; }
    .card {
      background: var(--card); border: 1px solid var(--border); border-radius: 14px;
      padding: 18px 20px; display: flex; align-items: flex-start; gap: 14px;
      transition: border-color 0.2s ease;
    }
    .card.done { border-color: rgba(34, 197, 94, 0.45); }
    .badge {
      width: 28px; height: 28px; border-radius: 50%; flex-shrink: 0;
      display: flex; align-items: center; justify-content: center;
      font-weight: 700; font-size: 0.85rem;
      background: rgba(147, 164, 195, 0.16); color: var(--muted); border: 1px solid var(--border);
    }
    .card.done .badge {
      background: rgba(34, 197, 94, 0.18); color: var(--ok);
      border-color: rgba(34, 197, 94, 0.55);
    }
    .body { flex: 1; min-width: 0; }
    .title {
      font-weight: 600; font-size: 1rem; margin-bottom: 4px;
      display: flex; align-items: center; gap: 8px;
    }
    .tag {
      font-size: 0.72rem; padding: 2px 7px; border-radius: 6px;
      background: rgba(147, 164, 195, 0.15); color: var(--muted);
    }
    .detail { color: var(--muted); font-size: 0.9rem; line-height: 1.45; }
    .actions { margin-top: 12px; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
    button {
      background: linear-gradient(135deg, #0ea5e9, #2563eb); color: #fff; border: 0;
      border-radius: 9px; padding: 9px 14px; font-weight: 600; font-size: 0.88rem;
      cursor: pointer;
    }
    button:disabled { opacity: 0.6; cursor: wait; }
    .meta {
      margin-top: 20px; padding: 16px 18px; border-radius: 14px;
      background: rgba(18, 25, 39, 0.75); border: 1px solid var(--border);
      display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px;
      font-size: 0.84rem;
    }
    .meta-k {
      color: var(--muted); font-size: 0.75rem;
      text-transform: uppercase; letter-spacing: 0.05em;
    }
    .meta-v { margin-top: 4px; font-weight: 600; }
    .msg { font-size: 0.84rem; color: var(--ok); }
    .msg.err { color: #f87171; }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>PinyinStream Live Setup</h1>
        <div class="detail">Automatic 4-step health checklist · polls every 2 seconds</div>
      </div>
      <div class="pill" id="ver-pill">Checking sidecar…</div>
    </header>

    <div class="grid" id="steps"></div>

    <div class="meta" id="meta"></div>
  </div>

  <script>
    let registerMsg = "";
    let registerErr = false;

    function esc(s) {
      return String(s).replace(/[&<>"']/g, (c) => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
      })[c]);
    }

    async function registerBrowsers(btn) {
      btn.disabled = true;
      registerMsg = "Registering native host…";
      registerErr = false;
      try {
        const resp = await fetch("/api/setup/register-browsers", { method: "POST" });
        const data = await resp.json();
        if (data.ok) {
          registerMsg = "Registered: " + data.manifest_path;
          registerErr = false;
        } else {
          registerMsg = data.error || "Registration failed";
          registerErr = true;
        }
      } catch (err) {
        registerMsg = String(err);
        registerErr = true;
      } finally {
        btn.disabled = false;
        await pollStatus();
      }
    }

    function render(data) {
      document.getElementById("ver-pill").textContent =
        "v" + data.version + " · " + data.os.system + " (" + data.os.machine + ")";

      const stepsEl = document.getElementById("steps");
      stepsEl.innerHTML = data.steps.map((step, idx) => {
        const done = Boolean(step.done);
        const msgSpan = registerMsg
          ? `<span class="msg ${registerErr ? "err" : ""}">${esc(registerMsg)}</span>`
          : "";
        const actionHtml = step.id === "native_host"
          ? `<div class="actions">
               <button id="reg-btn" type="button">Register Browser Native Host</button>
               ${msgSpan}
             </div>`
          : "";
        return `
          <div class="card ${done ? "done" : ""}">
            <div class="badge">${done ? "✓" : idx + 1}</div>
            <div class="body">
              <div class="title">
                <span>${esc(step.title)}</span>
                ${step.optional ? '<span class="tag">Optional</span>' : ""}
              </div>
              <div class="detail">${esc(step.detail)}</div>
              ${actionHtml}
            </div>
          </div>
        `;
      }).join("");

      const regBtn = document.getElementById("reg-btn");
      if (regBtn) {
        regBtn.addEventListener("click", () => registerBrowsers(regBtn));
      }

      const installedBrowsers = (data.browsers || [])
        .filter((b) => b.installed)
        .map((b) => b.name)
        .join(", ") || "None detected";
      const dicts = data.dictionaries || {};
      const dictSummary = ["zh", "ja", "ko"]
        .map((k) => {
          const d = dicts[k];
          if (!d) return "";
          const badge = d.full_loaded ? "full" : "core";
          return `${k.toUpperCase()} ${d.name} (${badge})`;
        })
        .filter(Boolean)
        .join(" · ");

      const extClients = esc(data.extension_connected_clients) + " connected";
      document.getElementById("meta").innerHTML = `
        <div>
          <div class="meta-k">Detected Browsers</div>
          <div class="meta-v">${esc(installedBrowsers)}</div>
        </div>
        <div>
          <div class="meta-k">Dictionaries</div>
          <div class="meta-v">${esc(dictSummary)}</div>
        </div>
        <div>
          <div class="meta-k">Compute</div>
          <div class="meta-v">${esc(data.gpu.detail)}</div>
        </div>
        <div>
          <div class="meta-k">Extension Clients</div>
          <div class="meta-v">${extClients}</div>
        </div>
      `;
    }

    async function pollStatus() {
      try {
        const resp = await fetch("/api/setup/status", { cache: "no-store" });
        if (!resp.ok) return;
        const data = await resp.json();
        render(data);
      } catch (_err) {}
    }

    pollStatus();
    setInterval(pollStatus, 2000);
  </script>
</body>
</html>
"""
