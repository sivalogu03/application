# iPhone & iPad Setup Guide — iSH Shell & a-Shell (`GUIDE_IPHONE.md`)

Run **Job Pilot** locally on **iPhone / iPad** using **iSH Shell** (or **a-Shell**) + **Safari**, or use your iPhone as a remote mobile controller for a PC, Mac, or Cloud VPS.

---

## Step 1: Install iSH Shell or a-Shell from the App Store

Install either terminal app from the Apple **App Store**:
- **iSH Shell** *(Alpine Linux x86 terminal on iOS — recommended for standard Linux `apk` + `git` commands)*
- **a-Shell** *(iOS-native terminal with pre-bundled `python3` and `git` — faster startup on Apple A-series/M-series chips)*

---

## Step 2: Install Git & Python and Clone the Repository

### Option A: Using **iSH Shell**
Open iSH and run:
```bash
apk update && apk add git python3 py3-pip
git clone https://github.com/sivalogu03/application.git
cd application
```

### Option B: Using **a-Shell**
`git` and `python3` are already built in (in a-Shell, clone via `lg2 clone` or standard `git` helper, then navigate into `application`):
```bash
git clone https://github.com/sivalogu03/application.git
cd application
```

Install the lightweight PDF & parsing dependencies needed on iOS:
```bash
pip install reportlab pypdf
```
*(If `pip` asks on newer Alpine/Python 3.12+ builds, pass `--break-system-packages` or run inside a `.venv`: `python3 -m venv .venv && .venv/bin/pip install reportlab pypdf`.)*

---

## Step 3: Place `resume.pdf` via the iOS Files App

1. Save or export your resume PDF into Apple **Files** (`Downloads` or `iCloud Drive`).
2. Open the **Files** app -> browse to **On My iPhone -> iSH** (or **On My iPhone -> a-Shell**).
3. Open the `application` folder inside it and paste/move your resume file there renamed exactly as **`resume.pdf`**.
4. Verify inside iSH / a-Shell:
   ```bash
   ls -la resume.pdf
   ```

---

## Step 4: Run Setup & Open the Mobile Web Dashboard in Safari

Enable script permissions and run setup + the dashboard server:

```bash
chmod +x *.sh
./setup.sh
```
*(Or in a-Shell / direct Python environments without Playwright installed: `python3 autopilot.py setup`.)*

Then launch the mobile web server:
```bash
./dashboard.sh
```
*(Or `python3 dashboard.py`.)*

Now switch to **Safari** on your iPhone/iPad and open:
```text
http://127.0.0.1:8765
```

### What You Can Do Locally on iPhone / iPad (`http://127.0.0.1:8765`)
- **Resume Parsing & Profile Editor (`/profile`)**: Upload new `resume.pdf` files from the iOS Files sheet, extract industry domain, skills, certifications, and projects across any profession, and edit roles/cities/CTC ranges cleanly without editing JSON.
- **Tailored Resume & Pre-Submit ATS Optimizer**: Generate grounded, ATS-keyword `tailored_resume.pdf` (checking and injecting missing verified skills/certifications/aliases) and matching `cover.pdf` documents inside `applications/<company_role>/`.
- **Conversion Analytics (`/analytics`) & Exclusions (`/profile`)**: Track response, assessment, and interview rates by portal, resume variant, role, hour, and score; configure blocked companies/keywords and click **Block Company** in CRM.
- **Interactive Interview Drill (`/prep`) & Calendar `.ics`**: Practice 8-10 JD-grounded questions (`Needs Practice` / `Ready`) alongside `prep_brief.md`, and tap **Download .ics** to add interviews/assessments straight to Apple Calendar.
- **One-Tap Outreach Copy**: Copy <=295-character LinkedIn connection notes and cold email follow-up drafts directly to your iOS clipboard.
- **Interview Pipeline CRM**: Track every application through `Applied` -> `Assessment` -> `HR Call` -> `Tech Round` -> `Offer` -> `Rejected`.
- **Multi-User Isolation**: Pass `--user <name>` (e.g., `./setup.sh --user priya` and `./dashboard.sh --user priya`).
- **Safe Self-Update**: Run `./update.sh` (backups stored in `backups/<timestamp>/` before `git pull --ff-only origin main`).

---

## Step 5: iOS Sandbox Limits & Full 24/7 Browser Automation Options

### Understanding Apple iOS Sandbox Limits
- Apple's iOS app sandbox **does not allow spawning desktop Chromium/Chrome binaries** directly inside iSH or a-Shell (`playwright install chromium` cannot run locally on iOS).
- iOS also pauses background terminal processes shortly after switching away from iSH / a-Shell.
- Therefore, **local iSH / a-Shell** runs the full **Profile Editor, Tailored PDF / Cover Generator, Prep Briefs, and Mobile CRM**, while full 24/7 browser portal scanning uses one of the two remote workflows below:

### Option 1: Control Your Windows PC or Mac Over Wi-Fi / Tailscale
On your PC or Mac running `./start.sh` (or `.\start`), run:
```bash
# Windows:
.\dashboard --host 0.0.0.0 --pin auto

# macOS:
./dashboard.sh --host 0.0.0.0 --pin auto
```
Open the printed LAN / Tailscale URL (e.g., `http://192.168.1.25:8765`) in **iPhone Safari** and enter the 6-digit PIN. You can tap **Start / Stop**, view live quotas, resolve **Human Gate / CAPTCHA** prompts, and update CRM stages right from your iPhone.

### Option 2: Phone-Only Cloud VPS Mode (Docker + noVNC)
For 24/7 automation with **zero laptop or PC turned on**, deploy [docker-compose.yml](docker-compose.yml) on any Linux cloud VPS:
```bash
docker compose up -d --build
docker compose logs -f
```
From iPhone Safari:
- Open `http://YOUR_SERVER_IP:8765` for the PIN-protected **Mobile CRM & Live Control Bar**.
- Open `http://YOUR_SERVER_IP:6080/vnc.html` for the **noVNC live browser view** to tap through any occasional login, OTP, or CAPTCHA directly from your iPhone.
- Optionally install the dashboard URL via **Safari Share -> Add to Home Screen** for an app-like experience on iOS.

---

## Step 6: Troubleshooting on iOS

- **`dash`/`ash`: `chmod` or `./setup.sh` permission / Python path issue in iSH**:
  Run directly with Python:
  ```bash
  python3 autopilot.py setup
  python3 dashboard.py
  ```
- **iOS suspends localhost server (`127.0.0.1:8765`) when switching to Safari**:
  In **iSH**, enable **Keep Screen Awake** / run `cat /dev/location > /dev/null &` (if Location permission for iSH is granted under **Settings -> Privacy & Security -> Location Services** -> iSH) or use Split View on iPadOS.
- **`playwright` package on iOS**:
  Desktop Chromium cannot be spawned inside the iOS app sandbox. `autopilot.py` imports `playwright` lazily only when starting the browser daemon, so installing just `reportlab` and `pypdf` (`pip install reportlab pypdf`) lets `./setup.sh` (`python3 autopilot.py setup`), `dashboard.py`, tailored PDF generation, prep briefs, and CRM features run cleanly on iPhone / iPad. To run automated browser scans against a remote desktop/VPS browser endpoint (`--headless` or CDP over SSH/VPN), pair Safari with a PC, Mac, or Docker host as described in Step 5.
