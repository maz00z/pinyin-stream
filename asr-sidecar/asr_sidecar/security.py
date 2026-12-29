from __future__ import annotations

import ipaddress
import re
import secrets
import socket
from urllib.parse import urlparse

_EXTENSION_HOST_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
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
        "169.254.169.254",
        "::1",
        "0.0.0.0",
    }
)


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
    if port > 0 and origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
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


def is_setup_privileged_origin(origin: str | None, port: int) -> bool:
    if origin is None or origin == "":
        return True
    if any(ch in origin for ch in ("\r", "\n", "\x00")) or any(ch.isspace() for ch in origin):
        return False
    if origin in _TAURI_ORIGINS:
        return True
    return port > 0 and origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")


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


def generate_auth_token() -> str:
    return secrets.token_urlsafe(32)


def verify_bearer_token(
    expected: str | None,
    auth_header: str | None,
    query_token: str | None,
) -> bool:
    if expected is None:
        return True
    if auth_header:
        stripped = auth_header.strip()
        if len(stripped) > 7 and stripped[:7].lower() == "bearer ":
            candidate = stripped[7:].strip()
            if candidate and secrets.compare_digest(candidate, expected):
                return True
    if query_token:
        candidate_q = query_token.strip()
        if candidate_q and secrets.compare_digest(candidate_q, expected):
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
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_blocked_ip(ip.ipv4_mapped)
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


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
    hostname = parsed.hostname
    if not hostname:
        raise ValueError("Media URL missing hostname")

    if allow_private:
        return cleaned

    host = hostname.lower().rstrip(".")
    if host in _BLOCKED_HOSTNAMES or host.endswith(".localhost"):
        raise ValueError(f"Blocked private or metadata host: {host}")

    ip_literal = _parse_ip_literal(host)
    if ip_literal is not None:
        if _is_blocked_ip(ip_literal):
            raise ValueError(f"Blocked private or reserved IP address: {host}")
        return cleaned

    if host.isdigit() or host.startswith("0x"):
        raise ValueError(f"Blocked ambiguous numeric host: {host}")

    try:
        addr_infos = socket.getaddrinfo(host, None)
    except OSError:
        return cleaned

    for info in addr_infos:
        raw_ip = str(info[4][0]).split("%", 1)[0]
        resolved_ip = _parse_ip_literal(raw_ip)
        if resolved_ip is not None and _is_blocked_ip(resolved_ip):
            raise ValueError(f"Media URL resolves to blocked IP address: {raw_ip}")

    return cleaned


def validate_image_bytes(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None
