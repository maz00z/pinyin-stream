from __future__ import annotations

import asyncio
import base64
import io
import json
import os
import socket
import time
import urllib.request
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import web
from pydantic import ValidationError

import asr_sidecar.lookahead as lookahead_module
import asr_sidecar.media as media_module
import asr_sidecar.native_host as native_host_module
import asr_sidecar.security as security_module
from asr_sidecar.clipper import SceneClipper
from asr_sidecar.media import (
    build_ffmpeg_header_args,
    clear_audio_stream_cache,
    resolve_audio_stream,
)
from asr_sidecar.protocol import ClipRequest
from asr_sidecar.security import (
    WsTicketStore,
    cors_headers_for_origin,
    generate_auth_token,
    is_allowed_host_header,
    is_allowed_origin,
    is_loopback_host,
    load_or_create_auth_token,
    resolve_and_validate_media_url,
    resolve_data_dir,
    sanitize_header_value,
    sanitize_page_origin,
    validate_hls_manifest_urls,
    validate_image_bytes,
    validate_media_url,
    verify_bearer_token,
)
from asr_sidecar.server import SCHEMA_VERSION, SIDECAR_VERSION, AsrWebSocketServer

_TINY_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO7Z0sQAAAAASUVORK5CYII="
)
_TINY_JPEG_B64 = base64.b64encode(b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01").decode("ascii")
_TINY_WEBP_B64 = base64.b64encode(b"RIFF\x10\x00\x00\x00WEBPVP8 ").decode("ascii")


def _bound_port(site: web.TCPSite) -> int:
    srv: Any = getattr(site, "_server", None)
    assert srv is not None
    sockets: list[Any] = list(srv.sockets)
    assert sockets
    return int(sockets[0].getsockname()[1])


def _fake_public_getaddrinfo(host: str, _port: Any, *_args: Any, **_kwargs: Any) -> list[Any]:
    if host.endswith(".example.com") or host in (
        "www.youtube.com",
        "rr1---sn-test.googlevideo.com",
        "cdn.public.test",
        "media.public.test",
        "pub-abc.r2.dev",
    ):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
    raise socket.gaierror(f"NXDOMAIN: {host}")


class _FakeHttpResponse:
    def __init__(
        self,
        *,
        status: int = 200,
        headers: dict[str, str] | None = None,
        body: bytes = b"",
    ) -> None:
        self.status = status
        self.headers = headers or {}
        self._buf = io.BytesIO(body)

    def read(self, amt: int = -1) -> bytes:
        return self._buf.read(amt)

    def __enter__(self) -> _FakeHttpResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        return None


def test_origin_allowlist_and_cors_headers() -> None:
    assert is_allowed_origin(None, port=8766) is True
    assert is_allowed_origin("", port=8766) is True
    assert is_allowed_origin("moz-extension://test-id-123", port=8766) is True
    assert is_allowed_origin("chrome-extension://abcdefghijklmnop", port=8766) is True
    assert is_allowed_origin("http://127.0.0.1:8766", port=8766) is True
    assert is_allowed_origin("http://localhost:8766", port=8766) is True
    assert is_allowed_origin("http://[::1]:8766", port=8766) is True
    assert is_allowed_origin("tauri://localhost", port=8766) is True
    assert is_allowed_origin("http://tauri.localhost", port=8766) is True
    assert is_allowed_origin("https://tauri.localhost", port=8766) is True
    assert (
        is_allowed_origin(
            "https://trusted.local",
            port=8766,
            extra_origins=frozenset({"https://trusted.local"}),
        )
        is True
    )

    rejected = [
        "https://evil.example",
        "https://kisskh.co",
        "http://127.0.0.1:9999",
        "null",
        "   ",
        "moz-extension://",
        "moz-extension://bad id",
        "chrome-extension://abc/path",
        "moz-extension://abc\r\nX-Evil: 1",
    ]
    for bad_origin in rejected:
        assert is_allowed_origin(bad_origin, port=8766) is False, bad_origin

    ext_headers = cors_headers_for_origin("moz-extension://test-id", port=8766)
    assert ext_headers["Access-Control-Allow-Origin"] == "moz-extension://test-id"
    assert ext_headers["Vary"] == "Origin"
    assert "Access-Control-Allow-Private-Network" not in ext_headers

    native_headers = cors_headers_for_origin(None, port=8766)
    assert "Access-Control-Allow-Origin" not in native_headers
    assert "Access-Control-Allow-Private-Network" not in native_headers

    evil_headers = cors_headers_for_origin("https://evil.example", port=8766)
    assert "Access-Control-Allow-Origin" not in evil_headers


def test_host_header_validation_blocks_dns_rebinding(tmp_path: Path) -> None:
    assert is_allowed_host_header("127.0.0.1:8766", "127.0.0.1", 8766) is True
    assert is_allowed_host_header("localhost:8766", "127.0.0.1", 8766) is True
    assert is_allowed_host_header("[::1]:8766", "127.0.0.1", 8766) is True
    assert is_allowed_host_header("127.0.0.1", "127.0.0.1", 8766) is True

    rejected_hosts = [
        None,
        "",
        "evil.example:8766",
        "127.0.0.1.evil.example:8766",
        "localhost.evil.example:8766",
        "127.0.0.1:9999",
        "192.168.1.50:8766",
        "127.0.0.1:8766\r\nX-Evil: 1",
        "[::1:8766",
        "127.0.0.1:notaport",
    ]
    for bad_host in rejected_hosts:
        assert is_allowed_host_header(bad_host, "127.0.0.1", 8766) is False, bad_host

    assert is_allowed_host_header("192.168.1.50:8766", "0.0.0.0", 8766) is True
    assert is_allowed_host_header("evil.example:8766", "0.0.0.0", 8766) is False
    assert is_allowed_host_header("192.168.1.50:8766", "192.168.1.50", 8766) is True
    assert is_allowed_host_header("192.168.1.99:8766", "192.168.1.50", 8766) is False

    async def scenario() -> None:
        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            port=0,
            data_dir=tmp_path / "data",
            auto_download_dict=False,
        )
        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = _bound_port(site)
        base_url = f"http://127.0.0.1:{port}"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{base_url}/health",
                    headers={"Host": f"rebind.attacker.example:{port}"},
                ) as resp:
                    assert resp.status == 403

                async with session.get(
                    f"{base_url}/health",
                    headers={"Host": "127.0.0.1:1"},
                ) as resp:
                    assert resp.status == 403

                async with session.get(
                    f"{base_url}/state",
                    headers={
                        "Host": f"evil.example:{port}",
                        "Authorization": f"Bearer {server.auth_token}",
                    },
                ) as resp:
                    assert resp.status == 403

                async with session.get(f"{base_url}/health") as resp:
                    assert resp.status == 200
                    body = await resp.json()
                    assert body == {
                        "ok": True,
                        "service": "pinyin-stream-sidecar",
                        "version": SIDECAR_VERSION,
                        "schema_version": SCHEMA_VERSION,
                        "auth_required": True,
                        "models_ready": False,
                        "active_ws_clients": 0,
                    }
        finally:
            await runner.cleanup()

    asyncio.run(scenario())


def test_loopback_persisted_token_bearer_only_and_single_use_ws_tickets(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "appdata"
    tok1, path1, created1 = load_or_create_auth_token(data_dir)
    assert created1 is True
    assert path1 == data_dir / "auth.token"
    assert len(tok1) == 64
    int(tok1, 16)
    if os.name != "nt":
        assert (path1.stat().st_mode & 0o777) == 0o600

    tok2, path2, created2 = load_or_create_auth_token(data_dir)
    assert created2 is False
    assert tok2 == tok1
    assert path2 == path1

    store = WsTicketStore(ttl_sec=0.1)
    short_ticket, _ = store.issue()
    time.sleep(0.15)
    assert store.consume(short_ticket) is False

    async def scenario() -> None:
        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            port=0,
            data_dir=data_dir,
            auto_download_dict=False,
        )
        assert server.auth_token == tok1
        assert server.auth_token_path == path1

        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = _bound_port(site)
        base_url = f"http://127.0.0.1:{port}"
        auth_headers = {
            "Authorization": f"Bearer {tok1}",
            "Origin": "moz-extension://test-id",
        }

        try:
            async with aiohttp.ClientSession() as session:
                for path in (
                    "/state",
                    "/clips",
                    "/dict?text=你好",
                    "/languages",
                    "/api/setup/status",
                ):
                    async with session.get(
                        f"{base_url}{path}",
                        headers={"Origin": "moz-extension://test-id"},
                    ) as resp:
                        assert resp.status == 401, path

                async with session.get(f"{base_url}/state?token={tok1}") as resp:
                    assert resp.status == 401

                async with session.post(f"{base_url}/api/auth/ws-ticket") as resp:
                    assert resp.status == 401

                async with session.post(
                    f"{base_url}/api/setup/register-browsers",
                    headers=auth_headers,
                ) as resp:
                    assert resp.status == 404

                async with session.get(f"{base_url}/setup", headers=auth_headers) as resp:
                    assert resp.status == 404

                async with session.get(
                    f"{base_url}/state",
                    headers={"Origin": "https://evil.example", "Authorization": f"Bearer {tok1}"},
                ) as resp:
                    assert resp.status == 403

                async with session.get(f"{base_url}/state", headers=auth_headers) as resp:
                    assert resp.status == 200
                    assert resp.headers.get("Access-Control-Allow-Origin") == (
                        "moz-extension://test-id"
                    )

                async with session.post(
                    f"{base_url}/api/auth/ws-ticket",
                    headers=auth_headers,
                ) as resp:
                    assert resp.status == 200
                    ticket_payload = await resp.json()
                    assert ticket_payload["ok"] is True
                    assert ticket_payload["expires_in_sec"] == 30
                    ticket = str(ticket_payload["ticket"])
                    assert len(ticket) >= 32

                with pytest.raises(aiohttp.WSServerHandshakeError) as ws_query_bearer:
                    async with session.ws_connect(f"ws://127.0.0.1:{port}/ws?token={tok1}"):
                        pass
                assert ws_query_bearer.value.status == 401

                with pytest.raises(aiohttp.WSServerHandshakeError) as ws_bad_ticket:
                    async with session.ws_connect(f"ws://127.0.0.1:{port}/ws?ticket=bogus"):
                        pass
                assert ws_bad_ticket.value.status == 403

                async with session.ws_connect(f"ws://127.0.0.1:{port}/ws?ticket={ticket}") as ws:
                    msg = json.loads(await ws.receive_str())
                    assert msg["type"] == "status"

                with pytest.raises(aiohttp.WSServerHandshakeError) as ws_reused:
                    async with session.ws_connect(f"ws://127.0.0.1:{port}/ws?ticket={ticket}"):
                        pass
                assert ws_reused.value.status == 403

                async with session.ws_connect(
                    f"ws://127.0.0.1:{port}/ws",
                    headers={"Authorization": f"Bearer {tok1}"},
                ) as ws_hdr:
                    msg2 = json.loads(await ws_hdr.receive_str())
                    assert msg2["type"] == "status"
        finally:
            await runner.cleanup()

    asyncio.run(scenario())


def test_lan_bind_enforces_bearer_auth_and_rejects_query_token(tmp_path: Path) -> None:
    assert is_loopback_host("127.0.0.1") is True
    assert is_loopback_host("localhost") is True
    assert is_loopback_host("::1") is True
    assert is_loopback_host("0.0.0.0") is False
    assert is_loopback_host("192.168.1.50") is False

    token = generate_auth_token()
    assert len(token) == 64
    assert verify_bearer_token(None, None) is True
    assert verify_bearer_token(token, f"Bearer {token}") is True
    assert verify_bearer_token(token, "Bearer wrong") is False
    assert verify_bearer_token(token, None) is False

    server = AsrWebSocketServer(
        models_root=tmp_path / "models",
        host="0.0.0.0",
        port=0,
        data_dir=tmp_path / "data",
        require_auth=False,
        auto_download_dict=False,
    )
    assert server.auth_token is not None


def test_crlf_header_injection_and_page_origin_neutralized(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security_module.socket, "getaddrinfo", _fake_public_getaddrinfo)

    with pytest.raises(ValueError):
        sanitize_header_value("https://kisskh.co/\r\nX-Injected: evil")
    with pytest.raises(ValueError):
        sanitize_header_value("value\nwith\nnewline")
    with pytest.raises(ValueError):
        sanitize_header_value("value\x00null")
    assert sanitize_header_value("  https://kisskh.co  ") == "https://kisskh.co"

    assert sanitize_page_origin("https://kisskh.co/path?a=1") == "https://kisskh.co"
    assert sanitize_page_origin("https://kisskh.co\r\nX-Injected: evil") == ""
    assert sanitize_page_origin("javascript:alert(1)") == ""
    assert sanitize_page_origin("") == ""

    args = build_ffmpeg_header_args(
        {
            "Referer": "https://kisskh.co/\r\nX-Injected: pwned",
            "User-Agent": "SafeAgent/1.0\r\nX-Evil: 1",
            "Accept": "*/*",
            "Bad\r\nKey": "val",
        }
    )
    joined = " ".join(args)
    assert "X-Injected" not in joined
    assert "X-Evil" not in joined
    assert "Bad" not in joined
    assert "Accept: */*\r\n" in args

    resolved = resolve_audio_stream(
        "https://cdn.example.com/ep01.mp4",
        page_origin="https://kisskh.co\r\nX-Injected: evil",
        validate_redirects=False,
    )
    assert resolved.http_headers["Origin"] == "https://kisskh.co"
    assert resolved.http_headers["Referer"] == "https://kisskh.co/"
    assert "\r" not in resolved.http_headers["Origin"]
    assert "\n" not in resolved.http_headers["Origin"]


def test_ssrf_fail_closed_dns_ipv4_mapped_ipv6_redirects_and_hls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocked_urls = [
        "http://169.254.169.254/latest/meta-data",
        "http://127.0.0.1:8765/anki",
        "http://[::1]:8765/anki",
        "http://[::ffff:127.0.0.1]:8766/state",
        "http://[::ffff:169.254.169.254]/latest/meta-data",
        "http://[::ffff:10.0.0.1]/secret.mp4",
        "http://[::ffff:7f00:1]/secret.mp4",
        "http://localhost:8766/state",
        "http://sub.localhost/video.mp4",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://10.0.0.1/internal.mp4",
        "http://192.168.1.10/video.m3u8",
        "http://2130706433/video.mp4",
        "http://0x7f000001/video.mp4",
        "http://0177.0.0.1/video.mp4",
        "http://127.1/video.mp4",
        "http://user:pass@93.184.216.34/video.mp4",
        "file:///etc/passwd",
        "ftp://cdn.example.com/video.mp4",
        "https://cdn.example.com/video.mp4\r\nX-Evil: 1",
    ]
    for bad_url in blocked_urls:
        with pytest.raises(ValueError):
            validate_media_url(bad_url)

    def _dns_fail(_host: str, _port: Any, *_args: Any, **_kwargs: Any) -> list[Any]:
        raise socket.gaierror("Temporary failure in name resolution")

    monkeypatch.setattr(security_module.socket, "getaddrinfo", _dns_fail)
    with pytest.raises(ValueError, match="Failed to resolve media host"):
        validate_media_url("https://nonexistent.invalid/video.mp4")

    def _dns_ipv4_mapped(_host: str, _port: Any, *_args: Any, **_kwargs: Any) -> list[Any]:
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::ffff:127.0.0.1", 0, 0, 0))]

    monkeypatch.setattr(security_module.socket, "getaddrinfo", _dns_ipv4_mapped)
    with pytest.raises(ValueError, match="blocked IP"):
        validate_media_url("https://rebind.example.com/video.mp4")

    monkeypatch.setattr(security_module.socket, "getaddrinfo", _fake_public_getaddrinfo)
    assert (
        validate_media_url("http://127.0.0.1:8765/local.mp4", allow_private=True)
        == "http://127.0.0.1:8765/local.mp4"
    )
    assert (
        validate_media_url("https://cdn.example.com/ep01.m3u8")
        == "https://cdn.example.com/ep01.m3u8"
    )

    redirect_map: dict[str, tuple[int, dict[str, str], bytes]] = {
        "https://cdn.example.com/to-loopback": (
            302,
            {"Location": "http://127.0.0.1:8766/state"},
            b"",
        ),
        "https://cdn.example.com/to-metadata": (
            301,
            {"Location": "http://169.254.169.254/latest/meta-data"},
            b"",
        ),
        "https://cdn.example.com/to-v4mapped": (
            307,
            {"Location": "http://[::ffff:127.0.0.1]/secret"},
            b"",
        ),
        "https://cdn.example.com/hop1": (
            302,
            {"Location": "https://media.public.test/final.mp4"},
            b"",
        ),
        "https://media.public.test/final.mp4": (200, {"Content-Type": "video/mp4"}, b""),
        "https://cdn.example.com/loop": (
            302,
            {"Location": "https://cdn.example.com/loop"},
            b"",
        ),
        "https://cdn.example.com/evil.m3u8": (
            200,
            {"Content-Type": "application/vnd.apple.mpegurl"},
            (
                b"#EXTM3U\n"
                b'#EXT-X-KEY:METHOD=AES-128,URI="http://169.254.169.254/key"\n'
                b"https://media.public.test/seg1.ts\n"
            ),
        ),
        "https://cdn.example.com/good.m3u8": (
            200,
            {"Content-Type": "application/vnd.apple.mpegurl"},
            b"#EXTM3U\nhttps://media.public.test/seg1.ts\n",
        ),
    }

    class _FakeOpener:
        def open(self, req: urllib.request.Request, timeout: float = 5.0) -> _FakeHttpResponse:
            _ = timeout
            url = req.full_url
            status, hdrs, body = redirect_map[url]
            return _FakeHttpResponse(status=status, headers=hdrs, body=body)

    def _build_fake_opener(*_args: Any) -> _FakeOpener:
        return _FakeOpener()

    monkeypatch.setattr(
        security_module.urllib.request,
        "build_opener",
        _build_fake_opener,
    )

    with pytest.raises(ValueError, match="Blocked"):
        resolve_and_validate_media_url("https://cdn.example.com/to-loopback")
    with pytest.raises(ValueError, match="Blocked"):
        resolve_and_validate_media_url("https://cdn.example.com/to-metadata")
    with pytest.raises(ValueError, match="Blocked"):
        resolve_and_validate_media_url("https://cdn.example.com/to-v4mapped")
    with pytest.raises(ValueError, match="Too many HTTP redirects"):
        resolve_and_validate_media_url("https://cdn.example.com/loop", max_redirects=2)
    with pytest.raises(ValueError, match="Blocked"):
        resolve_and_validate_media_url("https://cdn.example.com/evil.m3u8")

    assert (
        resolve_and_validate_media_url("https://cdn.example.com/hop1")
        == "https://media.public.test/final.mp4"
    )
    assert (
        resolve_and_validate_media_url("https://cdn.example.com/good.m3u8")
        == "https://cdn.example.com/good.m3u8"
    )

    with pytest.raises(ValueError, match="Blocked"):
        validate_hls_manifest_urls(
            "#EXTM3U\nhttp://127.0.0.1:8765/seg0.ts\n",
            "https://cdn.example.com/master.m3u8",
        )


def test_ytdlp_prevalidation_and_ffmpeg_protocol_and_hls_flags(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(security_module.socket, "getaddrinfo", _fake_public_getaddrinfo)
    def _passthrough_validate(
        url: str,
        allow_local_media: bool = False,
        **_kw: Any,
    ) -> str:
        return validate_media_url(url, allow_private=allow_local_media)

    monkeypatch.setattr(
        media_module,
        "resolve_and_validate_media_url",
        _passthrough_validate,
    )

    clear_audio_stream_cache()
    extract_calls: list[tuple[str, dict[str, Any]]] = []

    class _FakeYoutubeDL:
        def __init__(self, opts: dict[str, Any]) -> None:
            self.opts = opts

        def __enter__(self) -> _FakeYoutubeDL:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def extract_info(self, url: str, download: bool = False) -> dict[str, Any]:
            assert download is False
            extract_calls.append((url, dict(self.opts)))
            return {
                "url": f"https://rr1---sn-test.googlevideo.com/videoplayback?n={len(extract_calls)}",
                "title": "Test",
                "http_headers": {"User-Agent": "TestAgent/1.0"},
            }

    class _FakeYtDlpMod:
        YoutubeDL = _FakeYoutubeDL

    orig_import = media_module.importlib.import_module

    def _fake_import(name: str) -> Any:
        if name == "yt_dlp":
            return _FakeYtDlpMod
        return orig_import(name)

    monkeypatch.setattr(media_module.importlib, "import_module", _fake_import)

    with pytest.raises(ValueError):
        resolve_audio_stream("http://127.0.0.1:8766/watch?v=ssrf")
    assert extract_calls == []

    captured_cmds: list[list[str]] = []

    class _FailThenSucceed:
        def __init__(self) -> None:
            self.calls = 0

        def __call__(self, cmd: list[str], **_kwargs: Any) -> Any:
            captured_cmds.append(cmd)
            self.calls += 1

            class _Proc:
                returncode = 1 if self.calls == 1 else 0
                stdout = b"" if self.calls == 1 else (b"\x00\x00" * 64)
                stderr = b"403 Forbidden" if self.calls == 1 else b""

            return _Proc()

    monkeypatch.setattr(lookahead_module.subprocess, "run", _FailThenSucceed())

    watch_url = "https://www.youtube.com/watch?v=expiredTest1"
    with pytest.raises(RuntimeError, match="403 Forbidden"):
        lookahead_module.extract_audio_slice_ffmpeg(
            video_url=watch_url,
            start_sec=0.0,
            duration_sec=5.0,
            page_origin="https://www.youtube.com",
        )

    pcm = lookahead_module.extract_audio_slice_ffmpeg(
        video_url=watch_url,
        start_sec=0.0,
        duration_sec=5.0,
        page_origin="https://www.youtube.com",
    )
    assert pcm.size == 64
    assert len(extract_calls) == 2
    assert extract_calls[0][1]["noplaylist"] is True
    assert extract_calls[0][1]["enable_file_urls"] is False
    assert "-protocol_whitelist" in captured_cmds[0]
    wl_idx = captured_cmds[0].index("-protocol_whitelist")
    assert captured_cmds[0][wl_idx + 1] == "http,https,tcp,tls,crypto"
    assert "-max_reload" not in captured_cmds[0]

    pcm_hls = lookahead_module.extract_audio_slice_ffmpeg(
        video_url="https://cdn.example.com/stream.m3u8",
        start_sec=0.0,
        duration_sec=5.0,
        page_origin="https://kisskh.co",
    )
    assert pcm_hls.size == 64
    hls_cmd = captured_cmds[-1]
    assert "-max_reload" in hls_cmd
    mr_idx = hls_cmd.index("-max_reload")
    assert hls_cmd[mr_idx + 1] == "0"
    clear_audio_stream_cache()


def test_clip_request_validation_aliases_and_image_magic_bytes(tmp_path: Path) -> None:
    assert validate_image_bytes(base64.b64decode(_TINY_PNG_B64)) == "png"
    assert validate_image_bytes(base64.b64decode(_TINY_JPEG_B64)) == "jpg"
    assert validate_image_bytes(base64.b64decode(_TINY_WEBP_B64)) == "webp"
    assert validate_image_bytes(b"<html>not an image</html>") is None
    assert validate_image_bytes(b"MZ\x90\x00executable") is None

    with pytest.raises(ValidationError):
        ClipRequest.model_validate(
            {
                "start_sec": 0.0,
                "end_sec": 999999.0,
                "zh_text": "超长测试",
            }
        )

    with pytest.raises(ValidationError):
        ClipRequest.model_validate(
            {
                "start_sec": 10.0,
                "end_sec": 5.0,
                "zh_text": "负数时长",
            }
        )

    with pytest.raises(ValidationError):
        ClipRequest.model_validate(
            {
                "start_sec": 1.0,
                "end_sec": 3.0,
                "zh_text": "未知字段",
                "misspelled_extra_field": "oops",
            }
        )

    req_primary = ClipRequest.model_validate(
        {
            "start_sec": 1.0,
            "end_sec": 3.0,
            "zh_text": "主字段",
            "frame_data_url": f"data:image/png;base64,{_TINY_PNG_B64}",
        }
    )
    assert req_primary.frame_data_url is not None

    req_alias = ClipRequest.model_validate(
        {
            "start_sec": 1.0,
            "end_sec": 3.0,
            "zh_text": "别名字段",
            "thumbnail_data_url": f"data:image/jpeg;base64,{_TINY_JPEG_B64}",
        }
    )
    assert req_alias.frame_data_url == f"data:image/jpeg;base64,{_TINY_JPEG_B64}"

    clipper = SceneClipper(clips_dir=tmp_path / "clips")
    saved = clipper.save_clip(req_alias)
    assert saved.clip_number == saved.vault_count == 1
    assert saved.anki_sent is False
    assert Path(saved.image_path).suffix == ".jpg"

    bad_payload = base64.b64encode(b"#!/bin/sh\nrm -rf /\n").decode("ascii")
    bad_req = ClipRequest(
        start_sec=1.0,
        end_sec=2.0,
        zh_text="伪造图片",
        frame_data_url=f"data:image/png;base64,{bad_payload}",
    )
    with pytest.raises(ValueError, match="valid JPEG, PNG, or WebP"):
        clipper.save_clip(bad_req)

    ssrf_req = ClipRequest(
        start_sec=1.0,
        end_sec=2.0,
        zh_text="内网探测",
        video_url="http://169.254.169.254/latest/meta-data",
    )
    with pytest.raises(ValueError, match="Blocked"):
        clipper.save_clip(ssrf_req)


def test_resolve_data_dir_cross_platform(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    explicit = tmp_path / "custom-data"
    assert resolve_data_dir(explicit) == explicit.resolve()

    env_path = tmp_path / "env-data"
    monkeypatch.setenv("PINYINSTREAM_DATA_DIR", str(env_path))
    assert resolve_data_dir() == env_path.resolve()
    monkeypatch.delenv("PINYINSTREAM_DATA_DIR", raising=False)

    win_local = tmp_path / "WinLocal"
    monkeypatch.setattr(security_module.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(win_local))
    assert resolve_data_dir() == (win_local / "PinyinStream").resolve()

    fake_home = tmp_path / "home"
    monkeypatch.setattr(security_module.Path, "home", staticmethod(lambda: fake_home))
    monkeypatch.setattr(security_module.sys, "platform", "darwin")
    assert (
        resolve_data_dir()
        == (fake_home / "Library" / "Application Support" / "PinyinStream").resolve()
    )

    xdg_dir = tmp_path / "xdg"
    monkeypatch.setattr(security_module.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg_dir))
    assert resolve_data_dir() == (xdg_dir / "pinyinstream").resolve()


def test_native_host_stop_verifies_process_ownership(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pid_file = tmp_path / ".sidecar.pid"
    pid_file.write_text("999991", encoding="utf-8")

    kill_calls: list[Any] = []
    def _notepad_cmdline(_pid: int) -> str:
        return "C:\\Windows\\System32\\notepad.exe"

    def _sidecar_cmdline(_pid: int) -> str:
        return "C:\\venv\\python.exe -m asr_sidecar --port 8766"

    def _record_run_fail(cmd: list[str], **_kw: Any) -> Any:
        kill_calls.append(cmd)
        return None

    def _record_kill(pid: int, sig: int) -> None:
        kill_calls.append((pid, sig))

    monkeypatch.setattr(native_host_module, "_get_process_cmdline", _notepad_cmdline)
    monkeypatch.setattr(native_host_module.subprocess, "run", _record_run_fail)
    monkeypatch.setattr(native_host_module.os, "kill", _record_kill)

    resp_unrelated = native_host_module.handle_native_command({"command": "stop"}, root=tmp_path)
    assert resp_unrelated["ok"] is True
    assert resp_unrelated["stopped"] is False
    assert kill_calls == []
    assert not pid_file.exists()

    pid_file.write_text("999992", encoding="utf-8")
    monkeypatch.setattr(native_host_module, "_get_process_cmdline", _sidecar_cmdline)

    class _OkProc:
        returncode = 0

    def _record_run_ok(cmd: list[str], **_kw: Any) -> _OkProc:
        kill_calls.append(cmd)
        return _OkProc()

    monkeypatch.setattr(native_host_module.subprocess, "run", _record_run_ok)
    resp_owned = native_host_module.handle_native_command({"command": "stop"}, root=tmp_path)
    assert resp_owned["ok"] is True
    assert resp_owned["stopped"] is True
    assert len(kill_calls) == 1
    assert not pid_file.exists()
