# macOS Setup & Daily Running Guide (`GUIDE_MAC.md`)

Beginner-friendly, step-by-step instructions to install, configure, run, and monitor **Job Pilot** on **macOS** (Apple Silicon M1/M2/M3/M4 & Intel Macs).

---

## Prerequisites

1. **macOS** (Ventura, Sonoma, Sequoia, or newer).
2. **Homebrew** (if Python 3.10+ or Git aren't installed yet, install Homebrew once in **Terminal**):
   ```sh
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```
3. **Google Chrome** installed in `/Applications/Google Chrome.app`, signed in to Gmail, LinkedIn, Naukri, and Indeed.

---

## Step 1: Clone & Single-Command All-In-One Install

Open **Terminal**, paste this **single command**, and press Enter:

```sh
git clone https://github.com/sivalogu03/application.git && cd application && chmod +x *.sh && ./install.sh
```

> **What `./install.sh` automatically does in one shot:**
> - Checks Python 3.10+ & Git (automatically runs `brew install python git` if Homebrew is present and either is missing).
> - Creates an isolated `.venv/` inside `application/` and installs `playwright`, `reportlab`, and `pypdf`.
> - Installs Playwright Chromium runtime for local automation.
> - Launches `./setup.sh` so you can pick your resume and build **your own** isolated `candidate_profile.json` inside this folder.

---

## Step 2: Choose Your Resume PDF, Browser & Complete Setup

1. **Method A — Pick in Terminal (`./setup.sh`, add `--fresh` to reset from scratch)**:
   `./setup.sh` offers `[M]` Finder File Chooser, scans `~/Downloads`, `~/Documents`, and `~/Desktop` for PDF files (`[1] ...`), and offers `[0]` to start blank without a resume yet. Next, select your **Browser App** (`Google Chrome`, `Chromium`, `Brave`, `Edge`, or custom path) and choose **`[0] Start FRESH Blank Browser Profile from Scratch`** (clean empty session for new setups) or an existing Chrome profile in `~/Library/Application Support/Google/Chrome/Local State`.
2. **Method B — Pick Visually in Chrome / Safari (`/profile`)**:
   Press **Enter** / run `./setup.sh --non-interactive`, launch `./dashboard.sh`, open **`http://127.0.0.1:8765/profile`**, upload your PDF via Finder, choose your Browser App, or click **Reset Browser Profile** anytime.

*(Optional role-specific templates such as `resume_fullstack.pdf`, `resume_frontend.pdf`, or `resume_php.pdf` placed in the same folder are automatically matched per job!)*

---

## Step 3: Daily Running Steps

### 1. Quit Chrome Completely (`Cmd + Q`) Once Before First Start
Close Chrome once before running `./start.sh` the first time so Job Pilot clones your signed-in Chrome profile cleanly into `chrome_profile_data/Default`.

### 2. Start the 24/7 Autopilot Daemon
```sh
./start.sh
```
- Connects Chrome CDP on `http://127.0.0.1:9222` and scans LinkedIn, Naukri, Indeed, and optional corporate career pages every 5 minutes (`300s`).
- Runs the Pre-Submit ATS Optimizer (`ats_score_before` -> `ats_score_after`), exclusion checks (`SKIPPED_EXCLUDED`), and deadline reminder checks cleanly.

### 3. Open the Web & Mobile CRM Dashboard
```sh
./dashboard.sh
```
Open **`http://127.0.0.1:8765`** in Chrome or Safari:
- **`/`**: Control Start/Stop, view daily quotas & telemetry, manage CRM stages, copy LinkedIn notes/cold emails, and click **Block Company**.
- **`/analytics`**: Conversion telemetry across portals, resume variants, roles/keywords, hours, and ATS scores.
- **`/prep`**: 8-10 JD-grounded interview drill Q&As (`Needs Practice` / `Ready`), `prep_brief.md`, and `.ics` calendar export.
- **`/profile`**: Visual editor for resume upload, Chrome account, skills, salary floor, exclusions, and career URLs.

#### Control From Your iPhone / Android on the Same Wi-Fi (or Tailscale)
```sh
./dashboard.sh --host 0.0.0.0 --pin auto
```
Open the printed LAN URL (`http://192.168.x.x:8765`) on your phone and enter the 6-digit PIN.

### 4. Status, Clean Stop & Safe Self-Update
```sh
./status.sh    # Check live PID, quotas & recent logs
./stop.sh      # Stop daemon without closing Chrome & save logs/last_session_report.md
./update.sh    # Snapshot profile/jobs/logs into backups/ before pulling updates cleanly
```

---

## Step 4: Multi-User Workspaces (`--user <name>`)

Keep separate friends/family workspaces cleanly isolated inside `profiles/<name>/`:
```sh
./setup.sh --user alex
./start.sh --user alex
./dashboard.sh --user alex
./status.sh --user alex
./stop.sh --user alex
```

---

## Step 5: macOS Notifications & Troubleshooting

- **CAPTCHA / OTP Sound Alerts**: Enable notifications for **Script Editor** and **Terminal** under **System Settings -> Notifications** so `osascript` Ping alerts appear immediately.
- **Port `9222` / `8765` in Use**: Check with `lsof -i :9222` or `lsof -i :8765`, or launch dashboard on another port (`./dashboard.sh --port 8770`).
- **Python `< 3.10`**: Install Homebrew Python (`brew install python`), remove stale `.venv` (`rm -rf .venv`), and re-run `./install.sh`.
