#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP_DIR="$ROOT_DIR/backups/$STAMP"
SKIP_PULL=0
SKIP_PIP=0

for arg in "$@"; do
  case "$arg" in
    --skip-pull) SKIP_PULL=1 ;;
    --skip-pip) SKIP_PIP=1 ;;
  esac
done

echo "=== Job Pilot Safe Updater ==="
mkdir -p "$BACKUP_DIR"

for item in candidate_profile.json applied_jobs.json logs; do
  if [ -e "$ROOT_DIR/$item" ]; then
    cp -a "$ROOT_DIR/$item" "$BACKUP_DIR/$item"
    echo "[Backup] Saved $item -> $BACKUP_DIR/$item"
  fi
done

if [ -d "$ROOT_DIR/profiles" ]; then
  for udir in "$ROOT_DIR/profiles"/*; do
    [ -d "$udir" ] || continue
    uname="$(basename "$udir")"
    for sub in candidate_profile.json applied_jobs.json logs; do
      if [ -e "$udir/$sub" ]; then
        mkdir -p "$BACKUP_DIR/profiles/$uname"
        cp -a "$udir/$sub" "$BACKUP_DIR/profiles/$uname/$sub"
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
  [ -x "$PY_BIN" ] || PY_BIN="$(command -v python3 || command -v python)"
  echo "[Pip] Syncing requirements.txt via $PY_BIN..."
  "$PY_BIN" -m pip install -r "$ROOT_DIR/requirements.txt"
else
  echo "[Pip] Skipped pip sync (--skip-pip set)."
fi

echo "Update complete! Snapshot stored at: $BACKUP_DIR"
