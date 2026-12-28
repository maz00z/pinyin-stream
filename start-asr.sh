#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SIDECAR_DIR="${SCRIPT_DIR}/asr-sidecar"

if ! command -v uv >/dev/null 2>&1; then
  echo "Error: 'uv' is required but was not found on PATH." >&2
  echo "Install uv: https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "Warning: 'ffmpeg' was not found on PATH. VOD Lookahead and audio clipping require ffmpeg." >&2
  echo "Install via Homebrew (brew install ffmpeg) or your system package manager." >&2
fi

cd "${SIDECAR_DIR}"
echo "Starting Pinyin Stream Mandarin ASR Sidecar..."
exec uv run python -m asr_sidecar "$@"
