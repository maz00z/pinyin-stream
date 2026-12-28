# Security Policy

## Privacy & Local-First Boundary

PinyinStream is designed so all speech recognition, dictionary lookup, and scene clipping happen locally on your device:

- The sidecar binds strictly to `127.0.0.1:8766` by default (loopback-only unless you explicitly pass `--host 0.0.0.0` for private LAN / Tailscale sharing).
- The browser extension avoids `<all_urls>` host permissions and only activates on supported video origins.
- No audio, video, captions, or browsing telemetry are ever sent to third-party cloud APIs.

## Reporting a Vulnerability

If you discover a security vulnerability (for example, CORS/WebSocket bypasses, command injection in `ffmpeg` invocation, or extension permission escalation), please report it privately via GitHub Security Advisories at:

https://github.com/maz00z/pinyin-stream/security/advisories/new

Please do not open public issues for unpatched security vulnerabilities.
