# iPhone & iPad Setup Guide — iSH Shell & a-Shell (`GUIDE_IPHONE.md`)

Beginner-friendly, step-by-step instructions to set up and run **Job Pilot** locally on **iPhone / iPad** using **iSH Shell** (or **a-Shell**) + **Safari**, or connect Safari to a Mac, Windows PC, or Cloud VPS.

---

## Step 1: Install iSH Shell or a-Shell from the App Store

1. Open the Apple **App Store** and install either:
   - **iSH Shell** *(Alpine Linux terminal on iOS — recommended)*, **or**
   - **a-Shell** *(iOS-native terminal with Python 3 & `git` pre-installed)*

---

## Step 2: All-In-One Clone & Single-Command Install

### Option A: Using **iSH Shell**
Open **iSH Shell**, paste this **single command** below, and press Enter:

```sh
# Install Git, download Job Pilot, and let install.sh install Python, PDF tools & launch Setup
apk update && apk add --no-cache git && git clone https://github.com/sivalogu03/application.git && cd application && chmod +x *.sh && ./install.sh
```

> **What `./install.sh` automatically does on iPhone iSH (no separate manual `pip` commands needed):**
> - Installs `python3`, `py3-pip`, `py3-pillow`, and image/PDF headers in one step.
> - Creates `.venv` reusing system packages cleanly (`--system-site-packages`) and installs `reportlab` + `pypdf`.
> - Automatically **skips desktop Chromium** (because Apple iOS blocks desktop Chrome binaries inside terminal apps) without failing!
> - Launches `./setup.sh` so you can create **your own** isolated profile inside `application/`.

### Option B: Using **a-Shell**
Open **a-Shell**, clone & run the single installer command:

```sh
git clone https://github.com/sivalogu03/application.git && cd application && chmod +x *.sh && ./install.sh
```
*(In a-Shell, `./install.sh` automatically detects iOS and installs pure-Python `reportlab` + `pypdf` without creating broken Chromium/Playwright binaries.)*

---

## Step 3: Pick Your Resume PDF from iPhone Files / Media Library

You can pick your resume in either of two easy ways:

1. **Method A — Browser Document / iCloud / Files Picker (Recommended on iPhone)**:
   - Run `./setup.sh --non-interactive` (or press Enter when prompted for a resume during `./install.sh`).
   - Run `./dashboard.sh` (or `python3 dashboard.py`).
   - Open **`http://127.0.0.1:8765`** in **Safari** -> tap **Choose File** in the top **First-Time Setup** card (or **Profile & Resume** tab) -> pick your resume PDF straight from **iCloud Drive / On My iPhone / Downloads**.
   - Job Pilot immediately parses it and stores **your own** `resume.pdf` + `candidate_profile.json` strictly inside your local project folder.

2. **Method B — Place Manually in Files App**:
   - Open Apple **Files** -> **Browse -> On My iPhone -> iSH** (or **a-Shell**) -> **`application`**.
   - Paste your resume file there named `resume.pdf`, then run `./setup.sh` in terminal.

---

## Step 4: How Setup Works (For Beginners)

When running `./setup.sh` (pass `--fresh` anytime to clear old test data and start from scratch):
- **`[M]` / `[1]` / `[0]` Resume Picker**: Skip or enter details manually, then upload `resume.pdf` visually in Safari via Apple Files / iCloud Drive.
- **Name, Email, Phone, Industry Domain**: Zero foreign user data is ever shown—everything starts blank and saves only inside your folder (`IT`, `Healthcare`, `Finance`, `HR`, `Sales`, `Operations`, `Engineering`, etc.).
- **Target Cities & Roles, Notice Period, Salary/Exclusions**: Optional salary/exclusion fields can be left empty if not needed.
- **Chrome / Mobile App Choice (`[M]` Mobile Apps / `[C]` Chrome / `[S]` Skip)**: On iPhone, choose **`[M]` Mobile Chrome + LinkedIn / Naukri / Indeed Apps** so `./dashboard.sh` prepares tailored PDFs, 1-tap screening answers, and Universal Links that open directly in your installed **LinkedIn**, **Naukri**, or **Indeed** iOS app, then tap **Mark Applied in App** in Safari! Note always use forward slash `./dashboard.sh` (never Windows `.\`).

Start the web dashboard anytime with:
```sh
./dashboard.sh
```
Then open **`http://127.0.0.1:8765`** in **Safari**:
- **`/` (CRM Home)**: First-time onboarding upload, pipeline stage updates (`Applied -> Assessment -> HR Call -> Tech Round -> Offer`), **Block Company**, and one-tap **Copy LinkedIn Note / Cold Email**.
- **`/analytics`**: Response rate, assessment rate, and interview conversion telemetry by portal, resume variant, role, hour-of-day, and ATS score cohorts.
- **`/prep`**: Interactive 8-10 question JD-grounded Interview Drill (`Needs Practice` / `Ready`) + `prep_brief.md` + **Download `.ics`** into Apple Calendar.
- **`/profile`**: Edit all settings cleanly without touching JSON files.

---

## Step 5: iOS Sandbox Limits & Remote Full Auto-Apply Options

1. **Why Automated Background Clicking Pauses on iPhone**:
   Apple's iOS sandbox does not allow third-party apps like iSH or a-Shell to run desktop Google Chrome locally (`./start.sh` prints a clear fallback notice and directs you to `./dashboard.sh` or remote mode). **All Resume Parsing, ATS Tailoring, Cover Letters, Interview Prep Drills, Analytics, Outreach Copy, and CRM features work locally on your iPhone.**
2. **Full 24/7 Portal Scanning Controlled from iPhone Safari**:
   - **Option 1 — Pair with your Mac / Windows PC on Wi-Fi or Tailscale**:
     Run `./dashboard.sh --host 0.0.0.0 --pin auto` on your Mac (or `.\dashboard --host 0.0.0.0 --pin auto` on Windows), open the printed LAN URL in Safari, enter the 6-digit PIN, and control Start/Stop, CAPTCHAs, and CRM from iPhone.
   - **Option 2 — Cloud VPS with Docker + noVNC (Zero Laptop Required)**:
     Deploy `docker compose up -d --build` on any Linux cloud VPS. Open `http://YOUR_SERVER_IP:8765` in Safari (add to Home Screen for an app icon) and use `http://YOUR_SERVER_IP:6080/vnc.html` to solve CAPTCHAs directly in Safari.

---

## Step 6: Multi-User Workspaces & Safe Updating

- **Separate Profile for Another Person**: `./setup.sh --user priya` and `./dashboard.sh --user priya` (kept isolated inside `profiles/priya/`).
- **Safe Update Later**: `./update.sh` (snapshots your `candidate_profile.json`, `applied_jobs.json`, and `logs/` into `backups/<timestamp>/` before running `git pull --ff-only origin main`).
- **Keep iSH Awake**: If iOS suspends Safari -> `127.0.0.1:8765`, switch briefly back to iSH (or use iPad Split View, or enable iSH background location keep-alive `cat /dev/location > /dev/null &`).
