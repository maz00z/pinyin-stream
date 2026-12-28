$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "asr-sidecar")
Write-Host "Starting Pinyin Stream Mandarin ASR Sidecar on http://127.0.0.1:8766 ..." -ForegroundColor Cyan
uv run python -m asr_sidecar @args
