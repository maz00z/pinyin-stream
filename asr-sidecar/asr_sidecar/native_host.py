from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, BinaryIO, cast

from .security import resolve_data_dir

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8766
MAX_MESSAGE_BYTES = 1_048_576
_SIDECAR_CMDLINE_MARKERS = ("asr_sidecar", "pinyin-stream", "pinyin_stream")


def _sidecar_root() -> Path:
    return Path(__file__).resolve().parent.parent


def _pid_file(root: Path | None = None) -> Path:
    if root is not None:
        return root / ".sidecar.pid"
    data_dir = resolve_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir / "sidecar.pid"


def is_port_listening(host: str = DEFAULT_HOST, port: int = DEFAULT_PORT) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.35):
            return True
    except OSError:
        return False


def read_native_message(stream: BinaryIO) -> dict[str, Any] | None:
    raw_len = stream.read(4)
    if len(raw_len) < 4:
        return None
    msg_len = int(struct.unpack("<I", raw_len)[0])
    if msg_len == 0 or msg_len > MAX_MESSAGE_BYTES:
        return None
    raw_body = stream.read(msg_len)
    if len(raw_body) < msg_len:
        return None
    decoded: Any = json.loads(raw_body.decode("utf-8"))
    if not isinstance(decoded, dict):
        return None
    return cast(dict[str, Any], decoded)


def write_native_message(stream: BinaryIO, payload: dict[str, Any]) -> None:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    stream.write(struct.pack("<I", len(encoded)))
    stream.write(encoded)
    stream.flush()


def _resolve_python_executable(root: Path) -> list[str]:
    win_venv = root / ".venv" / "Scripts" / "python.exe"
    if win_venv.exists():
        return [str(win_venv)]
    posix_venv = root / ".venv" / "bin" / "python"
    if posix_venv.exists():
        return [str(posix_venv)]
    return [sys.executable]


def _read_saved_pid(root: Path | None = None) -> int | None:
    pid_path = _pid_file(root)
    if not pid_path.exists():
        return None
    try:
        pid = int(pid_path.read_text(encoding="utf-8").strip())
        return pid if pid > 0 else None
    except (OSError, ValueError):
        return None


def _cmdline_matches_sidecar(cmdline: str) -> bool:
    lowered = cmdline.strip().lower()
    if not lowered:
        return False
    return any(marker in lowered for marker in _SIDECAR_CMDLINE_MARKERS)


def _get_process_cmdline(pid: int) -> str | None:
    if pid <= 0:
        return None
    if os.name == "nt":
        shell = shutil.which("powershell.exe") or shutil.which("pwsh")
        if not shell:
            return None
        try:
            proc = subprocess.run(
                [
                    shell,
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    f"(Get-CimInstance Win32_Process -Filter 'ProcessId = {int(pid)}').CommandLine",
                ],
                capture_output=True,
                text=True,
                timeout=4,
                check=False,
            )
            if proc.returncode != 0:
                return None
            out = proc.stdout.strip()
            return out or None
        except (OSError, subprocess.SubprocessError):
            return None

    proc_cmdline = Path(f"/proc/{int(pid)}/cmdline")
    if proc_cmdline.exists():
        try:
            raw = proc_cmdline.read_bytes().replace(b"\x00", b" ")
            decoded = raw.decode("utf-8", errors="replace").strip()
            return decoded or None
        except OSError:
            return None

    try:
        proc = subprocess.run(
            ["ps", "-p", str(int(pid)), "-o", "command="],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0:
            return None
        out = proc.stdout.strip()
        return out or None
    except (OSError, subprocess.SubprocessError):
        return None


def _is_owned_sidecar_process(pid: int) -> bool:
    if pid <= 0 or pid == os.getpid():
        return False
    cmdline = _get_process_cmdline(pid)
    if cmdline is None:
        return False
    return _cmdline_matches_sidecar(cmdline)


def _spawn_sidecar(
    root: Path,
    port: int,
    engine: str,
    live_mode: str,
    pid_root: Path | None = None,
) -> int:
    python_cmd = _resolve_python_executable(root)
    cmd = [
        *python_cmd,
        "-m",
        "asr_sidecar",
        "--host",
        DEFAULT_HOST,
        "--port",
        str(port),
        "--engine",
        engine,
        "--live-mode",
        live_mode,
    ]
    log_dir = pid_root if pid_root is not None else resolve_data_dir()
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "sidecar-native.log"
    creationflags = (
        int(getattr(subprocess, "DETACHED_PROCESS", 0))
        | int(getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        | int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    )

    with log_path.open("ab") as log_file:
        if os.name == "nt":
            proc = subprocess.Popen(
                cmd,
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=log_file,
                creationflags=creationflags,
                close_fds=True,
            )
        else:
            proc = subprocess.Popen(
                cmd,
                cwd=str(root),
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=log_file,
                start_new_session=True,
                close_fds=True,
            )

    _pid_file(pid_root).write_text(str(proc.pid), encoding="utf-8")
    return proc.pid


def _stop_sidecar(root: Path | None = None) -> bool:
    pid_path = _pid_file(root)
    pid = _read_saved_pid(root)
    if pid is None:
        return False

    if not _is_owned_sidecar_process(pid):
        pid_path.unlink(missing_ok=True)
        return False

    stopped = False
    try:
        if os.name == "nt":
            proc = subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=5,
                check=False,
            )
            stopped = proc.returncode == 0
        else:
            os.kill(pid, signal.SIGTERM)
            stopped = True
    except OSError:
        stopped = False
    finally:
        pid_path.unlink(missing_ok=True)
    return stopped


def handle_native_command(
    message: dict[str, Any],
    root: Path | None = None,
) -> dict[str, Any]:
    spawn_root = root or _sidecar_root()
    cmd = str(message.get("command") or message.get("action") or "").strip().lower()
    raw_port = message.get("port", DEFAULT_PORT)
    port = int(raw_port) if isinstance(raw_port, (int, float, str)) else DEFAULT_PORT
    engine = str(message.get("engine") or "sensevoice")
    if engine not in ("sensevoice", "whisper-cuda"):
        engine = "sensevoice"
    live_mode = str(message.get("live_mode") or "sensevoice")
    if live_mode not in ("sensevoice", "streaming"):
        live_mode = "sensevoice"

    if cmd == "status":
        running = is_port_listening(DEFAULT_HOST, port)
        return {
            "ok": True,
            "running": running,
            "port": port,
            "pid": _read_saved_pid(root),
            "ws_url": f"ws://{DEFAULT_HOST}:{port}",
        }

    if cmd == "ensure_started":
        if is_port_listening(DEFAULT_HOST, port):
            return {
                "ok": True,
                "running": True,
                "already_running": True,
                "port": port,
                "pid": _read_saved_pid(root),
                "ws_url": f"ws://{DEFAULT_HOST}:{port}",
            }
        pid = _spawn_sidecar(
            spawn_root,
            port=port,
            engine=engine,
            live_mode=live_mode,
            pid_root=root,
        )
        deadline = time.monotonic() + 4.0
        ready = False
        while time.monotonic() < deadline:
            if is_port_listening(DEFAULT_HOST, port):
                ready = True
                break
            time.sleep(0.15)
        return {
            "ok": True,
            "running": ready,
            "starting": not ready,
            "already_running": False,
            "port": port,
            "pid": pid,
            "ws_url": f"ws://{DEFAULT_HOST}:{port}",
        }

    if cmd == "stop":
        stopped = _stop_sidecar(root)
        return {
            "ok": True,
            "stopped": stopped,
            "running": is_port_listening(DEFAULT_HOST, port),
            "port": port,
        }

    return {
        "ok": False,
        "error": f"Unknown command: {cmd or '(empty)'}",
    }


def main() -> None:
    stdin_bin = sys.stdin.buffer
    stdout_bin = sys.stdout.buffer
    while True:
        msg = read_native_message(stdin_bin)
        if msg is None:
            break
        try:
            response = handle_native_command(msg)
        except Exception as exc:
            response = {"ok": False, "error": str(exc)}
        write_native_message(stdout_bin, response)


if __name__ == "__main__":
    main()
