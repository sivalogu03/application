#!/bin/sh
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
STAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="$ROOT_DIR/backups/$STAMP"
SKIP_PULL=0
SKIP_PIP=0

for arg do
  case "$arg" in
    --skip-pull) SKIP_PULL=1 ;;
    --skip-pip) SKIP_PIP=1 ;;
  esac
done

echo "=== Job Pilot Safe Updater ==="
mkdir -p "$BACKUP_DIR"

for item in candidate_profile.json applied_jobs.json logs; do
  if [ -e "$ROOT_DIR/$item" ]; then
    cp -Rp "$ROOT_DIR/$item" "$BACKUP_DIR/$item"
    echo "[Backup] Saved $item -> $BACKUP_DIR/$item"
  fi
done

if [ -d "$ROOT_DIR/profiles" ]; then
  for udir in "$ROOT_DIR/profiles"/*; do
    [ -d "$udir" ] || continue
    uname=$(basename "$udir")
    for sub in candidate_profile.json applied_jobs.json logs; do
      if [ -e "$udir/$sub" ]; then
        mkdir -p "$BACKUP_DIR/profiles/$uname"
        cp -Rp "$udir/$sub" "$BACKUP_DIR/profiles/$uname/$sub"
      fi
    done
  done
fi

if [ "$SKIP_PULL" -eq 0 ]; then
  echo "[Git] Running: git pull --ff-only origin main"
  git -C "$ROOT_DIR" pull --ff-only origin main
else
  echo "[Git] Skipped pull (--skip-pull set)."
fi

chmod +x "$ROOT_DIR"/*.sh 2>/dev/null || true

if [ "$SKIP_PIP" -eq 0 ]; then
  PY_BIN="$ROOT_DIR/.venv/bin/python3"
  [ -x "$PY_BIN" ] || PY_BIN="$ROOT_DIR/.venv/bin/python"
  [ -x "$PY_BIN" ] || PY_BIN=$(command -v python3 || command -v python)
  IS_TERMUX=0
  if [ -n "${TERMUX_VERSION:-}" ] || [ -d "/data/data/com.termux/files/usr" ]; then
    IS_TERMUX=1
  fi
  if [ "$IS_TERMUX" -eq 1 ]; then
    echo "[Termux] Ensuring native Node.js & PDF dependencies for Playwright..."
    pkg install -y nodejs python-pillow 2>/dev/null || true
    PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 "$PY_BIN" -m pip install --prefer-binary reportlab pypdf playwright || "$PY_BIN" -m pip install --prefer-binary reportlab pypdf
  elif command -v apk >/dev/null 2>&1; then
    echo "[Alpine/iSH] Syncing PDF dependencies..."
    "$PY_BIN" -m pip install --prefer-binary reportlab pypdf || "$PY_BIN" -m pip install reportlab pypdf
  else
    echo "[Pip] Syncing requirements.txt via $PY_BIN..."
    "$PY_BIN" -m pip install -r "$ROOT_DIR/requirements.txt"
  fi
else
  echo "[Pip] Skipped pip sync (--skip-pip set)."
fi

echo "Update complete! Snapshot stored at: $BACKUP_DIR"
