#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SIDECAR_DIR="${SCRIPT_DIR}/asr-sidecar"
HOST_NAME="pinyin_stream_host"

if [[ ! -d "${SIDECAR_DIR}" ]]; then
  echo "Error: asr-sidecar directory not found at ${SIDECAR_DIR}" >&2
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
cat > "${LAUNCHER_SH}" <<EOF
#!/usr/bin/env bash
set -euo pipefail
export PATH="\${HOME}/.local/bin:/opt/homebrew/bin:/usr/local/bin:\${PATH}"
cd "${SIDECAR_DIR}"
if [[ -x "${SIDECAR_DIR}/.venv/bin/python" ]]; then
  exec "${SIDECAR_DIR}/.venv/bin/python" -m asr_sidecar.native_host "\$@"
fi
exec uv run python -m asr_sidecar.native_host "\$@"
EOF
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

echo "Registered Firefox Native Messaging host: ${HOST_NAME}"
echo "  Manifest : ${MANIFEST_PATH}"
echo "  Launcher : ${LAUNCHER_SH}"
