# Windows Setup & Daily Running Guide (`GUIDE_WINDOWS.md`)

Complete step-by-step instructions to install, configure, run, monitor, and troubleshoot **Job Pilot** on **Windows 10 / 11**.

---

## Prerequisites

Before starting, confirm you have:

1. **Windows 10 or Windows 11** (64-bit).
2. **Python 3.10 or newer** installed (check "Add Python to PATH" during installation, or install from [python.org](https://www.python.org/downloads/)). Verify in PowerShell:
   ```powershell
   python --version
   ```
3. **Git for Windows** ([git-scm.com](https://git-scm.com/download/win)). Verify in PowerShell:
   ```powershell
   git --version
   ```
4. **Google Chrome** installed at its default path (`C:\Program Files\Google\Chrome\Application\chrome.exe`), signed in to your Google account (`Gmail`), LinkedIn, Naukri, and Indeed profiles.

> **Note on PowerShell Script Permissions:** If Windows blocks `.ps1` scripts on your machine, run this once in PowerShell:
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
> ```

---

## Step 1: Clone the Repository

Open **PowerShell** (or Windows Terminal) in the parent folder where you want Job Pilot stored (for example `C:\`), clone the repository, and enter the `application` directory:

```powershell
git clone https://github.com/sivalogu03/application.git
cd application
```

---

## Step 2: Add Your Resume PDF

Copy your master resume PDF into the repository root and name it `resume.pdf`:

```powershell
Copy-Item "$HOME\Downloads\Your_Resume.pdf" .\resume.pdf
```

### Optional Role-Specific Base Resumes
If you target multiple specialties, you may also place optional role-specific PDFs in the same folder:
- `resume_fullstack.pdf`
- `resume_frontend.pdf`
- `resume_php.pdf`

Job Pilot automatically picks the matching role template when present (falling back to `resume.pdf`) and builds a job-tailored `applications\<company_role>\tailored_resume.pdf` + `cover.pdf` preserving your original typography and verified facts.

---

## Step 3: Install Dependencies & Run Setup

### 3A. Run the Installer
Inside the `application` folder in PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```
*(Or simply `.\install` if PowerShell execution policy is already `RemoteSigned`.)*

What `.\install` does:
1. Creates a dedicated Python virtual environment at `.venv\`.
2. Installs `playwright`, `reportlab`, and `pypdf` from `requirements.txt`.
3. Downloads the Playwright Chromium runtime.
4. Automatically launches the interactive `.\setup` wizard.

### 3B. Complete `.\setup` (or Configure Later via Web UI)
`.\setup` parses `resume.pdf` (across any profession: IT, Healthcare, Finance, HR, Sales, Engineering, etc.) and asks you to confirm or customize:
- **Candidate details**: Name, Email, Phone, Current City, Industry Domain.
- **Target roles & skills**: Automatically extracted from `resume.pdf`; edit or press Enter to accept.
- **Target cities**: Cities you want to filter for (e.g., `Bengaluru`, `Chennai`, `Tiruchirappalli`, `Madurai`).
- **Compensation & availability**: Notice period, Current CTC, Minimum acceptable CTC floor (`min_acceptable_ctc_lpa`), Expected CTC range.
- **Google Chrome profile**: Auto-detected from `%LOCALAPPDATA%\Google\Chrome\User Data\Local State` so your signed-in job portals are reused.
- **Optional Corporate Career Pages**: Leave empty to scan LinkedIn, Naukri, and Indeed only, or paste company Workday / Greenhouse / SmartRecruiters / Zoho / custom career URLs.

> **Prefer a visual form instead of terminal prompts?**
> Skip terminal prompts with `.\setup --non-interactive`, run `.\dashboard`, and open `http://127.0.0.1:8765/profile` to upload `resume.pdf`, pick your Chrome profile from a dropdown, and save your settings in your browser.

---

## Step 4: Daily Running Steps

### 1. Close Chrome Once Before First Start
Before running `.\start` for the very first time (when `chrome_profile_data\Default` does not exist yet), **close all open Google Chrome windows** so Job Pilot can cleanly clone your signed-in Chrome profile (`Local State` + detected profile folder) into `chrome_profile_data\Default`.

> Chrome 136+ blocks remote DevTools on the default `%LOCALAPPDATA%\Google\Chrome\User Data` path, so cloning once into the local `chrome_profile_data\` workspace keeps all your logins active and DevTools port `9222` reliable.

### 2. Start the 24/7 Background Daemon
```powershell
.\start
```
What happens:
- Writes `RUNNING` to `run_state.flag` and `CONTINUE` to `human_gate.flag`.
- Launches Chrome with CDP debugging on `http://127.0.0.1:9222` (if not already attached).
- Starts the background daemon, waits 3+ seconds to confirm `Daemon PID : <pid> (ALIVE)`, and runs parallel portal scans every **5 minutes (300s)**.
- Keeps your primary **LinkedIn, Naukri, and Indeed** tabs permanently open across cycles; closes corporate career tabs cleanly after submission and Gmail confirmation checks (`EMAIL_CONFIRMED`).

### 3. Open the Web Dashboard & Interview CRM
In a terminal window, run:
```powershell
.\dashboard
```
Open **`http://127.0.0.1:8765`** in Google Chrome to:
- **Start / Stop** the daemon and watch remaining daily platform quotas.
- **Track Applications (CRM) & Exclusions**: Filter by status or company, update pipeline stages (`Applied`, `Assessment`, `HR Call`, `Tech Round`, `Offer`, `Rejected`), save notes, see ATS match optimization (`ats_score_before -> ats_score_after`), open `tailored_resume.pdf` / `cover.pdf` / `prep_brief.md`, or click **Block Company** on any row to add it to `exclusions.blocked_companies`.
- **Conversion Analytics (`/analytics`)**: View response, assessment, and interview rates by portal, resume variant, role/keyword, hour-of-day, and shortlisted vs unreturned ATS scores.
- **Interactive Interview Drill (`/prep`) & Calendar `.ics`**: Practice 8-10 company/JD-specific questions mapped to your verified projects (`Needs Practice` / `Ready`), download `.ics` calendar invites from Gmail alerts, and receive automatic `<24h` / `<1h` desktop alerts before interviews or assessment deadlines.
- **Outreach & Follow-Up Hub**: Copy <=295-character LinkedIn connection notes and cold email follow-up drafts in one click.
- **Profile Editor (`/profile`)**: Re-upload `resume.pdf` or update roles, cities, salary floor/range, `exclusions` (`blocked_companies`, `blocked_keywords`, `company_cooldown_days`), and career URLs anytime.

#### Optional: Control From Your Phone (Same Wi-Fi / Tailscale)
```powershell
.\dashboard --host 0.0.0.0 --pin auto
```
The terminal prints your local Wi-Fi URL (e.g., `http://192.168.1.25:8765`) and a 6-digit PIN (`Mobile Login PIN : 123456`). Open that URL on your Android or iPhone browser and log in with the PIN.

### 4. Check Live Status & Quotas Anytime
```powershell
.\status
```
Displays:
- `run_state.flag` (`RUNNING` / `STOPPED`)
- `Daemon PID` liveness (`ALIVE` or `NOT RUNNING`)
- Active Chrome profile & CDP endpoint (`http://127.0.0.1:9222`)
- Application totals (`total`, `submitted`, `pending`, `skipped`)
- Remaining daily caps (defaults: `linkedin 35`, `naukri 50`, `indeed 40`, `corporate 100`)
- Recent scan log lines from `logs\autopilot.log`

### 5. Stop Gracefully & Export Session Report
```powershell
.\stop
```
- Sets `run_state.flag` to `STOPPED` and terminates the daemon cleanly **without closing your Chrome window**.
- Prints a formatted session application table in PowerShell.
- Saves the Markdown report to `logs\last_session_report.md`.

### 6. Safe One-Command Self-Update (`.\update`)
To pull the latest improvements without overwriting or risking your profile/application history:
```powershell
.\update
```
Snapshots `candidate_profile.json`, `applied_jobs.json`, and `logs\` into `backups\<timestamp>\`, runs `git pull --ff-only origin main`, and syncs `requirements.txt`.

---

## Step 5: Multi-User Workspaces (`--user <name>`)

To run Job Pilot for multiple family members or clients on the same Windows PC with completely separate resumes, Chrome profiles, logs, and `applied_jobs.json`, pass `--user <name>`:

```powershell
.\setup --user alex
.\start --user alex
.\dashboard --user alex
.\status --user alex
.\stop --user alex
```

Each named user gets an isolated folder under `profiles\<name>\` without touching the default root workspace.

---

## Step 6: Troubleshooting (Windows)

### CAPTCHA, OTP, or Login Wall Appears
- **Symptom**: Windows plays an alert chime + toast notification and the top of `http://127.0.0.1:8765` shows the **Human Gate** banner (`logs\human_gate_state.json`).
- **Fix**: Switch to the paused Chrome tab, solve the CAPTCHA or enter the SMS/email OTP manually, and click **Continue** in the dashboard banner (or popup / edit `human_gate.flag` to `CONTINUE`).

### Port `9222` (Chrome CDP) Issues
- **Check if Chrome DevTools is listening**:
  ```powershell
  Test-NetConnection 127.0.0.1 -Port 9222
  ```
- **Fix**: If the first launch fails to attach after an older Chrome session stayed open, run `.\stop`, close all background `chrome.exe` processes cleanly (or check Task Manager), ensure `chrome_profile_data\Default` was copied cleanly (no stale `Singleton*` lockfiles), and run `.\start` again.

### Port `8765` Already in Use (`dashboard.py`)
- **Check what uses port 8765**:
  ```powershell
  netstat -ano | findstr :8765
  ```
- **Fix**: Stop the old dashboard process (`Ctrl+C` or Task Manager / `Stop-Process -Id <PID>`) or launch on a different port:
  ```powershell
  .\dashboard --port 8770
  ```

### PowerShell Execution Policy Error (`.ps1 cannot be loaded because running scripts is disabled`)
- **Fix Option A (Recommended once)**:
  ```powershell
  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
  ```
- **Fix Option B (Per command, no policy change)**:
  Use the `.bat` wrappers (`start.bat`, `status.bat`, `stop.bat`, `setup.bat`, `dashboard.bat`) or run directly with Python:
  ```powershell
  .\.venv\Scripts\python.exe autopilot.py start
  .\.venv\Scripts\python.exe dashboard.py
  ```
