from __future__ import annotations

import asyncio
import contextlib
import json
import sqlite3
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from aiohttp import WSMsgType, web
from pydantic import ValidationError

from .clipper import SceneClipper
from .dictionary import CedictDictionary
from .engine import EngineConfig, LiveMandarinEngine, LiveModeChoice
from .japanese import JapaneseDictionary
from .korean import KoreanDictionary
from .languages import list_language_packs
from .lookahead import VodLookaheadEngine
from .media import AudioFilterMode
from .models import SENSEVOICE_DIR_NAME
from .protocol import (
    CaptionEvent,
    ClipRequest,
    HelloCommand,
    LookaheadCuesEvent,
    LookaheadStatusEvent,
    SaveClipWsCommand,
    SetLiveAudioCommand,
    StatusEvent,
    SyncPlaybackCommand,
    TabAudioControlCommand,
)
from .security import (
    WsTicketStore,
    cors_headers_for_origin,
    is_allowed_host_header,
    is_allowed_origin,
    is_loopback_host,
    load_or_create_auth_token,
    verify_bearer_token,
)
from .setup_api import build_setup_status
from .tab_audio import TabAudioDecoder, TabAudioPipeline
from .transcriber import EngineChoice

SIDECAR_VERSION = "3.2.1"
SCHEMA_VERSION = 2
MAX_CLIENT_QUEUE_SIZE = 64


@dataclass(eq=False)
class _WsClientSession:
    client_id: str
    ws: web.WebSocketResponse
    send_queue: asyncio.Queue[str]
    sender_task: asyncio.Task[None] | None = None
    tab_id: int | str | None = None
    frame_id: int | str | None = None
    session_id: str | None = None
    tab_audio: TabAudioPipeline | None = None


class AsrWebSocketServer:
    def __init__(
        self,
        models_root: Path,
        host: str = "127.0.0.1",
        port: int = 8766,
        engine_name: EngineChoice = "sensevoice",
        whisper_model: str = "large-v3-turbo",
        live_mode: LiveModeChoice = "sensevoice",
        enable_live_audio: bool = False,
        audio_filter: AudioFilterMode = "none",
        clips_dir: Path | None = None,
        data_dir: Path | None = None,
        anki_url: str = "http://127.0.0.1:8765",
        auto_download_dict: bool = True,
        tab_audio_decoder: TabAudioDecoder | None = None,
        auth_token: str | None = None,
        require_auth: bool = True,
        allow_origins: tuple[str, ...] = (),
        allow_local_media: bool = False,
    ) -> None:
        self._host = host
        self._port = port
        self._models_root = models_root
        self._data_dir = data_dir if data_dir is not None else models_root.parent
        self._anki_url = anki_url
        self._engine_name: EngineChoice = engine_name
        self._live_mode: LiveModeChoice = live_mode
        self._enable_live_audio: bool = enable_live_audio
        self._audio_filter: AudioFilterMode = audio_filter
        self._tab_audio_decoder = tab_audio_decoder
        self._extra_origins: frozenset[str] = frozenset(
            item.strip() for item in allow_origins if item.strip()
        )
        self._allow_local_media: bool = allow_local_media

        cleaned_token = auth_token.strip() if auth_token is not None else ""
        self._auth_token_path: Path | None = None
        if cleaned_token:
            self._auth_token: str | None = cleaned_token
        elif require_auth or not is_loopback_host(host):
            token, token_path, _created = load_or_create_auth_token(self._data_dir)
            self._auth_token = token
            self._auth_token_path = token_path
        else:
            self._auth_token = None

        self._ws_tickets = WsTicketStore(ttl_sec=30.0)
        self._live_audio_running: bool = False
        self._live_audio_lock = asyncio.Lock()
        self._clients: dict[str, _WsClientSession] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._seq = 0
        self._last_caption: CaptionEvent | None = None
        self._last_lookahead_status = LookaheadStatusEvent(
            episode_key="",
            state="idle",
            covered_until_sec=0.0,
            total_cues=0,
            detail="Waiting for video URL",
        )
        self._http_client_logged = False
        self._last_status = StatusEvent(
            state="ready",
            device_name="lookahead-only" if not enable_live_audio else "initializing",
            model_name=(
                "StreamingZipformer-zh-en"
                if live_mode == "streaming"
                else "SenseVoiceSmall-int8"
            ),
            detail=(
                "VOD Lookahead ready (live audio off)"
                if not enable_live_audio
                else "Loading models..."
            ),
        )
        self._engine = LiveMandarinEngine(
            config=EngineConfig(models_root=models_root, live_mode=live_mode),
            on_caption=self._handle_caption_threadsafe,
            on_status=self._handle_status_threadsafe,
        )
        self._lookahead = VodLookaheadEngine(
            models_root=models_root,
            cache_dir=self._data_dir / "cache",
            on_cues=self._handle_lookahead_cues_threadsafe,
            on_status=self._handle_lookahead_status_threadsafe,
            engine_name=engine_name,
            whisper_model=whisper_model,
            audio_filter=audio_filter,
            allow_local_media=allow_local_media,
        )
        self._dictionary = CedictDictionary(
            cedict_path=models_root / "cedict_ts.u8",
            auto_download=auto_download_dict,
        )
        self._ja_dictionary = JapaneseDictionary(
            models_root=models_root,
            auto_download=auto_download_dict,
        )
        self._ko_dictionary = KoreanDictionary(
            models_root=models_root,
            auto_download=auto_download_dict,
        )
        self._clipper = SceneClipper(
            clips_dir=clips_dir or (self._data_dir / "clips"),
            anki_url=anki_url,
            allow_local_media=allow_local_media,
        )

    @property
    def host(self) -> str:
        return self._host

    @property
    def port(self) -> int:
        return self._port

    @property
    def data_dir(self) -> Path:
        return self._data_dir

    @property
    def auth_token(self) -> str | None:
        return self._auth_token

    @property
    def auth_token_path(self) -> Path | None:
        return self._auth_token_path

    @property
    def dictionary(self) -> CedictDictionary:
        return self._dictionary

    @property
    def ja_dictionary(self) -> JapaneseDictionary:
        return self._ja_dictionary

    @property
    def ko_dictionary(self) -> KoreanDictionary:
        return self._ko_dictionary

    @property
    def clipper(self) -> SceneClipper:
        return self._clipper

    @property
    def live_audio_enabled(self) -> bool:
        return self._enable_live_audio

    @property
    def tab_audio_active(self) -> bool:
        return any(
            client.tab_audio is not None and client.tab_audio.is_active
            for client in self._clients.values()
        )

    def _models_ready(self) -> bool:
        sv_dir = self._models_root / SENSEVOICE_DIR_NAME
        return (
            (sv_dir / "model.int8.onnx").exists()
            and (sv_dir / "tokens.txt").exists()
            and (self._models_root / "silero_vad.onnx").exists()
        )

    async def set_live_audio(self, enabled: bool) -> None:
        async with self._live_audio_lock:
            if enabled:
                if not self._engine.is_available:
                    self._enable_live_audio = False
                    self._engine.start()
                    return
                self._enable_live_audio = True
                if not self._live_audio_running:
                    await asyncio.to_thread(self._engine.prepare)
                    await asyncio.to_thread(self._engine.start)
                    self._live_audio_running = True
                    print("[asr-sidecar] Live WASAPI speaker audio enabled", flush=True)
            else:
                self._enable_live_audio = False
                if self._live_audio_running:
                    await asyncio.to_thread(self._engine.stop)
                    self._live_audio_running = False
                    print("[asr-sidecar] Live WASAPI speaker audio disabled", flush=True)
                self._last_caption = None
                self._last_status = StatusEvent(
                    state="ready",
                    device_name="lookahead-only",
                    model_name=self._engine.model_name,
                    detail="VOD Lookahead ready (live audio off)",
                )
                self._broadcast_now(self._last_status.model_dump_json())

    def _enqueue_to_client(self, client: _WsClientSession, payload: str) -> None:
        if client.ws.closed:
            self._clients.pop(client.client_id, None)
            return
        try:
            client.send_queue.put_nowait(payload)
        except asyncio.QueueFull:
            self._clients.pop(client.client_id, None)
            loop = self._loop
            if loop is not None and not loop.is_closed():
                loop.create_task(self._close_slow_client(client))

    async def _close_slow_client(self, client: _WsClientSession) -> None:
        with contextlib.suppress(Exception):
            await client.ws.close(code=1008, message=b"Slow consumer")

    def _broadcast_now(self, payload: str) -> None:
        for client in list(self._clients.values()):
            self._enqueue_to_client(client, payload)

    def _enqueue_to_client_id(self, client_id: str, payload: str) -> None:
        client = self._clients.get(client_id)
        if client is not None:
            self._enqueue_to_client(client, payload)

    def _schedule_broadcast(self, payload: str) -> None:
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._broadcast_now, payload)

    def _schedule_client_message(self, client_id: str, payload: str) -> None:
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(self._enqueue_to_client_id, client_id, payload)

    def _handle_caption_threadsafe(self, event: CaptionEvent) -> None:
        if not self._enable_live_audio:
            return
        self._seq += 1
        self._last_caption = event
        self._schedule_broadcast(event.model_dump_json())

    def _handle_client_tab_caption_threadsafe(
        self,
        client_id: str,
        event: CaptionEvent,
    ) -> None:
        client = self._clients.get(client_id)
        if client is None or client.tab_audio is None or not client.tab_audio.is_active:
            return
        self._seq += 1
        self._schedule_client_message(client_id, event.model_dump_json())

    def _handle_client_tab_status_threadsafe(
        self,
        client_id: str,
        event: StatusEvent,
    ) -> None:
        self._schedule_client_message(client_id, event.model_dump_json())

    def _handle_status_threadsafe(self, event: StatusEvent) -> None:
        self._last_status = event
        self._schedule_broadcast(event.model_dump_json())

    def _handle_lookahead_cues_threadsafe(self, event: LookaheadCuesEvent) -> None:
        self._seq += 1
        self._schedule_broadcast(event.model_dump_json())

    def _handle_lookahead_status_threadsafe(self, event: LookaheadStatusEvent) -> None:
        self._last_lookahead_status = event
        self._schedule_broadcast(event.model_dump_json())

    def _effective_port(self, request: web.Request) -> int:
        transport = request.transport
        if transport is not None:
            sockname: Any = transport.get_extra_info("sockname")
            if isinstance(sockname, tuple):
                sock_tuple = cast(tuple[Any, ...], sockname)
                if len(sock_tuple) >= 2:
                    try:
                        bound = int(sock_tuple[1])
                        if bound > 0:
                            return bound
                    except (TypeError, ValueError):
                        pass
        if self._port > 0:
            return self._port
        return int(request.url.port or 0)

    def _health_payload(self) -> dict[str, Any]:
        return {
            "ok": True,
            "service": "pinyin-stream-sidecar",
            "version": SIDECAR_VERSION,
            "schema_version": SCHEMA_VERSION,
            "auth_required": self._auth_token is not None,
            "models_ready": self._models_ready(),
            "active_ws_clients": len(self._clients),
        }

    async def _handle_health(self, _request: web.Request) -> web.Response:
        return web.json_response(self._health_payload())

    async def _handle_root(self, request: web.Request) -> web.StreamResponse:
        if request.headers.get("Upgrade", "").lower() == "websocket":
            return await self._handle_ws(request)
        return web.json_response(self._health_payload())

    async def _handle_issue_ws_ticket(self, _request: web.Request) -> web.Response:
        ticket, expires_in_sec = self._ws_tickets.issue()
        return web.json_response(
            {
                "ok": True,
                "ticket": ticket,
                "expires_in_sec": expires_in_sec,
            }
        )

    async def _handle_state(self, _request: web.Request) -> web.Response:
        if not self._http_client_logged:
            self._http_client_logged = True
            print("[asr-sidecar] HTTP /state client connected", flush=True)
        status, cues = self._lookahead.get_snapshot()
        return web.json_response(
            {
                "seq": self._seq,
                "status": self._last_status.model_dump(),
                "caption": self._last_caption.model_dump() if self._last_caption else None,
                "lookahead_status": status.model_dump(),
                "lookahead_cues_count": len(cues),
                "dict_ready": self._dictionary.is_ready,
                "engine": self._engine_name,
                "audio_filter": self._audio_filter,
                "live_mode": self._live_mode,
                "live_audio_enabled": self._enable_live_audio,
                "tab_audio_active": self.tab_audio_active,
            }
        )

    async def _handle_languages(self, _request: web.Request) -> web.Response:
        packs = list_language_packs(
            cedict_ready=self._dictionary.is_ready,
            ja_ready=True,
            ko_ready=True,
        )
        return web.json_response(
            {
                "ok": True,
                "languages": [pack.model_dump() for pack in packs],
            }
        )

    async def _handle_dict(self, request: web.Request) -> web.Response:
        text = request.query.get("text", "")
        lang = request.query.get("lang", "zh").strip().lower() or "zh"
        if lang == "ja":
            self._ja_dictionary.start_background_load()
            segments = await asyncio.to_thread(self._ja_dictionary.segment_and_lookup, text)
            ready = self._ja_dictionary.is_ready
        elif lang == "ko":
            self._ko_dictionary.start_background_load()
            segments = await asyncio.to_thread(self._ko_dictionary.segment_and_lookup, text)
            ready = self._ko_dictionary.is_ready
        else:
            segments = await asyncio.to_thread(self._dictionary.segment_and_lookup, text)
            ready = self._dictionary.is_ready
        return web.json_response(
            {
                "ok": True,
                "language": lang,
                "ready": ready,
                "segments": [seg.model_dump() for seg in segments],
            }
        )

    async def _handle_setup_status(self, request: web.Request) -> web.Response:
        payload = await asyncio.to_thread(
            build_setup_status,
            models_root=self._models_root,
            host=self._host,
            port=self._effective_port(request),
            engine_name=self._engine_name,
            cedict_ready=self._dictionary.is_ready,
            cedict_entries=self._dictionary.entry_count,
            ja_ready=self._ja_dictionary.is_ready,
            ja_entries=self._ja_dictionary.entry_count,
            ko_ready=self._ko_dictionary.is_ready,
            ko_entries=self._ko_dictionary.entry_count,
            extension_connected_clients=len(self._clients),
            anki_url=self._anki_url,
            version=SIDECAR_VERSION,
        )
        return web.json_response(payload)

    async def _handle_post_clip(self, request: web.Request) -> web.Response:
        try:
            body: Any = await request.json()
        except Exception as exc:
            return web.json_response(
                {"ok": False, "error": f"Invalid JSON body: {exc}"},
                status=400,
            )

        try:
            clip_req = ClipRequest.model_validate(body)
        except ValidationError as exc:
            return web.json_response(
                {"ok": False, "error": str(exc)},
                status=400,
            )

        try:
            result = await asyncio.to_thread(self._clipper.save_clip, clip_req)
        except (sqlite3.IntegrityError, ValueError) as exc:
            return web.json_response(
                {"ok": False, "error": str(exc)},
                status=400,
            )
        return web.json_response(result.model_dump())

    async def _handle_get_clips(self, request: web.Request) -> web.Response:
        raw_limit = request.query.get("limit", "50")
        try:
            limit = max(1, min(200, int(raw_limit)))
        except ValueError:
            limit = 50
        clips, total = await asyncio.to_thread(self._clipper.list_clips, limit)
        return web.json_response(
            {
                "ok": True,
                "clips": [item.model_dump() for item in clips],
                "total": total,
            }
        )

    def _ensure_client_tab_audio(self, client: _WsClientSession) -> TabAudioPipeline:
        if client.tab_audio is None:
            cid = client.client_id
            client.tab_audio = TabAudioPipeline(
                models_root=self._models_root,
                on_caption=lambda ev, _cid=cid: self._handle_client_tab_caption_threadsafe(
                    _cid, ev
                ),
                on_status=lambda ev, _cid=cid: self._handle_client_tab_status_threadsafe(
                    _cid, ev
                ),
                decoder=self._tab_audio_decoder,
            )
        return client.tab_audio

    async def _handle_ws_message(self, client: _WsClientSession, raw: str) -> None:
        try:
            parsed: Any = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(parsed, dict):
            return

        data = cast(dict[str, Any], parsed)
        msg_type = data.get("type")
        if msg_type == "hello":
            try:
                hello_cmd = HelloCommand.model_validate(data)
            except ValidationError:
                return
            client.tab_id = hello_cmd.tab_id
            client.frame_id = hello_cmd.frame_id
            client.session_id = hello_cmd.session_id
            self._enqueue_to_client(
                client,
                json.dumps(
                    {
                        "type": "hello_ack",
                        "client_id": client.client_id,
                        "tab_id": client.tab_id,
                        "frame_id": client.frame_id,
                        "session_id": client.session_id,
                    },
                    ensure_ascii=False,
                ),
            )
        elif msg_type == "sync_playback":
            try:
                cmd = SyncPlaybackCommand.model_validate(data)
            except ValidationError:
                return
            await asyncio.to_thread(self._lookahead.sync_playback, cmd)
        elif msg_type == "set_live_audio":
            try:
                live_cmd = SetLiveAudioCommand.model_validate(data)
            except ValidationError:
                return
            await self.set_live_audio(live_cmd.enabled)
        elif msg_type == "tab_audio_control":
            try:
                tab_cmd = TabAudioControlCommand.model_validate(data)
            except ValidationError:
                return
            if tab_cmd.session_id is not None:
                client.session_id = tab_cmd.session_id
            if tab_cmd.active:
                pipeline = self._ensure_client_tab_audio(client)
                pipeline.start(
                    language=tab_cmd.language,
                    sample_rate=tab_cmd.sample_rate,
                )
            elif client.tab_audio is not None:
                await asyncio.to_thread(client.tab_audio.stop)
        elif msg_type == "save_clip":
            try:
                clip_cmd = SaveClipWsCommand.model_validate(data)
            except ValidationError as exc:
                self._enqueue_to_client(
                    client,
                    json.dumps(
                        {
                            "type": "clip_result",
                            "request_id": str(data.get("request_id", "")),
                            "ok": False,
                            "error": str(exc),
                        },
                        ensure_ascii=False,
                    ),
                )
                return
            try:
                result = await asyncio.to_thread(self._clipper.save_clip, clip_cmd.payload)
            except (sqlite3.IntegrityError, ValueError) as exc:
                self._enqueue_to_client(
                    client,
                    json.dumps(
                        {
                            "type": "clip_result",
                            "request_id": clip_cmd.request_id,
                            "ok": False,
                            "error": str(exc),
                        },
                        ensure_ascii=False,
                    ),
                )
                return
            self._enqueue_to_client(
                client,
                json.dumps(
                    {
                        "type": "clip_result",
                        "request_id": clip_cmd.request_id,
                        **result.model_dump(),
                    },
                    ensure_ascii=False,
                ),
            )

    async def _client_sender_loop(self, client: _WsClientSession) -> None:
        try:
            while not client.ws.closed:
                payload = await client.send_queue.get()
                await client.ws.send_str(payload)
        except (asyncio.CancelledError, ConnectionResetError, RuntimeError):
            return
        except Exception:
            self._clients.pop(client.client_id, None)

    async def _handle_ws(self, request: web.Request) -> web.WebSocketResponse:
        if self._loop is None or self._loop.is_closed():
            self._loop = asyncio.get_running_loop()
        ws = web.WebSocketResponse(heartbeat=30.0)
        await ws.prepare(request)

        client = _WsClientSession(
            client_id=uuid.uuid4().hex,
            ws=ws,
            send_queue=asyncio.Queue(maxsize=MAX_CLIENT_QUEUE_SIZE),
        )
        sender_task = asyncio.create_task(self._client_sender_loop(client))
        client.sender_task = sender_task
        self._clients[client.client_id] = client
        print(f"[asr-sidecar] WS client connected (total={len(self._clients)})", flush=True)
        try:
            self._enqueue_to_client(client, self._last_status.model_dump_json())
            self._enqueue_to_client(client, self._last_lookahead_status.model_dump_json())
            if self._enable_live_audio and self._last_caption is not None:
                self._enqueue_to_client(client, self._last_caption.model_dump_json())

            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    await self._handle_ws_message(client, str(msg.data))
                elif msg.type == WSMsgType.BINARY:
                    if (
                        isinstance(msg.data, (bytes, bytearray))
                        and client.tab_audio is not None
                    ):
                        client.tab_audio.feed_pcm16(bytes(msg.data))
                elif msg.type == WSMsgType.ERROR:
                    break
        finally:
            self._clients.pop(client.client_id, None)
            if client.tab_audio is not None and client.tab_audio.is_active:
                await asyncio.to_thread(client.tab_audio.stop)
            sender_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await sender_task
            print(
                f"[asr-sidecar] WS client disconnected (total={len(self._clients)})",
                flush=True,
            )
        return ws

    async def _on_app_cleanup(self, _app: web.Application) -> None:
        for client in list(self._clients.values()):
            if client.tab_audio is not None and client.tab_audio.is_active:
                await asyncio.to_thread(client.tab_audio.stop)
            if client.sender_task is not None:
                client.sender_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await client.sender_task
            with contextlib.suppress(Exception):
                await client.ws.close()
        self._clients.clear()

    def build_app(self) -> web.Application:
        @web.middleware
        async def _security_middleware(
            request: web.Request,
            handler: Callable[[web.Request], Awaitable[web.StreamResponse]],
        ) -> web.StreamResponse:
            effective_port = self._effective_port(request)
            host_header = request.headers.get("Host")
            if not is_allowed_host_header(
                host_header,
                bind_host=self._host,
                port=effective_port,
            ):
                return web.json_response(
                    {"ok": False, "error": "Host header not allowed"},
                    status=403,
                    headers={"Cache-Control": "no-store"},
                )

            origin = request.headers.get("Origin")
            if origin is not None and origin != "" and not is_allowed_origin(
                origin,
                port=effective_port,
                extra_origins=self._extra_origins,
            ):
                return web.json_response(
                    {"ok": False, "error": "Origin not allowed"},
                    status=403,
                    headers={"Cache-Control": "no-store"},
                )

            cors_headers = cors_headers_for_origin(
                origin,
                port=effective_port,
                extra_origins=self._extra_origins,
            )

            if request.method == "OPTIONS":
                return web.Response(status=204, headers=cors_headers)

            is_ws_upgrade = request.headers.get("Upgrade", "").lower() == "websocket"
            is_public_health = (
                request.method == "GET"
                and request.path in ("/health", "/")
                and not is_ws_upgrade
            )
            if not is_public_health and self._auth_token is not None:
                auth_header = request.headers.get("Authorization")
                if is_ws_upgrade and request.path in ("/ws", "/"):
                    if not verify_bearer_token(self._auth_token, auth_header):
                        ticket = request.query.get("ticket")
                        if ticket is not None:
                            if not self._ws_tickets.consume(ticket):
                                return web.json_response(
                                    {"ok": False, "error": "Invalid or expired WebSocket ticket"},
                                    status=403,
                                    headers=cors_headers,
                                )
                        else:
                            return web.json_response(
                                {"ok": False, "error": "Unauthorized"},
                                status=401,
                                headers={**cors_headers, "WWW-Authenticate": "Bearer"},
                            )
                else:
                    if not verify_bearer_token(self._auth_token, auth_header):
                        return web.json_response(
                            {"ok": False, "error": "Unauthorized"},
                            status=401,
                            headers={**cors_headers, "WWW-Authenticate": "Bearer"},
                        )

            try:
                response = await handler(request)
            except web.HTTPException as exc:
                for key, value in cors_headers.items():
                    exc.headers.setdefault(key, value)
                raise
            if isinstance(response, web.Response) and not response.prepared:
                for key, value in cors_headers.items():
                    response.headers.setdefault(key, value)
            return response

        app = web.Application(
            middlewares=[_security_middleware],
            client_max_size=12 * 1024 * 1024,
        )
        app.on_cleanup.append(self._on_app_cleanup)
        app.router.add_get("/", self._handle_root)
        app.router.add_get("/health", self._handle_health)
        app.router.add_get("/ws", self._handle_ws)
        app.router.add_post("/api/auth/ws-ticket", self._handle_issue_ws_ticket)
        app.router.add_get("/state", self._handle_state)
        app.router.add_get("/languages", self._handle_languages)
        app.router.add_get("/dict", self._handle_dict)
        app.router.add_get("/api/setup/status", self._handle_setup_status)
        app.router.add_post("/clip", self._handle_post_clip)
        app.router.add_get("/clips", self._handle_get_clips)
        return app

    async def run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._dictionary.start_background_load()
        if self._enable_live_audio:
            if self._engine.is_available:
                self._engine.prepare()
                self._engine.start()
                self._live_audio_running = True
            else:
                self._enable_live_audio = False
                self._engine.start()
        self._lookahead.start()

        app = self.build_app()
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, self._host, self._port)
        await site.start()

        lan_note = " (LAN/Tailscale enabled)" if not is_loopback_host(self._host) else ""
        print(
            f"[asr-sidecar] Server ready at ws://{self._host}:{self._port}{lan_note} "
            f"(v{SIDECAR_VERSION}, engine={self._engine_name}, live_mode={self._live_mode}, "
            f"live_audio={'on' if self._enable_live_audio else 'off'})",
            flush=True,
        )
        if self._auth_token is not None:
            if self._auth_token_path is not None:
                print(
                    f"[asr-sidecar] Bearer authentication enabled "
                    f"(token file: {self._auth_token_path})",
                    flush=True,
                )
            else:
                print("[asr-sidecar] Bearer authentication enabled.", flush=True)
        try:
            await asyncio.Future()
        finally:
            await runner.cleanup()
            self._lookahead.stop()
            if self._live_audio_running:
                self._engine.stop()
                self._live_audio_running = False
