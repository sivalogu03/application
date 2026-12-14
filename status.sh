#!/bin/sh
ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
PY="$ROOT_DIR/.venv/bin/python3"
[ -x "$PY" ] || PY="$ROOT_DIR/.venv/bin/python"
[ -x "$PY" ] || PY=$(command -v python3 || command -v python)
exec "$PY" "$ROOT_DIR/autopilot.py" status "$@"
