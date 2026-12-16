# Android Setup & Running Guide — Termux (`GUIDE_ANDROID.md`)

A beginner-friendly, step-by-step guide to run **Job Pilot** on your **Android phone or tablet** using **Termux** + **Android Chrome** (no laptop required).

---

## Step 1: Install Termux (Do NOT Use Google Play Store)

1. Download and install **Termux** from:
   - **F-Droid**: [f-droid.org/packages/com.termux](https://f-droid.org/en/packages/com.termux/) *(Recommended)*, **or**
   - **GitHub Releases**: [github.com/termux/termux-app/releases](https://github.com/termux/termux-app/releases)
2. *(Optional for Android Media Library Picker)*: Also install **Termux:API** from F-Droid so Termux can open Android's native **Files / Media / Drive Document Chooser** straight from terminal.
3. **Why avoid Google Play Store?** The old Play Store Termux build is unmaintained and breaks when downloading Python or packages.

---

## Step 2: All-In-One Clone & Single-Command Install

Open **Termux**, paste **ONE single command block** below, and press Enter:

```sh
# 1. Refresh Termux store & install Git, then download Job Pilot
pkg update -y && pkg upgrade -y && pkg install -y git && git clone https://github.com/sivalogu03/application.git && cd application && chmod +x *.sh && ./install.sh
```

> **What this single command does automatically (no separate manual package commands needed):**
> - Installs `git`, `python`, `python-pip`, `python-pillow`, **`nodejs`** (required by Playwright on Android), image/PDF libraries, and Android storage support (`termux-api`).
> - Installs Termux **Chromium** (`x11-repo`, `tur-repo`, `chromium`) and automatically links Chromium + `PLAYWRIGHT_NODEJS_PATH` so `./start.sh` works reliably in Termux without X11 errors (`~800 MB` browser download; pass `--crm-only` to skip browser automation).
> - Asks Android storage permission (`termux-setup-storage` — tap **Allow** when Android pops up the permission box).
> - Automatically opens the **Resume Picker** (Media/Downloads), **Browser & Fresh Profile Selector** (`[0]` blank profile from scratch), and creates **your own blank `candidate_profile.json`** strictly inside this `application` folder (nobody else's profile, email, or resume is shown or prefilled).

### Fast Lightweight Mode (~30 Seconds, No Large Chromium Download)
If you only want **tailored resumes (`tailored_resume.pdf`), cover letters (`cover.pdf`), 1-page interview `prep_brief.md` Q&As, and the mobile CRM** right now (skipping the `~800 MB` Chromium download):

```sh
pkg update -y && pkg install -y git && git clone https://github.com/sivalogu03/application.git && cd application && chmod +x *.sh && ./install.sh --crm-only
```

---

## Step 3: Pick Your Resume PDF (Media Library / Document Picker / Browser)

You NEVER have to manually guess paths with `cp` anymore. Pick whichever way feels easiest:

1. **Method A — Inside Terminal (`./setup.sh` or `./autopilot.py pick-resume`)**:
   - `./install.sh` automatically launches `./setup.sh`.
   - It scans your phone's **Downloads** & **Documents** folders and shows numbered PDFs (`[1] My_Resume.pdf`, `[2] ...`). Just type `1` and press Enter!
   - If you installed **Termux:API**, type **`M`** to pop open Android's **Media / Files / Google Drive Document Picker** and tap your resume PDF directly.
2. **Method B — Using Android Chrome Browser (Easiest for Visual Choosing)**:
   - Press **Enter** to skip terminal upload, launch `./dashboard.sh`, and open **`http://127.0.0.1:8765`** in **Android Chrome**.
   - Tap **Choose File** in the top **First-Time Setup** card (or `/profile`). Android opens your native **Media / Documents / Files / Drive Chooser**. Tap your resume PDF—Job Pilot immediately reads it, auto-fills your details, and saves **your own** `resume.pdf` + `candidate_profile.json` inside `application/`.

---

## Step 4: How Setup Questions Work (Beginner Guide)

When `./install.sh` finishes installing dependencies, `./setup.sh` runs interactively (pass `--fresh` anytime to wipe previous test/setup files in the workspace and start 100% from scratch):

1. **Fresh Start vs Existing Files**: If old test files exist in the folder, pick **`[1] Start FRESH from scratch`** so no earlier data remains.
2. **Choose Resume PDF (`[M]` Media Picker / `[1]..` Downloads / `[0]` Blank)**: Pick your resume from Android Media/Files, or `[0]` to start blank and upload later via Chrome. Brackets like `[Full Name]` only prefill from **your own** selected PDF—nothing foreign is shown when starting from scratch.
3. **Full Name / Email / Phone / Cities / Domain / CTC / Exclusions**: Works for **any field** (`IT / Software`, `Healthcare`, `Finance`, `HR`, `Sales`, `Engineering`, etc.). Leave optional salary/exclusions empty if not needed.
4. **Choose Browser & Fresh Blank Profile**: Pick Termux **Chromium** (or Chrome / Custom path) and select **`[0] Start FRESH Blank Browser Profile from Scratch`** so you sign into only your own Google, LinkedIn, Naukri, and Indeed accounts inside this project.

*(Prefer picking visually? Run `./setup.sh --non-interactive` or press Enter, start `./dashboard.sh`, and upload your resume + choose browser settings in Android Chrome at `http://127.0.0.1:8765/profile`.)*

---

## Step 5: Daily Running Steps on Android

### 1. Open the Mobile Web CRM Dashboard
```sh
./dashboard.sh
```
Open **`http://127.0.0.1:8765`** in **Android Chrome** to:
- Upload/update `resume.pdf` via phone Media/Document picker and manage your profile (`/profile`).
- Generate ATS-optimized `tailored_resume.pdf` & `cover.pdf`, inspect analytics (`/analytics`), drill 8-10 interview questions (`/prep`), and download `.ics` calendar invites.
- Copy LinkedIn notes and cold emails in one tap (fixed for mobile browsers!).
- Tap **Block Company** or update pipeline stages (`Applied` -> `Assessment` -> `HR Call` -> `Tech Round` -> `Offer`).

### 2. Start / Check / Stop Background Scanning
In a second Termux session (swipe from the left edge of Termux -> **New Session** — always use forward slash `./`, NOT Windows `.\`):
```sh
./start.sh     # Starts 5-minute scanning loop (uses native Termux Node.js + Chromium)
./status.sh    # Shows live status, remaining quotas & recent logs
./stop.sh      # Stops cleanly and saves logs/last_session_report.md
```

### 3. Separate Profiles (`--user <name>`)
Keep every friend/family member's resume and job history separate inside `profiles/<name>/`:
```sh
./setup.sh --user alex
./dashboard.sh --user alex
./start.sh --user alex
```

---

## Step 6: Keep Termux Alive & Troubleshooting

1. **Stop Android from Killing Termux in Background**:
   - Pull down notifications -> expand **Termux** -> tap **Acquire wakelock** (keeps CPU awake cleanly).
   - Open **Android Settings -> Apps -> Termux -> Battery** -> select **Unrestricted**.
2. **`Python not found` or package errors if an older Termux repo is cached**:
   Re-run `./install.sh` cleanly—it automatically runs `pkg update -y`, installs `python`, `python-pillow`, build libraries, and native `chromium` in one flow.
3. **24/7 Cloud Hosting Controlled from Android Chrome**:
   Deploy [docker-compose.yml](docker-compose.yml) on any Linux server (`docker compose up -d --build`) and manage everything from Android Chrome via `http://YOUR_SERVER_IP:8765` (CRM) and `http://YOUR_SERVER_IP:6080/vnc.html` (live Chrome browser).
