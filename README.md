# Job Pilot — Cross-Platform Automated Job Search & Mobile CRM

**Job Pilot** is a cross-platform, privacy-first job search automation engine and interview CRM that works for **any profession** (IT & Software, Healthcare, Finance & Accounting, HR, Sales & Marketing, Engineering, Operations, and more).

It parses your resume, builds ATS-tailored `tailored_resume.pdf` and `cover.pdf` files matching your resume style, generates 1-page interview `prep_brief.md` documents and recruiter outreach copy, tracks interview stages in a local/mobile web CRM dashboard, and automates applications on **LinkedIn, Naukri, Indeed, and corporate career portals** using your own signed-in Chrome browser.

---

## Platform Guides

Choose the step-by-step setup and daily running guide for your device:

| Platform | Environment | Best For | Step-by-Step Guide |
|---|---|---|---|
| **Windows 10 / 11** | PowerShell + Chrome | Full 24/7 desktop auto-apply + mobile CRM | [GUIDE_WINDOWS.md](GUIDE_WINDOWS.md) |
| **macOS** | Terminal + Chrome | Full 24/7 Mac auto-apply + mobile CRM | [GUIDE_MAC.md](GUIDE_MAC.md) |
| **Android** | Termux + Android Chrome | Portable terminal + phone CRM / Termux Chromium | [GUIDE_ANDROID.md](GUIDE_ANDROID.md) |
| **iPhone / iPad** | iSH / a-Shell + Safari | Tailored PDFs, prep briefs, outreach & remote control | [GUIDE_IPHONE.md](GUIDE_IPHONE.md) |
| **Docker / Cloud VPS** | Linux Container + noVNC | 24/7 cloud server controlled from any phone | [Dockerfile](Dockerfile) / [docker-compose.yml](docker-compose.yml) |

> Prefer a simple plain-text cheat sheet? Open [`HOW_TO_USE.txt`](HOW_TO_USE.txt) in Notepad or any mobile text viewer.

---

## Quick Start (30-Second Overview)

1. **Clone the repository:**
   ```bash
   git clone https://github.com/sivalogu03/application.git
   cd application
   ```
2. **Copy your `resume.pdf`** into the folder (optional role-specific bases such as `resume_fullstack.pdf`, `resume_frontend.pdf`, or `resume_php.pdf` are also supported).
3. **Install & run interactive setup:**
   - **Windows (PowerShell):**
     ```powershell
     powershell -ExecutionPolicy Bypass -File .\install.ps1
     ```
   - **macOS / Linux / Android Termux:**
     ```bash
     chmod +x *.sh && ./install.sh
     ```
4. **Launch the 24/7 autopilot & dashboard:**
   - **Windows:** `.\start` and `.\dashboard`
   - **macOS / Linux / Termux:** `./start.sh` and `./dashboard.sh`
   - Open `http://127.0.0.1:8765` in your browser (or add `--host 0.0.0.0 --pin auto` to open from your phone on Wi-Fi / Tailscale).

---

## Complete Command Reference

All commands support **`--user <name>`** for isolated multi-user workspaces under `profiles/<name>/`.

| Task | Windows (PowerShell / CMD) | macOS / Linux / Termux | Notes & Key Flags |
|---|---|---|---|
| **Install runtime & deps** | `.\install` *(or `powershell -ExecutionPolicy Bypass -File .\install.ps1`)* | `chmod +x *.sh && ./install.sh` | Creates `.venv`, installs `requirements.txt`, installs Playwright Chromium, and launches setup (skip setup with `-SkipSetup` / `--skip-setup`). |
| **Setup / Configure Profile** | `.\setup` | `./setup.sh` | Parses `resume.pdf`, detects Chrome profile from `Local State`, configures roles, cities, CTC, and notice period. Supports `--resume <path>`, `--non-interactive`, `--user <name>`. |
| **Start 24/7 Autopilot** | `.\start` | `./start.sh` | Sets `run_state.flag` to `RUNNING`, starts the background 5-minute scan daemon, waits to confirm PID liveness. Supports `--verify-logins`, `--user <name>`. |
| **Check Status & Quotas** | `.\status` | `./status.sh` | Shows `RUNNING`/`STOPPED`, Daemon PID liveness, active Chrome CDP profile, application counts, remaining daily platform quotas, and recent logs. Supports `--user <name>`. |
| **Stop Autopilot Cleanly** | `.\stop` | `./stop.sh` | Sets `run_state.flag` to `STOPPED`, stops daemon without closing Chrome, prints session report table, and saves `logs/last_session_report.md`. Supports `--user <name>`. |
| **Open Web & Mobile CRM** | `.\dashboard` | `./dashboard.sh` | Starts CRM, `/analytics` conversion telemetry, `/prep` interview drill, `/profile` editor, `.ics` export, and **Block Company** controls on `http://127.0.0.1:8765`. Add `--host 0.0.0.0 --pin auto` for PIN-protected mobile/LAN access, `--port <num>`, `--open`, `--user <name>`. |
| **Safe Self-Updater** | `.\update` | `./update.sh` | Snapshots `candidate_profile.json`, `applied_jobs.json`, and `logs/` into `backups/<timestamp>/` before running `git pull --ff-only origin main` and syncing `requirements.txt`. |
| **Cloud / Phone-Only Mode** | `docker compose up -d --build` | `docker compose up -d --build` | Launches Web CRM on port `8765` (auto PIN in `docker compose logs`) and live Chromium browser view via noVNC on port `6080`. |

> **Direct Python invocation** (works from any folder if needed):
> `python autopilot.py <setup|start|status|stop|run> [--user <name>]` and `python dashboard.py [--host 0.0.0.0 --pin auto --user <name>]`

---

## Folder & File Architecture

```text
application/
├── autopilot.py                   # Core 24/7 Playwright CDP automation, SPA corporate search,
│                                  # PDF generator (tailored_resume.pdf, cover.pdf), & prep briefs
├── dashboard.py                   # Zero-dependency Web CRM, /profile editor, mobile PIN auth, & ZIP export
├── candidate_profile.example.json # Clean profession-agnostic profile template
├── requirements.txt               # Python dependencies (playwright, reportlab, pypdf)
├── .gitignore                     # Blocks all personal data, PDFs, Chrome profiles, & logs from Git
│
├── install.ps1 / install.sh       # Cross-platform .venv + Playwright setup bootstrappers
├── setup.ps1 / .bat / .sh         # Interactive resume-powered onboarding wrappers
├── start.ps1 / .bat / .sh         # Daemon launcher wrappers
├── status.ps1 / .bat / .sh        # Status & quota check wrappers
├── stop.ps1 / .bat / .sh          # Clean stop & session report wrappers
├── dashboard.ps1 / .bat / .sh     # Web & mobile dashboard launchers
├── update.ps1 / .bat / .sh        # Safe snapshot + git pull --ff-only + pip updater
│
├── Dockerfile                     # Linux + Chromium + Xvfb + noVNC container image
├── docker-compose.yml             # One-command cloud/mobile deployment (ports 8765 & 6080)
├── docker-entrypoint.sh           # Container supervisor script
│
├── README.md                      # Main overview & command reference
├── HOW_TO_USE.txt                 # Plain-ASCII quick-start guide
├── GUIDE_WINDOWS.md               # Windows 10/11 step-by-step guide
├── GUIDE_MAC.md                   # macOS step-by-step guide
├── GUIDE_ANDROID.md               # Android Termux step-by-step guide
├── GUIDE_IPHONE.md                # iPhone / iPad (iSH & a-Shell) step-by-step guide
│
├── applications/                  # [Git-ignored] Generated per-job folders (<company_role>/)
│   └── <company_role>/            # Contains tailored_resume.pdf, cover.pdf, & prep_brief.md
├── logs/                          # [Git-ignored] Runtime logs, interview_tracker.json,
│                                  # outreach_queue.json, followup_drafts.json, & last_session_report.md
├── backups/                       # [Git-ignored] Pre-update snapshots from .\update / ./update.sh
└── profiles/<user>/               # [Git-ignored] Isolated multi-user workspaces (--user <name>)
```

---

## Any-Profession & Conversion Highlights

- **Universal Resume Parsing**: Automatically detects industry domain (`IT`, `Healthcare`, `Finance & Accounting`, `Human Resources`, `Sales & Marketing`, `Engineering`, `Operations`, etc.), skills, certifications, experience, and notable projects from your `resume.pdf` or `/profile` web editor.
- **Role Variants & Pre-Submit ATS Optimizer**: Preserves your resume's font styling and verified achievements while checking ATS keyword overlap (`ats_score_before` -> `ats_score_after`), injecting matching verified profile skills/certifications/aliases truthfully into `CORE SKILLS & COMPETENCIES`, and building `applications/<company_role>/tailored_resume.pdf` and `cover.pdf`.
- **Conversion Analytics (`/analytics`) & Exclusion Guard (`exclusions`)**: Tracks Response, Assessment, and Interview rates by portal, base resume variant, role/keyword, hour-of-day, and ATS score cohorts. Blocks unwanted agencies, keywords, or recently applied companies (`SKIPPED_EXCLUDED`) before spending daily submit quota.
- **Interactive Interview Drill (`/prep`), Deadline Guard & `.ics` Export**: Parses interview dates/links and assessment deadlines from Gmail, triggers `<24h` / `<1h` reminders, exports standard `.ics` calendar invites (`/api/interview/ics`), and provides an 8-10 question JD-grounded practice drill (`Needs Practice` / `Ready`) in `prep_brief.md` and `/prep`.
- **Daily Safe Caps & 60-Day Dedup**: Enforces configurable daily limits (`linkedin: 35`, `naukri: 50`, `indeed: 40`, `corporate: 100`) and prevents duplicate submissions across portals with normalized `(company, role)` locking.
- **Interview Alerts & Outreach**: Monitors assessment invitations and interview emails, builds 1-page `prep_brief.md` sheets, and drafts <=295-character LinkedIn connection notes and cold emails ready for one-click copy in the dashboard.

---

## Privacy & Security Guarantees

1. **Strict `.gitignore` Protection**: Your personal data is never tracked or pushed to Git. `.gitignore` explicitly excludes:
   - `candidate_profile.json`
   - `resume.pdf` and `resume_*.pdf`
   - `applied_jobs.json`
   - `chrome_profile_data/` (local Chrome CDP profile clone)
   - `profiles/` (multi-user isolated workspaces)
   - `logs/`, `applications/`, `*.pid`, `*.flag`, `.venv/`
2. **Real Browser Session Ownership**: Job Pilot connects over Chrome DevTools (`127.0.0.1:9222`) to a local copy of your chosen Chrome profile (`chrome_profile_data/`). Passwords and cookies never leave your machine, and `.\stop` / `./stop.sh` leaves your Chrome window open.
3. **Human-Gate Safety Pause**: Whenever a login wall, CAPTCHA, SMS OTP, or email verification appears, Job Pilot pauses cleanly, alerts you on desktop/mobile (`human_gate.flag` + dashboard banner), and waits for your confirmation.
4. **PIN Authentication for Mobile / LAN Mode**: Binding to `0.0.0.0` automatically enables PIN protection (`--pin auto` generates a 6-digit PIN printed in terminal and sets an `HttpOnly` session cookie on login).
5. **Safe Template Sharing**: Clicking **Template ZIP** (`GET /export-template`) in the dashboard exports only code, scripts, `candidate_profile.example.json`, and documentation—never your resume, profile, cookies, or job history.
