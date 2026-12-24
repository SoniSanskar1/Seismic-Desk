#!/usr/bin/env bash
# Seismic Desk Pro — One-Command macOS Local Launcher
# Usage: chmod +x desktop/run_mac.sh && ./desktop/run_mac.sh

set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [ ! -d ".venv" ]; then
  echo "[Seismic Desk] Creating Python virtual environment (.venv)..."
  python3 -m venv .venv
  .venv/bin/python -m pip install --upgrade pip
  .venv/bin/python -m pip install -r server/requirements.txt
fi

echo "[Seismic Desk] Launching background Menu Bar app & local server..."
echo "Tip: Grant Accessibility permission once in System Settings -> Privacy & Security -> Accessibility for Mac shortcuts."
exec .venv/bin/python desktop/tray_app.py "$@"
