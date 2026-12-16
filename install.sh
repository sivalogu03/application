#!/bin/sh
set -eu

ROOT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
VENV_DIR="$ROOT_DIR/.venv"
SKIP_SETUP=0
CRM_ONLY=0
FRESH_FLAG=0
PASS_USER=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --skip-setup) SKIP_SETUP=1 ;;
    --crm-only|--lightweight|--no-browser) CRM_ONLY=1 ;;
    --fresh) FRESH_FLAG=1 ;;
    --user)
      shift || true
      PASS_USER="${1:-}"
      ;;
  esac
  shift || break
done

echo "============================================================"
echo "  Job Pilot — Unified All-in-One Installer"
echo "============================================================"

IS_TERMUX=0
if [ -n "${TERMUX_VERSION:-}" ] || [ -d "/data/data/com.termux/files/usr" ]; then
  IS_TERMUX=1
else
  case "${PREFIX:-}" in
    *com.termux*) IS_TERMUX=1 ;;
  esac
fi

UNAME_S=$(uname -s 2>/dev/null || echo "Linux")
UNAME_M=$(uname -m 2>/dev/null || echo "")

# ------------------------------------------------------------
# [1/4] Install OS-level prerequisites cleanly in one command
# ------------------------------------------------------------
if [ "$IS_TERMUX" -eq 1 ]; then
  echo "[1/4] Detected Android Termux — installing Python, Node.js (for Playwright), PDF tools & storage support..."
  pkg update -y
  pkg upgrade -y -o Dpkg::Options::="--force-confold" || true
  pkg install -y git python python-pip python-pillow nodejs libjpeg-turbo freetype zlib libxml2 libxslt clang make pkg-config termux-api || pkg install -y git python python-pip python-pillow nodejs libjpeg-turbo freetype zlib libxml2 libxslt clang make pkg-config
  pkg install -y python-greenlet 2>/dev/null || true
  if [ "$CRM_ONLY" -eq 0 ]; then
    echo "      Installing Termux Chromium (pass --crm-only to skip ~800 MB browser download)..."
    pkg install -y x11-repo tur-repo || true
    pkg install -y chromium || echo "[Note] Optional Termux Chromium skipped; CRM, PDFs & Prep Drill still work."
  else
    echo "      Skipped Chromium download (--crm-only mode)."
  fi
  if [ ! -d "$HOME/storage" ] && command -v termux-setup-storage >/dev/null 2>&1; then
    echo "      Requesting Android Storage permission (tap Allow if prompted)..."
    termux-setup-storage || true
    sleep 2
  fi
elif command -v apk >/dev/null 2>&1; then
  echo "[1/4] Detected Alpine / iSH Shell (iOS) — installing Git, Python 3 & PDF build libs..."
  apk update
  apk add --no-cache git python3 py3-pip py3-pillow py3-setuptools jpeg-dev zlib-dev freetype-dev || apk add --no-cache git python3 py3-pip
elif [ "$UNAME_S" = "Darwin" ]; then
  case "$UNAME_M" in
    iPhone*|iPad*|iPod*)
      echo "[1/4] Detected iOS (a-Shell / Apple Silicon) — using built-in Python 3..."
      ;;
    *)
      echo "[1/4] Detected macOS..."
      PY_CHECK=$(command -v python3 || true)
      NEED_PY=0
      if [ -z "$PY_CHECK" ]; then
        NEED_PY=1
      elif ! "$PY_CHECK" -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>/dev/null; then
        NEED_PY=1
      fi
      if [ "$NEED_PY" -eq 1 ] || ! command -v git >/dev/null 2>&1; then
        if command -v brew >/dev/null 2>&1; then
          echo "      Installing Python 3 & Git via Homebrew..."
          brew install python git
        else
          echo "Python 3.10+ (or Homebrew) is missing. Install Homebrew from https://brew.sh then re-run ./install.sh." >&2
          exit 1
        fi
      fi
      ;;
  esac
else
  echo "[1/4] Detected Linux — checking Python 3 & venv..."
  if ! command -v python3 >/dev/null 2>&1 && command -v apt-get >/dev/null 2>&1; then
    SUDO=""
    [ "$(id -u 2>/dev/null || echo 1)" -ne 0 ] && command -v sudo >/dev/null 2>&1 && SUDO="sudo"
    $SUDO apt-get update && $SUDO apt-get install -y git python3 python3-venv python3-pip || true
  fi
fi

PY_BIN=$(command -v python3 || command -v python || true)
if [ -z "$PY_BIN" ]; then
  echo "Python 3.10+ is required and could not be found on PATH." >&2
  exit 1
fi

# ------------------------------------------------------------
# [2/4] Create virtual environment & install Python packages
# ------------------------------------------------------------
USE_SYSTEM_PACKAGES=0
[ "$IS_TERMUX" -eq 1 ] && USE_SYSTEM_PACKAGES=1
command -v apk >/dev/null 2>&1 && USE_SYSTEM_PACKAGES=1

IS_ASHELL=0
case "$UNAME_M" in
  iPhone*|iPad*|iPod*) IS_ASHELL=1 ;;
esac

if [ "$IS_ASHELL" -eq 1 ]; then
  echo "[2/4] Installing pure-Python PDF tools (reportlab, pypdf) directly for iOS a-Shell..."
  "$PY_BIN" -m pip install --upgrade reportlab pypdf || "$PY_BIN" -m pip install --break-system-packages reportlab pypdf
  VENV_PY="$PY_BIN"
else
  if [ ! -x "$VENV_DIR/bin/python3" ] && [ ! -x "$VENV_DIR/bin/python" ]; then
    echo "[2/4] Creating virtual environment at $VENV_DIR..."
    if [ "$USE_SYSTEM_PACKAGES" -eq 1 ]; then
      "$PY_BIN" -m venv --system-site-packages "$VENV_DIR"
    else
      "$PY_BIN" -m venv "$VENV_DIR"
    fi
  else
    echo "[2/4] Reusing existing virtual environment at $VENV_DIR."
  fi
  VENV_PY="$VENV_DIR/bin/python3"
  [ -x "$VENV_PY" ] || VENV_PY="$VENV_DIR/bin/python"

  "$VENV_PY" -m pip install --upgrade pip || true

  if [ "$IS_TERMUX" -eq 1 ]; then
    echo "      Installing PDF & automation dependencies (Termux optimized)..."
    "$VENV_PY" -m pip install --prefer-binary reportlab pypdf
    if [ "$CRM_ONLY" -eq 0 ]; then
      PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 "$VENV_PY" -m pip install --prefer-binary playwright || echo "[Note] Playwright optional on Termux; CRM, tailored PDFs, prep drill & native Chromium CDP remain ready."
    fi
  elif command -v apk >/dev/null 2>&1; then
    echo "      Installing PDF tools for iSH / Alpine..."
    "$VENV_PY" -m pip install --prefer-binary reportlab pypdf || "$VENV_PY" -m pip install reportlab pypdf
  else
    "$VENV_PY" -m pip install -r "$ROOT_DIR/requirements.txt"
  fi
fi

# ------------------------------------------------------------
# [3/4] Browser Runtime Setup (skipped cleanly on Termux / iOS)
# ------------------------------------------------------------
if [ "$IS_TERMUX" -eq 1 ]; then
  echo "[3/4] Android Termux detected — using Termux native Chromium instead of Playwright download."
elif command -v apk >/dev/null 2>&1 || [ "$IS_ASHELL" -eq 1 ]; then
  echo "[3/4] iOS / Alpine sandbox detected — skipped desktop Chromium download (CRM, tailored PDFs & remote mode ready)."
else
  echo "[3/4] Installing Playwright Chromium runtime..."
  "$VENV_PY" -m playwright install chromium || echo "[Note] Playwright install returned a warning; Chrome CDP remains available."
fi

chmod +x "$ROOT_DIR"/*.sh 2>/dev/null || true

if [ "$SKIP_SETUP" -eq 1 ]; then
  echo "[4/4] Install complete (--skip-setup set). Run ./setup.sh or ./dashboard.sh when ready."
  exit 0
fi

echo "[4/4] Launching ./setup.sh (resume picker + browser selector + profile onboarding)..."
if [ -n "$PASS_USER" ] && [ "$FRESH_FLAG" -eq 1 ]; then
  exec "$ROOT_DIR/setup.sh" --user "$PASS_USER" --fresh
elif [ -n "$PASS_USER" ]; then
  exec "$ROOT_DIR/setup.sh" --user "$PASS_USER"
elif [ "$FRESH_FLAG" -eq 1 ]; then
  exec "$ROOT_DIR/setup.sh" --fresh
fi
exec "$ROOT_DIR/setup.sh"
