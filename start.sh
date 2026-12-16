#!/bin/sh
ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ -z "${PLAYWRIGHT_NODEJS_PATH:-}" ] && { [ -n "${TERMUX_VERSION:-}" ] || [ -d "/data/data/com.termux/files/usr" ]; }; then
  NODE_BIN=$(command -v node || true)
  [ -n "$NODE_BIN" ] && export PLAYWRIGHT_NODEJS_PATH="$NODE_BIN"
fi
PY="$ROOT_DIR/.venv/bin/python3"
[ -x "$PY" ] || PY="$ROOT_DIR/.venv/bin/python"
[ -x "$PY" ] || PY=$(command -v python3 || command -v python)
exec "$PY" "$ROOT_DIR/autopilot.py" start "$@"
