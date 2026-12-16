# Job Pilot — Cross-Platform Automated Job Search & Mobile CRM

**Job Pilot** is a cross-platform, privacy-first job application engine and interview CRM that works for **any profession** (IT & Software, Healthcare, Finance & Accounting, HR, Sales & Marketing, Engineering, Operations, etc.).

Every new install starts **100% blank and private inside your own running folder**: Job Pilot guides you (or opens your device's **Downloads / Documents / Android Media Library Picker / Web File Picker**) to select **your own resume PDF**, stores your profile and job history locally in your own project workspace (`./` or `./profiles/<user>/`), and never ships anyone else's personal details.

---

## Platform Guides

Choose the beginner-friendly guide for your device:

| Platform | Environment | Single-Command Start | Step-by-Step Guide |
|---|---|---|---|
| **Windows 10 / 11** | PowerShell / CMD + Chrome | `powershell -ExecutionPolicy Bypass -File .\install.ps1` | [GUIDE_WINDOWS.md](GUIDE_WINDOWS.md) |
| **macOS** | Terminal + Chrome | `chmod +x *.sh && ./install.sh` | [GUIDE_MAC.md](GUIDE_MAC.md) |
| **Android** | Termux + Android Chrome | `pkg update -y && pkg install -y git && git clone https://github.com/sivalogu03/application.git && cd application && chmod +x *.sh && ./install.sh` | [GUIDE_ANDROID.md](GUIDE_ANDROID.md) |
| **iPhone / iPad** | iSH / a-Shell + Safari | `apk update && apk add --no-cache git && git clone https://github.com/sivalogu03/application.git && cd application && chmod +x *.sh && ./install.sh` | [GUIDE_IPHONE.md](GUIDE_IPHONE.md) |
| **Docker / Cloud VPS** | Linux Container + noVNC | `docker compose up -d --build` | [Dockerfile](Dockerfile) / [docker-compose.yml](docker-compose.yml) |

> Prefer a simple plain-text cheat sheet? Open [`HOW_TO_USE.txt`](HOW_TO_USE.txt) in Notepad or any mobile text viewer.

---

## Complete Command Reference

All commands support **`--user <name>`** for isolated multi-user workspaces under `profiles/<name>/`.

| Task | Windows (PowerShell / `.bat`) | macOS / Linux / Android / iOS | What It Does |
|---|---|---|---|
| **All-in-One Installer** | `.\install` *(or `install.bat`)* | `./install.sh` | Automatically detects Windows, macOS, Android Termux, iPhone iSH/a-Shell, or Linux; installs OS packages + Python tools in one command; requests mobile storage access; and launches setup (`--crm-only` on Termux skips Chromium download; `--skip-setup` skips wizard). |
| **Pick Resume from Device** | `python autopilot.py pick-resume` | `python3 autopilot.py pick-resume` | Scans Downloads/Documents or launches Android Media/Document Library picker (`termux-storage-get`) and copies your chosen PDF to `./resume.pdf`. |
| **Setup / Configure Profile** | `.\setup` | `./setup.sh` | Guides resume selection/upload, lets you choose your Browser App (Chrome / Chromium / Brave / Edge) & either a **Fresh Blank Profile from Scratch** (`--fresh`) or local profile, and writes your private `candidate_profile.json` + `applied_jobs.json`. Supports `--resume <path>`, `--fresh`, `--non-interactive`, `--user <name>`. |
| **Start 24/7 Autopilot** | `.\start` | `./start.sh` | Launches/attaches Chrome CDP (`127.0.0.1:9222`) and runs 5-minute scanning cycles (`Fallback notice:` shown cleanly on Chromium-less iOS iSH sandboxes). Supports `--verify-logins`, `--user <name>`. |
| **Check Status & Quotas** | `.\status` | `./status.sh` | Shows `RUNNING`/`STOPPED`, PID liveness, CDP profile, counts, remaining daily quotas, and recent logs. |
| **Stop Cleanly & Report** | `.\stop` | `./stop.sh` | Stops daemon cleanly without closing Chrome and saves `logs/last_session_report.md`. |
| **Open Web & Mobile CRM** | `.\dashboard` | `./dashboard.sh` | Starts CRM (`/`), `/analytics`, `/prep`, `/profile` (with browser Media/Document resume picker), `.ics` calendar export, and **Block Company** controls at `http://127.0.0.1:8765`. Add `--host 0.0.0.0 --pin auto` for phone Wi-Fi control. |
| **Safe Self-Updater** | `.\update` | `./update.sh` | Snapshots `candidate_profile.json`, `applied_jobs.json`, and `logs/` into `backups/<timestamp>/` before running `git pull --ff-only origin main` and syncing `requirements.txt`. |

---

## Folder & File Architecture

```text
application/
├── autopilot.py                   # Core engine: Playwright CDP, SPA search, Pre-Submit ATS optimizer,
│                                  # exclusions, Device/Termux resume picker, PDFs, prep drill & .ics export
├── dashboard.py                   # Mobile-first Web CRM, /analytics, /prep, /profile, PIN auth & ZIP export
├── candidate_profile.example.json # Blank-ready profile schema template (no real user details)
├── requirements.txt               # Python dependencies (playwright, reportlab, pypdf)
├── .gitignore                     # Protects personal profiles, resumes, cookies, logs & backups from Git
├── .gitattributes                 # Preserves Unix LF line endings on .sh scripts across all OS checkouts
│
├── install.ps1 / .bat / .sh       # Unified all-in-one installers per OS
├── setup / start / status / stop / dashboard / update (.ps1, .bat, .sh)
├── Dockerfile / docker-compose.yml / docker-entrypoint.sh
├── README.md / HOW_TO_USE.txt / GUIDE_WINDOWS.md / GUIDE_MAC.md / GUIDE_ANDROID.md / GUIDE_IPHONE.md
│
├── applications/                  # [Git-ignored] Per-job tailored_resume.pdf, cover.pdf & prep_brief.md
├── logs/                          # [Git-ignored] Runtime logs, interview_tracker.json, prep_practice_state.json
├── backups/                       # [Git-ignored] Snapshots from .\update / ./update.sh
└── profiles/<user>/               # [Git-ignored] Isolated workspaces per person (--user <name>)
```

---

## Privacy & Per-Project Data Isolation

- **Zero Shared Personal Data**: `.gitignore` and `.gitattributes` keep `candidate_profile.json`, `resume.pdf`, `resume_*.pdf`, `applied_jobs.json`, `chrome_profile_data/`, `profiles/`, `logs/`, `applications/`, `backups/`, `*.pid`, `*.flag`, and `.venv/` strictly local to your folder. Running setup on any new device starts from scratch with a clean blank browser profile and zero third-party details.
- **Auto Google / Indeed / LinkedIn SSO & Zero-Draft Submit**: Portals requiring login (such as Freshworks / SmartRecruiters, Workday, and Greenhouse) automatically trigger **Continue with Google / Indeed / LinkedIn** via your signed-in Chrome profile, skip **Save as Draft** buttons, and walk every step until final submission across Windows, macOS, Android Termux, and Linux/Docker.
- **Per-Workspace Isolation**: Every clone or `--user <name>` profile stores only that person's chosen resume PDF, settings, and applications inside its own folder.
- **Safe Clean Sharing**: **Template ZIP** (`GET /export-template`) exports scripts, container files, and guides only—never your resume, cookies, or personal records.
