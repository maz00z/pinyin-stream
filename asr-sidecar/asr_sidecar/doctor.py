from __future__ import annotations

import importlib
import importlib.metadata
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, cast

from .engine import is_wasapi_available
from .media import ffmpeg_source_label, resolve_ffmpeg_binary
from .models import SENSEVOICE_DIR_NAME
from .native_host import is_port_listening


def _probe_yt_dlp() -> dict[str, Any]:
    try:
        mod: Any = importlib.import_module("yt_dlp")
    except Exception as exc:
        return {"ok": False, "version": "", "detail": f"missing ({exc})"}

    version_mod: Any = getattr(mod, "version", None)
    raw_version = getattr(version_mod, "__version__", None)
    if isinstance(raw_version, str) and raw_version.strip():
        version = raw_version.strip()
    else:
        try:
            version = importlib.metadata.version("yt-dlp")
        except importlib.metadata.PackageNotFoundError:
            version = "unknown"
    return {"ok": True, "version": version, "detail": f"yt-dlp {version}"}


def _probe_anki(anki_url: str) -> dict[str, Any]:
    payload = json.dumps({"action": "version", "version": 6}).encode("utf-8")
    request = urllib.request.Request(
        anki_url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=1.0) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        data: Any = json.loads(raw)
        if isinstance(data, dict):
            payload_dict = cast(dict[str, Any], data)
            if payload_dict.get("error") is None:
                ver = payload_dict.get("result")
                return {
                    "reachable": True,
                    "url": anki_url,
                    "version": ver,
                    "detail": f"reachable at {anki_url} (API v{ver})",
                }
            err: Any = payload_dict.get("error")
        else:
            err = "unexpected response"
        return {
            "reachable": False,
            "url": anki_url,
            "version": None,
            "detail": f"error from {anki_url} ({err})",
        }
    except (urllib.error.URLError, ConnectionError, TimeoutError, OSError, ValueError):
        return {
            "reachable": False,
            "url": anki_url,
            "version": None,
            "detail": f"not reachable at {anki_url} (optional; clips save locally)",
        }


def run_doctor(
    models_root: Path,
    port: int = 8766,
    anki_url: str = "http://127.0.0.1:8765",
) -> dict[str, Any]:
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 12)

    ffmpeg_source = ffmpeg_source_label()
    ffmpeg_bin = resolve_ffmpeg_binary()
    ffmpeg_ok = ffmpeg_source != "missing"

    yt_dlp_info = _probe_yt_dlp()

    sv_dir = models_root / SENSEVOICE_DIR_NAME
    sv_model = sv_dir / "model.int8.onnx"
    sv_tokens = sv_dir / "tokens.txt"
    silero_vad = models_root / "silero_vad.onnx"
    sensevoice_present = sv_model.exists() and sv_tokens.exists()
    silero_present = silero_vad.exists()
    models_ok = sensevoice_present and silero_present

    cedict_path = models_root / "cedict_ts.u8"
    cedict_present = cedict_path.exists()

    wasapi_available = is_wasapi_available()
    is_windows = sys.platform == "win32"
    if wasapi_available:
        wasapi_detail = "available (Windows WASAPI loopback via pyaudiowpatch)"
    elif is_windows:
        wasapi_detail = "unavailable (pyaudiowpatch missing; VOD lookahead still works)"
    else:
        wasapi_detail = f"not applicable on {sys.platform} (VOD lookahead works cross-platform)"

    port_listening = is_port_listening("127.0.0.1", port)
    port_detail = (
        f"listening on 127.0.0.1:{port} (sidecar already running)"
        if port_listening
        else f"127.0.0.1:{port} is free (sidecar not running)"
    )

    anki_info = _probe_anki(anki_url)

    return {
        "ok": py_ok and ffmpeg_ok and bool(yt_dlp_info["ok"]),
        "python": {
            "ok": py_ok,
            "version": py_ver,
            "platform": sys.platform,
            "executable": sys.executable,
        },
        "ffmpeg": {
            "ok": ffmpeg_ok,
            "source": ffmpeg_source,
            "binary": ffmpeg_bin,
        },
        "yt_dlp": yt_dlp_info,
        "models": {
            "ok": models_ok,
            "models_root": str(models_root),
            "sensevoice_present": sensevoice_present,
            "silero_vad_present": silero_present,
        },
        "cedict": {
            "ok": cedict_present,
            "present": cedict_present,
            "path": str(cedict_path),
        },
        "wasapi": {
            "available": wasapi_available,
            "platform": sys.platform,
            "detail": wasapi_detail,
        },
        "sidecar_port": {
            "port": port,
            "listening": port_listening,
            "detail": port_detail,
        },
        "anki_connect": anki_info,
    }


def format_doctor_report(report: dict[str, Any]) -> str:
    py = report["python"]
    ffmpeg = report["ffmpeg"]
    yt_dlp = report["yt_dlp"]
    models = report["models"]
    cedict = report["cedict"]
    wasapi = report["wasapi"]
    sidecar_port = report["sidecar_port"]
    anki = report["anki_connect"]

    models_parts: list[str] = [
        f"SenseVoice={'ready' if models['sensevoice_present'] else 'missing'}",
        f"SileroVAD={'ready' if models['silero_vad_present'] else 'missing'}",
    ]
    rows: list[tuple[str, str, str]] = [
        (
            "OK" if py["ok"] else "FAIL",
            "Python",
            f"{py['version']} ({py['platform']})",
        ),
        (
            "OK" if ffmpeg["ok"] else "FAIL",
            "ffmpeg",
            f"{ffmpeg['source']} ({ffmpeg['binary']})" if ffmpeg["ok"] else "missing",
        ),
        (
            "OK" if yt_dlp["ok"] else "FAIL",
            "yt-dlp",
            str(yt_dlp["detail"]),
        ),
        (
            "OK" if models["ok"] else "WARN",
            "ASR Models",
            ", ".join(models_parts) + f" ({models['models_root']})",
        ),
        (
            "OK" if cedict["ok"] else "WARN",
            "CC-CEDICT",
            f"present ({cedict['path']})"
            if cedict["present"]
            else f"missing; auto-downloads on start ({cedict['path']})",
        ),
        (
            "OK" if wasapi["available"] else "INFO",
            "Live WASAPI",
            str(wasapi["detail"]),
        ),
        (
            "INFO",
            "Sidecar Port",
            str(sidecar_port["detail"]),
        ),
        (
            "OK" if anki["reachable"] else "INFO",
            "AnkiConnect",
            str(anki["detail"]),
        ),
    ]

    lines = [
        "pinyin-stream doctor",
        "-" * 72,
    ]
    for status, label, detail in rows:
        lines.append(f"[{status:<4}] {label:<14} {detail}")
    lines.append("-" * 72)
    summary = "Core runtime ready." if report["ok"] else "Action required on [FAIL] checks."
    lines.append(f"Summary: {summary}")
    return "\n".join(lines)
