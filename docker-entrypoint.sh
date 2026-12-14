#!/usr/bin/env bash
set -euo pipefail
export DISPLAY="${DISPLAY:-:99}"
export JOB_PILOT_DOCKER=1

Xvfb "$DISPLAY" -screen 0 1366x860x24 >/tmp/xvfb.log 2>&1 &
sleep 1
fluxbox >/tmp/fluxbox.log 2>&1 &
x11vnc -display "$DISPLAY" -nopw -listen 0.0.0.0 -forever -shared -rfbport 5900 >/tmp/x11vnc.log 2>&1 &
websockify --web=/usr/share/novnc 6080 localhost:5900 >/tmp/novnc.log 2>&1 &

echo "============================================================"
echo "noVNC Chrome View (for mobile CAPTCHA / login): http://<YOUR_SERVER_IP>:6080/vnc.html"
echo "============================================================"

if [ "${AUTO_START:-0}" = "1" ] && [ -f /app/candidate_profile.json ]; then
  python3 /app/autopilot.py start --skip-login-check || true
fi

exec python3 /app/dashboard.py --host "${DASHBOARD_HOST:-0.0.0.0}" --port "${DASHBOARD_PORT:-8765}" --pin "${DASHBOARD_PIN:-auto}"
