#!/usr/bin/env bash
# Optional / Experimental: Registers a standalone Firefox Native Messaging host manifest.
# Standard PinyinStream setups do NOT require native messaging: captioned videos work
# extension-only, and uncaptioned ASR pairs directly with the Desktop Companion / local
# sidecar via the OS AppData pairing token (127.0.0.1:8766).
set -euo pipefail

posix_quote() {
  local s="$1"
  local sq="'"
  local repl="'\\''"
  printf "'%s'" "${s//"${sq}"/${repl}}"
}

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SIDECAR_DIR="${SCRIPT_DIR}/asr-sidecar"
HOST_NAME="pinyin_stream_host"

if [[ ! -d "${SIDECAR_DIR}" ]]; then
  echo "Error: asr-sidecar directory not found at ${SIDECAR_DIR}" >&2
  exit 1
fi

if [[ "${SIDECAR_DIR}" == *$'\n'* || "${SIDECAR_DIR}" == *$'\r'* ]]; then
  echo "Error: asr-sidecar path must not contain newline characters" >&2
  exit 1
fi

OS_NAME="$(uname -s)"
case "${OS_NAME}" in
  Darwin)
    MANIFEST_DIR="${HOME}/Library/Application Support/Mozilla/NativeMessagingHosts"
    ;;
  Linux)
    MANIFEST_DIR="${HOME}/.mozilla/native-messaging-hosts"
    ;;
  *)
    echo "Error: Unsupported OS '${OS_NAME}'. Use install-native-host.ps1 on Windows." >&2
    exit 1
    ;;
esac

LAUNCHER_SH="${SIDECAR_DIR}/native-host-launcher.sh"
QUOTED_SIDECAR_DIR="$(posix_quote "${SIDECAR_DIR}")"
QUOTED_VENV_PYTHON="$(posix_quote "${SIDECAR_DIR}/.venv/bin/python")"

{
  printf '%s\n' '#!/usr/bin/env bash'
  printf '%s\n' 'set -euo pipefail'
  printf '%s\n' 'export PATH="${HOME}/.local/bin:/opt/homebrew/bin:/usr/local/bin:${PATH}"'
  printf 'cd -- %s\n' "${QUOTED_SIDECAR_DIR}"
  printf 'if [[ -x %s ]]; then\n' "${QUOTED_VENV_PYTHON}"
  printf '  exec %s -m asr_sidecar.native_host "$@"\n' "${QUOTED_VENV_PYTHON}"
  printf '%s\n' 'fi'
  printf '%s\n' 'exec uv run python -m asr_sidecar.native_host "$@"'
} > "${LAUNCHER_SH}"
chmod +x "${LAUNCHER_SH}"

mkdir -p "${MANIFEST_DIR}"
MANIFEST_PATH="${MANIFEST_DIR}/${HOST_NAME}.json"
ESCAPED_LAUNCHER="${LAUNCHER_SH//\\/\\\\}"
ESCAPED_LAUNCHER="${ESCAPED_LAUNCHER//\"/\\\"}"

cat > "${MANIFEST_PATH}" <<EOF
{
  "name": "${HOST_NAME}",
  "description": "Pinyin Stream Local Mandarin ASR Sidecar Launcher",
  "path": "${ESCAPED_LAUNCHER}",
  "type": "stdio",
  "allowed_extensions": [
    "pinyin-stream@local.dev",
    "kisskh-companion@local.dev"
  ]
}
EOF

echo "Registered optional Firefox Native Messaging host: ${HOST_NAME}"
echo "  Manifest : ${MANIFEST_PATH}"
echo "  Launcher : ${LAUNCHER_SH}"
