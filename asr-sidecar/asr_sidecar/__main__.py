from __future__ import annotations

import argparse
import asyncio
from pathlib import Path
from typing import cast

from .doctor import format_doctor_report, run_doctor
from .engine import LiveModeChoice
from .models import ensure_models, ensure_streaming_models
from .server import AsrWebSocketServer
from .transcriber import EngineChoice


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Local Windows WASAPI loopback + Mandarin ASR HTTP/WS sidecar"
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=["doctor"],
        default=None,
        help="Optional subcommand ('doctor' runs environment diagnostics and exits)",
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument(
        "--anki-url",
        default="http://127.0.0.1:8765",
        help="AnkiConnect HTTP endpoint (default: http://127.0.0.1:8765)",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        default=False,
        help="Run environment diagnostics and exit",
    )
    parser.add_argument(
        "--engine",
        choices=["sensevoice", "whisper-cuda"],
        default="sensevoice",
        help="Lookahead ASR backend (default: sensevoice)",
    )
    parser.add_argument(
        "--whisper-model",
        default="large-v3-turbo",
        help="faster-whisper model size when --engine whisper-cuda is selected",
    )
    parser.add_argument(
        "--live-mode",
        choices=["sensevoice", "streaming"],
        default="sensevoice",
        help="Live WASAPI loopback decoder mode (default: sensevoice)",
    )
    parser.add_argument(
        "--enable-live-audio",
        action="store_true",
        default=False,
        help="Start live WASAPI speaker-loopback ASR on boot (default: off; opt-in via UI)",
    )
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "models",
    )
    parser.add_argument(
        "--download-only",
        action="store_true",
        help="Download and verify required ASR + Silero VAD models, then exit",
    )
    args = parser.parse_args()

    if args.command == "doctor" or args.doctor:
        report = run_doctor(
            models_root=args.models_dir,
            port=args.port,
            anki_url=str(args.anki_url),
        )
        print(format_doctor_report(report), flush=True)
        return

    engine_choice = cast(EngineChoice, args.engine)
    live_mode = cast(LiveModeChoice, args.live_mode)

    if args.download_only:
        paths = ensure_models(args.models_dir)
        print(f"[asr-sidecar] Models ready: {paths.sensevoice_model} & {paths.silero_vad}")
        if live_mode == "streaming":
            stream_paths = ensure_streaming_models(args.models_dir)
            print(f"[asr-sidecar] Streaming model ready: {stream_paths.encoder}")
        return

    server = AsrWebSocketServer(
        models_root=args.models_dir,
        host=args.host,
        port=args.port,
        engine_name=engine_choice,
        whisper_model=str(args.whisper_model),
        live_mode=live_mode,
        enable_live_audio=bool(args.enable_live_audio),
    )
    try:
        asyncio.run(server.run())
    except KeyboardInterrupt:
        print("\n[asr-sidecar] Stopped.", flush=True)


if __name__ == "__main__":
    main()
