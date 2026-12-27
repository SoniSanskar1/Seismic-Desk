# Package separated Windows, macOS, and Android release artifacts + SHA256SUMS.txt
# Usage: .\desktop\package_release.ps1 -Version "2.0.0"

param(
    [string]$Version = "2.0.0"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$OutDir = Join-Path $Root "release\v$Version"
if (Test-Path $OutDir) { Remove-Item -Recurse -Force $OutDir }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

# 1. Windows Release Artifacts
$WinSetupSrc = Join-Path $Root "dist\Seismic Desk Setup.exe"
$WinAppSrc = Join-Path $Root "dist\Seismic Desk.exe"
if (-not (Test-Path $WinSetupSrc)) { throw "Missing $WinSetupSrc - run .\desktop\build_windows.ps1 first" }
if (-not (Test-Path $WinAppSrc)) { throw "Missing $WinAppSrc - run .\desktop\build_windows.ps1 first" }

$WinSetupDst = Join-Path $OutDir "SeismicDesk-Windows-Setup-v$Version.exe"
$WinPortableDst = Join-Path $OutDir "SeismicDesk-Windows-Portable-v$Version.exe"
Copy-Item $WinSetupSrc $WinSetupDst -Force
Copy-Item $WinAppSrc $WinPortableDst -Force
Write-Host "[Windows] Packaged Setup & Portable EXEs" -ForegroundColor Green

# 2. macOS Release Artifact (Self-contained ZIP with double-click .command launcher)
$MacStage = Join-Path $OutDir "_mac_stage\Seismic Desk"
New-Item -ItemType Directory -Force -Path (Join-Path $MacStage "desktop") | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $MacStage "server") | Out-Null

Copy-Item (Join-Path $Root "desktop\tray_app.py") (Join-Path $MacStage "desktop\tray_app.py") -Force

# Ensure LF line endings for macOS shell scripts
$runMacContent = (Get-Content -Raw (Join-Path $Root "desktop\run_mac.sh")) -replace "`r`n", "`n"
[System.IO.File]::WriteAllText((Join-Path $MacStage "desktop\run_mac.sh"), $runMacContent, (New-Object System.Text.UTF8Encoding $false))

$cmdContent = @(
    "#!/usr/bin/env bash"
    'cd "$(dirname "$0")"'
    'chmod +x desktop/run_mac.sh'
    'exec ./desktop/run_mac.sh'
) -join "`n"
[System.IO.File]::WriteAllText((Join-Path $MacStage "Launch Seismic Desk.command"), $cmdContent + "`n", (New-Object System.Text.UTF8Encoding $false))

$macReadme = @"
Seismic Desk v$Version for macOS
================================

Quick Start:
1. Unzip this folder anywhere (e.g. Applications or Desktop).
2. Double-click "Launch Seismic Desk.command" (or run in Terminal):
      chmod +x desktop/run_mac.sh && ./desktop/run_mac.sh
3. First launch automatically sets up a local Python venv and starts Seismic Desk
   in your macOS Menu Bar + opens the Seismic Desk console at http://localhost:8000.
4. Optional (for PC shortcuts): grant Accessibility permission once in
   System Settings -> Privacy & Security -> Accessibility.
"@
[System.IO.File]::WriteAllText((Join-Path $MacStage "README-macOS.txt"), ($macReadme -replace "`r`n", "`n"), (New-Object System.Text.UTF8Encoding $false))

# Copy server/ without __pycache__
Get-ChildItem -Path (Join-Path $Root "server") -Recurse | Where-Object {
    $_.FullName -notmatch "\\__pycache__(\\|$)" -and $_.Extension -ne ".pyc"
} | ForEach-Object {
    $rel = $_.FullName.Substring((Join-Path $Root "server").Length).TrimStart("\")
    $dest = Join-Path (Join-Path $MacStage "server") $rel
    if ($_.PSIsContainer) {
        New-Item -ItemType Directory -Force -Path $dest | Out-Null
    } else {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dest) | Out-Null
        Copy-Item $_.FullName $dest -Force
    }
}

$MacZipDst = Join-Path $OutDir "SeismicDesk-macOS-v$Version.zip"
Compress-Archive -Path (Join-Path $OutDir "_mac_stage\Seismic Desk") -DestinationPath $MacZipDst -Force
Remove-Item -Recurse -Force (Join-Path $OutDir "_mac_stage")
Write-Host "[macOS]   Packaged $MacZipDst" -ForegroundColor Green

# 3. Android Signed Release APK
$ApkSrc = Join-Path $Root "android-app\app\build\outputs\apk\release\app-release.apk"
if (-not (Test-Path $ApkSrc)) { throw "Missing signed release APK at $ApkSrc" }
$ApkDst = Join-Path $OutDir "SeismicDesk-Android-v$Version.apk"
Copy-Item $ApkSrc $ApkDst -Force
Write-Host "[Android] Packaged Signed Release APK" -ForegroundColor Green

# 4. Generate SHA256SUMS.txt (verified automatically by Android AppUpdater.kt)
$Assets = @(
    $WinSetupDst,
    $WinPortableDst,
    $MacZipDst,
    $ApkDst
)
$sumLines = @()
foreach ($file in $Assets) {
    $hash = (Get-FileHash -Path $file -Algorithm SHA256).Hash.ToLower()
    $name = Split-Path -Leaf $file
    $sumLines += "$hash  $name"
}
$SumsPath = Join-Path $OutDir "SHA256SUMS.txt"
[System.IO.File]::WriteAllText($SumsPath, ($sumLines -join "`n") + "`n", (New-Object System.Text.UTF8Encoding $false))

# 5. Generate Clean Platform-Separated Release Notes
$Notes = @"
## Seismic Desk v$Version

Turn any ordinary desk into a smart touch, tap-combo, and knock-controlled surface using only your phone lying flat on the table.

### Downloads by Platform

#### Windows
- **``SeismicDesk-Windows-Setup-v$Version.exe``** *(Recommended)* - Graphical installer that installs **Seismic Desk** into ``%LOCALAPPDATA%\Programs\Seismic Desk``, creates Start Menu & Desktop shortcuts, registers in Windows Installed Apps (with Uninstall), and keeps running silently in the **Windows System Tray** even when you close the app window.
- **``SeismicDesk-Windows-Portable-v$Version.exe``** - Standalone portable desktop app (no install required).

#### macOS
- **``SeismicDesk-macOS-v$Version.zip``** - Unzip and double-click ``Launch Seismic Desk.command`` (or run ``./desktop/run_mac.sh``) to start the macOS Menu Bar app + local server.

#### Android
- **``SeismicDesk-Android-v$Version.apk``** - Signed Release APK for Android 8.0+ (``minSdk 26``).
  - Includes **Zero-IP Wi-Fi Auto-Discovery**, **400+ Hz IMU + 48 kHz Dual-Mic** streaming, Foreground Service background running, Studio Light/Dark theme, and **60-Second Desk Calibration** right from your phone.
  - **Verified In-App Updater:** Tap **Update** in the app header to check GitHub Releases, verify both the **SHA-256 release checksum** (``SHA256SUMS.txt``) and the **Android Release Signing Certificate**, and install updates directly in-app.

### Highlights in v$Version
- **Magnetic-Free 360-Degree Orientation & Top-Center Stability:** Switched Android yaw tracking to 6-axis ``TYPE_GAME_ROTATION_VECTOR`` (zero magnetometer interference near monitors, laptops, and mechanical keyboards) with flat-desk auto-anchoring so sliding the phone from Center to Top Center or rotating Horizontal <-> Vertical keeps Left/Right rock solid.
- **2-Expert Position & Angle ML Engine:** Separates **Aligned Dual-Mic + Position-Invariant** inference (preserving full 48 kHz Stereo ITD strength across desk spots) from **Vertical-Safe IMU + Mono-Audio** inference (``±90°``), auto-upgrading existing desk profiles on startup with zero retraining required.
- **Acoustic Mechanical Keyboard Rejection & Dual-Mic Priority Isolation:** Blocks bright keycap clacks and heavy spacebar thocks directly at the DSP gate (bypassed when recording ``Ignore``), isolates phone 48 kHz dual-mic audio from mono laptop-mic fallback, and tightens ``Ignore``-class vote protection.
- **Showcase README & Real-Desk Telemetry:** Added real-desk sensor fusion graphs, 411 Hz bounce-guard / multi-tap diagrams, Mermaid architecture, and desktop + Android UI showcases.

### Verification (``SHA256SUMS.txt``)
``````
$($sumLines -join "`n")
``````
"@
$NotesPath = Join-Path $OutDir "RELEASE_NOTES.md"
[System.IO.File]::WriteAllText($NotesPath, ($Notes -replace "`r`n", "`n"), (New-Object System.Text.UTF8Encoding $false))

Write-Host "`nAll release assets ready in: $OutDir" -ForegroundColor Cyan
Get-ChildItem $OutDir | Select-Object Name, @{Name="SizeMB";Expression={[math]::Round($_.Length/1MB,2)}} | Format-Table -AutoSize
