# Build standalone Windows "dist\Seismic Desk.exe" (Background System Tray App + Server + UI)
# Usage: .\desktop\build_windows.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

# Prefer Python 3.11+ for PyInstaller (Python 3.10.0 has a known CPython dis.py bytecode bug)
$BuildVenv = Join-Path $Root ".venv-build"
$Py = Join-Path $BuildVenv "Scripts\python.exe"

if (-not (Test-Path $Py)) {
    Write-Host "[0/3] Creating clean Python 3.11 build environment (.venv-build)..." -ForegroundColor Cyan
    & py -3.11 -m venv $BuildVenv
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Falling back to .venv..." -ForegroundColor Yellow
        $Py = Join-Path $Root ".venv\Scripts\python.exe"
    } else {
        & $Py -m pip install --upgrade pip
        & $Py -m pip install -r server/requirements.txt "pyinstaller>=6.10.0" "pystray>=0.19.5"
        if ($LASTEXITCODE -ne 0) { throw "Failed to install build dependencies" }
    }
}

Write-Host "[1/3] Generating Seismic Desk app icon..." -ForegroundColor Cyan
& $Py -c "
from desktop.tray_app import create_tray_icon_image
img = create_tray_icon_image(512)
img.save('desktop/seismic_desk.ico', format='ICO', sizes=[(256,256),(128,128),(64,64),(48,48),(32,32),(24,24),(16,16)])
print('Saved desktop/seismic_desk.ico')
"
if ($LASTEXITCODE -ne 0) { throw "Failed to generate app icon" }

Write-Host "[2/3] Bundling standalone dist\Seismic Desk.exe with PyInstaller..." -ForegroundColor Cyan
& $Py -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --noconsole `
    --name "Seismic Desk" `
    --icon "desktop/seismic_desk.ico" `
    --add-data "server/static;server/static" `
    --hidden-import "uvicorn.logging" `
    --hidden-import "uvicorn.loops.auto" `
    --hidden-import "uvicorn.protocols.http.auto" `
    --hidden-import "uvicorn.protocols.websockets.auto" `
    --hidden-import "uvicorn.lifespan.on" `
    --hidden-import "sklearn.ensemble._forest" `
    --hidden-import "sklearn.neighbors._classification" `
    --hidden-import "pystray._win32" `
    "desktop/tray_app.py"

if ($LASTEXITCODE -ne 0) { throw "PyInstaller build failed with exit code $LASTEXITCODE" }

$Exe = Join-Path $Root "dist\Seismic Desk.exe"
if (-not (Test-Path $Exe)) { throw "Expected $Exe was not created" }
$SizeMB = [math]::Round((Get-Item $Exe).Length / 1MB, 1)
Write-Host "`n[3/3] SUCCESS! Standalone Windows app ready at: $Exe ($SizeMB MB)" -ForegroundColor Green
