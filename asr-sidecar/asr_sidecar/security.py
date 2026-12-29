from __future__ import annotations

import ipaddress
import os
import re
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

_EXTENSION_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_HLS_URI_ATTR_RE = re.compile(r'URI="([^"]+)"', re.IGNORECASE)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_WILDCARD_BIND_HOSTS = frozenset({"0.0.0.0", "::"})
_TAURI_ORIGINS = frozenset(
    {
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
    }
)
_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata.goog",
        "169.254.169.254",
        "::1",
        "0.0.0.0",
        "::",
    }
)
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")
_REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
_MAX_HLS_MANIFEST_BYTES = 512 * 1024
_MAX_ACTIVE_WS_TICKETS = 256


def resolve_data_dir(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit.expanduser().resolve()
    env_dir = os.environ.get("PINYINSTREAM_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return (base / "PinyinStream").resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "PinyinStream").resolve()
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".local" / "share")
    return (base / "pinyinstream").resolve()


def generate_auth_token() -> str:
    return secrets.token_hex(32)


def load_or_create_auth_token(data_dir: Path) -> tuple[str, Path, bool]:
    data_dir.mkdir(parents=True, exist_ok=True)
    token_path = data_dir / "auth.token"
    if token_path.exists():
        try:
            existing = token_path.read_text(encoding="utf-8").strip()
            if (
                len(existing) >= 32
                and not any(ch.isspace() or ch in "\r\n\x00" for ch in existing)
            ):
                if os.name != "nt":
                    os.chmod(token_path, 0o600)
                return existing, token_path, False
        except OSError:
            pass

    token = generate_auth_token()
    if os.name != "nt":
        fd = os.open(token_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, (token + "\n").encode("ascii"))
        finally:
            os.close(fd)
        os.chmod(token_path, 0o600)
    else:
        tmp_path = token_path.with_suffix(".token.tmp")
        tmp_path.write_text(token + "\n", encoding="ascii")
        tmp_path.replace(token_path)
    return token, token_path, True


class WsTicketStore:
    def __init__(self, ttl_sec: float = 30.0, max_tickets: int = _MAX_ACTIVE_WS_TICKETS) -> None:
        self._ttl_sec = max(0.01, float(ttl_sec))
        self._max_tickets = max(1, int(max_tickets))
        self._lock = threading.Lock()
        self._tickets: dict[str, float] = {}

    @property
    def ttl_sec(self) -> int:
        return max(1, int(round(self._ttl_sec)))

    def _prune_unlocked(self, now: float) -> None:
        expired = [tok for tok, exp in self._tickets.items() if exp <= now]
        for tok in expired:
            self._tickets.pop(tok, None)

    def issue(self) -> tuple[str, int]:
        now = time.monotonic()
        ticket = secrets.token_urlsafe(32)
        with self._lock:
            self._prune_unlocked(now)
            while len(self._tickets) >= self._max_tickets:
                oldest = next(iter(self._tickets))
                self._tickets.pop(oldest, None)
            self._tickets[ticket] = now + self._ttl_sec
        return ticket, self.ttl_sec

    def consume(self, ticket: str | None) -> bool:
        if not ticket:
            return False
        candidate = ticket.strip()
        if not candidate:
            return False
        now = time.monotonic()
        with self._lock:
            self._prune_unlocked(now)
            matched_key: str | None = None
            for stored in self._tickets:
                if secrets.compare_digest(stored, candidate):
                    matched_key = stored
                    break
            if matched_key is None:
                return False
            expires_at = self._tickets.pop(matched_key)
            return now <= expires_at


def _parse_host_header(raw: str) -> tuple[str, int | None] | None:
    if not raw or any(ch in raw for ch in ("\r", "\n", "\x00")) or any(ch.isspace() for ch in raw):
        return None
    cleaned = raw.strip()
    if cleaned.startswith("["):
        end_bracket = cleaned.find("]")
        if end_bracket == -1:
            return None
        host_part = cleaned[1:end_bracket].lower()
        rest = cleaned[end_bracket + 1 :]
        if not host_part:
            return None
        if not rest:
            return host_part, None
        if not rest.startswith(":"):
            return None
        port_str = rest[1:]
        if not port_str.isdigit():
            return None
        port_val = int(port_str)
        if not (1 <= port_val <= 65535):
            return None
        return host_part, port_val

    colon_count = cleaned.count(":")
    if colon_count > 1:
        return None
    if colon_count == 1:
        host_part, port_str = cleaned.split(":", 1)
        if not host_part or not port_str.isdigit():
            return None
        port_val = int(port_str)
        if not (1 <= port_val <= 65535):
            return None
        return host_part.lower(), port_val
    return cleaned.lower(), None


def is_allowed_host_header(
    host_header: str | None,
    bind_host: str,
    port: int,
    extra_hosts: frozenset[str] = frozenset(),
) -> bool:
    if host_header is None:
        return False
    parsed = _parse_host_header(host_header)
    if parsed is None:
        return False
    req_host, req_port = parsed
    if req_port is not None and port > 0 and req_port != port:
        return False

    if req_host in _LOOPBACK_HOSTS:
        return True
    if req_host in extra_hosts:
        return True

    normalized_bind = bind_host.strip().lower().strip("[]")
    if normalized_bind in _LOOPBACK_HOSTS:
        return False
    if normalized_bind in _WILDCARD_BIND_HOSTS:
        return _parse_ip_literal(req_host) is not None
    return req_host == normalized_bind


def is_allowed_origin(
    origin: str | None,
    port: int,
    extra_origins: frozenset[str] = frozenset(),
) -> bool:
    if origin is None or origin == "":
        return True
    if any(ch in origin for ch in ("\r", "\n", "\x00")) or any(ch.isspace() for ch in origin):
        return False
    if origin in extra_origins or origin in _TAURI_ORIGINS:
        return True
    if port > 0 and origin in (
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
        f"http://[::1]:{port}",
    ):
        return True

    parsed = urlparse(origin)
    if parsed.scheme in ("moz-extension", "chrome-extension"):
        return (
            bool(parsed.netloc)
            and parsed.username is None
            and parsed.password is None
            and parsed.path == ""
            and parsed.params == ""
            and parsed.query == ""
            and parsed.fragment == ""
            and _EXTENSION_HOST_RE.fullmatch(parsed.netloc) is not None
        )
    return False


def cors_headers_for_origin(
    origin: str | None,
    port: int,
    extra_origins: frozenset[str] = frozenset(),
) -> dict[str, str]:
    headers: dict[str, str] = {
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type, Authorization",
        "Cache-Control": "no-store",
    }
    if origin and is_allowed_origin(origin, port=port, extra_origins=extra_origins):
        headers["Access-Control-Allow-Origin"] = origin
        headers["Vary"] = "Origin"
    return headers


def is_loopback_host(host: str) -> bool:
    normalized = host.strip().lower().strip("[]")
    return normalized in _LOOPBACK_HOSTS


def verify_bearer_token(
    expected: str | None,
    auth_header: str | None,
) -> bool:
    if expected is None:
        return True
    if not auth_header:
        return False
    stripped = auth_header.strip()
    if len(stripped) > 7 and stripped[:7].lower() == "bearer ":
        candidate = stripped[7:].strip()
        if candidate and secrets.compare_digest(candidate, expected):
            return True
    return False


def sanitize_header_value(raw: str) -> str:
    if "\r" in raw or "\n" in raw or "\x00" in raw:
        raise ValueError("Header value contains forbidden control characters")
    return raw.strip()


def sanitize_page_origin(raw: str) -> str:
    if not raw or "\r" in raw or "\n" in raw or "\x00" in raw:
        return ""
    cleaned = raw.strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return ""
    if not parsed.netloc or not parsed.hostname:
        return ""
    if parsed.username is not None or parsed.password is not None:
        return ""
    if any(ch.isspace() for ch in parsed.netloc):
        return ""
    return f"{scheme}://{parsed.netloc}"


def _parse_ip_literal(raw: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(raw)
    except ValueError:
        return None


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _is_blocked_ip(ip.ipv4_mapped)
        if ip.sixtofour is not None and _is_blocked_ip(ip.sixtofour):
            return True
        if ip.teredo is not None and (
            _is_blocked_ip(ip.teredo[0]) or _is_blocked_ip(ip.teredo[1])
        ):
            return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def _is_ambiguous_numeric_host(host: str) -> bool:
    if host.isdigit() or host.startswith("0x"):
        return True
    parts = host.split(".")
    if len(parts) >= 2 and all(
        part.isdigit() or part.startswith("0x") for part in parts if part
    ):
        for part in parts:
            if part.startswith("0x") or (len(part) > 1 and part.startswith("0")):
                return True
        if len(parts) < 4:
            return True
    return False


def validate_media_url(url: str, allow_private: bool = False) -> str:
    if not url or "\r" in url or "\n" in url or "\x00" in url:
        raise ValueError("Media URL is empty or contains forbidden control characters")
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("Media URL is empty")

    parsed = urlparse(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Unsupported media URL scheme: {scheme or '(empty)'}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Media URL must not contain embedded credentials")
    hostname = parsed.hostname
    if not hostname:
        raise ValueError("Media URL missing hostname")

    if allow_private:
        return cleaned

    host = hostname.lower().rstrip(".")
    if host in _BLOCKED_HOSTNAMES or any(host.endswith(suf) for suf in _BLOCKED_HOST_SUFFIXES):
        raise ValueError(f"Blocked private or metadata host: {host}")

    ip_literal = _parse_ip_literal(host)
    if ip_literal is not None:
        if _is_blocked_ip(ip_literal):
            raise ValueError(f"Blocked private or reserved IP address: {host}")
        return cleaned

    if _is_ambiguous_numeric_host(host):
        raise ValueError(f"Blocked ambiguous numeric host: {host}")

    try:
        addr_infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise ValueError(f"Failed to resolve media host {host!r}: {exc}") from exc

    if not addr_infos:
        raise ValueError(f"Media host {host!r} resolved to no IP addresses")

    for info in addr_infos:
        raw_ip = str(info[4][0]).split("%", 1)[0]
        resolved_ip = _parse_ip_literal(raw_ip)
        if resolved_ip is None or _is_blocked_ip(resolved_ip):
            raise ValueError(f"Media URL resolves to blocked IP address: {raw_ip}")

    return cleaned


def is_hls_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    return parsed.path.lower().endswith(".m3u8")


def validate_hls_manifest_urls(
    manifest_text: str,
    base_url: str,
    *,
    allow_local_media: bool = False,
) -> None:
    if allow_local_media:
        return
    for raw_line in manifest_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#"):
            for match in _HLS_URI_ATTR_RE.finditer(line):
                uri = match.group(1).strip()
                if uri:
                    validate_media_url(urljoin(base_url, uri), allow_private=False)
            continue
        validate_media_url(urljoin(base_url, line), allow_private=False)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        return None


def resolve_and_validate_media_url(
    url: str,
    allow_local_media: bool = False,
    *,
    headers: dict[str, str] | None = None,
    check_redirects: bool = True,
    max_redirects: int = 5,
    timeout: float = 5.0,
) -> str:
    current = validate_media_url(url, allow_private=allow_local_media)
    if allow_local_media or not check_redirects:
        return current

    safe_headers: dict[str, str] = {}
    if headers:
        for raw_k, raw_v in headers.items():
            try:
                k = sanitize_header_value(raw_k)
                v = sanitize_header_value(raw_v)
            except ValueError:
                continue
            if k and v and ":" not in k and not any(ch.isspace() for ch in k):
                safe_headers[k] = v

    opener = urllib.request.build_opener(_NoRedirectHandler())
    for _ in range(max_redirects + 1):
        current = validate_media_url(current, allow_private=False)
        hls_candidate = is_hls_url(current)
        method = "GET" if hls_candidate else "HEAD"
        req = urllib.request.Request(current, headers=safe_headers, method=method)
        try:
            with opener.open(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 200))
                if status in _REDIRECT_STATUS_CODES:
                    location = resp.headers.get("Location")
                    if not location:
                        raise ValueError("Redirect response missing Location header")
                    current = validate_media_url(
                        urljoin(current, location.strip()),
                        allow_private=False,
                    )
                    continue
                content_type = str(resp.headers.get("Content-Type", "")).lower()
                if hls_candidate or "mpegurl" in content_type:
                    raw_manifest = resp.read(_MAX_HLS_MANIFEST_BYTES)
                    manifest_text = raw_manifest.decode("utf-8", errors="replace")
                    validate_hls_manifest_urls(
                        manifest_text,
                        current,
                        allow_local_media=False,
                    )
                return current
        except urllib.error.HTTPError as exc:
            if exc.code in _REDIRECT_STATUS_CODES:
                location = exc.headers.get("Location")
                if not location:
                    raise ValueError("Redirect response missing Location header") from exc
                current = validate_media_url(
                    urljoin(current, location.strip()),
                    allow_private=False,
                )
                continue
            return current
        except urllib.error.URLError as exc:
            raise ValueError(f"Failed to validate media URL {current!r}: {exc}") from exc

    raise ValueError(f"Too many HTTP redirects (>{max_redirects})")


def validate_image_bytes(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None
