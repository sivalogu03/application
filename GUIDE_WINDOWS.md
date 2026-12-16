# Windows Setup & Daily Running Guide (`GUIDE_WINDOWS.md`)

Beginner-friendly, step-by-step instructions to install, configure, run, and monitor **Job Pilot** on **Windows 10 / 11**.

---

## Prerequisites

1. **Windows 10 or Windows 11** (64-bit).
2. **Python 3.10+** (from [python.org](https://www.python.org/downloads/) — tick **"Add Python to PATH"** during setup). Verify: `python --version`.
3. **Git for Windows** ([git-scm.com](https://git-scm.com/download/win)). Verify: `git --version`.
4. **Google Chrome** installed and signed into Gmail, LinkedIn, Naukri, and Indeed.

> **One-time PowerShell script setting (if `.ps1` scripts are blocked on your PC):**
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
> ```
> *(Or run `install.bat`, `setup.bat`, `start.bat`, `status.bat`, `stop.bat`, `dashboard.bat`, `update.bat` directly in Command Prompt.)*

---

## Step 1: Clone & Single-Command All-In-One Install

Open **PowerShell** in your preferred folder (for example `C:\`), paste and run:

```powershell
git clone https://github.com/sivalogu03/application.git; cd application; powershell -ExecutionPolicy Bypass -File .\install.ps1
```

> **What `.\install` (`install.ps1` / `install.bat`) automatically does:**
> 1. Creates an isolated Python virtual environment `.venv\` inside your folder.
> 2. Installs `playwright`, `reportlab`, and `pypdf` from `requirements.txt`.
> 3. Downloads Playwright Chromium runtime.
> 4. Automatically launches `.\setup`, which scans your `Downloads`, `Documents`, and `Desktop` folders to let you pick your resume PDF (zero foreign user data or pre-filled accounts exist).

---

## Step 2: Pick Your Resume PDF, Browser & Complete Setup

1. **Method A — Pick During `.\setup`** *(pass `--fresh` anytime to wipe old setup files and start 100% from scratch)*:
   If `resume.pdf` isn't already in `application\`, `.\setup` lists PDFs found in your `Downloads` / `Documents` (`[M]` Windows File Explorer picker, `[1] ...`, `[0]` start blank without a resume). Then choose which **Browser App** to launch (Google Chrome, Brave, Microsoft Edge, or custom path) and pick **`[0] Start FRESH Blank Browser Profile from Scratch`** (recommended on a new PC so you log in with your own Google account cleanly) or an existing signed-in Chrome profile on your computer.
   *(Optional role variants: `resume_fullstack.pdf`, `resume_frontend.pdf`, `resume_php.pdf`.)*
2. **Method B — Pick Visually in Chrome (`/profile`)**:
   Skip terminal prompts with `.\setup --non-interactive`, run `.\dashboard`, and open **`http://127.0.0.1:8765/profile`** -> tap **Choose File** to select your PDF through Windows File Explorer, select your Browser App / Profile, or tap **Reset Browser Profile** to start blank from scratch.

---

## Step 3: Daily Running Steps

### 1. Close Chrome Once Before First Start
Close all Google Chrome windows once before running `.\start` the very first time so Job Pilot clones your signed-in Chrome profile into `chrome_profile_data\Default`.

### 2. Start the 24/7 Background Daemon
```powershell
.\start
```
Launches Chrome CDP on `http://127.0.0.1:9222`, runs 5-minute (`300s`) parallel scans across LinkedIn, Naukri, Indeed, and optional corporate career pages, runs the Pre-Submit ATS Optimizer (`ats_score_before` -> `ats_score_after`), checks `exclusions`, and fires `<24h` / `<1h` interview/assessment alerts.

### 3. Open the Web Dashboard & Mobile CRM
```powershell
.\dashboard
```
Open **`http://127.0.0.1:8765`** in Chrome:
- **`/`**: Start/Stop daemon, view daily quotas & conversion summary, track CRM pipeline stages (`Applied`, `Assessment`, `HR Call`, `Tech Round`, `Offer`, `Rejected`), copy LinkedIn notes/cold emails, view `tailored_resume.pdf` / `cover.pdf` / `prep_brief.md`, and click **Block Company** on unwanted agencies.
- **`/analytics`**: Conversion & A/B telemetry by portal, resume variant, role/keyword, hour-of-day, and ATS score cohorts.
- **`/prep`**: Interactive 8-10 question JD-grounded Interview Drill (`Needs Practice` / `Ready`), `prep_brief.md`, and **Download `.ics`** calendar invites.
- **`/profile`**: Visual editor for resume upload, Chrome account, skills, salary expectations, `exclusions`, and career URLs.

#### Control From Your Phone (Same Wi-Fi / Tailscale)
```powershell
.\dashboard --host 0.0.0.0 --pin auto
```
Open the printed LAN URL (`http://192.168.x.x:8765`) on Android/iPhone and log in with the printed 6-digit PIN.

### 4. Status, Clean Stop & Safe Self-Update
```powershell
.\status    # Check live PID liveness, remaining quotas & recent logs
.\stop      # Stop cleanly (keeps Chrome open) & saves logs\last_session_report.md
.\update    # Snapshots candidate_profile.json, applied_jobs.json & logs\ into backups\ before git pull --ff-only
```

---

## Step 4: Multi-User Workspaces (`--user <name>`)

Each person gets completely isolated resume, profile, Chrome clone, and job history inside `profiles\<name>\`:
```powershell
.\setup --user alex
.\start --user alex
.\dashboard --user alex
.\status --user alex
.\stop --user alex
```

---

## Step 5: Troubleshooting (Windows)

- **CAPTCHA / OTP Human Gate**: Windows plays a chime/notification and the dashboard highlights a top **Human Gate** banner. Complete verification in Chrome and tap **Resolved — Continue**.
- **Port `9222` (CDP) / `8765` (Dashboard)**: Check `Test-NetConnection 127.0.0.1 -Port 9222` or `netstat -ano | findstr :8765`, or launch dashboard on another port (`.\dashboard --port 8770`).
- **Execution Policy Error**: Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` or use `.bat` launchers (`install.bat`, `setup.bat`, `start.bat`, `dashboard.bat`).
