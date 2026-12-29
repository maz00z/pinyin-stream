from __future__ import annotations

import importlib
import shutil
import threading
import time
from collections.abc import Callable
from typing import Any, Literal, cast
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from .security import (
    resolve_and_validate_media_url,
    sanitize_header_value,
    sanitize_page_origin,
    validate_media_url,
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:149.0) Gecko/20100101 Firefox/149.0"
)
STREAM_CACHE_TTL_SEC = 20.0 * 60.0
_MAX_CACHE_ENTRIES = 64

AudioFilterMode = Literal["none", "bandpass", "dynaudnorm", "speech"]
AUDIO_FILTER_ARGS: dict[AudioFilterMode, list[str]] = {
    "none": [],
    "bandpass": ["-af", "highpass=f=80,lowpass=f=7600"],
    "dynaudnorm": ["-af", "dynaudnorm=f=150:g=15"],
    "speech": ["-af", "highpass=f=80,lowpass=f=7600,dynaudnorm=f=150:g=15"],
}

_DIRECT_MEDIA_EXTENSIONS = (
    ".mp4",
    ".m3u8",
    ".webm",
    ".mkv",
    ".mpd",
    ".ts",
    ".m4a",
    ".mp3",
    ".aac",
    ".ogg",
    ".opus",
    ".flv",
    ".mov",
    ".wav",
)

_YOUTUBE_HOSTS = frozenset({"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"})
_YOUTU_BE_HOSTS = frozenset({"youtu.be", "www.youtu.be"})
_BILIBILI_HOSTS = frozenset({"bilibili.com", "www.bilibili.com", "m.bilibili.com"})
_B23_HOSTS = frozenset({"b23.tv", "www.b23.tv"})
_VIMEO_HOSTS = frozenset({"vimeo.com", "www.vimeo.com"})
_TWITCH_HOSTS = frozenset({"twitch.tv", "www.twitch.tv", "m.twitch.tv"})


def _empty_headers() -> dict[str, str]:
    return {}


class ResolvedAudioStream(BaseModel):
    model_config = ConfigDict(strict=True)

    audio_url: str
    http_headers: dict[str, str] = Field(default_factory=_empty_headers)
    resolved_from_watch_url: bool
    title: str = ""


_STREAM_CACHE: dict[str, tuple[float, ResolvedAudioStream]] = {}
_STREAM_CACHE_LOCK = threading.Lock()


def clear_audio_stream_cache() -> None:
    with _STREAM_CACHE_LOCK:
        _STREAM_CACHE.clear()


def invalidate_audio_stream_cache(url: str) -> None:
    with _STREAM_CACHE_LOCK:
        _STREAM_CACHE.pop(url, None)


def _load_bundled_ffmpeg() -> str | None:
    try:
        mod: Any = importlib.import_module("imageio_ffmpeg")
        get_exe = getattr(mod, "get_ffmpeg_exe", None)
        if not callable(get_exe):
            return None
        exe = get_exe()
        if isinstance(exe, str) and exe.strip():
            return exe.strip()
    except Exception:
        return None
    return None


def resolve_ffmpeg_binary() -> str:
    system_bin = shutil.which("ffmpeg")
    if system_bin:
        return system_bin
    bundled = _load_bundled_ffmpeg()
    if bundled:
        return bundled
    return "ffmpeg"


def ffmpeg_source_label() -> str:
    if shutil.which("ffmpeg"):
        return "system PATH"
    if _load_bundled_ffmpeg():
        return "bundled imageio-ffmpeg"
    return "missing"


def is_resolvable_watch_url(url: str) -> bool:
    raw = url.strip()
    if not raw:
        return False
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False

    path = parsed.path or ""
    path_lower = path.lower()
    if path_lower.endswith(_DIRECT_MEDIA_EXTENSIONS):
        return False

    if host in _YOUTUBE_HOSTS:
        if path_lower == "/watch" or path_lower.startswith("/watch/"):
            return True
        if path_lower.startswith("/shorts/") and len(path_lower) > len("/shorts/"):
            return True
        return path_lower.startswith("/live/") and len(path_lower) > len("/live/")

    if host in _YOUTU_BE_HOSTS:
        return len(path.strip("/")) > 0

    if host in _BILIBILI_HOSTS:
        if path_lower.startswith("/video/") and len(path_lower) > len("/video/"):
            return True
        return path_lower.startswith("/bangumi/play/") and len(path_lower) > len("/bangumi/play/")

    if host in _B23_HOSTS:
        return len(path.strip("/")) > 0

    if host in _VIMEO_HOSTS:
        segments = [seg for seg in path.split("/") if seg]
        return any(seg.isdigit() for seg in segments)

    if host == "player.vimeo.com":
        return path_lower.startswith("/video/") and len(path_lower) > len("/video/")

    if host in _TWITCH_HOSTS:
        return path_lower.startswith("/videos/") and len(path_lower) > len("/videos/")

    return False


def build_ffmpeg_header_args(http_headers: dict[str, str]) -> list[str]:
    user_agent: str | None = None
    header_lines: list[str] = []
    for raw_key, raw_val in http_headers.items():
        try:
            key = sanitize_header_value(raw_key)
            val = sanitize_header_value(raw_val)
        except ValueError:
            continue
        if not key or not val or ":" in key or any(ch.isspace() for ch in key):
            continue
        if key.lower() == "user-agent":
            user_agent = val
        else:
            header_lines.append(f"{key}: {val}\r\n")

    args: list[str] = []
    if header_lines:
        args.extend(["-headers", "".join(header_lines)])
    if user_agent:
        args.extend(["-user_agent", user_agent])
    return args


def _normalize_headers(raw_headers: Any) -> dict[str, str]:
    headers: dict[str, str] = {}
    if isinstance(raw_headers, dict):
        typed_headers = cast(dict[Any, Any], raw_headers)
        for raw_k, raw_v in typed_headers.items():
            try:
                key = sanitize_header_value(str(raw_k))
                val = sanitize_header_value(str(raw_v))
            except ValueError:
                continue
            if key and val and ":" not in key and not any(ch.isspace() for ch in key):
                headers[key] = val
    if not any(k.lower() == "user-agent" for k in headers):
        headers["User-Agent"] = DEFAULT_USER_AGENT
    return headers


def _extract_stream_from_info(info: dict[str, Any], source_url: str) -> ResolvedAudioStream:
    entry: dict[str, Any] = info
    raw_entries = info.get("entries")
    if not info.get("url") and isinstance(raw_entries, list):
        for candidate in cast(list[Any], raw_entries):
            if isinstance(candidate, dict):
                entry = cast(dict[str, Any], candidate)
                break

    audio_url: Any = entry.get("url")
    selected_headers: Any = entry.get("http_headers")

    if not isinstance(audio_url, str) or not audio_url.strip():
        requested = entry.get("requested_formats")
        if isinstance(requested, list):
            fmt_dicts: list[dict[str, Any]] = [
                cast(dict[str, Any], fmt)
                for fmt in cast(list[Any], requested)
                if isinstance(fmt, dict)
            ]
            audio_only = [
                fmt
                for fmt in fmt_dicts
                if isinstance(fmt.get("url"), str) and fmt.get("vcodec") == "none"
            ]
            chosen_list = audio_only or [
                fmt for fmt in fmt_dicts if isinstance(fmt.get("url"), str)
            ]
            if chosen_list:
                chosen = chosen_list[0]
                audio_url = chosen.get("url")
                if chosen.get("http_headers"):
                    selected_headers = chosen.get("http_headers")

    if not isinstance(audio_url, str) or not audio_url.strip():
        raise RuntimeError(f"yt-dlp returned no playable audio stream URL for {source_url}")

    title_raw = entry.get("title") or info.get("title") or ""
    return ResolvedAudioStream(
        audio_url=audio_url.strip(),
        http_headers=_normalize_headers(selected_headers),
        resolved_from_watch_url=True,
        title=str(title_raw).strip(),
    )


def _extract_with_ytdlp(url: str) -> ResolvedAudioStream:
    try:
        yt_dlp_mod: Any = importlib.import_module("yt_dlp")
        ydl_cls: Any = yt_dlp_mod.YoutubeDL
    except Exception as exc:
        raise RuntimeError(f"yt-dlp is not available: {exc}") from exc

    opts: dict[str, Any] = {
        "format": "bestaudio/best",
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "extract_flat": False,
        "allow_unplayable_formats": False,
        "enable_file_urls": False,
        "socket_timeout": 15,
        "playlist_items": "1",
    }
    try:
        with ydl_cls(opts) as ydl:
            info: Any = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise RuntimeError(f"yt-dlp failed to extract audio stream: {exc}") from exc

    if not isinstance(info, dict):
        raise RuntimeError(f"yt-dlp returned unexpected metadata for {url}")
    return _extract_stream_from_info(cast(dict[str, Any], info), source_url=url)


def resolve_audio_stream(
    url: str,
    page_origin: str = "",
    on_resolving: Callable[[], None] | None = None,
    allow_private: bool = False,
    validate_redirects: bool = True,
) -> ResolvedAudioStream:
    safe_url = validate_media_url(url, allow_private=allow_private)
    if not is_resolvable_watch_url(safe_url):
        origin = sanitize_page_origin(page_origin) or "https://kisskh.co"
        headers = {
            "User-Agent": DEFAULT_USER_AGENT,
            "Referer": f"{origin}/",
            "Origin": origin,
        }
        final_url = resolve_and_validate_media_url(
            safe_url,
            allow_local_media=allow_private,
            headers=headers,
            check_redirects=validate_redirects,
        )
        return ResolvedAudioStream(
            audio_url=final_url,
            http_headers=headers,
            resolved_from_watch_url=False,
            title="",
        )

    now = time.monotonic()
    with _STREAM_CACHE_LOCK:
        cached_entry = _STREAM_CACHE.get(safe_url)
        if cached_entry is not None and now < cached_entry[0]:
            cached_stream = cached_entry[1]
            validated_cached_url = resolve_and_validate_media_url(
                cached_stream.audio_url,
                allow_local_media=allow_private,
                headers=cached_stream.http_headers,
                check_redirects=validate_redirects,
            )
            if validated_cached_url != cached_stream.audio_url:
                return cached_stream.model_copy(update={"audio_url": validated_cached_url})
            return cached_stream

    if on_resolving is not None:
        on_resolving()

    safe_watch_url = resolve_and_validate_media_url(
        safe_url,
        allow_local_media=allow_private,
        headers={"User-Agent": DEFAULT_USER_AGENT},
        check_redirects=validate_redirects,
    )
    resolved = _extract_with_ytdlp(safe_watch_url)
    validated_audio_url = resolve_and_validate_media_url(
        resolved.audio_url,
        allow_local_media=allow_private,
        headers=resolved.http_headers,
        check_redirects=validate_redirects,
    )
    if validated_audio_url != resolved.audio_url:
        resolved = resolved.model_copy(update={"audio_url": validated_audio_url})
    expires_at = time.monotonic() + STREAM_CACHE_TTL_SEC
    with _STREAM_CACHE_LOCK:
        if len(_STREAM_CACHE) >= _MAX_CACHE_ENTRIES:
            cutoff = time.monotonic()
            expired_keys = [k for k, (exp, _) in _STREAM_CACHE.items() if exp <= cutoff]
            for key in expired_keys:
                _STREAM_CACHE.pop(key, None)
            if len(_STREAM_CACHE) >= _MAX_CACHE_ENTRIES:
                oldest_key = next(iter(_STREAM_CACHE))
                _STREAM_CACHE.pop(oldest_key, None)
        _STREAM_CACHE[safe_url] = (expires_at, resolved)
    return resolved
