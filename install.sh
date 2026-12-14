#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$ROOT_DIR/.venv"
PY_BIN="$(command -v python3 || command -v python || true)"
if [ -z "$PY_BIN" ]; then
  echo "Python 3.10+ not found on PATH. Install Python 3 first." >&2
  exit 1
fi

echo "=== Job Application Autopilot Installer ==="
if [ ! -x "$VENV_DIR/bin/python3" ] && [ ! -x "$VENV_DIR/bin/python" ]; then
  echo "[1/4] Creating virtual environment at $VENV_DIR..."
  "$PY_BIN" -m venv "$VENV_DIR"
else
  echo "[1/4] Reusing existing virtual environment at $VENV_DIR."
fi

VENV_PY="$VENV_DIR/bin/python3"
[ -x "$VENV_PY" ] || VENV_PY="$VENV_DIR/bin/python"

echo "[2/4] Installing Python dependencies from requirements.txt..."
"$VENV_PY" -m pip install --upgrade pip
"$VENV_PY" -m pip install -r "$ROOT_DIR/requirements.txt"

echo "[3/4] Installing Playwright Chromium runtime..."
"$VENV_PY" -m playwright install chromium

if [ "${1:-}" = "--skip-setup" ]; then
  echo "[4/4] Skipped setup (--skip-setup set). Run ./setup.sh when ready."
  exit 0
fi

echo "[4/4] Launching interactive ./setup.sh wizard..."
exec "$ROOT_DIR/setup.sh" "$@"
