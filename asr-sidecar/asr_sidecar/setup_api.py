from __future__ import annotations

import importlib
import importlib.util
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

from .doctor import _probe_anki  # pyright: ignore[reportPrivateUsage]
from .models import SENSEVOICE_DIR_NAME

NATIVE_HOST_NAME = "pinyin_stream_host"
WINDOWS_FIREFOX_REG_PATH = rf"Software\Mozilla\NativeMessagingHosts\{NATIVE_HOST_NAME}"


def _sanitize_display_path(raw_path: str | None) -> str | None:
    if not raw_path:
        return None
    return Path(raw_path).name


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
    version: str = "3.3.0",
) -> dict[str, Any]:
    sv_dir = models_root / SENSEVOICE_DIR_NAME
    sensevoice_ready = (sv_dir / "model.int8.onnx").exists() and (sv_dir / "tokens.txt").exists()
    silero_ready = (models_root / "silero_vad.onnx").exists()
    models_ready = sensevoice_ready and silero_ready
    browsers = detect_installed_browsers()
    native_host_registered = is_firefox_native_host_registered()
    anki = _probe_anki(anki_url)
    gpu = detect_gpu_info()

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
            "ready": models_ready,
            "models_ready": models_ready,
            "name": engine_name,
            "host": host,
            "port": port,
            "sensevoice_ready": sensevoice_ready,
            "silero_vad_ready": silero_ready,
        },
        "dictionaries": {
            "zh": {
                "name": "CC-CEDICT",
                "ready": cedict_entries > 0,
                "full_loaded": cedict_ready,
                "entries": cedict_entries,
            },
            "ja": {
                "name": "JMdict",
                "ready": ja_entries > 0,
                "full_loaded": ja_ready,
                "entries": ja_entries,
            },
            "ko": {
                "name": "KengDic",
                "ready": ko_entries > 0,
                "full_loaded": ko_ready,
                "entries": ko_entries,
            },
        },
        "browsers": browsers,
        "native_host_registered": native_host_registered,
        "extension_connected_clients": extension_connected_clients,
        "anki": anki,
        "gpu": gpu,
    }
