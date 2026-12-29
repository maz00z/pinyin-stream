# Optional / Experimental: Registers a standalone Firefox Native Messaging host manifest.
# Standard PinyinStream setups do NOT require native messaging: captioned videos work
# extension-only, and uncaptioned ASR pairs directly with the Desktop Companion / local
# sidecar via the OS AppData pairing token (127.0.0.1:8766).

$ErrorActionPreference = "Stop"

$SidecarDir = Join-Path $PSScriptRoot "asr-sidecar"
$VenvPython = Join-Path $SidecarDir ".venv\Scripts\python.exe"
$LauncherBat = Join-Path $SidecarDir "native-host-launcher.bat"
$ManifestPath = Join-Path $SidecarDir "pinyin_stream_host.json"
$RegKeyPath = "HKCU:\Software\Mozilla\NativeMessagingHosts\pinyin_stream_host"

if (-not (Test-Path $SidecarDir)) {
    throw "asr-sidecar directory not found at $SidecarDir"
}

foreach ($Candidate in @($SidecarDir, $VenvPython)) {
    if ($Candidate -match '["%!&|<>\r\n]') {
        throw "Unsafe cmd.exe batch metacharacter in path: $Candidate"
    }
}

if (Test-Path $VenvPython) {
    $BatContent = "@echo off`r`nchcp 65001 >nul`r`ncd /d `"$SidecarDir`"`r`n`"$VenvPython`" -m asr_sidecar.native_host %*`r`n"
} else {
    $BatContent = "@echo off`r`nchcp 65001 >nul`r`ncd /d `"$SidecarDir`"`r`nuv run python -m asr_sidecar.native_host %*`r`n"
}

$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($LauncherBat, $BatContent, $Utf8NoBom)

$ManifestObject = [ordered]@{
    name               = "pinyin_stream_host"
    description        = "Pinyin Stream Local Mandarin ASR Sidecar Launcher"
    path               = $LauncherBat
    type               = "stdio"
    allowed_extensions = @(
        "pinyin-stream@local.dev",
        "kisskh-companion@local.dev"
    )
}
$ManifestJson = ($ManifestObject | ConvertTo-Json -Depth 4) + "`n"
[System.IO.File]::WriteAllText($ManifestPath, $ManifestJson, $Utf8NoBom)

New-Item -Path $RegKeyPath -Force | Out-Null
Set-ItemProperty -Path $RegKeyPath -Name "(Default)" -Value $ManifestPath

Write-Host "Registered optional Firefox Native Messaging host: pinyin_stream_host" -ForegroundColor Green
Write-Host "  Manifest : $ManifestPath"
Write-Host "  Launcher : $LauncherBat"
Write-Host "  Registry : $RegKeyPath"
