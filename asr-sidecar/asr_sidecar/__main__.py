from __future__ import annotations

import argparse
import asyncio
import contextlib
import inspect
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from .doctor import format_doctor_report, run_doctor
from .engine import LiveModeChoice
from .evals import (
    format_asr_eval_markdown,
    format_eval_markdown,
    load_nlp_eval_report,
    run_asr_eval,
    run_nlp_eval,
)
from .media import AudioFilterMode
from .models import SENSEVOICE_DIR_NAME, ensure_models, ensure_streaming_models
from .security import resolve_data_dir
from .server import AsrWebSocketServer
from .transcriber import EngineChoice


def _safe_print(text: str) -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(reconfigure):
        with contextlib.suppress(Exception):
            reconfigure(encoding="utf-8", errors="replace")
    try:
        print(text, flush=True)
    except UnicodeEncodeError:
        encoded = text.encode("ascii", errors="replace").decode("ascii")
        print(encoded, flush=True)


def resolve_models_dir(
    explicit: Path | None,
    sidecar_root: Path,
    data_dir: Path,
) -> Path:
    if explicit is not None:
        return explicit.expanduser().resolve()
    repo_models = sidecar_root / "models"
    if repo_models.is_dir():
        markers = (
            repo_models / SENSEVOICE_DIR_NAME,
            repo_models / "silero_vad.onnx",
            repo_models / "cedict_ts.u8",
            repo_models / "jmdict_index.json",
            repo_models / "kengdic.tsv",
        )
        if any(marker.exists() for marker in markers):
            return repo_models.resolve()
    return (data_dir / "models").resolve()


def _call_with_supported_kwargs(fn: Callable[..., Any], **kwargs: Any) -> Any:
    params = inspect.signature(fn).parameters
    accepts_var_kw = any(
        param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()
    )
    if accepts_var_kw:
        filtered = {key: val for key, val in kwargs.items() if val is not None}
    else:
        filtered = {
            key: val for key, val in kwargs.items() if key in params and val is not None
        }
    return fn(**filtered)


def main() -> None:
    default_sidecar_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(
        description="Local Windows WASAPI loopback + Mandarin ASR HTTP/WS sidecar"
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=["doctor", "eval"],
        default=None,
        help="Optional subcommand ('doctor' runs diagnostics; 'eval' runs CJK NLP/ASR benchmarks)",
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
        "--compute-type",
        default=None,
        help="Optional faster-whisper compute type for ASR evaluation (e.g. float16, int8_float16)",
    )
    parser.add_argument(
        "--live-mode",
        choices=["sensevoice", "streaming"],
        default="sensevoice",
        help="Live WASAPI loopback decoder mode (default: sensevoice)",
    )
    parser.add_argument(
        "--audio-filter",
        choices=["none", "bandpass", "dynaudnorm", "speech"],
        default="none",
        help="Optional ffmpeg audio pre-filter for lookahead/eval decoding (default: none)",
    )
    parser.add_argument(
        "--vad",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Enable or disable VAD filtering during ASR evaluation",
    )
    parser.add_argument(
        "--nlp-mode",
        default=None,
        help="Optional NLP mode forwarded to NLP evaluation",
    )
    parser.add_argument(
        "--enable-live-audio",
        action="store_true",
        default=False,
        help="Start live WASAPI speaker-loopback ASR on boot (default: off; opt-in via UI)",
    )
    parser.add_argument(
        "--auth-token",
        default=None,
        help="Explicit Bearer token (defaults to persisted token in data_dir/auth.token)",
    )
    parser.add_argument(
        "--no-loopback-auth",
        action="store_true",
        default=False,
        help="Disable Bearer authentication on loopback binds (dev/testing only)",
    )
    parser.add_argument(
        "--allow-origin",
        action="append",
        default=[],
        help="Additional trusted Origin header allowed by CORS and WebSocket checks (repeatable)",
    )
    parser.add_argument(
        "--allow-local-media",
        action="store_true",
        default=False,
        help="Allow fetching media streams from loopback or private network addresses",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Persistent OS data directory for auth.token, clips vault, and cache",
    )
    parser.add_argument(
        "--models-dir",
        type=Path,
        default=None,
        help="Optional override for models and dictionary directory",
    )
    parser.add_argument(
        "--download-only",
        action="store_true",
        help="Download and verify required ASR + Silero VAD models, then exit",
    )
    parser.add_argument(
        "--suite",
        type=Path,
        default=default_sidecar_root / "evals" / "golden_nlp_suite.json",
        help="Path to golden NLP evaluation suite JSON (for 'eval' subcommand)",
    )
    parser.add_argument(
        "--version-tag",
        default="dev",
        help="Version tag recorded in evaluation reports (e.g. v3.0.0-baseline)",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="Optional output path for structured JSON evaluation report",
    )
    parser.add_argument(
        "--md-out",
        type=Path,
        default=None,
        help="Optional output path for Markdown evaluation scorecard",
    )
    parser.add_argument(
        "--compare-baseline",
        type=Path,
        default=None,
        help="Optional prior NLP JSON report path to render a before/after delta scorecard",
    )
    parser.add_argument(
        "--asr-manifest",
        type=Path,
        default=None,
        help="Optional local private ASR manifest JSON to run CER/WER/RTF evaluation",
    )
    parser.add_argument(
        "--eval-engines",
        default="sensevoice",
        help="Comma-separated ASR engines for --asr-manifest eval (default: sensevoice)",
    )
    parser.add_argument(
        "--eval-filters",
        default=None,
        help="Comma-separated audio filters for --asr-manifest eval",
    )
    args = parser.parse_args()

    data_dir = resolve_data_dir(args.data_dir)
    models_dir = resolve_models_dir(args.models_dir, default_sidecar_root, data_dir)

    if args.command == "doctor" or args.doctor:
        report = run_doctor(
            models_root=models_dir,
            port=args.port,
            anki_url=str(args.anki_url),
        )
        _safe_print(format_doctor_report(report))
        return

    if args.command == "eval":
        if args.asr_manifest is not None:
            engines = [item.strip() for item in str(args.eval_engines).split(",") if item.strip()]
            if args.eval_filters is not None:
                filters = [
                    item.strip() for item in str(args.eval_filters).split(",") if item.strip()
                ]
            elif args.audio_filter != "none":
                filters = [str(args.audio_filter)]
            else:
                filters = ["none", "speech"]
            asr_report = _call_with_supported_kwargs(
                run_asr_eval,
                models_root=models_dir,
                manifest_path=args.asr_manifest,
                engines=engines,
                audio_filters=filters,
                audio_filter=cast(AudioFilterMode, args.audio_filter),
                version_tag=str(args.version_tag),
                whisper_model=str(args.whisper_model),
                compute_type=str(args.compute_type) if args.compute_type is not None else None,
                vad=args.vad,
            )
            markdown = format_asr_eval_markdown(asr_report)
            if args.json_out is not None:
                args.json_out.parent.mkdir(parents=True, exist_ok=True)
                args.json_out.write_text(
                    asr_report.model_dump_json(indent=2) + "\n",
                    encoding="utf-8",
                )
            if args.md_out is not None:
                args.md_out.parent.mkdir(parents=True, exist_ok=True)
                args.md_out.write_text(markdown, encoding="utf-8")
            _safe_print(markdown)
            return

        nlp_report = _call_with_supported_kwargs(
            run_nlp_eval,
            models_root=models_dir,
            suite_path=args.suite,
            version_tag=str(args.version_tag),
            auto_download=False,
            nlp_mode=str(args.nlp_mode) if args.nlp_mode is not None else None,
        )
        baseline_report = (
            load_nlp_eval_report(args.compare_baseline)
            if args.compare_baseline is not None
            else None
        )
        markdown = format_eval_markdown(nlp_report, baseline=baseline_report)
        if args.json_out is not None:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(
                nlp_report.model_dump_json(indent=2) + "\n",
                encoding="utf-8",
            )
        if args.md_out is not None:
            args.md_out.parent.mkdir(parents=True, exist_ok=True)
            args.md_out.write_text(markdown, encoding="utf-8")
        _safe_print(markdown)
        return

    engine_choice = cast(EngineChoice, args.engine)
    live_mode = cast(LiveModeChoice, args.live_mode)
    audio_filter = cast(AudioFilterMode, args.audio_filter)

    if args.download_only:
        paths = ensure_models(models_dir)
        print(f"[asr-sidecar] Models ready: {paths.sensevoice_model} & {paths.silero_vad}")
        if live_mode == "streaming":
            stream_paths = ensure_streaming_models(models_dir)
            print(f"[asr-sidecar] Streaming model ready: {stream_paths.encoder}")
        return

    server = AsrWebSocketServer(
        models_root=models_dir,
        host=args.host,
        port=args.port,
        engine_name=engine_choice,
        whisper_model=str(args.whisper_model),
        live_mode=live_mode,
        enable_live_audio=bool(args.enable_live_audio),
        audio_filter=audio_filter,
        data_dir=data_dir,
        anki_url=str(args.anki_url),
        auth_token=str(args.auth_token) if args.auth_token else None,
        require_auth=not bool(args.no_loopback_auth),
        allow_origins=tuple(str(item) for item in args.allow_origin),
        allow_local_media=bool(args.allow_local_media),
    )
    try:
        asyncio.run(server.run())
    except KeyboardInterrupt:
        print("\n[asr-sidecar] Stopped.", flush=True)


if __name__ == "__main__":
    main()
