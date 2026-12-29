from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from types import TracebackType
from typing import Any

import aiohttp
import pytest
from aiohttp import web
from pydantic import ValidationError

import asr_sidecar.lookahead as lookahead_module
import asr_sidecar.media as media_module
import asr_sidecar.setup_api as setup_api_module
from asr_sidecar.clipper import SceneClipper
from asr_sidecar.media import (
    build_ffmpeg_header_args,
    clear_audio_stream_cache,
    resolve_audio_stream,
)
from asr_sidecar.protocol import ClipRequest
from asr_sidecar.security import (
    cors_headers_for_origin,
    generate_auth_token,
    is_allowed_origin,
    is_loopback_host,
    sanitize_header_value,
    sanitize_page_origin,
    validate_image_bytes,
    validate_media_url,
    verify_bearer_token,
)
from asr_sidecar.server import AsrWebSocketServer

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


def test_origin_allowlist_and_cors_headers() -> None:
    assert is_allowed_origin(None, port=8766) is True
    assert is_allowed_origin("", port=8766) is True
    assert is_allowed_origin("moz-extension://test-id-123", port=8766) is True
    assert is_allowed_origin("chrome-extension://abcdefghijklmnop", port=8766) is True
    assert is_allowed_origin("http://127.0.0.1:8766", port=8766) is True
    assert is_allowed_origin("http://localhost:8766", port=8766) is True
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


def test_http_and_ws_reject_untrusted_origins_and_allow_extensions(tmp_path: Path) -> None:
    async def scenario() -> None:
        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            port=0,
            clips_dir=tmp_path / "clips",
            auto_download_dict=False,
        )
        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = _bound_port(site)
        base_url = f"http://127.0.0.1:{port}"
        evil_headers = {"Origin": "https://evil.example"}

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{base_url}/clips", headers=evil_headers) as resp:
                    assert resp.status == 403
                    assert "Access-Control-Allow-Origin" not in resp.headers

                async with session.post(
                    f"{base_url}/clip",
                    headers=evil_headers,
                    json={"start_sec": 1.0, "end_sec": 2.0, "zh_text": "你好"},
                ) as resp:
                    assert resp.status == 403

                async with session.post(
                    f"{base_url}/api/setup/register-browsers",
                    headers=evil_headers,
                ) as resp:
                    assert resp.status == 403

                async with session.post(
                    f"{base_url}/api/setup/register-browsers",
                    headers={"Origin": "moz-extension://test-id"},
                ) as resp:
                    assert resp.status == 403

                async with session.get(f"{base_url}/state", headers=evil_headers) as resp:
                    assert resp.status == 403

                async with session.options(f"{base_url}/clip", headers=evil_headers) as resp:
                    assert resp.status == 403

                with pytest.raises(aiohttp.WSServerHandshakeError) as ws_exc:
                    async with session.ws_connect(
                        f"ws://127.0.0.1:{port}/ws",
                        headers=evil_headers,
                    ):
                        pass
                assert ws_exc.value.status == 403

                for ext_origin in (
                    "moz-extension://test-id",
                    "chrome-extension://test-id",
                ):
                    async with session.get(
                        f"{base_url}/state",
                        headers={"Origin": ext_origin},
                    ) as resp:
                        assert resp.status == 200
                        assert resp.headers.get("Access-Control-Allow-Origin") == ext_origin
                        assert resp.headers.get("Vary") == "Origin"
                        assert resp.headers.get("Access-Control-Allow-Origin") != "*"
                        assert "Access-Control-Allow-Private-Network" not in resp.headers
        finally:
            await runner.cleanup()

    asyncio.run(scenario())


def test_lan_bind_autogenerates_bearer_token_and_enforces_auth(tmp_path: Path) -> None:
    assert is_loopback_host("127.0.0.1") is True
    assert is_loopback_host("localhost") is True
    assert is_loopback_host("::1") is True
    assert is_loopback_host("0.0.0.0") is False
    assert is_loopback_host("192.168.1.50") is False

    token = generate_auth_token()
    assert len(token) >= 32
    assert verify_bearer_token(None, None, None) is True
    assert verify_bearer_token(token, f"Bearer {token}", None) is True
    assert verify_bearer_token(token, None, token) is True
    assert verify_bearer_token(token, "Bearer wrong", None) is False
    assert verify_bearer_token(token, None, "wrong") is False
    assert verify_bearer_token(token, None, None) is False

    async def scenario() -> None:
        server = AsrWebSocketServer(
            models_root=tmp_path / "models",
            host="0.0.0.0",
            port=0,
            clips_dir=tmp_path / "clips",
            auto_download_dict=False,
        )
        assert server.auth_token is not None
        lan_token = server.auth_token

        app = server.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = _bound_port(site)
        base_url = f"http://127.0.0.1:{port}"

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(f"{base_url}/") as resp:
                    assert resp.status == 200
                    health = await resp.json()
                    assert health["ok"] is True
                    assert health["service"] == "pinyin-stream-sidecar"
                    assert health["auth_required"] is True

                async with session.get(f"{base_url}/state") as resp:
                    assert resp.status == 401

                async with session.get(
                    f"{base_url}/state",
                    headers={"Authorization": "Bearer wrong-token"},
                ) as resp:
                    assert resp.status == 401

                async with session.get(
                    f"{base_url}/state",
                    headers={"Authorization": f"Bearer {lan_token}"},
                ) as resp:
                    assert resp.status == 200

                with pytest.raises(aiohttp.WSServerHandshakeError) as ws_unauth:
                    async with session.ws_connect(f"ws://127.0.0.1:{port}/ws"):
                        pass
                assert ws_unauth.value.status == 401

                with pytest.raises(aiohttp.WSServerHandshakeError) as ws_wrong:
                    async with session.ws_connect(f"ws://127.0.0.1:{port}/ws?token=wrong"):
                        pass
                assert ws_wrong.value.status == 401

                async with session.ws_connect(f"ws://127.0.0.1:{port}/ws?token={lan_token}") as ws:
                    msg = json.loads(await ws.receive_str())
                    assert msg["type"] == "status"
        finally:
            await runner.cleanup()

    asyncio.run(scenario())


def test_crlf_header_injection_and_page_origin_neutralized() -> None:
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
    )
    assert resolved.http_headers["Origin"] == "https://kisskh.co"
    assert resolved.http_headers["Referer"] == "https://kisskh.co/"
    assert "\r" not in resolved.http_headers["Origin"]
    assert "\n" not in resolved.http_headers["Origin"]


def test_ssrf_media_urls_blocked_and_protocol_whitelist_enforced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blocked_urls = [
        "http://169.254.169.254/latest/meta-data",
        "http://127.0.0.1:8765/anki",
        "http://[::1]:8765/anki",
        "http://localhost:8766/state",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://10.0.0.1/internal.mp4",
        "http://192.168.1.10/video.m3u8",
        "file:///etc/passwd",
        "ftp://cdn.example.com/video.mp4",
        "https://cdn.example.com/video.mp4\r\nX-Evil: 1",
    ]
    for bad_url in blocked_urls:
        with pytest.raises(ValueError):
            validate_media_url(bad_url)

    assert (
        validate_media_url("http://127.0.0.1:8765/local.mp4", allow_private=True)
        == "http://127.0.0.1:8765/local.mp4"
    )
    assert (
        validate_media_url("https://cdn.example.com/ep01.m3u8")
        == "https://cdn.example.com/ep01.m3u8"
    )

    clear_audio_stream_cache()
    extract_calls: list[str] = []

    class _FakeYoutubeDL:
        def __init__(self, _opts: dict[str, Any]) -> None:
            pass

        def __enter__(self) -> _FakeYoutubeDL:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def extract_info(self, url: str, download: bool = False) -> dict[str, Any]:
            assert download is False
            extract_calls.append(url)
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
    assert "-protocol_whitelist" in captured_cmds[0]
    wl_idx = captured_cmds[0].index("-protocol_whitelist")
    assert captured_cmds[0][wl_idx + 1] == "http,https,tcp,tls,crypto"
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


def test_register_firefox_native_host_cjk_path_utf8_and_metachar_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cjk_project = tmp_path / "田中" / "PinyinStream"
    (cjk_project / "asr-sidecar" / "asr_sidecar").mkdir(parents=True, exist_ok=True)
    fake_localappdata = tmp_path / "田中" / "LocalAppData"

    written_reg: list[tuple[str, str]] = []

    class _FakeRegKey:
        def __enter__(self) -> _FakeRegKey:
            return self

        def __exit__(
            self,
            _exc_type: type[BaseException] | None,
            _exc: BaseException | None,
            _tb: TracebackType | None,
        ) -> None:
            return None

    class _FakeWinReg:
        HKEY_CURRENT_USER = 1
        REG_SZ = 1

        @staticmethod
        def CreateKey(_root: int, subkey: str) -> _FakeRegKey:
            written_reg.append(("create", subkey))
            return _FakeRegKey()

        @staticmethod
        def SetValueEx(_key: _FakeRegKey, _name: str, _res: int, _typ: int, val: str) -> None:
            written_reg.append(("set", val))

    orig_import = setup_api_module.importlib.import_module

    def _fake_import(name: str) -> Any:
        if name == "winreg":
            return _FakeWinReg
        return orig_import(name)

    monkeypatch.setattr(setup_api_module.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(fake_localappdata))
    monkeypatch.setattr(setup_api_module.importlib, "import_module", _fake_import)

    result = setup_api_module.register_firefox_native_host(cjk_project)
    assert result["ok"] is True
    launcher = Path(result["launcher_path"])
    manifest = Path(result["manifest_path"])
    assert launcher.exists()
    assert manifest.exists()

    bat_content = launcher.read_text(encoding="utf-8")
    assert "chcp 65001 >nul" in bat_content
    assert "田中" in bat_content
    assert any(kind == "set" and "田中" in val for kind, val in written_reg)

    dangerous_project = tmp_path / "bad&cmd" / "PinyinStream"
    (dangerous_project / "asr-sidecar" / "asr_sidecar").mkdir(parents=True, exist_ok=True)
    with pytest.raises(ValueError, match="unsafe shell metacharacters"):
        setup_api_module.register_firefox_native_host(dangerous_project)
