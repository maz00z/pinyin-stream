$ErrorActionPreference = "Stop"

$SidecarDir = Join-Path $PSScriptRoot "asr-sidecar"
$VenvPython = Join-Path $SidecarDir ".venv\Scripts\python.exe"
$LauncherBat = Join-Path $SidecarDir "native-host-launcher.bat"
$ManifestPath = Join-Path $SidecarDir "pinyin_stream_host.json"
$RegKeyPath = "HKCU:\Software\Mozilla\NativeMessagingHosts\pinyin_stream_host"

if (-not (Test-Path $SidecarDir)) {
    throw "asr-sidecar directory not found at $SidecarDir"
}

if (Test-Path $VenvPython) {
    $BatContent = "@echo off`r`ncd /d `"$SidecarDir`"`r`n`"$VenvPython`" -m asr_sidecar.native_host %*`r`n"
} else {
    $BatContent = "@echo off`r`ncd /d `"$SidecarDir`"`r`nuv run python -m asr_sidecar.native_host %*`r`n"
}
Set-Content -Path $LauncherBat -Value $BatContent -Encoding Ascii -NoNewline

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
$ManifestJson = $ManifestObject | ConvertTo-Json -Depth 4
Set-Content -Path $ManifestPath -Value $ManifestJson -Encoding UTF8

New-Item -Path $RegKeyPath -Force | Out-Null
Set-ItemProperty -Path $RegKeyPath -Name "(Default)" -Value $ManifestPath

Write-Host "Registered Firefox Native Messaging host: pinyin_stream_host" -ForegroundColor Green
Write-Host "  Manifest : $ManifestPath"
Write-Host "  Launcher : $LauncherBat"
Write-Host "  Registry : $RegKeyPath"
