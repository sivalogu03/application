# macOS Setup & Daily Running Guide (`GUIDE_MAC.md`)

Complete step-by-step instructions to install, configure, run, monitor, and troubleshoot **Job Pilot** on **macOS** (Apple Silicon M1/M2/M3/M4 & Intel Macs).

---

## Prerequisites

1. **macOS** (Ventura, Sonoma, Sequoia, or newer recommended).
2. **Homebrew** + **Python 3.10+** + **Git** installed. Check in **Terminal**:
   ```bash
   python3 --version
   git --version
   ```
   If either is missing, install via Homebrew:
   ```bash
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   brew install python git
   ```
3. **Google Chrome** installed at `/Applications/Google Chrome.app` (or `~/Applications/Google Chrome.app`) and signed in to Gmail, LinkedIn, Naukri, and Indeed.

---

## Step 1: Clone the Repository & Enable Scripts

Open **Terminal** in your desired folder (e.g., `~/Projects`), clone the repository, enter `application`, and mark all shell wrappers executable:

```bash
git clone https://github.com/sivalogu03/application.git
cd application
chmod +x *.sh
```

---

## Step 2: Add Resume, Install Dependencies & Run Setup

### 2A. Place Your Resume PDF
Copy your resume into the `application` folder as `resume.pdf`:

```bash
cp ~/Downloads/Your_Resume.pdf ./resume.pdf
```
*(Optional role-specific variants such as `resume_fullstack.pdf`, `resume_frontend.pdf`, or `resume_php.pdf` can also be placed in the same directory.)*

### 2B. Run `./install.sh` and `./setup.sh`
```bash
./install.sh
```
What `./install.sh` does:
1. Creates `.venv/` inside the project folder using `python3 -m venv .venv`.
2. Installs `playwright`, `reportlab`, and `pypdf` from `requirements.txt`.
3. Downloads Playwright Chromium (`playwright install chromium`).
4. Automatically launches `./setup.sh`.

During `./setup.sh`:
- Job Pilot parses `resume.pdf` across any profession (IT, Healthcare, Finance, HR, Sales, Engineering, etc.).
- Automatically detects your macOS Chrome profiles inside `~/Library/Application Support/Google/Chrome/Local State`.
- Prompts you to confirm roles, skills, target cities, CTC expectations, notice period, and optional corporate career portals.
- Writes `candidate_profile.json` and initializes `applied_jobs.json`.

> **Visual setup alternative:** Run `./setup.sh --non-interactive`, launch `./dashboard.sh`, and configure everything at `http://127.0.0.1:8765/profile`.

---

## Step 3: Daily Running Steps

### 1. Quit Chrome Once Before First Start
Before running `./start.sh` for the very first time, quit Google Chrome completely (`Cmd + Q`) so Job Pilot can cleanly clone `~/Library/Application Support/Google/Chrome/Local State` and your chosen profile folder into `chrome_profile_data/Default`.

### 2. Start the 24/7 Autopilot Daemon
```bash
./start.sh
```
- Sets `run_state.flag` to `RUNNING` and `human_gate.flag` to `CONTINUE`.
- Launches `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` with `--remote-debugging-port=9222` backed by `chrome_profile_data/`.
- Starts the 5-minute parallel scanning daemon and verifies PID liveness (`ALIVE`).
- Keeps primary **LinkedIn, Naukri, and Indeed** tabs permanently open across cycles and closes corporate career tabs cleanly after confirmation checks (`EMAIL_CONFIRMED`).

### 3. Open the Web Dashboard & Interview CRM
```bash
./dashboard.sh
```
Open **`http://127.0.0.1:8765`** in Chrome or Safari to:
- Start/Stop the daemon, check ATS match optimization (`ats_score_before -> ats_score_after`), and track daily portal quotas.
- Review applied jobs, change pipeline stages (`Applied`, `Assessment`, `HR Call`, `Tech Round`, `Offer`, `Rejected`), click **Block Company** to add exclusions, and edit `exclusions` at `/profile`.
- Inspect conversion telemetry at `/analytics` (by portal, resume variant, role/keyword, hour-of-day, and ATS score cohorts).
- Drill 8-10 JD-grounded interview questions (`Needs Practice` / `Ready`) at `/prep`, download `.ics` calendar invites, and get `<24h` / `<1h` deadline reminders.
- Open tailored `applications/<company_role>/tailored_resume.pdf`, `cover.pdf`, and `prep_brief.md` files, and copy LinkedIn notes/cold emails.

#### Control From Your iPhone / Android on the Same Wi-Fi (or Tailscale)
```bash
./dashboard.sh --host 0.0.0.0 --pin auto
```
Terminal displays your Mac's LAN URL (e.g., `http://192.168.1.40:8765`) and a 6-digit PIN so you can manage Job Pilot directly from Safari or Chrome on your phone.

### 4. Check Status & Quotas
```bash
./status.sh
```
Shows `run_state.flag`, daemon PID liveness, active Chrome profile, application counts, remaining daily platform quotas, and recent log lines from `logs/autopilot.log`.

### 5. Stop Gracefully & View Session Report
```bash
./stop.sh
```
Sets `run_state.flag` to `STOPPED`, stops the background daemon **without closing your Chrome window**, prints a formatted summary table, and writes `logs/last_session_report.md`.

### 6. Safe One-Command Self-Update (`./update.sh`)
```bash
./update.sh
```
Snapshots `candidate_profile.json`, `applied_jobs.json`, and `logs/` into `backups/<timestamp>/` before running `git pull --ff-only origin main`, preserving `.sh` permissions, and syncing `requirements.txt`.

---

## Step 4: Multi-User Workspaces (`--user <name>`)

Keep separate profiles, resumes, Chrome clones, and application histories inside `profiles/<name>/`:

```bash
./setup.sh --user alex
./start.sh --user alex
./dashboard.sh --user alex
./status.sh --user alex
./stop.sh --user alex
```

---

## Step 5: macOS Notifications & Troubleshooting

### Enable macOS CAPTCHA / OTP Alert Notifications
When Job Pilot pauses on a CAPTCHA or OTP gate, it triggers:
```text
osascript -e 'display notification "..." with title "..." sound name "Ping"'
```
To ensure macOS shows banners and plays the **Ping** chime:
1. Open **System Settings -> Notifications**.
2. Enable notifications for **Script Editor** (and **Terminal** / **iTerm**).
3. Also keep `./dashboard.sh` open in Chrome or on your phone—its top **Human Gate** banner appears automatically whenever a pause occurs.

### Chrome Fails to Attach on Port `9222`
- Check whether port `9222` is occupied:
  ```bash
  lsof -i :9222
  ```
- Make sure Google Chrome is located at `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` (or `~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome`).
- On very first setup, quit Chrome (`Cmd + Q`) so `chrome_profile_data/Default` clones cleanly without lock conflicts, then run `./start.sh` again.

### Port `8765` Already in Use
- Check which process holds `8765`:
  ```bash
  lsof -i :8765
  ```
- Kill the old server (`kill <PID>`) or bind a custom port:
  ```bash
  ./dashboard.sh --port 8770
  ```

### Script Permission Denied
If you get `Permission denied: ./start.sh`:
```bash
chmod +x *.sh
```

### Wrong or System Python Version (`< 3.10`)
macOS's built-in Xcode stub Python may be `3.9`. Install Python `3.12+` with Homebrew (`brew install python`), remove any broken `.venv` (`rm -rf .venv`), and re-run `./install.sh`.
