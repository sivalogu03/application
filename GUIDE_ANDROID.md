# Android Setup & Running Guide — Termux (`GUIDE_ANDROID.md`)

Run **Job Pilot** directly on your **Android phone or tablet** using **Termux** and **Android Chrome**—no PC or laptop required.

---

## Step 1: Install Termux (Important Source Note)

1. Download and install **Termux** from:
   - **F-Droid**: [f-droid.org/packages/com.termux](https://f-droid.org/en/packages/com.termux/) *(Recommended)*, **or**
   - **GitHub Releases**: [github.com/termux/termux-app/releases](https://github.com/termux/termux-app/releases)
2. **Do NOT use the old Google Play Store build.** That listing is years out of date, targets legacy Android APIs, and fails when running `pkg update` or installing modern Python/Chromium packages.

---

## Step 2: Update Termux Packages & Clone Repository

Open Termux and run:

```bash
pkg update -y && pkg upgrade -y && pkg install -y git
git clone https://github.com/sivalogu03/application.git
cd application
```

---

## Step 3: Copy `resume.pdf` from Android Downloads

Grant Termux access to shared storage once, then copy your resume PDF from your Android `Download` folder into `application/`:

```bash
termux-setup-storage
cp ~/storage/downloads/resume.pdf .
```
*(If your file has a different name, replace `resume.pdf` on the source side, e.g., `cp ~/storage/downloads/My_CV.pdf ./resume.pdf`. You can also copy optional role variants such as `resume_fullstack.pdf`, `resume_frontend.pdf`, or `resume_php.pdf`.)*

---

## Step 4: Install Dependencies & Run Setup

Make all shell wrappers executable and run the installer + setup wizard:

```bash
chmod +x *.sh && ./install.sh
```
This prepares Python packages (`playwright`, `reportlab`, `pypdf`), native Termux Python/Chromium support, and starts `./setup.sh`.

> **Termux Native Package Tip (if `playwright install chromium` cannot fetch standard glibc binaries on Android Bionic ARM64):**
> Install Termux's native Python and Chromium packages directly, then run setup:
> ```bash
> pkg install -y python x11-repo tur-repo
> pkg install -y chromium python-pip
> pip install reportlab pypdf playwright
> ./setup.sh
> ```
> Alternatively, if you need full desktop Playwright Chromium binaries inside Android, install Ubuntu via `pkg install -y proot-distro && proot-distro install ubuntu` and run `./install.sh` inside `proot-distro login ubuntu`.

During `./setup.sh`:
- Job Pilot parses `resume.pdf` (for any profession: IT, Healthcare, Finance, HR, Sales, Engineering, etc.).
- Confirm or customize your name, email, phone, target roles, target cities, CTC expectations, notice period, and optional corporate career portals.
- *(Or run `./setup.sh --non-interactive` and finish configuration visually in Chrome at `http://127.0.0.1:8765/profile`.)*

---

## Step 5: Daily Running Steps

### 1. Start the Autopilot Daemon
```bash
./start.sh
```
*(Tip: If running Termux Chromium without desktop Chrome profile seeding, make sure Chromium is reachable on CDP `http://127.0.0.1:9222`, or pair Android Chrome with the local Dashboard & Cloud noVNC options below.)*

### 2. Open the Mobile CRM Dashboard in Android Chrome
In a second Termux session (swipe from the left edge -> **New Session**), run:
```bash
./dashboard.sh
```
Then open **`http://127.0.0.1:8765`** in **Android Chrome**. From the touch-friendly mobile UI you can:
- Monitor live daemon status, ATS match scores, and remaining daily platform quotas.
- Tap **Start / Stop**, respond immediately to any **Human Gate / CAPTCHA** banner, or click **Block Company** on unwanted recruiters/agencies (`exclusions`).
- View conversion analytics at `/analytics`, drill 8-10 JD-grounded interview questions (`Needs Practice` / `Ready`) at `/prep`, and download `.ics` calendar invites for assessments/interviews.
- Generate and download tailored `tailored_resume.pdf`, `cover.pdf`, and 1-page interview `prep_brief.md` files.
- Update CRM stages (`Applied`, `Assessment`, `HR Call`, `Tech Round`, `Offer`, `Rejected`) and save notes.
- Tap **Copy LinkedIn Note** or **Copy Cold Email** with one touch.

> **Control from another device on the same Wi-Fi:**
> Run `./dashboard.sh --host 0.0.0.0 --pin auto` to print your LAN IP URL (`http://192.168.x.x:8765`) and 6-digit login PIN.

### 3. Check Status & Quotas
```bash
./status.sh
```

### 4. Stop Cleanly & Save Session Report
```bash
./stop.sh
```
Stops the daemon cleanly and writes `logs/last_session_report.md`.

### 5. Safe Self-Update (`./update.sh`)
```bash
./update.sh
```
Backs up `candidate_profile.json`, `applied_jobs.json`, and `logs/` to `backups/<timestamp>/` before pulling `origin/main` (`--ff-only`) and syncing `requirements.txt`.

### 6. Multi-User Workspaces (`--user <name>`)
Run separate workspaces for different profiles under `profiles/<name>/`:
```bash
./setup.sh --user alex
./dashboard.sh --user alex
./start.sh --user alex
```

---

## Step 6: Keep Termux Alive in the Background (Battery Optimization Tips)

Android aggressively kills background terminal processes unless exempted:

1. **Acquire Termux Wake Lock**:
   - Pull down your Android notification shade -> expand the **Termux** notification -> tap **Acquire wakelock** (or run `termux-wake-lock` if **Termux:API** is installed).
2. **Disable Battery Optimization for Termux**:
   - Open **Android Settings -> Apps -> Termux -> Battery** -> select **Unrestricted** (or **Don't optimize**).
3. **Disable Phantom Process Killer (Android 12+)**:
   - On Android 12/13/14/15, if Android force-closes Termux background shells with signal 9, toggle **Developer Options -> Disable child process restrictions** (where available on your device).
4. **Alternative 24/7 Cloud Mode Controlled from Android Chrome**:
   - If you prefer zero battery drain on your phone, deploy [docker-compose.yml](docker-compose.yml) on a cloud VPS (`docker compose up -d --build`) and manage everything from Android Chrome via `http://YOUR_SERVER_IP:8765` (CRM) and `http://YOUR_SERVER_IP:6080/vnc.html` (live Chrome noVNC view).
