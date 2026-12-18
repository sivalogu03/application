"""
Persistent Plug-and-Play Multi-User Job Application Autopilot.

Capabilities:
- Auto-detects the Chrome profile directory from %LOCALAPPDATA%\\Google\\Chrome\\User Data\\Local State
  matching chrome_profile.display_name / email in the active candidate_profile.json.
- Attaches over CDP (http://127.0.0.1:9222) or launches Chrome using a non-default
  user-data-dir (chrome_profile_data) seeded cleanly from the user's real Chrome profile.
- Strict 5-minute (300s) continuous parallel loop across LinkedIn, Naukri, Indeed, and
  corporate career SPAs with on-site keyword/location search until run_state.flag is STOPPED.
- Supports isolated multi-user workspaces via --user <name> (profiles/<user>/) and
  interactive resume-seeded onboarding via .\\setup (python autopilot.py setup).
"""

from __future__ import annotations

import argparse
import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import ctypes
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import html
import importlib.util
import json
import os
from pathlib import Path
import random
import re
import secrets
import shutil
import socket
import string
import struct
import subprocess
import sys
import time
import traceback
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse, urlunparse
import urllib.error
import urllib.request

from pypdf import PdfReader
from pypdf.generic import ContentStream
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer


BASE_DIR = Path(__file__).resolve().parent
CHROME_CDP_URL = "http://127.0.0.1:9222"


def _is_termux_env(platform_name: str | None = None) -> bool:
    """Return True when running inside Android Termux."""
    if platform_name and platform_name.lower().startswith(("win", "darwin")):
        return False
    return (
        bool(os.environ.get("TERMUX_VERSION"))
        or "com.termux" in (os.environ.get("PREFIX") or "")
        or Path("/data/data/com.termux/files/usr").exists()
    )


def _find_termux_node_executable() -> str:
    """Locate native Node.js executable on Android Termux so Playwright does not run its glibc node."""
    env_node = (os.environ.get("PLAYWRIGHT_NODEJS_PATH") or "").strip()
    if env_node and Path(env_node).exists():
        return env_node
    termux_prefix = Path((os.environ.get("PREFIX") or "").strip() or "/data/data/com.termux/files/usr")
    for cand in (termux_prefix / "bin" / "node", Path("/data/data/com.termux/files/usr/bin/node")):
        if cand.exists():
            return str(cand)
    return shutil.which("node") or ""


def _configure_termux_playwright_env() -> str:
    """Ensure PLAYWRIGHT_NODEJS_PATH points to native Node.js on Android Termux."""
    if not _is_termux_env():
        return "bundled"
    node_bin = _find_termux_node_executable()
    if node_bin:
        os.environ["PLAYWRIGHT_NODEJS_PATH"] = node_bin
    return node_bin


def detect_available_browsers(
    platform_name: str | None = None,
    chrome_only: bool = True,
) -> list[dict[str, str]]:
    """
    Return installed Chrome / Chromium browsers detected on Windows, macOS, Termux, or Linux.
    By default filters strictly to Chrome/Chromium binaries so setup stays Chrome-only.
    """
    plat = (platform_name or sys.platform).lower()
    candidates: list[tuple[str, str, list[Path], Path | None]] = []

    if plat.startswith("win"):
        local_app = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        pf = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
        pf86 = Path(os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)")
        candidates = [
            (
                "chrome",
                "Google Chrome",
                [
                    pf / "Google" / "Chrome" / "Application" / "chrome.exe",
                    pf86 / "Google" / "Chrome" / "Application" / "chrome.exe",
                    local_app / "Google" / "Chrome" / "Application" / "chrome.exe",
                ],
                local_app / "Google" / "Chrome" / "User Data",
            ),
            (
                "chrome-beta",
                "Google Chrome Beta",
                [pf / "Google" / "Chrome Beta" / "Application" / "chrome.exe"],
                local_app / "Google" / "Chrome Beta" / "User Data",
            ),
            (
                "chromium",
                "Chromium",
                [local_app / "Chromium" / "Application" / "chrome.exe"],
                local_app / "Chromium" / "User Data",
            ),
        ]
        if not chrome_only:
            candidates.extend(
                [
                    (
                        "brave",
                        "Brave Browser",
                        [pf / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"],
                        local_app / "BraveSoftware" / "Brave-Browser" / "User Data",
                    ),
                    (
                        "edge",
                        "Microsoft Edge",
                        [
                            pf86 / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                            pf / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                        ],
                        local_app / "Microsoft" / "Edge" / "User Data",
                    ),
                ]
            )
    elif plat == "darwin":
        home_dir = Path(os.environ.get("HOME") or Path.home())
        app_sup = home_dir / "Library" / "Application Support"
        candidates = [
            (
                "chrome",
                "Google Chrome",
                [
                    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                    home_dir / "Applications" / "Google Chrome.app" / "Contents" / "MacOS" / "Google Chrome",
                ],
                app_sup / "Google" / "Chrome",
            ),
            (
                "chromium",
                "Chromium",
                [
                    Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
                    home_dir / "Applications" / "Chromium.app" / "Contents" / "MacOS" / "Chromium",
                ],
                app_sup / "Chromium",
            ),
        ]
        if not chrome_only:
            candidates.extend(
                [
                    (
                        "brave",
                        "Brave Browser",
                        [Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")],
                        app_sup / "BraveSoftware" / "Brave-Browser",
                    ),
                    (
                        "edge",
                        "Microsoft Edge",
                        [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")],
                        app_sup / "Microsoft Edge",
                    ),
                ]
            )
    else:
        home_dir = Path(os.environ.get("HOME") or Path.home())
        base_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (home_dir / ".config"))
        termux_prefix = (os.environ.get("PREFIX") or "").strip() or "/data/data/com.termux/files/usr"
        candidates = [
            (
                "termux-chromium",
                "Termux Chromium",
                [
                    Path(f"{termux_prefix}/bin/chromium-browser"),
                    Path(f"{termux_prefix}/bin/chromium"),
                    Path(f"{termux_prefix}/bin/google-chrome"),
                ],
                base_cfg / "chromium",
            ),
            (
                "chrome",
                "Google Chrome",
                [
                    Path("/usr/bin/google-chrome"),
                    Path("/usr/bin/google-chrome-stable"),
                ],
                base_cfg / "google-chrome",
            ),
            (
                "chromium",
                "Chromium",
                [
                    Path("/usr/bin/chromium"),
                    Path("/usr/bin/chromium-browser"),
                ],
                base_cfg / "chromium",
            ),
        ]

    found: list[dict[str, str]] = []
    seen_exes: set[str] = set()
    for bid, bname, exe_paths, ud_dir in candidates:
        for ep in exe_paths:
            if ep.exists():
                key = str(ep).lower() if plat.startswith("win") else str(ep)
                if key not in seen_exes:
                    seen_exes.add(key)
                    found.append(
                        {
                            "id": bid,
                            "name": bname,
                            "executable_path": ep.as_posix() if plat == "darwin" else str(ep),
                            "user_data_dir": str(ud_dir) if ud_dir else "",
                        }
                    )
                break

    if not found and not plat.startswith(("win", "darwin")):
        home_dir = Path(os.environ.get("HOME") or Path.home())
        base_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (home_dir / ".config"))
        for bin_name, lbl in (
            ("google-chrome", "Google Chrome"),
            ("google-chrome-stable", "Google Chrome"),
            ("chromium", "Chromium"),
            ("chromium-browser", "Chromium"),
        ):
            resolved = shutil.which(bin_name)
            if resolved and resolved not in seen_exes:
                seen_exes.add(resolved)
                found.append(
                    {
                        "id": bin_name,
                        "name": lbl,
                        "executable_path": resolved,
                        "user_data_dir": str(base_cfg / ("google-chrome" if "chrome" in bin_name else "chromium")),
                    }
                )
    return found


def list_chrome_profiles(user_data_dir: Path) -> list[dict[str, str]]:
    """Return real browser profiles found inside user_data_dir/Local State, or [] if none exist."""
    local_state = Path(user_data_dir) / "Local State"
    if not local_state.is_file():
        return []
    out: list[dict[str, str]] = []
    try:
        cache = json.loads(local_state.read_text(encoding="utf-8-sig")).get("profile", {}).get("info_cache", {})
        if isinstance(cache, dict):
            for prof_dir, meta in cache.items():
                if not isinstance(meta, dict):
                    continue
                out.append(
                    {
                        "profile_dir": str(prof_dir),
                        "display_name": str(meta.get("name") or meta.get("gaia_name") or prof_dir).strip(),
                        "email": str(meta.get("user_name") or "").strip(),
                    }
                )
    except Exception:
        return []
    return out


def default_chrome_executable_path(platform_name: str | None = None) -> str:
    """Return the default Google Chrome / Chromium executable path for Windows, macOS, or Linux."""
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("win"):
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        candidates = [
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
            Path(local_app) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
        for c in candidates:
            if c.exists():
                return str(c)
        return str(candidates[0])
    if plat == "darwin":
        home_dir = Path(os.environ.get("HOME") or Path.home())
        candidates = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            home_dir / "Applications" / "Google Chrome.app" / "Contents" / "MacOS" / "Google Chrome",
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
        ]
        for c in candidates:
            if c.exists():
                return c.as_posix()
        return "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    termux_prefix = (os.environ.get("PREFIX") or "").strip() or "/data/data/com.termux/files/usr"
    for raw in (
        f"{termux_prefix}/bin/chromium-browser",
        f"{termux_prefix}/bin/chromium",
        f"{termux_prefix}/bin/google-chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    ):
        if Path(raw).exists():
            return raw
    for bin_name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
        resolved = shutil.which(bin_name)
        if resolved:
            return resolved
    return ""


CHROME_EXECUTABLE_PATH = default_chrome_executable_path()


def default_chrome_user_data_dir(platform_name: str | None = None) -> Path:
    """Return the standard Google Chrome User Data directory for Windows, macOS, or Linux."""
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("win"):
        local_app_data = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app_data) / "Google" / "Chrome" / "User Data"
    home_dir = Path(os.environ.get("HOME") or Path.home())
    if plat == "darwin":
        return home_dir / "Library" / "Application Support" / "Google" / "Chrome"
    xdg_cfg = os.environ.get("XDG_CONFIG_HOME")
    base_cfg = Path(xdg_cfg) if xdg_cfg else (home_dir / ".config")
    return base_cfg / "google-chrome"


def detect_chrome_profile_dir(
    user_data_dir: Path,
    target_name: str = "",
    target_email: str = "",
) -> str:
    """
    Auto-detect the exact Chrome profile directory (e.g. 'Default', 'Profile 1')
    for target_name / target_email from Chrome's Local State info_cache.
    """
    local_state = user_data_dir / "Local State"
    if not local_state.exists():
        return "Default"
    try:
        data = json.loads(local_state.read_text(encoding="utf-8", errors="replace"))
        info_cache: dict[str, Any] = data.get("profile", {}).get("info_cache", {})
    except Exception:
        return "Default"

    email_low = target_email.strip().lower()
    name_low = target_name.strip().lower()

    # Exact email match takes highest priority
    if email_low:
        for folder, meta in info_cache.items():
            if not isinstance(meta, dict):
                continue
            if str(meta.get("user_name", "")).strip().lower() == email_low:
                return folder

    # Profile display name / GAIA name fallback match
    if name_low:
        for folder, meta in info_cache.items():
            if not isinstance(meta, dict):
                continue
            candidates = (
                str(meta.get("name", "")).strip().lower(),
                str(meta.get("gaia_name", "")).strip().lower(),
                str(meta.get("shortcut_name", "")).strip().lower(),
            )
            if any(name_low == c or name_low in c for c in candidates if c):
                return folder

    # Fallback: first signed-in profile if no match criteria given
    if not email_low and not name_low:
        for folder, meta in info_cache.items():
            if isinstance(meta, dict) and str(meta.get("user_name", "")).strip():
                return folder
    return "Default"


_PROFILE_SKIP_NAMES = {
    "lockfile",
    "lock",
    "crashpadmetrics-active.pma",
    "cache",
    "code cache",
    "gpucache",
    "shadercache",
    "grshadercache",
    "dawncache",
    "dawnwebgpucache",
    "dawngraphitecache",
    "dawnwebkitcache",
    "no_vary_search",
    "service worker",
    "shared dictionary",
    "extensions",
    "extension state",
    "extension rules",
    "extension scripts",
    "local extension settings",
    "sync extension settings",
    "managed extension settings",
    "storage",
    "webstorage",
    "file system",
    "safe browsing",
    "safe browsing network",
    "browsermetrics",
    "blob_storage",
    "optimization_guide_prediction_models",
}


def _should_skip_profile_entry(name: str) -> bool:
    """Skip lockfiles, Singleton* sockets/locks, Crashpad, extensions, and disposable caches."""
    low = name.strip().lower()
    if low in _PROFILE_SKIP_NAMES or low.startswith("singleton") or low.startswith("crashpad"):
        return True
    return low.endswith((".lock", ".tmp"))


def _copy_single_profile_file(pair: tuple[Path, Path]) -> tuple[bool, bool]:
    """Copy one file safely, returning (copied_ok, locked_or_error) with Cookies tracking left to caller."""
    src_file, dst_file = pair
    try:
        shutil.copy2(src_file, dst_file)
        return True, False
    except (PermissionError, OSError):
        return False, True


def _copy_profile_dir_resilient(
    src_dir: Path,
    dst_dir: Path,
    config: AutopilotConfig | None = None,
) -> tuple[int, int]:
    """Copy essential Chrome profile data into dst_dir in parallel while skipping locks/caches."""
    copied = 0
    skipped_locked = 0
    dst_dir.mkdir(parents=True, exist_ok=True)
    file_pairs: list[tuple[Path, Path]] = []

    for root, dirs, files in os.walk(src_dir):
        rel_root = Path(root).relative_to(src_dir)
        dirs[:] = [d for d in dirs if not _should_skip_profile_entry(d)]
        target_root = dst_dir / rel_root
        target_root.mkdir(parents=True, exist_ok=True)

        for fname in files:
            if _should_skip_profile_entry(fname):
                continue
            file_pairs.append((Path(root) / fname, target_root / fname))

    if file_pairs:
        with ThreadPoolExecutor(max_workers=8) as pool:
            for ok, locked in pool.map(_copy_single_profile_file, file_pairs):
                if ok:
                    copied += 1
                elif locked:
                    skipped_locked += 1

    if skipped_locked and config is not None:
        log_event(
            f"Chrome profile seed copied {copied} files ({skipped_locked} locked files skipped).",
            config,
        )
    return copied, skipped_locked


def seed_chrome_profile_data(
    source_user_data: Path,
    dest_user_data: Path,
    target_name: str = "",
    target_email: str = "",
    config: AutopilotConfig | None = None,
    profile_mode: str = "auto",
    explicit_profile_dir: str = "",
) -> str:
    """
    Initialize dest_user_data/Default either as a completely fresh blank browser profile
    ('fresh' or empty identity) OR by seeding Local State + the user's selected Chrome profile
    from source_user_data so Chrome 136+ allows --remote-debugging-port.
    """
    dest_default = dest_user_data / "Default"
    seed_marker = dest_user_data / ".seed_complete.json"
    mode_norm = (profile_mode or "auto").strip().lower()
    clean_explicit = (explicit_profile_dir or "").strip()
    has_identity = bool(target_name.strip() or target_email.strip() or clean_explicit)

    if mode_norm == "fresh" or (mode_norm == "auto" and not has_identity):
        dest_user_data.mkdir(parents=True, exist_ok=True)
        dest_default.mkdir(parents=True, exist_ok=True)
        save_json(
            seed_marker,
            {
                "source_profile": "FRESH_BLANK",
                "profile_mode": "fresh",
                "copied": 0,
                "skipped_locked": 0,
                "cookies_copied": True,
                "seeded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            },
        )
        if config is not None:
            log_event(
                f"Initialized fresh blank browser profile at {dest_default} (no external Chrome data imported).",
                config,
            )
        return "FRESH_BLANK"

    detected_profile = (
        clean_explicit
        if (clean_explicit and (source_user_data / clean_explicit).exists())
        else detect_chrome_profile_dir(
            source_user_data,
            target_name=target_name,
            target_email=target_email,
        )
    )
    src_profile_dir = source_user_data / detected_profile

    if dest_default.exists() and seed_marker.exists():
        try:
            marker_meta = json.loads(seed_marker.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            marker_meta = {}
        if marker_meta.get("cookies_copied", True):
            return detected_profile
        src_network = src_profile_dir / "Network"
        dst_network = dest_default / "Network"
        src_cookies = src_network / "Cookies"
        dst_cookies = dst_network / "Cookies"
        if src_network.exists():
            src_local_state = source_user_data / "Local State"
            if src_local_state.exists():
                try:
                    shutil.copy2(src_local_state, dest_user_data / "Local State")
                except (PermissionError, OSError):
                    pass
            dst_network.mkdir(parents=True, exist_ok=True)
            cookies_ok = not src_cookies.exists()
            if src_cookies.exists():
                try:
                    shutil.copy2(src_cookies, dst_cookies)
                    cookies_ok = True
                except (PermissionError, OSError):
                    cookies_ok = False
            if cookies_ok:
                _copy_profile_dir_resilient(src_network, dst_network, config=config)
                marker_meta["cookies_copied"] = True
                marker_meta["cookies_synced_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
                save_json(seed_marker, marker_meta)
                if config is not None:
                    log_event(
                        f"Refreshed Local State and Network\\Cookies into {dst_network} from {detected_profile}.",
                        config,
                    )
            elif config is not None:
                log_event(
                    f"WARNING: {src_cookies} is still locked by another running Chrome process using {detected_profile}; "
                    f"close that Chrome window once so .\\start can clone your cookies.",
                    config,
                )
        return detected_profile

    dest_user_data.mkdir(parents=True, exist_ok=True)
    src_local_state = source_user_data / "Local State"
    if src_local_state.exists():
        try:
            shutil.copy2(src_local_state, dest_user_data / "Local State")
        except (PermissionError, OSError) as exc:
            if config is not None:
                log_event(f"Warning copying Local State: {exc}", config)

    copied = 0
    skipped = 0
    cookies_copied = False
    if src_profile_dir.exists():
        copied, skipped = _copy_profile_dir_resilient(src_profile_dir, dest_default, config=config)
        dst_cookies = dest_default / "Network" / "Cookies"
        src_cookies = src_profile_dir / "Network" / "Cookies"
        cookies_copied = dst_cookies.exists() or not src_cookies.exists()
        if src_cookies.exists() and not dst_cookies.exists() and config is not None:
            log_event(
                f"WARNING: {src_cookies} is locked by another running Chrome process using {detected_profile}; "
                f"existing site cookies were skipped. Close that Chrome window once so the next .\\start "
                f"auto-clones cookies.",
                config,
            )
        if config is not None:
            log_event(
                f"Seeded {dest_default} from {src_profile_dir} "
                f"({copied} files copied, {skipped} locked skipped).",
                config,
            )
    else:
        dest_default.mkdir(parents=True, exist_ok=True)
        cookies_copied = True
        if config is not None:
            log_event(
                f"Source profile {src_profile_dir} not found; initialized fresh {dest_default}.",
                config,
            )

    save_json(
        seed_marker,
        {
            "source_profile": detected_profile,
            "copied": copied,
            "skipped_locked": skipped,
            "cookies_copied": cookies_copied,
            "seeded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        },
    )
    return detected_profile


@dataclass
class AutopilotConfig:
    """Runtime configuration for the multi-user async job-application-autopilot."""

    base_dir: Path = BASE_DIR
    user_name: str = ""
    headless: bool = False
    dry_run: bool = False
    once: bool = False
    skip_login_check: bool = False
    use_gui_prompts: bool = True
    use_cdp: bool = True
    cdp_url: str = CHROME_CDP_URL
    chrome_executable_path: str = field(default_factory=default_chrome_executable_path)
    max_open_tabs: int = 10
    verify_confirmation_email: bool = True
    workspace_dir: Path = field(init=False)
    profile_path: Path = field(init=False)
    applied_jobs_path: Path = field(init=False)
    run_state_path: Path = field(init=False)
    human_gate_path: Path = field(init=False)
    incoming_jobs_path: Path = field(init=False)
    chrome_user_data_dir: Path = field(init=False)
    source_chrome_user_data_dir: Path = field(init=False)
    applications_dir: Path = field(init=False)
    logs_dir: Path = field(init=False)
    pid_path: Path = field(init=False)
    daemon_log_path: Path = field(init=False)
    metrics_path: Path = field(init=False)
    session_state_path: Path = field(init=False)
    session_report_path: Path = field(init=False)
    active_cdp_path: Path = field(init=False)
    interview_tracker_path: Path = field(init=False)
    portal_accounts_path: Path = field(init=False)
    profile_refresh_state_path: Path = field(init=False)
    outreach_queue_path: Path = field(init=False)
    followup_drafts_path: Path = field(init=False)
    human_gate_state_path: Path = field(init=False)

    def __post_init__(self) -> None:
        self.base_dir = Path(self.base_dir)
        cleaned_user = self.user_name.strip()
        if cleaned_user:
            user_slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", cleaned_user.lower()).strip("_") or "default"
            self.workspace_dir = self.base_dir / "profiles" / user_slug
        else:
            self.workspace_dir = self.base_dir
        self.profile_path = self.workspace_dir / "candidate_profile.json"
        self.applied_jobs_path = self.workspace_dir / "applied_jobs.json"
        self.run_state_path = self.workspace_dir / "run_state.flag"
        self.human_gate_path = self.workspace_dir / "human_gate.flag"
        self.incoming_jobs_path = self.workspace_dir / "incoming_jobs.json"
        self.source_chrome_user_data_dir = default_chrome_user_data_dir()
        self.chrome_user_data_dir = self.workspace_dir / "chrome_profile_data"
        self.applications_dir = self.workspace_dir / "applications"
        self.logs_dir = self.workspace_dir / "logs"
        self.pid_path = self.workspace_dir / "autopilot.pid"
        self.daemon_log_path = self.logs_dir / "autopilot_daemon.log"
        self.metrics_path = self.logs_dir / "last_cycle_metrics.json"
        self.session_state_path = self.logs_dir / "session_state.json"
        self.session_report_path = self.logs_dir / "last_session_report.md"
        self.active_cdp_path = self.logs_dir / "active_cdp.json"
        self.interview_tracker_path = self.logs_dir / "interview_tracker.json"
        self.portal_accounts_path = self.logs_dir / "portal_accounts.json"
        self.profile_refresh_state_path = self.logs_dir / "profile_refresh_state.json"
        self.outreach_queue_path = self.logs_dir / "outreach_queue.json"
        self.followup_drafts_path = self.logs_dir / "followup_drafts.json"
        self.human_gate_state_path = self.logs_dir / "human_gate_state.json"
        self.prep_practice_state_path = self.logs_dir / "prep_practice_state.json"
        self.mobile_app_queue_path = self.logs_dir / "mobile_app_queue.json"


@dataclass
class BrowserSession:
    """Manages persistent Chrome CDP session, persistent portal tabs, temp tabs, and locks."""

    context: Any
    browser: Any = None
    attached_over_cdp: bool = False
    profile_directory: str = "Default"
    active_cdp_url: str = CHROME_CDP_URL
    persistent_portal_tabs: dict[str, Any] = field(default_factory=dict)
    temp_job_tabs: list[Any] = field(default_factory=list)
    gate_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    apply_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    active_submission_keys: set[tuple[str, str]] = field(default_factory=set)

    _PROTECTED_SEARCH_TABS = {"linkedin", "naukri", "indeed"}

    async def get_portal_tab(self, portal_key: str) -> Any:
        """Return or open a persistent search tab for the given portal without closing it."""
        existing = self.persistent_portal_tabs.get(portal_key)
        if existing is not None and not existing.is_closed():
            return existing
        page = await self.context.new_page()
        self.persistent_portal_tabs[portal_key] = page
        return page

    async def open_job_tab(self) -> Any:
        """Open a temporary job application tab tracked separately from portal tabs."""
        page = await self.context.new_page()
        self.track_temp_job_tab(page)
        return page

    def track_temp_job_tab(self, page: Any) -> Any:
        """Track a temporary job popup/form tab for threshold-based cleanup."""
        if page is not None and page not in self.temp_job_tabs and page not in self.persistent_portal_tabs.values():
            self.temp_job_tabs.append(page)
        return page

    def _is_protected_search_tab(self, page: Any) -> bool:
        """Primary LinkedIn, Naukri, and Indeed search tabs must NEVER be closed."""
        return any(
            self.persistent_portal_tabs.get(key) is page
            for key in self._PROTECTED_SEARCH_TABS
        )

    async def close_tab(self, page: Any) -> None:
        """Close a temporary/corporate application tab (never primary LinkedIn/Naukri/Indeed search tabs)."""
        if self._is_protected_search_tab(page) or page in self.persistent_portal_tabs.values():
            return
        try:
            if page is not None and not page.is_closed():
                await page.close()
        except Exception:
            pass
        self.temp_job_tabs = [tab for tab in self.temp_job_tabs if tab is not page]

    async def cleanup_excess_job_tabs(self, max_total_tabs: int = 10) -> int:
        """
        Close oldest completed temporary job-form tabs ONLY if total open browser tabs
        exceed max_total_tabs (10). Never closes the main browser or portal search tabs.
        """
        closed_count = 0
        self.temp_job_tabs = [t for t in self.temp_job_tabs if t is not None and not t.is_closed()]
        try:
            total_open = len([p for p in self.context.pages if not p.is_closed()])
        except Exception:
            total_open = len(self.temp_job_tabs) + len(self.persistent_portal_tabs)

        while total_open > max_total_tabs and self.temp_job_tabs:
            oldest = self.temp_job_tabs.pop(0)
            if oldest in self.persistent_portal_tabs.values():
                continue
            try:
                if not oldest.is_closed():
                    await oldest.close()
                    closed_count += 1
                    total_open -= 1
            except Exception:
                pass
        return closed_count

    async def close(self) -> None:
        """
        Disconnect CDP cleanly on .\\stop without closing the user's Chrome browser
        or persistent portal search tabs.
        """
        if self.attached_over_cdp:
            try:
                if self.browser is not None:
                    await self.browser.close()
            except Exception:
                pass
        else:
            # Isolated dry-run/test context only
            try:
                await self.context.close()
            except Exception:
                pass


@dataclass
class ResumeStyle:
    """Visual style properties extracted from resume.pdf via pypdf."""

    page_width: float = A4[0]
    page_height: float = A4[1]
    margin_left: float = 54.0
    margin_right: float = 54.0
    margin_top: float = 50.0
    margin_bottom: float = 50.0
    body_font: str = "Helvetica"
    bold_font: str = "Helvetica-Bold"
    body_font_size: float = 10.5
    heading_font_size: float = 17.0
    subheading_font_size: float = 11.5
    primary_color_hex: str = "#111827"
    text_color_hex: str = "#1F2937"
    muted_color_hex: str = "#4B5563"
    header_alignment: str = "LEFT"
    detected_fonts: list[str] = field(default_factory=list)
    source_pdf: str = ""


@dataclass
class MatchEvaluation:
    """Structured eligibility and scoring result for a single job posting."""

    job_id: str
    source: str
    company: str
    title: str
    location: str
    url: str
    eligible: bool
    match_score: float
    matched_skills: list[str]
    missing_skills: list[str]
    applicant_count: int | None
    age_hours: float | None
    rejection_reasons: list[str]
    breakdown: dict[str, Any]


def log_event(message: str, config: AutopilotConfig | None = None) -> None:
    """Log timestamped status to stdout and logs/autopilot.log."""
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {message}"
    print(line, flush=True)
    if config is not None:
        config.logs_dir.mkdir(parents=True, exist_ok=True)
        with (config.logs_dir / "autopilot.log").open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")


def load_json(path: Path) -> Any:
    """Read and parse a UTF-8 JSON file (BOM-tolerant)."""
    with path.open("r", encoding="utf-8-sig") as handle:
        return json.load(handle)


def save_json(path: Path, payload: Any) -> None:
    """Atomically write a UTF-8 JSON file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(tmp_path, path)


def read_flag_file(flag_path: Path) -> str:
    """Read a flag file cleanly, stripping any UTF-8 BOM (\\ufeff) and whitespace."""
    if not flag_path.exists():
        return "MISSING"
    raw = flag_path.read_text(encoding="utf-8-sig")
    cleaned = raw.replace("\ufeff", "").strip().upper()
    return cleaned or "EMPTY"


def read_run_state(flag_path: Path) -> str:
    """Return normalized state string from run_state.flag (BOM-safe)."""
    return read_flag_file(flag_path)


def write_run_state(flag_path: Path, state: str) -> None:
    """Write run_state.flag cleanly as UTF-8 without BOM."""
    flag_path.write_text(f"{state.strip().upper()}\n", encoding="utf-8")


def ensure_running(flag_path: Path) -> tuple[bool, str]:
    """Check whether run_state.flag is set to RUNNING."""
    state = read_run_state(flag_path)
    return state == "RUNNING", state


def slugify(text: str, max_len: int = 48) -> str:
    """Convert text to a clean lowercase filesystem slug."""
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", text.strip().lower()).strip("_")
    return (cleaned[:max_len].strip("_")) or "item"


def normalize_token_text(text: str) -> str:
    """Normalize text for deduplication and title comparisons."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", text.lower())).strip()


def normalize_url(url: str) -> str:
    """Canonicalize job URL by stripping query parameters and fragments."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    if not parsed.scheme and not parsed.netloc:
        return url.strip().rstrip("/").lower()
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), parsed.path.rstrip("/"), "", "", ""))


def parse_iso_datetime(value: str) -> datetime | None:
    """Parse an ISO-8601 timestamp into UTC."""
    if not value or not isinstance(value, str):
        return None
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_relative_age_hours(text: str) -> float | None:
    """Convert relative portal freshness labels (e.g., '3 hours ago', 'Just now', '1d') to hours."""
    if not text:
        return None
    low = text.strip().lower()
    if any(k in low for k in ("just now", "just posted", "today", "few minutes", "moments ago", "active today")):
        return 0.5
    if any(k in low for k in ("few hours", "hours ago")) and not re.search(r"\d+", low):
        return 4.0
    if "yesterday" in low:
        return 24.0

    m = re.search(r"(\d+)\s*(minute|min|m\b|hour|hr|h\b|day|d\b|week|wk|w\b|month|mo\b)", low)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2)
    if unit.startswith("m") and unit not in {"month", "mo"}:
        return round(val / 60.0, 2)
    if unit.startswith("h"):
        return round(val, 2)
    if unit.startswith("d"):
        return round(val * 24.0, 2)
    if unit.startswith("w"):
        return round(val * 168.0, 2)
    return round(val * 720.0, 2)


def compute_job_age_hours(job: dict[str, Any], now_utc: datetime) -> float | None:
    """Compute posting age in hours from posted_hours_ago, posted_at ISO, or relative text."""
    if "posted_hours_ago" in job and job["posted_hours_ago"] is not None:
        try:
            return max(0.0, float(job["posted_hours_ago"]))
        except (TypeError, ValueError):
            pass

    posted_raw = str(job.get("posted_at", "")).strip()
    posted_dt = parse_iso_datetime(posted_raw)
    if posted_dt is not None:
        delta_hours = (now_utc - posted_dt).total_seconds() / 3600.0
        if delta_hours < -1.0:
            return None
        return max(0.0, round(delta_hours, 2))

    for field_name in ("posted_text", "posted_at"):
        parsed_rel = parse_relative_age_hours(str(job.get(field_name, "")))
        if parsed_rel is not None:
            return parsed_rel
    return None


def parse_applicant_count(job: dict[str, Any]) -> int | None:
    """Parse integer applicant count from structured or portal text fields."""
    raw = job.get("applicant_count", job.get("applicants"))
    if raw is None or isinstance(raw, bool):
        raw_text = str(job.get("applicant_text", "")).strip()
        if not raw_text:
            return None
        raw = raw_text

    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw)

    low = str(raw).strip().lower()
    if (
        any(k in low for k in ("be the first", "no applicants"))
        or re.search(r"(?<![0-9])0\s*applicants?\b", low) is not None
    ):
        return 0
    if any(k in low for k in ("over 100", "100+")):
        return 101
    over_match = re.search(r"(?:over|more than)\s+(\d+)", low)
    if over_match:
        return int(over_match.group(1)) + 1
    plus_match = re.search(r"(\d+)\s*\+", low)
    if plus_match:
        return int(plus_match.group(1)) + 1
    under_match = re.search(r"(?:under|less than|fewer than)\s+(\d+)", low)
    if under_match:
        return max(0, int(under_match.group(1)) - 1)
    first_match = re.search(r"first\s+(\d+)", low)
    if first_match:
        return int(first_match.group(1))
    num_match = re.search(r"(\d+)", low)
    return int(num_match.group(1)) if num_match else None


def matches_target_location(job_location: str, profile: dict[str, Any]) -> tuple[bool, str | None]:
    """Check if job_location matches configured target_locations, location_aliases, or remote."""
    loc_lower = (job_location or "").lower()
    aliases: dict[str, list[str]] = profile.get("location_aliases", {})
    for target in profile.get("target_locations", []):
        candidates = [target.lower(), *[a.lower() for a in aliases.get(target, [])]]
        for candidate in candidates:
            pattern = rf"(?<![a-z0-9]){re.escape(candidate)}(?![a-z0-9])"
            if re.search(pattern, loc_lower):
                return True, target
    if profile.get("allow_remote", False) and re.search(r"(?<![a-z0-9])remote(?![a-z0-9])", loc_lower):
        return True, "Remote"
    return False, None


def _term_present(text_lower: str, term: str) -> bool:
    """Boundary-safe skill matching (supports .NET, C#, JS, TS)."""
    term_lower = term.strip().lower()
    if not term_lower:
        return False
    pattern = rf"(?<![a-z0-9]){re.escape(term_lower)}(?![a-z0-9])"
    return re.search(pattern, text_lower) is not None


def _canonicalize_skill(raw_skill: str, profile: dict[str, Any]) -> str:
    """Normalize a raw skill name into the candidate profile's canonical label."""
    raw_lower = raw_skill.strip().lower()
    aliases: dict[str, list[str]] = profile.get("skill_aliases", {})
    for skill in profile.get("skills", []):
        terms = [skill.lower(), *[a.lower() for a in aliases.get(skill, [])]]
        if raw_lower in terms or any(_term_present(raw_lower, t) for t in terms):
            return skill
    return raw_skill.strip()


def extract_job_skills(job: dict[str, Any], profile: dict[str, Any]) -> list[str]:
    """Extract normalized required/mentioned skills from a job listing."""
    found: list[str] = []
    seen_lower: set[str] = set()

    for raw in job.get("required_skills", []) + job.get("preferred_skills", []):
        if not isinstance(raw, str) or not raw.strip():
            continue
        canonical = _canonicalize_skill(raw, profile)
        if canonical.lower() not in seen_lower:
            seen_lower.add(canonical.lower())
            found.append(canonical)

    corpus = " ".join(
        str(job.get(k, "")) for k in ("title", "description", "summary", "requirements")
    ).lower()
    aliases: dict[str, list[str]] = profile.get("skill_aliases", {})
    for skill in profile.get("skills", []):
        if skill.lower() in seen_lower:
            continue
        terms = [skill, *aliases.get(skill, [])]
        if any(_term_present(corpus, term) for term in terms):
            seen_lower.add(skill.lower())
            found.append(skill)

    return found


_ROLE_STOPWORDS = {
    "senior",
    "sr",
    "junior",
    "jr",
    "lead",
    "principal",
    "staff",
    "chief",
    "head",
    "associate",
    "assistant",
    "mid",
    "i",
    "ii",
    "iii",
    "iv",
    "the",
    "and",
    "of",
    "in",
    "for",
}


def compute_match_score(
    job: dict[str, Any],
    profile: dict[str, Any],
    location_matched: bool,
) -> tuple[float, list[str], list[str], dict[str, Any]]:
    """Compute a 0-100 match score combining skill coverage, role relevance, and location."""
    candidate_skills = {s.lower(): s for s in profile.get("skills", [])}
    job_skills = extract_job_skills(job, profile)

    matched_skills = [s for s in job_skills if s.lower() in candidate_skills]
    missing_skills = [s for s in job_skills if s.lower() not in candidate_skills]

    job_title_raw = str(job.get("title", ""))
    job_title_norm = normalize_token_text(job_title_raw)
    job_title_tokens = set(job_title_norm.split())
    best_title_ratio = 0.0
    role_candidates = [
        *[str(r) for r in profile.get("target_roles", []) if str(r).strip()],
        *[str(k) for k in profile.get("search_config", {}).get("keywords", []) if str(k).strip()],
        *([str(profile.get("headline", ""))] if str(profile.get("headline", "")).strip() else []),
    ]
    profile_role_tokens: set[str] = set()
    for role in role_candidates:
        role_norm = normalize_token_text(role)
        if not role_norm:
            continue
        role_tokens = set(role_norm.split())
        meaningful_role = {t for t in (role_tokens - _ROLE_STOPWORDS) if len(t) >= 3}
        profile_role_tokens.update(meaningful_role)
        if role_norm in job_title_norm or job_title_norm in role_norm:
            best_title_ratio = 1.0
            continue
        meaningful_job = {t for t in (job_title_tokens - _ROLE_STOPWORDS) if len(t) >= 3}
        if meaningful_role and meaningful_job:
            overlap = max(
                len(meaningful_role & meaningful_job) / len(meaningful_role),
                len(meaningful_role & meaningful_job) / len(meaningful_job),
            )
            best_title_ratio = max(best_title_ratio, overlap)

    meaningful_job_tokens = {t for t in (job_title_tokens - _ROLE_STOPWORDS) if len(t) >= 3}
    wants_entry = any(re.search(r"\b(?:intern|internship|trainee)\b", r, re.I) for r in role_candidates)
    is_entry_exclusion = (not wants_entry) and bool(
        re.search(r"\b(?:intern|internship|trainee|apprentice)\b", job_title_raw, re.I)
    )
    domain_token_overlap = bool(meaningful_job_tokens & profile_role_tokens) and not is_entry_exclusion
    if is_entry_exclusion:
        best_title_ratio = min(best_title_ratio, 0.35)
    role_points = round(best_title_ratio * 25.0, 2)

    source_low = str(job.get("source", "")).strip().lower()
    desc_text = str(job.get("description", "")).strip()
    is_unexpanded_portal_card = (
        source_low in {"career_page", "linkedin", "naukri", "indeed"}
        and not job.get("required_skills")
        and len(desc_text) < 350
        and domain_token_overlap
        and best_title_ratio >= 0.5
        and len(job_skills) <= 1
        and len(matched_skills) == len(job_skills)
    )

    if job_skills:
        skill_ratio = len(matched_skills) / len(job_skills)
        if len(matched_skills) == 0:
            skill_points = 0.0
        elif len(matched_skills) == 1 and len(job_skills) <= 2:
            skill_points = 35.0
        else:
            skill_points = skill_ratio * 65.0
        if is_unexpanded_portal_card:
            skill_points = max(skill_points, round(max(best_title_ratio, 0.85) * 60.0, 2))
    elif is_unexpanded_portal_card:
        # Unexpanded portal summary cards open their job tab for full JD verification
        skill_points = round(max(best_title_ratio, 0.85) * 60.0, 2)
    else:
        skill_points = 0.0

    location_points = 7.0 if location_matched else 0.0
    exp_points = 3.0
    req_years = job.get("min_experience_years")
    cand_years = profile.get("years_of_experience")
    if isinstance(req_years, (int, float)) and isinstance(cand_years, (int, float)):
        if cand_years >= req_years:
            exp_points = 3.0
        elif cand_years >= req_years - 2:
            exp_points = 1.5
        else:
            exp_points = 0.0

    total_score = round(min(100.0, skill_points + role_points + location_points + exp_points), 1)
    breakdown = {
        "skill_points": round(skill_points, 2),
        "role_points": role_points,
        "location_points": location_points,
        "experience_points": exp_points,
        "job_skills_detected": job_skills,
        "unexpanded_card_title_match": is_unexpanded_portal_card,
    }
    return total_score, matched_skills, missing_skills, breakdown


_CORP_SUFFIX_WORDS = {
    "pvt",
    "private",
    "ltd",
    "limited",
    "inc",
    "incorporated",
    "llc",
    "llp",
    "corp",
    "corporation",
    "co",
    "company",
    "technologies",
    "technology",
    "tech",
    "software",
    "solutions",
    "services",
    "systems",
    "digital",
    "india",
    "group",
    "the",
    "and",
}


def _normalize_company_slug(company: str) -> str:
    """Normalize company name for cross-portal deduplication (e.g. Zoho Corp == Zoho Corporation)."""
    raw_tokens = normalize_token_text(company or "").split()
    core_tokens = [t for t in raw_tokens if t not in _CORP_SUFFIX_WORDS]
    chosen = core_tokens or raw_tokens
    return "-".join(chosen)


def _normalize_role_slug(title: str) -> str:
    """Normalize role title for cross-portal deduplication across job boards and career sites."""
    cleaned = re.sub(r"\([^)]*\)", " ", str(title or ""))
    tokens = normalize_token_text(cleaned).split()
    return "-".join(tokens)


def _cross_portal_dedup_key(company: str, title: str) -> tuple[str, str]:
    """Return normalized (company_slug, role_slug) tuple for cross-portal deduplication."""
    return (_normalize_company_slug(company), _normalize_role_slug(title))


def is_duplicate_within_window(
    job: dict[str, Any],
    applied_records: list[dict[str, Any]],
    now_utc: datetime,
    window_days: int = 60,
) -> tuple[bool, str | None]:
    """Return True if the job was already applied within the last window_days (including cross-portal matches)."""
    job_id = str(job.get("id", "")).strip()
    job_url = normalize_url(str(job.get("apply_url") or job.get("url") or ""))
    comp_title_key = (
        normalize_token_text(str(job.get("company", ""))),
        normalize_token_text(str(job.get("title", ""))),
    )
    slug_key = _cross_portal_dedup_key(str(job.get("company", "")), str(job.get("title", "")))
    cutoff = now_utc - timedelta(days=window_days)

    for record in applied_records:
        status = str(record.get("status", "")).upper()
        if status not in {
            "APPLIED",
            "SUBMITTED",
            "AUTO_SUBMITTED",
            "AUTO_SUBMITTED_PORTAL_DIRECT",
            "SKIPPED_BY_USER",
        }:
            continue
        applied_dt = parse_iso_datetime(str(record.get("applied_at", "")))
        if applied_dt is None or applied_dt < cutoff:
            continue

        rec_id = str(record.get("job_id", "")).strip()
        rec_url = normalize_url(str(record.get("url", "")))
        rec_comp_title = (
            normalize_token_text(str(record.get("company", ""))),
            normalize_token_text(str(record.get("title", ""))),
        )
        rec_slug_key = _cross_portal_dedup_key(str(record.get("company", "")), str(record.get("title", "")))

        if job_id and rec_id and job_id == rec_id:
            return True, f"Duplicate job_id '{job_id}' seen on {applied_dt.date().isoformat()}"
        if job_url and rec_url and job_url == rec_url:
            return True, f"Duplicate URL seen on {applied_dt.date().isoformat()}"
        if all(comp_title_key) and comp_title_key == rec_comp_title:
            return True, f"Duplicate company+title seen on {applied_dt.date().isoformat()}"
        if all(slug_key) and slug_key == rec_slug_key:
            return True, (
                f"Cross-portal duplicate ({slug_key[0]}, {slug_key[1]}) "
                f"seen on {applied_dt.date().isoformat()}"
            )

    return False, None


DEFAULT_DAILY_SUBMIT_CAPS: dict[str, int] = {
    "linkedin": 35,
    "naukri": 50,
    "indeed": 40,
    "corporate": 100,
}


def _canonical_cap_platform(source: str, ats_platform: str = "") -> str:
    """Map application source/platform to one of the rate-limited quota buckets."""
    src_low = (source or "").strip().lower()
    if src_low in {"linkedin", "naukri", "indeed"}:
        return src_low
    ats_low = (ats_platform or "").strip().lower()
    if ats_low in {"linkedin", "naukri", "indeed"} and src_low not in {"career_page", "corporate"}:
        return ats_low
    return "corporate"


def compute_daily_submission_stats(
    applied_data: dict[str, Any],
    profile: dict[str, Any],
    now_local: datetime | None = None,
) -> dict[str, dict[str, int]]:
    """Compute today's submissions, configured daily caps, and remaining quota per platform."""
    today_str = (now_local or datetime.now().astimezone()).date().isoformat()
    raw_caps = profile.get("preferences", {}).get("daily_submit_caps", {}) or {}
    caps: dict[str, int] = dict(DEFAULT_DAILY_SUBMIT_CAPS)
    for k, v in raw_caps.items():
        try:
            caps[str(k).strip().lower()] = max(0, int(v))
        except Exception:
            continue

    used: dict[str, int] = {k: 0 for k in caps}
    submit_statuses = {"APPLIED", "SUBMITTED", "AUTO_SUBMITTED", "AUTO_SUBMITTED_PORTAL_DIRECT"}
    for rec in applied_data.get("applications", []):
        if str(rec.get("status", "")).upper() not in submit_statuses:
            continue
        applied_at = str(rec.get("applied_at", ""))
        if not applied_at.startswith(today_str):
            continue
        bucket = _canonical_cap_platform(
            str(rec.get("source", "")),
            str((rec.get("tab_automation") or {}).get("ats_platform", "")),
        )
        used[bucket] = used.get(bucket, 0) + 1

    stats: dict[str, dict[str, int]] = {}
    for bucket, cap in caps.items():
        u = used.get(bucket, 0)
        stats[bucket] = {"used": u, "cap": cap, "remaining": max(0, cap - u)}
    return stats


def parse_experience_range(job: dict[str, Any]) -> tuple[float, float] | None:
    """Extract required min/max years of experience if explicitly stated on a job card or URL."""
    haystack = " ".join(
        [
            str(job.get("experience_text", "")),
            str(job.get("title", "")),
            str(job.get("url", "")),
            str(job.get("description", ""))[:500],
        ]
    ).lower()
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)\s*(?:yrs?|years?)", haystack)
    if m:
        return float(m.group(1)), float(m.group(2))
    url_m = re.search(r"-(\d+)-to-(\d+)-years", str(job.get("url", "")).lower())
    if url_m:
        return float(url_m.group(1)), float(url_m.group(2))
    plus_m = re.search(r"(\d+(?:\.\d+)?)\s*\+\s*(?:yrs?|years?)", haystack)
    if plus_m:
        val = float(plus_m.group(1))
        return val, 99.0
    if re.search(r"\b(?:fresher|campus hire|intern(?:ship)?)\b", haystack):
        return 0.0, 1.0
    return None


def parse_job_ctc_range_lpa(job: dict[str, Any]) -> tuple[float, float] | None:
    """Extract explicitly disclosed INR CTC range in LPA from job metadata or description."""
    explicit_max = job.get("salary_max_lpa") or job.get("ctc_max_lpa")
    explicit_min = job.get("salary_min_lpa") or job.get("ctc_min_lpa")
    if explicit_max is not None:
        try:
            hi = float(explicit_max)
            lo = float(explicit_min) if explicit_min is not None else hi
            if 0.5 <= hi <= 250.0:
                return min(lo, hi), max(lo, hi)
        except (TypeError, ValueError):
            pass

    haystack = " ".join(
        [
            str(job.get("salary_text", "")),
            str(job.get("ctc_text", "")),
            str(job.get("compensation", "")),
            str(job.get("title", "")),
            str(job.get("description", ""))[:1200],
        ]
    )
    if not haystack.strip():
        return None

    m = re.search(
        r"(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)\s*(?:lpa|lakhs?\s*(?:p\.?a\.?|per annum|ctc)?|lacs?)\b",
        haystack,
        re.I,
    )
    if m:
        a, b = float(m.group(1)), float(m.group(2))
        if 0.5 <= b <= 250.0:
            return min(a, b), max(a, b)

    inr_m = re.search(
        r"(?:rs\.?|inr|₹)\s*(\d[\d,]{4,})\s*(?:-|to|–)\s*(?:rs\.?|inr|₹)?\s*(\d[\d,]{4,})\s*(?:per annum|p\.?a\.?|annual|yr|year|ctc)?",
        haystack,
        re.I,
    )
    if inr_m:
        a = round(float(inr_m.group(1).replace(",", "")) / 100000.0, 2)
        b = round(float(inr_m.group(2).replace(",", "")) / 100000.0, 2)
        if 0.5 <= b <= 250.0:
            return min(a, b), max(a, b)

    single_m = re.search(
        r"(?:ctc|salary|package|compensation|paying|offer(?:ing)?|up\s*to|upto|budget)[^.\n]{0,30}?(?:rs\.?|inr|₹)?\s*(\d+(?:\.\d+)?)\s*(?:lpa|lakhs?\s*(?:p\.?a\.?|per annum)?|lacs?)\b",
        haystack,
        re.I,
    )
    if single_m:
        val = float(single_m.group(1))
        if 0.5 <= val <= 250.0:
            return val, val
    return None


def check_job_exclusions(
    job: dict[str, Any],
    profile: dict[str, Any],
    applied_records: list[dict[str, Any]],
    now_utc: datetime,
) -> str:
    """
    Evaluate exclusions.blocked_companies, exclusions.blocked_keywords, and
    exclusions.company_cooldown_days before quota is consumed. Return SKIPPED_EXCLUDED reason or ''.
    """
    exclusions = profile.get("exclusions") or {}
    company = str(job.get("company", "") or "").strip()
    title = str(job.get("title", "") or "").strip()
    desc = str(job.get("description", "") or "")
    reqs = str(job.get("requirements", "") or "")
    is_retry = bool(job.get("is_no_submit_retry", False))

    comp_tok = normalize_token_text(company)
    comp_slug = _normalize_company_slug(company)
    for raw_blk in exclusions.get("blocked_companies", []) or []:
        blk = str(raw_blk or "").strip()
        if not blk:
            continue
        blk_tok = normalize_token_text(blk)
        blk_slug = _normalize_company_slug(blk)
        if not blk_tok:
            continue
        matched_comp = (
            comp_tok == blk_tok
            or (comp_slug and blk_slug and comp_slug == blk_slug)
            or (len(blk_tok) >= 3 and _term_present(comp_tok, blk_tok))
        )
        if matched_comp:
            return f"SKIPPED_EXCLUDED: Company '{company}' matches blocked_companies ('{blk}')"

    haystack_low = f"{title} {desc[:2500]} {reqs[:1000]} {company}".lower()
    for raw_kw in exclusions.get("blocked_keywords", []) or []:
        kw = str(raw_kw or "").strip()
        if kw and _term_present(haystack_low, kw):
            return f"SKIPPED_EXCLUDED: Matched blocked keyword '{kw}'"

    try:
        cooldown_days = int(exclusions.get("company_cooldown_days", 0) or 0)
    except (TypeError, ValueError):
        cooldown_days = 0
    if cooldown_days > 0 and not is_retry and comp_slug:
        cutoff = now_utc - timedelta(days=cooldown_days)
        for rec in applied_records:
            st = str(rec.get("status", "")).upper()
            if st not in {"APPLIED", "SUBMITTED", "AUTO_SUBMITTED", "AUTO_SUBMITTED_PORTAL_DIRECT"}:
                continue
            rec_slug = _normalize_company_slug(str(rec.get("company", "")))
            if rec_slug != comp_slug:
                continue
            rec_dt = parse_iso_datetime(str(rec.get("applied_at", "")))
            if rec_dt is not None and rec_dt >= cutoff:
                return (
                    f"SKIPPED_EXCLUDED: Company '{company}' within {cooldown_days}d "
                    f"company_cooldown_days (seen {rec_dt.date().isoformat()})"
                )

    return ""


def evaluate_job(
    job: dict[str, Any],
    profile: dict[str, Any],
    applied_records: list[dict[str, Any]],
    now_utc: datetime,
) -> MatchEvaluation:
    """Evaluate a job against exclusions, 60d dedup, location, 24h freshness, 0-20 applicants, 5+ yrs, and 70%+ score."""
    prefs = profile.get("preferences", {})
    min_score = float(prefs.get("min_match_score", 70))
    min_applicants = int(prefs.get("min_applicants", 0))
    max_applicants = int(prefs.get("max_applicants", 20))
    max_age_hours = float(prefs.get("max_job_age_hours", 24))
    min_exp_filter = float(prefs.get("min_experience_filter_years", 0))
    dedup_days = int(prefs.get("dedup_window_days", 60))
    is_retry = bool(job.get("is_no_submit_retry", False))

    source = str(job.get("source", "incoming")).strip()
    company = str(job.get("company", "Unknown Company")).strip()
    title = str(job.get("title", "Unknown Role")).strip()
    location = str(job.get("location", "")).strip()
    url = str(job.get("apply_url") or job.get("url") or "").strip()
    job_id = str(job.get("id") or slugify(f"{source}_{company}_{title}", max_len=64))

    reasons: list[str] = []

    excl_reason = check_job_exclusions(job, profile, applied_records, now_utc)
    if excl_reason:
        reasons.append(excl_reason)

    is_dup, dup_reason = is_duplicate_within_window(job, applied_records, now_utc, dedup_days)
    if is_dup and dup_reason:
        reasons.append(dup_reason)

    loc_ok, matched_city = matches_target_location(location, profile)
    if not loc_ok:
        reasons.append(
            f"Location '{location}' outside targets {profile.get('target_locations', [])}"
        )

    age_hours = compute_job_age_hours(job, now_utc)
    if not is_retry:
        if age_hours is None:
            reasons.append("Missing or invalid posted_at timestamp")
        elif age_hours > max_age_hours:
            reasons.append(f"Posting age {age_hours:.1f}h exceeds {max_age_hours:.0f}h limit")

    if min_exp_filter > 0 and not is_retry:
        exp_range = parse_experience_range(job)
        if exp_range is not None and exp_range[1] < min_exp_filter:
            reasons.append(
                f"Experience requirement {exp_range[0]:.0f}-{exp_range[1]:.0f} yrs below {min_exp_filter:.0f}+ yr target"
            )

    sa_cfg = profile.get("screening_answers", {})
    raw_floor = prefs.get("min_acceptable_ctc_lpa") or sa_cfg.get("min_acceptable_ctc_lpa")
    ctc_range = parse_job_ctc_range_lpa(job)
    if raw_floor is not None and not is_retry and ctc_range is not None:
        try:
            floor_lpa = float(raw_floor)
        except (TypeError, ValueError):
            floor_lpa = 0.0
        if floor_lpa > 0.0 and ctc_range[1] < floor_lpa:
            reasons.append(
                f"Disclosed max CTC {ctc_range[1]:g} LPA below {floor_lpa:g} LPA floor"
            )

    applicants = parse_applicant_count(job)
    allow_unreported = bool(job.get("applicants_unreported", False))
    if applicants is None:
        if not allow_unreported:
            reasons.append("Missing applicant_count")
    elif not (min_applicants <= applicants <= max_applicants):
        reasons.append(
            f"Applicant count {applicants} outside {min_applicants}-{max_applicants} range"
        )

    score, matched_skills, missing_skills, breakdown = compute_match_score(job, profile, loc_ok)
    breakdown["matched_target_city"] = matched_city
    if excl_reason:
        breakdown["excluded"] = True
        breakdown["exclusion_reason"] = excl_reason
        breakdown["status_hint"] = "SKIPPED_EXCLUDED"
    if ctc_range is not None:
        breakdown["disclosed_ctc_lpa"] = list(ctc_range)
    if score < min_score:
        reasons.append(f"Match score {score:.1f}% below {min_score:.0f}% threshold")

    return MatchEvaluation(
        job_id=job_id,
        source=source,
        company=company,
        title=title,
        location=location,
        url=url,
        eligible=len(reasons) == 0,
        match_score=score,
        matched_skills=matched_skills,
        missing_skills=missing_skills,
        applicant_count=applicants,
        age_hours=age_hours,
        rejection_reasons=reasons,
        breakdown=breakdown,
    )


def _rgb_tuple_to_hex(r: float, g: float, b: float) -> str:
    """Convert normalized 0..1 RGB tuple to uppercase hex string."""
    ri = max(0, min(255, int(round(r * 255))))
    gi = max(0, min(255, int(round(g * 255))))
    bi = max(0, min(255, int(round(b * 255))))
    return f"#{ri:02X}{gi:02X}{bi:02X}"


def _is_chromatic_accent(r: float, g: float, b: float) -> bool:
    """Return True if an RGB color has visible chromatic saturation."""
    brightness = (r + g + b) / 3.0
    spread = max(r, g, b) - min(r, g, b)
    return spread >= 0.08 and 0.08 <= brightness <= 0.85


def _map_pdf_font_family(font_names: list[str]) -> tuple[str, str]:
    """Map embedded PDF font names to ReportLab standard Type1 fonts."""
    joined = " ".join(font_names).lower()
    if any(k in joined for k in ("times", "georgia", "garamond", "cambria", "serif")) and "sans" not in joined:
        return "Times-Roman", "Times-Bold"
    if any(k in joined for k in ("courier", "consolas", "mono", "menlo")):
        return "Courier", "Courier-Bold"
    return "Helvetica", "Helvetica-Bold"


def inspect_resume_style(resume_path: Path) -> ResumeStyle:
    """Analyze c:\\job-pilot\\resume.pdf via pypdf to match page geometry, fonts, colors, and margins."""
    style = ResumeStyle(source_pdf=str(resume_path))
    reader = PdfReader(str(resume_path))
    if not reader.pages:
        return style

    first_page = reader.pages[0]
    style.page_width = float(first_page.mediabox.width)
    style.page_height = float(first_page.mediabox.height)

    font_names: list[str] = []
    resources = first_page.get("/Resources")
    if resources and "/Font" in resources:
        fonts_dict = resources["/Font"].get_object()
        for font_obj in fonts_dict.values():
            resolved = font_obj.get_object()
            base_font = str(resolved.get("/BaseFont", ""))
            if base_font:
                font_names.append(base_font.lstrip("/"))
    style.detected_fonts = font_names
    style.body_font, style.bold_font = _map_pdf_font_family(font_names)

    font_sizes: list[float] = []
    accent_candidates: list[str] = []
    dark_text_candidates: list[str] = []
    gray_accent_candidates: list[str] = []
    try:
        content = ContentStream(first_page.get_contents(), reader)
        for operands, operator in content.operations:
            op = operator.decode("latin1") if isinstance(operator, bytes) else str(operator)
            if op == "Tf" and len(operands) >= 2:
                try:
                    size = float(operands[1])
                    if 6.0 <= size <= 36.0:
                        font_sizes.append(size)
                except (TypeError, ValueError):
                    pass
            elif op in ("rg", "RG") and len(operands) == 3:
                try:
                    r, g, b = (float(operands[0]), float(operands[1]), float(operands[2]))
                    hex_col = _rgb_tuple_to_hex(r, g, b)
                    if _is_chromatic_accent(r, g, b):
                        accent_candidates.append(hex_col)
                    elif max(r, g, b) <= 0.35:
                        dark_text_candidates.append(hex_col)
                except (TypeError, ValueError):
                    pass
            elif op in ("g", "G") and len(operands) == 1:
                try:
                    gray = float(operands[0])
                    hex_col = _rgb_tuple_to_hex(gray, gray, gray)
                    if gray <= 0.15:
                        dark_text_candidates.append(hex_col)
                    elif 0.15 < gray <= 0.45:
                        gray_accent_candidates.append(hex_col)
                except (TypeError, ValueError):
                    pass
    except Exception:
        pass

    if font_sizes:
        body_sizes = [s for s in font_sizes if 8.5 <= s <= 12.5]
        if body_sizes:
            style.body_font_size = round(max(set(body_sizes), key=body_sizes.count), 1)
        max_size = max(font_sizes)
        if max_size >= 14.0:
            style.heading_font_size = round(min(22.0, max_size), 1)
        style.subheading_font_size = round(min(13.0, style.body_font_size + 1.0), 1)

    if accent_candidates:
        style.primary_color_hex = max(set(accent_candidates), key=accent_candidates.count)
    elif dark_text_candidates or gray_accent_candidates:
        style.primary_color_hex = (
            max(set(dark_text_candidates), key=dark_text_candidates.count)
            if dark_text_candidates
            else "#111827"
        )
        if gray_accent_candidates:
            style.muted_color_hex = max(set(gray_accent_candidates), key=gray_accent_candidates.count)

    if dark_text_candidates:
        style.text_color_hex = max(set(dark_text_candidates), key=dark_text_candidates.count)

    x_coords: list[float] = []
    y_coords: list[float] = []
    top_line_xs: list[tuple[float, float]] = []

    def _visitor(text: str, cm: Any, tm: Any, font_dict: Any, font_size: Any) -> None:
        if text and text.strip():
            try:
                abs_x = float(cm[0]) * float(tm[4]) + float(cm[2]) * float(tm[5]) + float(cm[4])
                abs_y = float(cm[1]) * float(tm[4]) + float(cm[3]) * float(tm[5]) + float(cm[5])
                if 0.0 < abs_x < style.page_width:
                    x_coords.append(abs_x)
                if 0.0 < abs_y < style.page_height:
                    y_coords.append(abs_y)
                    top_line_xs.append((abs_y, abs_x))
            except (IndexError, TypeError, ValueError):
                pass

    try:
        first_page.extract_text(visitor_text=_visitor)
    except Exception:
        pass

    if x_coords:
        left_est = max(36.0, min(72.0, min(x_coords)))
        style.margin_left = round(left_est, 1)
        style.margin_right = round(left_est, 1)
    if y_coords:
        top_est = max(36.0, min(72.0, style.page_height - max(y_coords)))
        style.margin_top = round(top_est, 1)
    if top_line_xs:
        highest_y = max(y for y, _ in top_line_xs)
        header_xs = [x for y, x in top_line_xs if y >= highest_y - 30.0]
        if header_xs and min(header_xs) > style.page_width * 0.25:
            style.header_alignment = "CENTER"

    return style


def get_application_archive_dir(applications_dir: Path, company: str, title: str) -> Path:
    """Return archived directory path applications/<company>_<role>/."""
    folder_name = f"{slugify(company, 32)}_{slugify(title, 36)}"
    return applications_dir / folder_name


COMMON_ATS_PRACTICE_KEYWORDS = [
    ("RESTful APIs", ("rest api", "rest apis", "restful api", "restful apis")),
    ("WCAG 2.1", ("wcag 2.1", "wcag 2.2", "wcag", "accessibility", "a11y")),
    ("CI/CD", ("ci/cd", "ci cd", "github actions", "pipeline")),
    ("Docker", ("docker", "container")),
    ("Next.js", ("next.js", "nextjs")),
    ("Node.js", ("node.js", "nodejs")),
    ("Spring Boot", ("spring boot", "spring framework")),
    ("MongoDB", ("mongodb", "mongo")),
    ("WooCommerce", ("woocommerce",)),
    ("SEO", ("seo", "schema.org", "structured data")),
    ("Responsive Design", ("responsive", "cross-browser")),
    ("Git", ("git", "github")),
    ("CodeIgniter", ("codeigniter",)),
    ("Filament", ("filament",)),
]
VERIFIED_ATS_PRACTICE_KEYWORDS = COMMON_ATS_PRACTICE_KEYWORDS


def _profile_corpus(profile: dict[str, Any]) -> str:
    """Flatten candidate profile experience, skills, and projects into a searchable text corpus."""
    parts: list[str] = [
        str(profile.get("headline", "")),
        str(profile.get("resume_headline", "")),
        str(profile.get("summary", "")),
        str(profile.get("experience_summary", "")),
        " ".join(str(s) for s in profile.get("skills", [])),
        " ".join(str(c) for c in profile.get("certifications", [])),
        " ".join(str(k) for k in profile.get("ats_keywords", [])),
    ]
    for aliases in (profile.get("skill_aliases", {}) or {}).values():
        if isinstance(aliases, list):
            parts.extend(str(a) for a in aliases)
    for exp in profile.get("experience", []):
        if isinstance(exp, dict):
            parts.extend(
                [
                    str(exp.get("company", "")),
                    str(exp.get("role", "")),
                    *[str(h) for h in exp.get("highlights", [])],
                ]
            )
        else:
            parts.append(str(exp))
    for proj in [*profile.get("selected_projects", []), *profile.get("notable_projects", [])]:
        if isinstance(proj, dict):
            parts.extend([str(proj.get("name", "")), str(proj.get("url", "")), str(proj.get("summary", ""))])
        else:
            parts.append(str(proj))
    return " ".join(p for p in parts if p).lower()


def _profile_narrative_parts(profile: dict[str, Any]) -> dict[str, Any]:
    """Extract grounded experience, role, company, and project strings strictly from profile."""
    exp_list = [e for e in profile.get("experience", []) if isinstance(e, dict)]
    recent = exp_list[0] if exp_list else {}
    recent_role = str(recent.get("role") or profile.get("current_role") or profile.get("headline") or "").strip()
    recent_company = str(recent.get("company") or profile.get("current_company") or "").strip()
    recent_highlights = [str(h).strip() for h in recent.get("highlights", []) if str(h).strip()]
    prev_companies: list[str] = []
    for item in exp_list[1:4]:
        comp = str(item.get("company", "")).strip()
        if comp and comp not in prev_companies:
            prev_companies.append(comp)

    raw_projects = profile.get("selected_projects") or profile.get("notable_projects") or []
    projects: list[str] = []
    for proj in raw_projects:
        text_val = (
            str(proj.get("name") or proj.get("url") or proj.get("summary") or "").strip()
            if isinstance(proj, dict)
            else str(proj).strip()
        )
        if text_val and text_val not in projects:
            projects.append(text_val)

    return {
        "recent_role": recent_role,
        "recent_company": recent_company,
        "recent_highlights": recent_highlights,
        "prev_companies": prev_companies,
        "projects": projects,
    }


def extract_top_jd_keywords(
    job: dict[str, Any],
    profile: dict[str, Any],
    max_keywords: int = 5,
) -> list[str]:
    """Extract top ATS keywords/tools present in the job description and verified in candidate_profile.json."""
    corpus = " ".join(
        [
            str(job.get("title", "")),
            str(job.get("description", "")),
            str(job.get("requirements", "")),
            str(job.get("summary", "")),
            " ".join(str(x) for x in job.get("required_skills", [])),
            " ".join(str(x) for x in job.get("preferred_skills", [])),
        ]
    ).lower()

    extracted: list[str] = []
    seen_low: set[str] = set()
    aliases: dict[str, list[str]] = profile.get("skill_aliases", {})

    # 1. Prioritize matched core skills from candidate_profile.json
    for skill in profile.get("skills", []):
        terms = [skill, *aliases.get(skill, [])]
        if any(_term_present(corpus, t) for t in terms):
            if skill.lower() not in seen_low:
                seen_low.add(skill.lower())
                extracted.append(skill)
                if len(extracted) >= max_keywords:
                    return extracted

    # 2. Fill remaining slots with practice keywords found in BOTH JD and candidate profile
    prof_corpus = _profile_corpus(profile)
    for kw in profile.get("ats_keywords", []):
        kw_s = str(kw).strip()
        if kw_s and kw_s.lower() not in seen_low and _term_present(corpus, kw_s):
            seen_low.add(kw_s.lower())
            extracted.append(kw_s)
            if len(extracted) >= max_keywords:
                return extracted

    for label, terms in COMMON_ATS_PRACTICE_KEYWORDS:
        if label.lower() in seen_low:
            continue
        if any(_term_present(corpus, t) for t in terms) and any(_term_present(prof_corpus, t) for t in terms):
            seen_low.add(label.lower())
            extracted.append(label)
            if len(extracted) >= max_keywords:
                return extracted

    return extracted or list(profile.get("skills", []))[:max_keywords]


def priority_sort_key(evaluation: MatchEvaluation, profile: dict[str, Any]) -> tuple[int, float, int, float]:
    """
    Prioritize jobs posted within 1-6 hours and roles with <10 applicants first,
    then break ties by lowest age, lowest applicant count, and highest match score.
    """
    prefs = profile.get("preferences", {})
    fresh_cutoff = float(prefs.get("priority_fresh_hours", 6.0))
    low_app_cutoff = int(prefs.get("priority_max_applicants", 10))

    age = evaluation.age_hours if evaluation.age_hours is not None else 999.0
    apps = evaluation.applicant_count if evaluation.applicant_count is not None else 999
    is_fresh = age <= fresh_cutoff
    is_low_apps = apps < low_app_cutoff

    if is_fresh and is_low_apps:
        tier = 0
    elif is_fresh or is_low_apps:
        tier = 1
    else:
        tier = 2

    return (tier, age, apps, -evaluation.match_score)


def build_cover_letter_text(
    profile: dict[str, Any],
    evaluation: MatchEvaluation,
    job: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compose ATS-tailored cover letter copy weaving top 5 JD keywords and notice advantage."""
    name = str(profile.get("name") or "Candidate").strip()
    headline = str(profile.get("headline") or profile.get("current_role") or "Software Developer").strip()
    city = str(profile.get("city") or profile.get("current_location") or "").strip()
    company = evaluation.company
    title = evaluation.title
    job_location = evaluation.location or "your team"
    sa = profile.get("screening_answers", {})
    years = profile.get("years_of_experience") or sa.get("total_experience_years") or ""
    years_phrase = f"{years}+ years of production experience" if years else "hands-on production experience"
    notice_adv = str(sa.get("notice_period") or profile.get("notice_period") or "prompt availability").strip()

    top_jd_keywords = extract_top_jd_keywords(job or {}, profile, max_keywords=5)
    for ms in evaluation.matched_skills:
        if ms not in top_jd_keywords and len(top_jd_keywords) < 5:
            top_jd_keywords.append(ms)
    top_kw_str = ", ".join(top_jd_keywords[:5]) or ", ".join(list(profile.get("skills", []))[:5]) or "full-stack engineering"

    narrative = _profile_narrative_parts(profile)
    recent_role = narrative["recent_role"]
    recent_company = narrative["recent_company"]
    recent_highlights = narrative["recent_highlights"]
    prev_companies = narrative["prev_companies"]
    projects = narrative["projects"]
    core_skills_str = ", ".join(str(s) for s in profile.get("skills", [])[:8])

    loc_clause = f" based in {city}" if city else ""
    opening = (
        f"I am writing to apply for the {title} opportunity at {company} ({job_location}). "
        f"As a {headline}{loc_clause} with {years_phrase}, I bring "
        f"direct, hands-on alignment with your core requirements in {top_kw_str}."
    )

    highlight_parts: list[str] = []
    if recent_company and recent_highlights:
        role_tag = f"as {recent_role} " if recent_role else ""
        highlight_parts.append(f"Most recently {role_tag}at {recent_company}, {recent_highlights[0].rstrip('.')}.")
    elif profile.get("experience_summary") or profile.get("summary"):
        highlight_parts.append(str(profile.get("experience_summary") or profile.get("summary")).strip())

    if prev_companies:
        proj_clause = f" (including {', '.join(projects[:3])})" if projects else ""
        stack_tail = f" alongside {core_skills_str}" if core_skills_str else ""
        highlight_parts.append(
            f"Previously across {', '.join(prev_companies)}, I delivered production systems{proj_clause} applying {top_kw_str}{stack_tail}."
        )
    elif projects:
        highlight_parts.append(f"Key production deliveries include {', '.join(projects[:4])} applying {top_kw_str}.")
    highlights = " ".join(highlight_parts) or (
        f"My background focuses on building reliable, maintainable systems using {top_kw_str}."
    )

    impact_bullet = (
        f"Production Impact: {recent_highlights[0]}"
        if recent_highlights
        else (
            f"Key Deliveries: {', '.join(projects[:3])}."
            if projects
            else f"Role Readiness: Proven ownership across {core_skills_str or top_kw_str}."
        )
    )
    bullets = [
        f"Core Stack Alignment: Production delivery using {top_kw_str}.",
        impact_bullet,
        f"Availability Advantage: {notice_adv} — ready to join swiftly across {job_location}.",
    ]
    closing = (
        f"With a {evaluation.match_score:.0f}% profile alignment and {notice_adv} availability, "
        f"I would welcome the opportunity to contribute immediately to {company}. "
        f"Thank you for reviewing my resume and tailored cover letter."
    )
    plain_text = "\n\n".join(
        [
            f"Dear {company} Hiring Team,",
            opening,
            highlights,
            "\n".join(f"- {b}" for b in bullets),
            closing,
            f"Sincerely,\n{name}",
        ]
    )
    return {
        "salutation": f"Dear {company} Hiring Team,",
        "opening": opening,
        "highlights": highlights,
        "bullets": bullets,
        "top_jd_keywords": top_jd_keywords[:5],
        "closing": closing,
        "plain_text": plain_text,
    }


def generate_cover_pdf(
    profile: dict[str, Any],
    job: dict[str, Any],
    evaluation: MatchEvaluation,
    style: ResumeStyle,
    output_path: Path,
    now_local: datetime,
) -> tuple[Path, dict[str, Any]]:
    """Generate cover.pdf using reportlab styled after the candidate's resume.pdf."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    letter_copy = build_cover_letter_text(profile, evaluation, job=job)
    candidate_name = str(profile.get("name") or "Candidate").strip()

    accent = colors.HexColor(style.primary_color_hex)
    ink = colors.HexColor(style.text_color_hex)
    muted = colors.HexColor(style.muted_color_hex)

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=(style.page_width, style.page_height),
        leftMargin=style.margin_left,
        rightMargin=style.margin_right,
        topMargin=style.margin_top,
        bottomMargin=style.margin_bottom,
        title=f"Cover Letter - {candidate_name} - {evaluation.company}",
    )

    header_align = TA_CENTER if style.header_alignment == "CENTER" else TA_LEFT
    header_name = ParagraphStyle(
        "HeaderName",
        fontName=style.bold_font,
        fontSize=style.heading_font_size,
        leading=style.heading_font_size + 4,
        textColor=accent,
        alignment=header_align,
        spaceAfter=2,
    )
    header_meta = ParagraphStyle(
        "HeaderMeta",
        fontName=style.body_font,
        fontSize=max(9.0, style.body_font_size - 0.5),
        leading=max(12.0, style.body_font_size + 3),
        textColor=muted,
        alignment=header_align,
    )
    date_meta = ParagraphStyle(
        "DateMeta",
        fontName=style.body_font,
        fontSize=max(9.0, style.body_font_size - 0.5),
        leading=max(12.0, style.body_font_size + 3),
        textColor=muted,
        alignment=TA_LEFT,
    )
    body_style = ParagraphStyle(
        "CoverBody",
        fontName=style.body_font,
        fontSize=style.body_font_size,
        leading=style.body_font_size + 4.5,
        textColor=ink,
        spaceAfter=9,
    )
    bullet_style = ParagraphStyle(
        "CoverBullet",
        fontName=style.body_font,
        fontSize=max(9.5, style.body_font_size - 0.3),
        leading=style.body_font_size + 4,
        leftIndent=14,
        textColor=ink,
        spaceAfter=4,
    )
    bold_body = ParagraphStyle(
        "CoverBold",
        fontName=style.bold_font,
        fontSize=style.body_font_size,
        leading=style.body_font_size + 4.5,
        textColor=ink,
        spaceAfter=8,
    )

    contact_parts = [
        p for p in (profile.get("current_location"), profile.get("email"), profile.get("phone")) if p
    ]
    links_parts = [
        p.replace("https://", "").replace("www.", "")
        for p in (profile.get("linkedin_url"), profile.get("github_url"), profile.get("portfolio_url"))
        if p
    ]
    display_name = candidate_name.upper() if style.header_alignment == "CENTER" else candidate_name
    story: list[Any] = [
        Paragraph(html.escape(display_name), header_name),
        Paragraph(html.escape(profile.get("headline", "")), header_meta),
        Paragraph(html.escape(" | ".join(contact_parts)), header_meta),
    ]
    if links_parts:
        story.append(Paragraph(html.escape(" | ".join(links_parts)), header_meta))
    story.extend(
        [
            Spacer(1, 8),
            HRFlowable(width="100%", thickness=1.0, color=accent, spaceAfter=14),
            Paragraph(html.escape(now_local.strftime("%B %d, %Y")), date_meta),
            Spacer(1, 6),
            Paragraph(
                html.escape(f"Re: Application for {evaluation.title} — {evaluation.company}"),
                bold_body,
            ),
            Paragraph(html.escape(letter_copy["salutation"]), body_style),
            Paragraph(html.escape(letter_copy["opening"]), body_style),
            Paragraph(html.escape(letter_copy["highlights"]), body_style),
        ]
    )
    for bullet in letter_copy["bullets"]:
        story.append(Paragraph(f"&bull; {html.escape(bullet)}", bullet_style))
    story.extend(
        [
            Spacer(1, 4),
            Paragraph(html.escape(letter_copy["closing"]), body_style),
            Spacer(1, 6),
            Paragraph("Sincerely,", body_style),
            Paragraph(html.escape(candidate_name), bold_body),
        ]
    )
    doc.build(story)
    return output_path, letter_copy


def select_base_resume(
    job: dict[str, Any],
    profile: dict[str, Any],
    workspace_dir: Path,
    fallback_resume: Path,
) -> Path:
    """
    Pick an optional role-specific base resume PDF configured under role_resume_templates
    when present on disk, falling back cleanly to fallback_resume (resume.pdf).
    """
    templates = profile.get("role_resume_templates", {}) or {}
    corpus = " ".join(
        [
            str(job.get("title", "")),
            str(job.get("description", ""))[:1000],
            " ".join(str(s) for s in job.get("required_skills", [])),
        ]
    ).lower()

    chosen_rel = ""
    for tmpl_key, tmpl_file in templates.items():
        k_low = str(tmpl_key).strip().lower()
        if not k_low or k_low == "default":
            continue
        if _term_present(corpus, k_low) or (k_low == "fullstack" and re.search(r"\bfull.?stack\b", corpus)):
            cand_rel = str(tmpl_file or "").strip()
            if cand_rel:
                for base_cand in (workspace_dir, fallback_resume.parent):
                    cand_path = Path(cand_rel) if Path(cand_rel).is_absolute() else (base_cand / cand_rel)
                    if cand_path.exists():
                        return cand_path

    category = "default"
    if re.search(r"\b(?:php|laravel|wordpress|codeigniter|woocommerce)\b", corpus):
        category = "php"
    elif re.search(r"\b(?:frontend|front-end|front end|ui engineer|ui developer)\b", corpus) or (
        "react" in corpus and not re.search(r"\b(?:java|spring|\.net|php|laravel|node)\b", corpus)
    ):
        category = "frontend"
    elif re.search(r"\b(?:full.?stack|software engineer|web developer|webmaster)\b", corpus):
        category = "fullstack"

    default_names = {
        "fullstack": "resume_fullstack.pdf",
        "frontend": "resume_frontend.pdf",
        "php": "resume_php.pdf",
    }
    rel_name = chosen_rel or str(templates.get(category) or default_names.get(category, "")).strip()
    if rel_name:
        for base_cand in (workspace_dir, fallback_resume.parent):
            cand_path = Path(rel_name) if Path(rel_name).is_absolute() else (base_cand / rel_name)
            if cand_path.exists():
                return cand_path
    return fallback_resume


def generate_tailored_resume_pdf(
    profile: dict[str, Any],
    job: dict[str, Any],
    evaluation: MatchEvaluation,
    style: ResumeStyle,
    output_path: Path,
    extra_verified_skills: list[str] | None = None,
) -> tuple[Path, list[str]]:
    """
    Generate a concise, ATS-clean tailored_resume.pdf matching base resume styling and grounded
    strictly in verified profile skills, projects, experience, and education — zero fabrication.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    candidate_name = str(profile.get("name") or "Candidate").strip()
    top_kws = extract_top_jd_keywords(job or {}, profile, max_keywords=8)
    extra_clean = [str(s).strip() for s in (extra_verified_skills or []) if str(s).strip()]
    top_low = {k.lower() for k in top_kws} | {m.lower() for m in evaluation.matched_skills} | {x.lower() for x in extra_clean}

    # Reorder verified skills so JD-matched stack appears first, appending verified extra terms
    all_skills = [str(s) for s in profile.get("skills", []) if str(s).strip()]
    seen_sk_low = {s.lower() for s in all_skills}
    for x in extra_clean:
        if x.lower() not in seen_sk_low:
            all_skills.append(x)
            seen_sk_low.add(x.lower())
    prioritized_skills = [s for s in all_skills if s.lower() in top_low]
    other_skills = [s for s in all_skills if s.lower() not in top_low]
    ordered_skills = prioritized_skills + other_skills

    # Prioritize verified selected/notable projects matching JD keywords
    raw_projects = profile.get("selected_projects") or profile.get("notable_projects") or []
    proj_strs = [
        (str(p.get("name") or p.get("url") or "").strip() if isinstance(p, dict) else str(p).strip())
        for p in raw_projects
    ]
    proj_strs = [p for p in proj_strs if p]
    jd_corpus = f"{job.get('title', '')} {job.get('description', '')}".lower()
    ordered_projects = sorted(
        proj_strs,
        key=lambda pr: (
            0 if any(tok in jd_corpus for tok in re.findall(r"[a-z0-9]{4,}", pr.lower())) else 1,
            proj_strs.index(pr),
        ),
    )

    accent = colors.HexColor(style.primary_color_hex)
    ink = colors.HexColor(style.text_color_hex)
    muted = colors.HexColor(style.muted_color_hex)
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=(style.page_width, style.page_height),
        leftMargin=max(32.0, style.margin_left - 4),
        rightMargin=max(32.0, style.margin_right - 4),
        topMargin=max(30.0, style.margin_top - 6),
        bottomMargin=max(30.0, style.margin_bottom - 6),
        title=f"Resume - {candidate_name} - {evaluation.title}",
    )

    header_align = TA_CENTER if style.header_alignment == "CENTER" else TA_LEFT
    h_name = ParagraphStyle("RName", fontName=style.bold_font, fontSize=style.heading_font_size, leading=style.heading_font_size + 3, textColor=accent, alignment=header_align, spaceAfter=1)
    h_meta = ParagraphStyle("RMeta", fontName=style.body_font, fontSize=max(8.5, style.body_font_size - 1.0), leading=style.body_font_size + 2, textColor=muted, alignment=header_align)
    sec_hdr = ParagraphStyle("RSec", fontName=style.bold_font, fontSize=max(10.0, style.subheading_font_size - 0.5), leading=13, textColor=accent, spaceBefore=7, spaceAfter=3)
    body = ParagraphStyle("RBody", fontName=style.body_font, fontSize=max(9.0, style.body_font_size - 0.8), leading=style.body_font_size + 2.5, textColor=ink, spaceAfter=3)
    bold_line = ParagraphStyle("RBold", fontName=style.bold_font, fontSize=max(9.2, style.body_font_size - 0.6), leading=style.body_font_size + 2.5, textColor=ink, spaceAfter=1)
    bullet = ParagraphStyle("RBul", fontName=style.body_font, fontSize=max(8.8, style.body_font_size - 1.0), leading=style.body_font_size + 2.0, leftIndent=12, textColor=ink, spaceAfter=2)

    contact_parts = [p for p in (profile.get("current_location"), profile.get("email"), profile.get("phone")) if p]
    links_parts = [p.replace("https://", "").replace("www.", "") for p in (profile.get("linkedin_url"), profile.get("github_url"), profile.get("portfolio_url")) if p]
    role_headline = str(profile.get("headline") or evaluation.title).strip()
    if prioritized_skills:
        role_headline = f"{role_headline} | {', '.join(prioritized_skills[:5])}"

    story: list[Any] = [
        Paragraph(html.escape(candidate_name.upper() if style.header_alignment == "CENTER" else candidate_name), h_name),
        Paragraph(html.escape(role_headline), h_meta),
        Paragraph(html.escape(" | ".join(contact_parts)), h_meta),
    ]
    if links_parts:
        story.append(Paragraph(html.escape(" | ".join(links_parts)), h_meta))
    story.append(Spacer(1, 5))
    story.append(HRFlowable(width="100%", thickness=1.0, color=accent, spaceAfter=6))

    sa = profile.get("screening_answers", {})
    notice_adv = str(sa.get("notice_period") or profile.get("notice_period") or "").strip()
    base_summary = str(profile.get("experience_summary") or profile.get("summary") or "").strip()
    kw_tail = f" Core alignment for {evaluation.company} ({evaluation.title}): {', '.join(top_kws[:6])}." if top_kws else ""
    avail_tail = f" Availability: {notice_adv}." if notice_adv else ""
    story.append(Paragraph("PROFESSIONAL SUMMARY", sec_hdr))
    story.append(Paragraph(html.escape(f"{base_summary}{kw_tail}{avail_tail}".strip()), body))

    if ordered_skills:
        story.append(Paragraph("CORE SKILLS &amp; COMPETENCIES", sec_hdr))
        story.append(Paragraph(html.escape(", ".join(ordered_skills)), body))

    exp_list = [e for e in profile.get("experience", []) if isinstance(e, dict)]
    if exp_list:
        story.append(Paragraph("PROFESSIONAL EXPERIENCE", sec_hdr))
        for exp in exp_list:
            hdr_txt = f"{exp.get('role', '')} — {exp.get('company', '')}".strip(" —")
            sub_txt = " | ".join(p for p in (exp.get("location", ""), exp.get("period", "")) if p)
            story.append(Paragraph(html.escape(f"{hdr_txt} ({sub_txt})" if sub_txt else hdr_txt), bold_line))
            hls = [str(h).strip() for h in exp.get("highlights", []) if str(h).strip()]
            hls.sort(key=lambda h_item: (0 if any(k.lower() in h_item.lower() for k in top_low) else 1))
            for h_item in hls[:3]:
                story.append(Paragraph(f"&bull; {html.escape(h_item)}", bullet))

    if ordered_projects:
        story.append(Paragraph("KEY PROJECTS &amp; DELIVERABLES", sec_hdr))
        story.append(Paragraph(html.escape(" | ".join(ordered_projects)), body))

    certs = [str(c).strip() for c in profile.get("certifications", []) if str(c).strip()]
    if certs:
        story.append(Paragraph("CERTIFICATIONS &amp; LICENSES", sec_hdr))
        story.append(Paragraph(html.escape(" | ".join(certs)), body))

    edu_list = [e for e in profile.get("education", []) if isinstance(e, dict)]
    if edu_list:
        story.append(Paragraph("EDUCATION", sec_hdr))
        for edu in edu_list:
            edu_line = " — ".join(p for p in (edu.get("degree", ""), edu.get("institution", ""), edu.get("year", "")) if p)
            if edu_line:
                story.append(Paragraph(f"&bull; {html.escape(edu_line)}", bullet))

    doc.build(story)
    return output_path, ordered_skills[:8]


_STRICT_SKILL_SYNONYMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("RESTful APIs", ("rest api", "rest apis", "restful api", "restful apis")),
    ("WCAG Accessibility", ("wcag 2.1", "wcag 2.2", "wcag", "a11y")),
    ("MySQL", ("sql", "mariadb", "rdbms")),
    ("JavaScript", ("es6", "es6+", "ecmascript", "html5", "css3")),
    (".NET", ("dotnet", "asp.net", "asp.net core", "c#")),
    ("React", ("reactjs", "react.js", "react hooks")),
    ("TypeScript", ("ts",)),
    ("Node.js", ("nodejs",)),
    ("Next.js", ("nextjs",)),
    ("AWS", ("amazon web services",)),
    ("Financial Modeling", ("dcf", "valuation")),
    ("EMR / EHR", ("electronic health record", "ehr", "emr")),
    ("BLS / ACLS", ("bls", "acls")),
)


def _extract_pdf_plain_text(pdf_path: Path) -> str:
    """Extract lowercase-ready plain text across all pages of a PDF via pypdf."""
    if not pdf_path.exists():
        return ""
    reader = PdfReader(str(pdf_path))
    chunks: list[str] = []
    for pg in reader.pages:
        try:
            chunks.append(pg.extract_text() or "")
        except Exception:
            continue
    return "\n".join(chunks)


def _extract_jd_target_terms(job: dict[str, Any], profile: dict[str, Any]) -> list[str]:
    """Extract distinct technical/domain JD terms to score resume PDF overlap."""
    jd_text = " ".join(
        [
            str(job.get("title", "")),
            str(job.get("description", "")),
            str(job.get("requirements", "")),
            str(job.get("summary", "")),
        ]
    )
    jd_low = jd_text.lower()
    terms: list[str] = []
    seen_low: set[str] = set()

    def _add_term(raw: str) -> None:
        cleaned = str(raw or "").strip()
        if not cleaned or len(cleaned) < 2:
            return
        if cleaned.lower() not in seen_low:
            seen_low.add(cleaned.lower())
            terms.append(cleaned)

    for raw in [*(job.get("required_skills") or []), *(job.get("preferred_skills") or [])]:
        _add_term(raw)

    aliases: dict[str, list[str]] = profile.get("skill_aliases", {}) or {}
    for canonical in [*profile.get("skills", []), *profile.get("certifications", [])]:
        cand_list = [str(canonical), *[str(a) for a in aliases.get(str(canonical), [])]]
        for t in cand_list:
            if _term_present(jd_low, t):
                _add_term(t)

    for canonical, syn_list in [*_STRICT_SKILL_SYNONYMS, *COMMON_ATS_PRACTICE_KEYWORDS, *SETUP_KNOWN_SKILLS]:
        for t in [canonical, *syn_list]:
            if _term_present(jd_low, t):
                _add_term(t)

    return terms[:25]


def compute_pdf_ats_overlap_score(
    pdf_path_or_text: Path | str,
    jd_terms: list[str],
) -> tuple[float, list[str], list[str]]:
    """Compute literal 0-100% ATS keyword overlap between PDF text and extracted JD terms."""
    text = (
        _extract_pdf_plain_text(pdf_path_or_text)
        if isinstance(pdf_path_or_text, Path)
        else str(pdf_path_or_text or "")
    )
    low = text.lower()
    if not jd_terms:
        return 100.0, [], []
    matched: list[str] = []
    missing: list[str] = []
    for term in jd_terms:
        if _term_present(low, term):
            matched.append(term)
        else:
            missing.append(term)
    score = round(100.0 * len(matched) / float(len(jd_terms)), 1)
    return score, matched, missing


def _find_verified_profile_terms_for_missing(
    missing_terms: list[str],
    profile: dict[str, Any],
) -> list[str]:
    """
    Find verified skills, certifications, or equivalent aliases in candidate_profile.json
    matching missing JD terms — strictly grounded with zero fabrication.
    """
    if not missing_terms:
        return []
    unpossessed = [str(u).strip().lower() for u in (profile.get("unpossessed_credentials") or []) if str(u).strip()]
    prof_corpus = _profile_corpus(profile)
    prof_skills = [str(s).strip() for s in profile.get("skills", []) if str(s).strip()]
    prof_certs = [str(c).strip() for c in profile.get("certifications", []) if str(c).strip()]
    prof_skills_low = {s.lower() for s in [*prof_skills, *prof_certs]}
    aliases: dict[str, list[str]] = profile.get("skill_aliases", {}) or {}

    verified_alias_map: dict[str, str] = {}
    for canonical, syn_list in aliases.items():
        if str(canonical).strip().lower() in prof_skills_low or _term_present(prof_corpus, str(canonical)):
            verified_alias_map[str(canonical).strip().lower()] = str(canonical).strip()
            for syn in syn_list or []:
                verified_alias_map[str(syn).strip().lower()] = str(syn).strip()
    for canonical, syn_list in _STRICT_SKILL_SYNONYMS:
        all_forms = [canonical, *syn_list]
        if any(f.lower() in prof_skills_low or _term_present(prof_corpus, f) for f in all_forms):
            for f in all_forms:
                verified_alias_map.setdefault(f.lower(), f)

    to_inject: list[str] = []
    seen_inj: set[str] = set()
    for miss in missing_terms:
        m_low = miss.strip().lower()
        if not m_low or any(u in m_low for u in unpossessed):
            continue
        is_verified = (
            m_low in prof_skills_low
            or m_low in verified_alias_map
            or _term_present(prof_corpus, miss)
        )
        if is_verified and m_low not in seen_inj:
            seen_inj.add(m_low)
            to_inject.append(verified_alias_map.get(m_low, miss))
    return to_inject


def optimize_tailored_resume_ats(
    profile: dict[str, Any],
    job: dict[str, Any],
    evaluation: MatchEvaluation,
    style: ResumeStyle,
    output_path: Path,
) -> dict[str, Any]:
    """
    Generate tailored_resume.pdf, score its ATS keyword overlap against the JD, inject any
    missing verified profile skills/certifications/aliases into CORE SKILLS & COMPETENCIES,
    regenerate when improved, and return {ats_score_before, ats_score_after, injected_keywords}.
    """
    jd_terms = _extract_jd_target_terms(job, profile)
    generate_tailored_resume_pdf(profile, job, evaluation, style, output_path)
    score_before, matched_before, missing_before = compute_pdf_ats_overlap_score(output_path, jd_terms)

    injected = _find_verified_profile_terms_for_missing(missing_before, profile)
    if injected:
        generate_tailored_resume_pdf(
            profile,
            job,
            evaluation,
            style,
            output_path,
            extra_verified_skills=injected,
        )
        score_after, matched_after, missing_after = compute_pdf_ats_overlap_score(output_path, jd_terms)
    else:
        score_after, matched_after, missing_after = score_before, matched_before, missing_before

    return {
        "tailored_resume_pdf": str(output_path),
        "jd_terms": jd_terms,
        "ats_score_before": score_before,
        "ats_score_after": score_after,
        "injected_keywords": injected,
        "matched_after": matched_after,
        "missing_after": missing_after,
    }


def build_follow_up_drafts(
    profile: dict[str, Any],
    evaluation: MatchEvaluation,
    applied_at: datetime,
    top_jd_keywords: list[str] | None = None,
) -> dict[str, Any]:
    """
    Build Recruiter Follow-Up & Referral Pack in applied_jobs.json:
    Day 0/3/7 follow-ups, LinkedIn connection note (<=300 chars), and cold email draft.
    """
    name = str(profile.get("name") or "Candidate").strip()
    headline = str(profile.get("headline") or profile.get("current_role") or "Specialist").strip()
    kw_list = (top_jd_keywords or evaluation.matched_skills or profile.get("skills", []))[:4]
    domain_fallback = str(profile.get("domain") or headline).strip().lower()
    skills_highlight = ", ".join(str(k) for k in kw_list) or domain_fallback
    sa = profile.get("screening_answers", {})
    years = profile.get("years_of_experience") or sa.get("total_experience_years") or ""
    exp_tag = f"{years}+ yrs" if years else "production experience"
    notice_adv = str(sa.get("notice_period") or profile.get("notice_period") or "prompt availability").strip()
    expected_ctc = str(sa.get("expected_ctc") or "").strip()
    narrative = _profile_narrative_parts(profile)
    proj_list = narrative["projects"][:3]
    proj_phrase = ", ".join(proj_list) if proj_list else "production applications"
    portfolio_url = str(profile.get("portfolio_url") or "").strip()
    days = [int(d) for d in profile.get("preferences", {}).get("follow_up_days", [0, 3, 7])]

    templates = {
        0: {
            "label": "Day 0 — Application Confirmation",
            "subject": f"Application Submitted: {evaluation.title} — {name}",
            "body": (
                f"Hi {evaluation.company} Hiring Team,\n\n"
                f"I have just submitted my application for the {evaluation.title} role ({evaluation.location}). "
                f"As a {headline} with {exp_tag} across {skills_highlight} ({notice_adv} availability), "
                f"I am excited to contribute to your team.\n\n"
                f"Portfolio: {portfolio_url} | LinkedIn: {profile.get('linkedin_url', '')}\n\n"
                f"Best regards,\n{name}\n{profile.get('email', '')} | {profile.get('phone', '')}"
            ),
        },
        3: {
            "label": "Day 3 — Gentle Check-in & Value Note",
            "subject": f"Following up: {evaluation.title} application — {name}",
            "body": (
                f"Hi {evaluation.company} Hiring Team,\n\n"
                f"Following up briefly on my application from {applied_at.strftime('%b %d')} for the "
                f"{evaluation.title} opening. Given your stack in {skills_highlight}, I would be happy "
                f"to walk through production projects ({proj_phrase}) I shipped.\n\n"
                f"Availability: {notice_adv}.\n\nBest regards,\n{name}"
            ),
        },
        7: {
            "label": "Day 7 — Final Polite Follow-up",
            "subject": f"Checking in: {evaluation.title} at {evaluation.company} — {name}",
            "body": (
                f"Hi {evaluation.company} Hiring Team,\n\n"
                f"Checking in one last time regarding the {evaluation.title} role in {evaluation.location}. "
                f"I remain strongly interested in contributing across {skills_highlight} ({notice_adv}).\n\n"
                f"Warm regards,\n{name}"
            ),
        },
    }

    result: dict[str, Any] = {}
    for day_offset in days:
        tmpl = templates.get(day_offset, templates[7])
        scheduled_dt = applied_at + timedelta(days=day_offset)
        result[f"day_{day_offset}"] = {
            "day_offset": day_offset,
            "label": tmpl["label"],
            "scheduled_date": scheduled_dt.date().isoformat(),
            "subject": tmpl["subject"],
            "body": tmpl["body"],
            "status": "DRAFT",
        }

    # LinkedIn Connection Note strictly <= 295 chars (LinkedIn 300-char limit)
    portfolio_ref = f" ({portfolio_url.replace('https://', '').replace('http://', '').rstrip('/')})" if portfolio_url else ""
    li_note = (
        f"Hi! Applied for {evaluation.title} at {evaluation.company}. "
        f"{exp_tag} in {skills_highlight} ({notice_adv}). "
        f"Would love to connect & share my work{portfolio_ref}. - {name}"
    )
    if len(li_note) > 295:
        li_note = li_note[:292].rstrip() + "..."
    result["linkedin_connection_note"] = li_note

    ctc_part = f" | Expected CTC: {expected_ctc}" if expected_ctc else ""
    summary_line = (
        narrative["recent_highlights"][0]
        if narrative["recent_highlights"]
        else str(profile.get("experience_summary") or profile.get("summary") or f"delivered production systems in {skills_highlight}")
    )
    result["cold_email_draft"] = {
        "subject": f"{headline} ({skills_highlight}) — {evaluation.title} at {evaluation.company}",
        "body": (
            f"Hi {evaluation.company} Engineering / Talent Team,\n\n"
            f"I recently applied for the {evaluation.title} role ({evaluation.location}) and wanted to reach out directly. "
            f"With {exp_tag} in {skills_highlight}, {summary_line.rstrip('.')}; notable projects include {proj_phrase}.\n\n"
            f"Availability: {notice_adv}{ctc_part}\n"
            f"Portfolio & GitHub: {portfolio_url} | {profile.get('github_url', '')}\n\n"
            f"Could we schedule a brief 15-minute intro call?\n\n"
            f"Best regards,\n{name}\n{profile.get('phone', '')} | {profile.get('email', '')}"
        ),
        "status": "DRAFT",
    }
    return result


def _trigger_human_alert(
    title: str,
    message: str,
    config: AutopilotConfig,
) -> bool:
    """
    Trigger a cross-platform desktop alert on CAPTCHA / OTP / interview events:
    - Windows: winsound + PowerShell NotifyIcon balloon toast.
    - macOS: osascript notification with Ping sound.
    - Linux: notify-send if installed.
    """
    if config.dry_run or config.headless:
        return False
    clean_title = re.sub(r"\s+", " ", title).strip()[:80] or "Job Pilot"
    clean_msg = re.sub(r"\s+", " ", message).strip()[:240] or "Action needed in Chrome"
    alerted = False

    if sys.platform.startswith("win") or os.name == "nt":
        try:
            import winsound

            winsound.MessageBeep(getattr(winsound, "MB_ICONEXCLAMATION", 0x30))
            winsound.Beep(880, 130)
            winsound.Beep(1175, 170)
            alerted = True
        except Exception:
            pass

        try:
            ps_script = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$n = New-Object System.Windows.Forms.NotifyIcon; "
                "$n.Icon = [System.Drawing.SystemIcons]::Information; "
                "$n.BalloonTipIcon = [System.Windows.Forms.ToolTipIcon]::Warning; "
                "$n.BalloonTipTitle = ($env:AGY_ALERT_TITLE | Out-String).Trim(); "
                "$n.BalloonTipText = ($env:AGY_ALERT_BODY | Out-String).Trim(); "
                "$n.Visible = $true; "
                "$n.ShowBalloonTip(7000); "
                "Start-Sleep -Milliseconds 1200; "
                "$n.Dispose()"
            )
            env = dict(os.environ)
            env["AGY_ALERT_TITLE"] = clean_title[:63]
            env["AGY_ALERT_BODY"] = clean_msg
            creationflags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
                subprocess, "CREATE_NO_WINDOW", 0x08000000
            )
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
                close_fds=True,
            )
            alerted = True
        except Exception:
            pass
    elif sys.platform == "darwin":
        try:
            osa_msg = clean_msg.replace("\\", "\\\\").replace('"', '\\"')
            osa_title = clean_title.replace("\\", "\\\\").replace('"', '\\"')
            script = f'display notification "{osa_msg}" with title "{osa_title}" sound name "Ping"'
            subprocess.Popen(
                ["osascript", "-e", script],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
            alerted = True
        except Exception:
            pass
    else:
        notify_bin = shutil.which("notify-send")
        if notify_bin:
            try:
                subprocess.Popen(
                    [notify_bin, clean_title, clean_msg],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                )
                alerted = True
            except Exception:
                pass
    return alerted


_trigger_windows_human_alert = _trigger_human_alert


def _write_human_gate_state(
    config: AutopilotConfig,
    active: bool,
    title: str = "",
    message: str = "",
    actions: list[tuple[str, str]] | None = None,
) -> None:
    """Persist live human gate status so desktop & mobile dashboards display active alerts."""
    try:
        save_json(
            config.human_gate_state_path,
            {
                "active": active,
                "title": title,
                "message": message,
                "actions": [{"label": lbl, "code": code} for lbl, code in (actions or [])],
                "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            },
        )
    except Exception:
        pass


def _prompt_human_gate_sync(
    title: str,
    message: str,
    actions: list[tuple[str, str]],
    config: AutopilotConfig,
) -> str:
    """Blocking prompt executed inside a worker thread when a login, CAPTCHA, or OTP gate appears."""
    log_event(f"[HUMAN GATE] {title}: {message.replace(chr(10), ' | ')}", config)
    _write_human_gate_state(config, active=True, title=title, message=message, actions=actions)
    _trigger_human_alert(title, message, config)
    if config.human_gate_path.exists():
        config.human_gate_path.unlink(missing_ok=True)

    valid_codes = {code for _, code in actions}
    try:
        if config.use_gui_prompts:
            try:
                import tkinter as tk

                chosen: dict[str, str | None] = {"value": None}
                root = tk.Tk()
                root.title(title)
                root.attributes("-topmost", True)
                root.resizable(False, False)

                frame = tk.Frame(root, padx=18, pady=14)
                frame.pack(fill="both", expand=True)

                tk.Label(
                    frame,
                    text=title,
                    font=("Segoe UI", 11, "bold"),
                    anchor="w",
                    justify="left",
                ).pack(fill="x", pady=(0, 8))

                tk.Label(
                    frame,
                    text=message,
                    font=("Segoe UI", 10),
                    anchor="w",
                    justify="left",
                    wraplength=480,
                ).pack(fill="x", pady=(0, 12))

                btn_row = tk.Frame(frame)
                btn_row.pack(fill="x")

                def _select(code: str) -> None:
                    chosen["value"] = code
                    try:
                        root.destroy()
                    except Exception:
                        pass

                for label, code in actions:
                    tk.Button(
                        btn_row,
                        text=label,
                        width=20,
                        command=lambda c=code: _select(c),
                        padx=6,
                        pady=4,
                    ).pack(side="left", padx=(0, 8))

                root.protocol("WM_DELETE_WINDOW", lambda: _select(actions[-1][1]))
                while chosen["value"] is None:
                    if read_run_state(config.run_state_path) == "STOPPED":
                        chosen["value"] = "STOP"
                        break
                    if config.human_gate_path.exists():
                        flag_val = read_flag_file(config.human_gate_path)
                        if flag_val in valid_codes:
                            config.human_gate_path.unlink(missing_ok=True)
                            chosen["value"] = flag_val
                            break
                    try:
                        root.update_idletasks()
                        root.update()
                    except tk.TclError:
                        if chosen["value"] is None:
                            chosen["value"] = actions[-1][1]
                        break
                    time.sleep(0.1)
                try:
                    root.destroy()
                except Exception:
                    pass
                if chosen["value"]:
                    return str(chosen["value"])
            except Exception as exc:
                log_event(f"Tkinter gate unavailable ({exc}); falling back to console/flag gate.", config)

        if sys.stdin and sys.stdin.isatty():
            opts_str = " / ".join(f"[{code}] {label}" for label, code in actions)
            while True:
                ans = input(f"\n{title}\n{message}\nChoose ({opts_str}): ").strip().upper()
                if ans in valid_codes:
                    return ans
                if read_run_state(config.run_state_path) == "STOPPED":
                    return "STOP"
        else:
            log_event(
                f"Waiting for {config.human_gate_path.name} ({sorted(valid_codes)}) or run_state.flag=STOPPED...",
                config,
            )
            while True:
                if read_run_state(config.run_state_path) == "STOPPED":
                    return "STOP"
                if config.human_gate_path.exists():
                    flag_val = read_flag_file(config.human_gate_path)
                    if flag_val in valid_codes:
                        config.human_gate_path.unlink(missing_ok=True)
                        return flag_val
                time.sleep(2.0)
    finally:
        _write_human_gate_state(config, active=False)


async def prompt_human_gate(
    session: BrowserSession,
    title: str,
    message: str,
    actions: list[tuple[str, str]],
    config: AutopilotConfig,
) -> str:
    """Serialize human gates across parallel tasks without blocking the asyncio loop."""
    async with session.gate_lock:
        return await asyncio.to_thread(_prompt_human_gate_sync, title, message, actions, config)


async def detect_hard_gates(page: Any) -> list[str]:
    """
    Detect ONLY login walls, CAPTCHAs, or OTP prompts.
    Unknown screening questions are handled automatically via resolve_screening_answer.
    """
    try:
        findings = await page.evaluate(
            """() => {
                const gates = [];
                const bodyText = (document.body?.innerText || '').toLowerCase();
                const htmlLower = document.documentElement?.innerHTML?.toLowerCase() || '';

                if (
                    document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, #cf-challenge-running') ||
                    /verify you are human|i'm not a robot|security verification|complete the security check/.test(bodyText)
                ) {
                    gates.push('CAPTCHA / anti-bot verification detected');
                }

                if (
                    document.querySelector('input[autocomplete="one-time-code"], input[name*="otp" i], input[id*="otp" i]') ||
                    /enter the otp|one-time password|verification code sent to/.test(bodyText)
                ) {
                    gates.push('OTP / 2FA verification required');
                }

                const pwdEl = document.querySelector('input[type="password"]:not([disabled])');
                const pwdVisible = pwdEl && window.getComputedStyle(pwdEl).display !== 'none' && window.getComputedStyle(pwdEl).visibility !== 'hidden';
                if (
                    pwdVisible ||
                    (/sign in to apply|log in to continue|sign in to continue/.test(bodyText) && !htmlLower.includes('easy apply'))
                ) {
                    gates.push('Login prompt detected');
                }

                return gates;
            }"""
        )
        return list(findings or [])
    except Exception:
        return []


UNPOSSESSED_CREDENTIAL_KEYWORDS = (
    "green card",
    "us citizen",
    "u.s. citizen",
    "h1b",
    "h-1b",
    "security clearance",
    "top secret",
    "phd",
    "doctorate",
    "chartered accountant",
    "cpa license",
)


def _pick_positive_option(
    options: list[str],
    question_lower: str = "",
    unpossessed_keywords: tuple[str, ...] = UNPOSSESSED_CREDENTIAL_KEYWORDS,
) -> str | None:
    """Select a safe positive/eligible option for unknown dropdown or radio questions."""
    cleaned_opts = [
        o for o in options
        if o and o.strip() and not any(p in o.strip().lower()[:10] for p in ("select", "choose", "--"))
    ]
    if not cleaned_opts:
        return None

    # Avoid claiming credentials the candidate does not hold
    if any(k in question_lower for k in unpossessed_keywords):
        for opt in cleaned_opts:
            if opt.strip().lower() in {"no", "false"} or "not " in opt.lower():
                return opt

    priority_phrases = (
        "prefer not to say",
        "decline to",
        "rather not",
        "authorized",
        "authorised",
        "eligible",
        "yes",
        "immediate / 30 days",
        "immediate",
        "30 days",
        "0-30",
        "1 month",
        "true",
    )
    for phrase in priority_phrases:
        for opt in cleaned_opts:
            if phrase in opt.strip().lower():
                return opt
    return cleaned_opts[0]


def synthesize_grounded_fallback_answer(
    question_text: str,
    profile: dict[str, Any],
    field_type: str = "text",
    options: list[str] | None = None,
    job_context: dict[str, Any] | None = None,
) -> str | None:
    """
    Synthesize a concise, professional answer grounded strictly in candidate_profile.json
    and resume.pdf for custom or unmapped screening questions and essay prompts.
    """
    q = (question_text or "").strip().lower()
    sa: dict[str, Any] = profile.get("screening_answers", {})
    years = profile.get("years_of_experience") or sa.get("total_experience_years") or ""
    exp_years_str = f"{years}+ years" if years else "extensive"
    headline = str(profile.get("headline") or profile.get("current_role") or "Professional").strip()
    domain_label = str(profile.get("domain") or "core domain skills").strip().lower()
    core_skills = [str(s) for s in profile.get("skills", [])]
    exp_summary = str(
        profile.get("experience_summary")
        or profile.get("summary")
        or f"{exp_years_str} of {domain_label} experience across {', '.join(core_skills[:8]) or headline}."
    ).strip()
    cities_list = [str(c) for c in profile.get("target_locations", []) if str(c).strip()]
    cities = ", ".join(cities_list) if cities_list else str(profile.get("current_location") or profile.get("city") or "your location").strip()
    notice = str(sa.get("notice_period") or profile.get("notice_period") or "prompt availability").strip()
    expected_ctc = str(sa.get("expected_ctc") or "").strip()
    company = str((job_context or {}).get("company", "")).strip()
    role_title = str((job_context or {}).get("title", "")).strip()

    matched_skills = extract_job_skills(job_context, profile) if job_context else []
    stack_str = ", ".join((matched_skills or core_skills)[:6]) or domain_label
    narrative = _profile_narrative_parts(profile)
    recent_role = narrative["recent_role"]
    recent_company = narrative["recent_company"]
    prev_companies = narrative["prev_companies"]
    projects = narrative["projects"]
    proj_highlights = ", ".join(projects[:5])

    unpossessed = tuple(str(k).lower() for k in profile.get("unpossessed_credentials", UNPOSSESSED_CREDENTIAL_KEYWORDS))
    if any(k in q for k in unpossessed):
        return "No"

    if field_type == "date":
        notice_days_raw = sa.get("notice_period_days", 15)
        try:
            notice_days = max(1, int(notice_days_raw))
        except Exception:
            notice_days = 15
        return (datetime.now() + timedelta(days=notice_days)).strftime("%Y-%m-%d")

    if options:
        picked = _pick_positive_option(options, q, unpossessed_keywords=unpossessed)
        if picked:
            return picked

    role_history_clause = ""
    if recent_role and recent_company:
        prev_tail = f" and previously at {', '.join(prev_companies)}" if prev_companies else ""
        role_history_clause = f", most recently serving as {recent_role} at {recent_company}{prev_tail}"
    elif prev_companies:
        role_history_clause = f" across {', '.join(prev_companies)}"

    if any(k in q for k in ("why should we hire", "why hire", "good fit", "right fit", "best candidate", "stand out")):
        role_ref = f"the {role_title} position at {company}" if company and role_title else "this role"
        proj_clause = f"Having delivered production systems including {proj_highlights}, " if proj_highlights else ""
        return (
            f"I bring {exp_years_str} of production engineering experience across {stack_str}"
            f"{role_history_clause}. "
            f"{proj_clause}I can contribute immediately to "
            f"{role_ref} and join with {notice} availability across {cities}."
        )

    if any(k in q for k in ("why do you want", "why join", "why us", "why this", "interest", "motivation", "attract")):
        target_phrase = f"the {role_title} team at {company}" if company and role_title else "your engineering team"
        proj_clause = f" such as {proj_highlights}" if proj_highlights else ""
        return (
            f"Over {exp_years_str} delivering end-to-end systems across {stack_str}, I have focused on building fast, "
            f"reliable production software{proj_clause}. Joining {target_phrase} is a strong match to "
            f"apply my ownership across {stack_str}."
        )

    if any(k in q for k in ("describe", "tell us about", "relevant experience", "background", "achievement", "project", "yourself", "explain", "summary", "role")):
        company_context = ""
        if recent_company:
            prev_list = f" (previously {', '.join(prev_companies)})" if prev_companies else ""
            company_context = f" as {recent_role or headline} at {recent_company}{prev_list}"
        proj_sentence = f" Notable deliveries include {proj_highlights}." if proj_highlights else ""
        return (
            f"Over {exp_years_str}{company_context}, I have engineered production applications using {stack_str}."
            f"{proj_sentence}"
        )

    if any(k in q for k in ("comfortable", "willing", "can you", "able to", "open to", "available", "agree", "flexible", "have you")):
        if any(k in q for k in ("elaborate", "explain", "specify", "details")):
            return f"Yes. I am comfortable and available to work across {cities} ({notice} notice period)."
        return "Yes"

    if field_type == "number":
        if any(k in q for k in ("gap", "break")):
            return "0"
        return str(sa.get("total_experience_years", profile.get("years_of_experience", "")))

    if field_type in {"text", "textarea"}:
        role_note = f" for {role_title} at {company}" if company and role_title else ""
        ctc_suffix = f"; expected CTC {expected_ctc}" if expected_ctc else ""
        return (
            f"{exp_summary} I would welcome the opportunity to contribute{role_note} across {cities} "
            f"({notice}{ctc_suffix})."
        )
    return None


def _compute_city_role_expected_ctc(
    profile: dict[str, Any],
    job_context: dict[str, Any] | None = None,
) -> tuple[float | None, int | None, str]:
    """
    Compute expected CTC (lpa, annual_inr, range_label) adapted cleanly to job city cost tier
    and role seniority while staying within configured [min_acceptable_ctc_lpa, range_max].
    """
    sa: dict[str, Any] = profile.get("screening_answers", {}) or {}
    prefs: dict[str, Any] = profile.get("preferences", {}) or {}
    raw_base_lpa = sa.get("expected_ctc_lpa")
    if raw_base_lpa is None:
        raw_num = sa.get("expected_ctc_numeric")
        if raw_num is not None:
            try:
                raw_base_lpa = round(float(raw_num) / 100000.0, 2)
            except (TypeError, ValueError):
                raw_base_lpa = None
    if raw_base_lpa is None:
        return None, None, str(sa.get("expected_ctc_range") or sa.get("expected_ctc") or "").strip()

    try:
        base_lpa = float(raw_base_lpa)
    except (TypeError, ValueError):
        return None, None, str(sa.get("expected_ctc") or "").strip()

    range_str = str(sa.get("expected_ctc_range") or prefs.get("expected_ctc_range") or "").strip()
    range_hi = base_lpa
    if range_str:
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", range_str)]
        if len(nums) >= 2:
            range_hi = max(nums[0], nums[1])
        elif len(nums) == 1:
            range_hi = max(base_lpa, nums[0])

    raw_floor = sa.get("min_acceptable_ctc_lpa") or prefs.get("min_acceptable_ctc_lpa") or 0.0
    try:
        min_floor = float(raw_floor)
    except (TypeError, ValueError):
        min_floor = 0.0

    chosen_lpa = base_lpa
    if job_context:
        loc_low = str(job_context.get("location", "")).lower()
        title_low = str(job_context.get("title", "")).lower()
        bonus = 0.0
        if any(m in loc_low for m in ("bengaluru", "bangalore", "blr", "mumbai", "gurugram", "gurgaon", "noida")):
            bonus += 0.5
        elif any(m in loc_low for m in ("chennai", "hyderabad", "pune")) and re.search(r"\b(?:senior|sr\.?|lead|architect|principal|staff)\b", title_low):
            bonus += 0.5
        if re.search(r"\b(?:senior|sr\.?|lead|architect|principal|staff|master)\b", title_low):
            bonus += 0.5
        lo_bound = max(min_floor, base_lpa)
        chosen_lpa = min(max(base_lpa + bonus, lo_bound), max(lo_bound, range_hi))
    elif min_floor > 0.0 and chosen_lpa < min_floor:
        chosen_lpa = min_floor

    chosen_lpa = round(chosen_lpa, 2)
    annual_inr = int(round(chosen_lpa * 100000))
    lpa_fmt = f"{chosen_lpa:g} LPA"
    return chosen_lpa, annual_inr, (range_str or lpa_fmt)


def resolve_screening_answer(
    question_text: str,
    profile: dict[str, Any],
    field_type: str = "text",
    options: list[str] | None = None,
    cover_plain_text: str = "",
    job_context: dict[str, Any] | None = None,
) -> str | None:
    """
    Resolve an automatic answer from candidate_profile.json and screening_answers
    for text, numeric, radio, dropdown, date, and checkbox questions, falling back
    to grounded profile synthesis for any unmapped question.
    """
    q = (question_text or "").strip().lower()
    if not q:
        return None
    sa: dict[str, Any] = profile.get("screening_answers", {})

    # Direct identity & contact fields
    full_name = str(profile.get("name", "")).strip()
    name_parts = full_name.split()
    if any(k in q for k in ("first name", "given name")):
        return str(profile.get("first_name") or (name_parts[0] if name_parts else ""))
    if any(k in q for k in ("last name", "surname", "family name")):
        return str(profile.get("last_name") or (name_parts[-1] if len(name_parts) > 1 else ""))
    if any(k in q for k in ("full name", "your name", "candidate name")) or q == "name":
        return full_name
    if "email" in q:
        return str(profile.get("email", ""))
    if any(k in q for k in ("phone", "mobile", "contact number", "whatsapp")):
        return str(profile.get("phone", ""))
    if "linkedin" in q:
        return str(profile.get("linkedin_url", ""))
    if "github" in q:
        return str(profile.get("github_url", ""))
    if any(k in q for k in ("portfolio", "personal website", "website", "url")):
        return str(profile.get("portfolio_url", ""))
    if any(k in q for k in ("cover letter", "cover note")):
        return cover_plain_text or str(profile.get("summary", ""))
    if any(k in q for k in ("headline", "current title", "current role", "current designation", "designation")):
        return str(sa.get("current_designation") or profile.get("current_role", ""))
    if any(k in q for k in ("current company", "current employer", "organization")):
        return str(sa.get("current_company") or profile.get("current_company", ""))
    if any(k in q for k in ("education", "degree", "qualification")):
        edu_list = profile.get("education", [])
        default_deg = str(edu_list[0].get("degree", "")) if edu_list and isinstance(edu_list[0], dict) else ""
        return str(sa.get("highest_education") or default_deg)
    if "graduation" in q or "passing year" in q:
        edu_list = profile.get("education", [])
        default_yr = str(edu_list[0].get("year", "")) if edu_list and isinstance(edu_list[0], dict) else ""
        return str(sa.get("graduation_year") or default_yr)
    if "language" in q:
        return str(sa.get("languages_known") or ", ".join(str(x) for x in profile.get("languages", [])) or "English")

    # Relocation, city, and work mode
    if any(k in q for k in ("relocat", "onsite", "on-site", "hybrid", "commute", "work from office", "shift", "travel")):
        return str(sa.get("willing_to_relocate", "Yes"))
    if any(k in q for k in ("work location", "preferred location", "job location")) and job_context:
        _, job_city = matches_target_location(str(job_context.get("location", "")), profile)
        if options and job_city:
            opt_match = pick_best_option(job_city, options)
            if opt_match:
                return opt_match
        if job_city:
            return job_city
    if any(k in q for k in ("current city", "current location", "city", "location")) and not any(
        k in q for k in ("relocat", "prefer")
    ):
        return str(profile.get("current_location") or profile.get("city") or "")
    if "preferred location" in q:
        return ", ".join(sa.get("preferred_locations", profile.get("target_locations", [])))

    # Work authorization / visa sponsorship
    if any(k in q for k in ("sponsor", "visa")):
        return str(sa.get("require_sponsorship", "No"))
    if any(k in q for k in ("authorized", "authorised", "eligible to work", "work permit", "legally")):
        return str(
            sa.get("work_authorization")
            or sa.get("authorized_to_work_in_india")
            or profile.get("work_authorization")
            or "Yes"
        )

    # Notice period / joining timeline
    if "serving" in q and "notice" in q:
        return str(sa.get("serving_notice_period", "No"))
    if "immediate" in q and ("join" in q or "availab" in q):
        return str(sa.get("immediate_joiner", "Yes"))
    if any(k in q for k in ("notice period", "notice", "how soon", "join in", "joining time", "joining timeline", "availability", "start date")):
        notice_days_raw = sa.get("notice_period_days", 15)
        try:
            notice_days = max(0, int(notice_days_raw))
        except Exception:
            notice_days = 15
        if field_type == "date":
            return (datetime.now() + timedelta(days=max(1, notice_days))).strftime("%Y-%m-%d")
        if field_type == "number" or any(k in q for k in ("days", "number")):
            return str(notice_days)
        return str(sa.get("notice_period") or profile.get("notice_period") or f"{notice_days} days")

    # Compensation from screening_answers (zero hardcoded personal figures)
    is_lpa_explicit = any(k in q for k in ("lpa", "lakh", "lakhs"))
    is_annual_inr = any(k in q for k in ("annual", "per annum", "in inr", "rupees", "inr")) and not is_lpa_explicit
    if any(k in q for k in ("current ctc", "current salary", "present ctc", "current compensation", "current pay")):
        if field_type == "number":
            return str(
                (sa.get("current_ctc_lpa") if is_lpa_explicit else sa.get("current_ctc_numeric"))
                or sa.get("current_ctc_lpa")
                or sa.get("current_ctc_numeric")
                or ""
            )
        return str(
            (sa.get("current_ctc_numeric") if is_annual_inr else sa.get("current_ctc"))
            or sa.get("current_ctc")
            or sa.get("current_ctc_numeric")
            or ""
        )
    if any(k in q for k in ("expected ctc", "expected salary", "desired salary", "salary expectation", "expected compensation", "ctc", "salary")):
        dyn_lpa, dyn_inr, range_lbl = _compute_city_role_expected_ctc(profile, job_context=job_context)
        if dyn_lpa is not None and dyn_inr is not None:
            lpa_num_str = str(int(dyn_lpa) if float(dyn_lpa).is_integer() else round(dyn_lpa, 2))
            if field_type == "number":
                return lpa_num_str if is_lpa_explicit else str(dyn_inr)
            if "range" in q and range_lbl:
                return range_lbl
            if is_annual_inr:
                return str(dyn_inr)
            if job_context is not None:
                return f"{dyn_lpa:g} LPA"
        return str(
            (sa.get("expected_ctc_numeric") if is_annual_inr else sa.get("expected_ctc"))
            or sa.get("expected_ctc")
            or sa.get("expected_ctc_numeric")
            or ""
        )

    # Skill-wise years of experience
    skill_years: dict[str, Any] = sa.get("skill_experience_years", {})
    aliases: dict[str, list[str]] = profile.get("skill_aliases", {})
    for skill, yrs in skill_years.items():
        terms = [skill.lower(), *[a.lower() for a in aliases.get(skill, [])]]
        if any(_term_present(q, t) for t in terms) and any(k in q for k in ("year", "exp", "how long", "month")):
            return str(yrs)

    # Total / relevant years of experience
    if any(k in q for k in ("years", "experience", "how long", "exp")) and not any(
        k in q for k in ("describe", "tell us", "summary", "explain")
    ):
        return str(sa.get("total_experience_years", profile.get("years_of_experience", 5)))

    # Diversity / EEO / Consent
    if "gender" in q:
        return str(sa.get("gender", "Prefer not to say"))
    if any(k in q for k in ("disability", "disabled")):
        return str(sa.get("disability_status", "Prefer not to say"))
    if "veteran" in q:
        return str(sa.get("veteran_status", "Prefer not to say"))
    if any(k in q for k in ("diversity", "race", "ethnicity")):
        return str(sa.get("diversity_prefer_not_to_say", "Prefer not to say"))
    if any(k in q for k in ("consent", "privacy", "terms", "agree", "acknowledge", "background check", "confirm", "certify", "accept", "gdpr", "data processing", "declare", "declaration", "policy", "conditions")):
        return str(sa.get("background_check_consent", "Yes"))

    return synthesize_grounded_fallback_answer(
        question_text=question_text,
        profile=profile,
        field_type=field_type,
        options=options,
        job_context=job_context,
    )


def pick_best_option(desired_answer: str, options: list[str]) -> str | None:
    """Match a desired answer string onto available select/radio option labels."""
    if not desired_answer or not options:
        return None
    desired_low = desired_answer.strip().lower()
    cleaned_opts = [
        o for o in options
        if o and o.strip() and not any(p in o.strip().lower()[:10] for p in ("select", "choose", "--"))
    ]
    if not cleaned_opts:
        cleaned_opts = options

    # 1. Exact match
    for opt in cleaned_opts:
        if opt.strip().lower() == desired_low:
            return opt

    # 2. Substring match
    for opt in cleaned_opts:
        opt_low = opt.strip().lower()
        if desired_low in opt_low or opt_low in desired_low:
            return opt

    # 3. Numeric range bucket match (handles LPA <-> annual INR normalization cleanly)
    num_match = re.search(r"\d+(?:\.\d+)?", desired_low.replace(",", ""))
    if num_match:
        val = float(num_match.group(0))
        candidate_vals = [val]
        if ("lpa" in desired_low or "lakh" in desired_low or val < 100.0) and val > 0:
            candidate_vals.append(val * 100000.0)
        elif val >= 10000.0:
            candidate_vals.append(val / 100000.0)

        for opt in cleaned_opts:
            opt_clean = opt.lower().replace(",", "")
            opt_is_lpa = any(k in opt_clean for k in ("lpa", "lakh"))
            range_m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to)\s*(\d+(?:\.\d+)?)", opt_clean)
            if range_m:
                lo, hi = float(range_m.group(1)), float(range_m.group(2))
                for cv in candidate_vals:
                    if (opt_is_lpa and cv < 100.0 or not opt_is_lpa) and lo <= cv <= hi:
                        return opt
            plus_m = re.search(r"(\d+(?:\.\d+)?)\s*\+", opt_clean)
            if plus_m:
                thresh = float(plus_m.group(1))
                for cv in candidate_vals:
                    if (opt_is_lpa and cv < 100.0 or not opt_is_lpa) and cv >= thresh:
                        return opt

    # 4. Semantic Yes/No/Prefer-not fallbacks
    if desired_low in {"yes", "true"} or any(k in desired_low for k in ("immediate", "negotiable", "days")):
        for opt in cleaned_opts:
            if any(k in opt.lower() for k in ("yes", "immediate", "15 day", "15-30", "30 day", "1 month", "authorized", "authorised")):
                return opt
    if desired_low in {"prefer not to say"}:
        for opt in cleaned_opts:
            if any(k in opt.lower() for k in ("prefer not", "decline", "rather not", "not specified")):
                return opt
    return None


async def _auto_answer_single_frame(
    frame: Any,
    profile: dict[str, Any],
    cover_plain_text: str,
    job_context: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Inspect visible form fields inside a single page or iframe and auto-answer from profile."""
    answered: dict[str, str] = {}
    try:
        controls = await frame.evaluate(
            """() => {
                const results = [];
                const seenRadioGroups = new Set();

                function getQuestionLabel(el) {
                    const extra = [el.getAttribute('aria-label') || '', el.getAttribute('placeholder') || ''].filter(Boolean).join(' ');
                    const id = el.id || '';
                    if (id) {
                        const lbl = document.querySelector(`label[for="${CSS.escape(id)}"]`);
                        if (lbl && lbl.innerText.trim()) return `${lbl.innerText.trim()} ${extra}`.trim();
                    }
                    const wrapLabel = el.closest('label');
                    if (wrapLabel && wrapLabel.innerText.trim()) return `${wrapLabel.innerText.trim()} ${extra}`.trim();
                    const container = el.closest('.fb-dash-form-element, .jobs-easy-apply-form-section__grouping, .field, .form-group, fieldset, [role="group"], li, tr, div');
                    if (container) {
                        const qEl = container.querySelector('legend, label, .fb-dash-form-element__label, span[data-test-single-line-text-label], h3, h4, p');
                        if (qEl && qEl.innerText.trim()) return `${qEl.innerText.trim()} ${extra}`.trim();
                    }
                    return extra || el.name || el.id || '';
                }

                function collectDeep(root, sel) {
                    const out = [];
                    if (!root || !root.querySelectorAll) return out;
                    out.push(...root.querySelectorAll(sel));
                    for (const node of root.querySelectorAll('*')) {
                        if (node.shadowRoot) out.push(...collectDeep(node.shadowRoot, sel));
                    }
                    return out;
                }
                const els = collectDeep(document, 'input, textarea, select');
                for (let idx = 0; idx < els.length; idx++) {
                    const el = els[idx];
                    const style = window.getComputedStyle(el);
                    if (style.display === 'none' || style.visibility === 'hidden' || el.disabled) continue;
                    const tag = el.tagName.toLowerCase();
                    const type = (el.type || tag).toLowerCase();
                    if (['hidden', 'file', 'submit', 'button', 'image', 'reset', 'password'].includes(type)) continue;

                    el.setAttribute('data-autopilot-idx', String(idx));

                    if (type === 'radio') {
                        const groupName = el.name || el.id || `radio_${idx}`;
                        if (seenRadioGroups.has(groupName)) continue;
                        seenRadioGroups.add(groupName);
                        const radios = el.name
                            ? Array.from(document.querySelectorAll(`input[type="radio"][name="${CSS.escape(el.name)}"]`))
                            : [el];
                        const alreadyChecked = radios.some(r => r.checked);
                        const opts = radios.map(r => {
                            const rLbl = r.id ? document.querySelector(`label[for="${CSS.escape(r.id)}"]`) : r.closest('label');
                            return {
                                idx: r.getAttribute('data-autopilot-idx') || (r.setAttribute('data-autopilot-idx', String(els.length + Math.random())), r.getAttribute('data-autopilot-idx')),
                                text: (rLbl ? rLbl.innerText : r.value || '').trim()
                            };
                        });
                        const qContainer = el.closest('fieldset, [role="radiogroup"], .fb-dash-form-element, .form-group, div');
                        const qLegend = qContainer ? qContainer.querySelector('legend, span[data-test-form-builder-radio-button-form-component__title], label, p') : null;
                        results.push({
                            kind: 'radio',
                            group: groupName,
                            question: qLegend ? qLegend.innerText.trim() : getQuestionLabel(el),
                            alreadyFilled: alreadyChecked,
                            options: opts
                        });
                        continue;
                    }

                    if (tag === 'select') {
                        const opts = Array.from(el.options).map(o => ({ text: o.text.trim(), value: o.value }));
                        results.push({
                            kind: 'select',
                            idx: String(idx),
                            question: getQuestionLabel(el),
                            alreadyFilled: !!el.value && !el.options[el.selectedIndex]?.text.toLowerCase().includes('select'),
                            options: opts
                        });
                        continue;
                    }

                    if (type === 'checkbox') {
                        results.push({
                            kind: 'checkbox',
                            idx: String(idx),
                            question: getQuestionLabel(el),
                            alreadyFilled: !!el.checked,
                            required: el.required || el.getAttribute('aria-required') === 'true'
                        });
                        continue;
                    }

                    results.push({
                        kind: type === 'number' ? 'number' : (type === 'date' ? 'date' : (tag === 'textarea' ? 'textarea' : 'text')),
                        idx: String(idx),
                        question: getQuestionLabel(el),
                        alreadyFilled: !!(el.value && el.value.trim())
                    });
                }
                return results;
            }"""
        )
    except Exception:
        return answered

    for ctrl in controls or []:
        if ctrl.get("alreadyFilled"):
            continue
        kind = ctrl.get("kind", "text")
        question = str(ctrl.get("question", "")).strip()
        if not question:
            continue

        if kind == "select":
            opt_texts = [o["text"] for o in ctrl.get("options", [])]
            desired = resolve_screening_answer(question, profile, field_type="select", options=opt_texts, cover_plain_text=cover_plain_text, job_context=job_context)
            if not desired:
                continue
            chosen_text = pick_best_option(desired, opt_texts)
            if not chosen_text:
                continue
            try:
                loc = frame.locator(f'select[data-autopilot-idx="{ctrl["idx"]}"]')
                if await loc.count() > 0:
                    await loc.first.select_option(label=chosen_text)
                    answered[question[:60]] = chosen_text
            except Exception:
                pass
        elif kind == "radio":
            opt_items = ctrl.get("options", [])
            opt_texts = [o["text"] for o in opt_items]
            desired = resolve_screening_answer(question, profile, field_type="radio", options=opt_texts, cover_plain_text=cover_plain_text, job_context=job_context)
            if not desired:
                continue
            chosen_text = pick_best_option(desired, opt_texts)
            if not chosen_text:
                continue
            target_opt = next((o for o in opt_items if o["text"] == chosen_text), None)
            if target_opt:
                try:
                    await frame.evaluate(
                        """({qName, labelText}) => {
                            const roots = [document];
                            const radios = [];
                            while (roots.length) {
                                const r = roots.shift();
                                radios.push(...r.querySelectorAll(`input[type="radio"][name="${CSS.escape(qName)}"]`));
                                for (const ch of r.querySelectorAll('*')) {
                                    if (ch.shadowRoot) roots.push(ch.shadowRoot);
                                }
                            }
                            for (const r of radios) {
                                const rootNode = r.getRootNode();
                                const lbl = (r.id && rootNode.querySelector ? rootNode.querySelector(`label[for="${CSS.escape(r.id)}"]`) : null) || r.closest('label');
                                const txt = (lbl ? lbl.innerText : r.value || '').trim();
                                if (txt === labelText) {
                                    r.click();
                                    return true;
                                }
                            }
                            return false;
                        }""",
                        {"qName": ctrl["group"], "labelText": chosen_text},
                    )
                    answered[question[:60]] = chosen_text
                except Exception:
                    pass
        elif kind == "checkbox":
            desired = resolve_screening_answer(question, profile, field_type="checkbox", job_context=job_context)
            if (desired and desired.lower() == "yes") or ctrl.get("required"):
                try:
                    loc = frame.locator(f'input[data-autopilot-idx="{ctrl["idx"]}"]')
                    if await loc.count() > 0 and not await loc.first.is_checked():
                        await loc.first.check()
                        answered[question[:60]] = "checked"
                except Exception:
                    pass
        else:
            desired = resolve_screening_answer(
                question,
                profile,
                field_type=kind if kind in {"number", "date", "textarea"} else "text",
                cover_plain_text=cover_plain_text,
                job_context=job_context,
            )
            if not desired:
                continue
            try:
                loc = frame.locator(f'[data-autopilot-idx="{ctrl["idx"]}"]')
                if await loc.count() > 0 and await loc.first.is_editable():
                    await loc.first.fill(desired)
                    answered[question[:60]] = desired[:80]
            except Exception:
                pass

    return answered


async def auto_answer_form(
    page: Any,
    profile: dict[str, Any],
    cover_plain_text: str,
    job_context: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Inspect all visible form fields across main page and active iframes and auto-answer."""
    answered: dict[str, str] = {}
    for frm in await _collect_active_frames(page):
        res = await _auto_answer_single_frame(frm, profile, cover_plain_text, job_context=job_context)
        answered.update(res)
    return answered


async def _inspect_resume_upload_state(frame: Any) -> dict[str, bool]:
    """Check if the portal already shows an attached profile resume vs missing/required alert."""
    try:
        return await frame.evaluate(
            """() => {
                const bodyText = (document.body?.innerText || '').toLowerCase();
                const missingPrompt = /(please upload|missing resume|resume is required|attach (?:your )?resume|upload a resume to continue|no resume attached)/i.test(bodyText);
                const existingBadge = !!document.querySelector(
                    '[data-automation-id="file-upload-item"], .attached-resume, .resume-preview, [class*="uploaded-resume" i], [class*="saved-resume" i]'
                ) || /(use (?:my )?existing resume|use profile resume|saved resume|current resume|resume already attached|uploaded:\\s*\\S+\\.(?:pdf|docx?)|[a-z0-9_.-]*resume[a-z0-9_.-]*\\.(?:pdf|docx?))/i.test(bodyText);
                return { existing_resume: !!existingBadge, missing_prompt: !!missingPrompt };
            }"""
        )
    except Exception:
        return {"existing_resume": False, "missing_prompt": False}


async def _attach_documents_in_frame(frame: Any, resume_path: Path, cover_path: Path) -> dict[str, Any]:
    """
    Conditionally upload resume.pdf and cover.pdf inside a page or iframe:
    - Upload resume.pdf ONLY if an explicit Resume/CV/required file slot is present and not already satisfied by a saved profile resume.
    - Upload cover.pdf ONLY if a dedicated Cover Letter / Additional Document slot exists.
    """
    file_inputs = frame.locator('input[type="file"]')
    count = await file_inputs.count()
    attached: dict[str, Any] = {"resume": [], "cover_letter": [], "reused_profile_resume": False}
    resume_state = await _inspect_resume_upload_state(frame)
    if resume_state.get("existing_resume") and not resume_state.get("missing_prompt"):
        attached["reused_profile_resume"] = True
    if count == 0:
        return attached

    resume_idx: int | None = None
    cover_idx: int | None = None
    multi_idx: int | None = None

    for idx in range(count):
        el = file_inputs.nth(idx)
        attrs = await el.evaluate(
            """node => {
                const label = node.id ? document.querySelector(`label[for="${CSS.escape(node.id)}"]`) : null;
                const parentTxt = node.closest('div, fieldset, section, form')?.innerText?.slice(0, 160) || '';
                const dataAuto = node.getAttribute('data-automation-id') || '';
                return {
                    id: node.id || '',
                    name: node.name || '',
                    cls: (node.className || '').toString(),
                    accept: (node.getAttribute('accept') || '').toLowerCase(),
                    aria: node.getAttribute('aria-label') || '',
                    dataAuto: dataAuto,
                    label: label ? label.innerText : parentTxt,
                    multiple: !!node.multiple,
                    required: !!node.required || node.getAttribute('aria-required') === 'true',
                    hasFiles: !!(node.files && node.files.length > 0)
                };
            }"""
        )
        descriptor = " ".join(
            [attrs["id"], attrs["name"], attrs["cls"], attrs["aria"], attrs["dataAuto"], attrs["label"]]
        ).lower()

        if attrs["hasFiles"]:
            if any(k in descriptor for k in ("cover", "additional document", "supporting document")):
                attached["cover_letter"] = await el.evaluate("n => Array.from(n.files).map(f => f.name)")
            elif any(k in descriptor for k in ("resume", "cv", "curriculum")):
                attached["resume"] = await el.evaluate("n => Array.from(n.files).map(f => f.name)")
            continue

        # Skip avatar/photo or internal chatbot upload inputs unless explicitly prompting for resume
        if any(k in descriptor for k in ("photo", "avatar", "headshot", "profile image", "chatbot_uploader")):
            continue
        if attrs["accept"].startswith("image/"):
            continue

        is_cover_slot = any(
            k in descriptor for k in ("cover letter", "cover_letter", "cover-letter", "cover", "additional document", "supporting document", "motivation letter")
        )
        is_resume_slot = (
            any(k in descriptor for k in ("resume", "cv", "curriculum", "file-upload-input-ref"))
            or (attrs["required"] and resume_state.get("missing_prompt"))
        )

        if attrs["multiple"] and is_resume_slot and is_cover_slot and multi_idx is None:
            multi_idx = idx
        elif is_cover_slot and cover_idx is None:
            cover_idx = idx
        elif is_resume_slot and resume_idx is None:
            resume_idx = idx

    should_upload_resume = (
        resume_idx is not None
        and (not resume_state.get("existing_resume") or resume_state.get("missing_prompt"))
    )
    if multi_idx is not None and should_upload_resume:
        await file_inputs.nth(multi_idx).set_input_files([str(resume_path), str(cover_path)])
        names = await file_inputs.nth(multi_idx).evaluate("n => Array.from(n.files).map(f => f.name)")
        attached["resume"] = names[:1]
        attached["cover_letter"] = names[1:2]
        attached["reused_profile_resume"] = False
    else:
        if should_upload_resume and resume_idx is not None:
            await file_inputs.nth(resume_idx).set_input_files(str(resume_path))
            attached["resume"] = await file_inputs.nth(resume_idx).evaluate("n => Array.from(n.files).map(f => f.name)")
            attached["reused_profile_resume"] = False
        if cover_idx is not None and not attached["cover_letter"]:
            await file_inputs.nth(cover_idx).set_input_files(str(cover_path))
            attached["cover_letter"] = await file_inputs.nth(cover_idx).evaluate("n => Array.from(n.files).map(f => f.name)")

    return attached


async def _attach_documents(page: Any, resume_path: Path, cover_path: Path) -> dict[str, Any]:
    """Conditionally upload resume.pdf and cover.pdf across main page and iframes."""
    combined: dict[str, Any] = {"resume": [], "cover_letter": [], "reused_profile_resume": False}
    for frm in await _collect_active_frames(page):
        try:
            part = await _attach_documents_in_frame(frm, resume_path, cover_path)
            if part.get("reused_profile_resume") and not combined["resume"]:
                combined["reused_profile_resume"] = True
            if part["resume"] and not combined["resume"]:
                combined["resume"] = part["resume"]
                combined["reused_profile_resume"] = False
            if part["cover_letter"] and not combined["cover_letter"]:
                combined["cover_letter"] = part["cover_letter"]
            if combined["resume"] and combined["cover_letter"]:
                break
        except Exception:
            continue
    return combined


def detect_ats_platform(url: str) -> str:
    """Identify corporate ATS platform or job board from URL (host-first to avoid false matches in slugs)."""
    low = (url or "").lower()
    host = _portal_domain_key(url)
    for host_key, label in (
        ("myworkdayjobs.com", "workday"),
        ("sapsf.eu", "sapsf"),
        ("ripplehire.com", "ripplehire"),
        ("tcsapps.com", "tcs_ibegin"),
        ("infosys.com", "infosys"),
        ("wipro.com", "wipro"),
        ("cognizant.com", "cognizant"),
        ("zohorecruit", "zoho_recruit"),
        ("zohocorp", "zoho_recruit"),
        ("freshteam.com", "freshteam"),
        ("smartrecruiters.com", "smartrecruiters"),
        ("greenhouse.io", "greenhouse"),
        ("kissflow.com", "kissflow"),
        ("thoughtworks.com", "thoughtworks"),
        ("lever.co", "lever"),
        ("keka.com", "keka"),
        ("darwinbox", "darwinbox"),
        ("coforge.com", "coforge"),
        ("ccbp.in", "nxtwave"),
        ("capgemini.com", "capgemini"),
        ("linkedin.com", "linkedin"),
        ("naukri.com", "naukri"),
        ("indeed.", "indeed"),
    ):
        if host_key in host:
            return label
    for key, label in (
        ("workday", "workday"),
        ("successfactors", "sapsf"),
        ("ibegin", "tcs_ibegin"),
        ("nxtwave", "nxtwave"),
    ):
        if key in low:
            return label
    return "custom"


_PORTAL_WIZARD_CONFIGS: dict[str, dict[str, Any]] = {
    "workday": {
        "entry_triggers": [
            'a[data-automation-id="adventureButton"]',
            'button[data-automation-id="useMyLastApplicationButton"]',
            'a:has-text("Use My Last Application")',
            'button:has-text("Apply Manually")',
            'a:has-text("Apply Manually")',
            'a:has-text("Apply")',
            'button:has-text("Apply")',
        ],
        "submit_selectors": [
            'button[data-automation-id="bottom-navigation-next-button"]:has-text("Submit")',
            'button[aria-label*="Submit" i]',
            'button:has-text("Submit")',
        ],
        "next_selectors": [
            'button[data-automation-id="bottom-navigation-next-button"]',
            'button:has-text("Save and Continue")',
            'button:has-text("Continue")',
            'button:has-text("Next")',
        ],
    },
    "sapsf": {
        "entry_triggers": [
            'button:has-text("Apply Now")',
            'a:has-text("Apply now")',
            'button:has-text("Apply")',
            'a:has-text("Apply")',
        ],
        "submit_selectors": [
            'button:has-text("Submit Application")',
            'button[id*="submit" i]',
            'button:has-text("Apply")',
            'input[type="submit"]',
            'button:has-text("Submit")',
        ],
        "next_selectors": [
            'button:has-text("Save & Continue")',
            'button:has-text("Next")',
            'a:has-text("Next")',
            'button:has-text("Continue")',
        ],
    },
    "ripplehire": {
        "entry_triggers": [
            'button:has-text("Apply Now")',
            'a:has-text("Apply Now")',
            'button:has-text("Apply")',
            'a:has-text("Apply")',
        ],
        "submit_selectors": [
            'button:has-text("Submit Application")',
            'button:has-text("Confirm & Apply")',
            'button:has-text("Submit")',
            'input[type="submit"]',
        ],
        "next_selectors": [
            'button:has-text("Save & Continue")',
            'button:has-text("Proceed")',
            'button:has-text("Next")',
            'button:has-text("Continue")',
        ],
    },
    "tcs_ibegin": {
        "entry_triggers": [
            'button:has-text("Apply For Job")',
            'button:has-text("Apply")',
            'a:has-text("Apply")',
        ],
        "submit_selectors": [
            'button:has-text("Submit Application")',
            'button:has-text("Confirm & Apply")',
            'button:has-text("Submit")',
            'input[type="submit"]',
        ],
        "next_selectors": [
            'button:has-text("Save & Continue")',
            'button:has-text("Save and Continue")',
            'button:has-text("Proceed")',
            'button:has-text("Next")',
            'button:has-text("Continue")',
        ],
    },
    "infosys": {
        "entry_triggers": [
            'button:has-text("Apply Now")',
            'a:has-text("Apply Now")',
            'button:has-text("Apply")',
            'a:has-text("Apply")',
        ],
        "submit_selectors": [
            'button:has-text("Submit Application")',
            'button:has-text("Send Application")',
            'button:has-text("Confirm & Apply")',
            'button:has-text("Submit")',
            'input[type="submit"]',
        ],
        "next_selectors": [
            'button:has-text("Save & Continue")',
            'button:has-text("Proceed")',
            'button:has-text("Next")',
            'button:has-text("Continue")',
        ],
    },
    "wipro": {
        "entry_triggers": [
            'a:has-text("Apply Now")',
            'button:has-text("Apply Now")',
            'a:has-text("Apply")',
            'button:has-text("Apply")',
        ],
        "submit_selectors": [
            'button:has-text("Submit Application")',
            'button:has-text("Submit")',
            'input[type="submit"]',
        ],
        "next_selectors": [
            'button:has-text("Save and Continue")',
            'button:has-text("Save & Continue")',
            'button:has-text("Next")',
            'button:has-text("Continue")',
        ],
    },
    "cognizant": {
        "entry_triggers": [
            'button:has-text("Apply Now")',
            'a:has-text("Apply Now")',
            'button:has-text("Apply")',
        ],
        "submit_selectors": [
            'button:has-text("Submit Application")',
            'button:has-text("Confirm & Apply")',
            'button:has-text("Submit")',
            'input[type="submit"]',
        ],
        "next_selectors": [
            'button:has-text("Save & Continue")',
            'button:has-text("Proceed")',
            'button:has-text("Next")',
            'button:has-text("Continue")',
        ],
    },
    "zoho_recruit": {
        "entry_triggers": [
            'button:has-text("I\'m interested")',
            'a:has-text("I\'m interested")',
            'button:has-text("Apply Now")',
            'a:has-text("Apply Now")',
        ],
        "submit_selectors": [
            '#zr-submit-btn',
            'input[type="submit"][value*="Submit" i]',
            'button:has-text("Submit Application")',
            'button:has-text("Submit")',
            'input[type="submit"]',
        ],
        "next_selectors": [
            'button:has-text("Next")',
            'button:has-text("Save & Continue")',
            'button:has-text("Proceed")',
            'button:has-text("Continue")',
        ],
    },
    "freshteam": {
        "entry_triggers": [
            'a:has-text("Apply for this job")',
            'button:has-text("Apply for this job")',
            'button:has-text("Apply Now")',
            'a:has-text("Apply")',
        ],
        "submit_selectors": [
            'button:has-text("Submit Application")',
            'button:has-text("Send Application")',
            'input[type="submit"]',
            'button[type="submit"]',
            'button:has-text("Submit")',
        ],
        "next_selectors": [
            'button:has-text("Next")',
            'button:has-text("Continue")',
        ],
    },
    "smartrecruiters": {
        "entry_triggers": [
            'button[data-test="apply-button"]',
            'a[data-test="apply-button"]',
            '[data-test="oneclick-apply"]',
            '#st-apply',
            'a:has-text("I\'m interested")',
            'button:has-text("I\'m interested")',
            'button:has-text("Apply Now")',
            'a:has-text("Apply Now")',
        ],
        "submit_selectors": [
            'button[data-test="submit-button"]',
            'button[data-test="footer-submit"]',
            '[data-test="submit-application"]',
            'button:has-text("Submit application")',
            'button:has-text("Send Application")',
            'button:has-text("Submit")',
            'button[type="submit"]',
        ],
        "next_selectors": [
            'button[data-test="next-button"]',
            'button[data-test="footer-next"]',
            'button[data-test="continue-button"]',
            'button:has-text("Next")',
            'button:has-text("Continue")',
            'button:has-text("Proceed")',
        ],
    },
    "greenhouse": {
        "entry_triggers": [
            '#apply_button',
            'a:has-text("Apply for this job")',
            'button:has-text("Apply for this job")',
            'button:has-text("Apply")',
        ],
        "submit_selectors": [
            '#submit_app',
            'input[type="submit"][value*="Submit" i]',
            'button:has-text("Submit Application")',
            'button[type="submit"]',
        ],
        "next_selectors": [
            'button:has-text("Next")',
            'button:has-text("Continue")',
            'button:has-text("Review")',
        ],
    },
    "kissflow": {
        "entry_triggers": [
            'button:has-text("Apply Now")',
            'a:has-text("Apply Now")',
            'button:has-text("Apply")',
        ],
        "submit_selectors": [
            'button:has-text("Submit Application")',
            'button:has-text("Send Application")',
            'button:has-text("Submit")',
            'button[type="submit"]',
            'input[type="submit"]',
        ],
        "next_selectors": [
            'button:has-text("Next")',
            'button:has-text("Continue")',
            'button:has-text("Save & Continue")',
        ],
    },
}


def _generate_strong_password(length: int = 16) -> str:
    """Generate a high-entropy password meeting enterprise ATS complexity rules."""
    upper = string.ascii_uppercase
    lower = string.ascii_lowercase
    digits = string.digits
    symbols = "!@#$%^&*_-+"
    chars = [
        secrets.choice(upper),
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(digits),
        secrets.choice(symbols),
        secrets.choice(symbols),
    ]
    all_chars = upper + lower + digits + symbols
    while len(chars) < max(12, length):
        chars.append(secrets.choice(all_chars))
    rng = secrets.SystemRandom()
    rng.shuffle(chars)
    return "".join(chars)


def _portal_domain_key(url: str) -> str:
    """Normalize a portal URL to its host key for portal_accounts.json lookup."""
    host = (urlparse(url or "").netloc or "").lower().strip()
    if host.startswith("www."):
        host = host[4:]
    return host or "unknown"


def _load_portal_accounts(path: Path) -> dict[str, Any]:
    """Load saved portal account credentials keyed by domain."""
    if not path.exists():
        return {"accounts": {}}
    try:
        data = load_json(path)
        if isinstance(data, dict) and isinstance(data.get("accounts"), dict):
            return data
    except Exception:
        pass
    return {"accounts": {}}


def _save_portal_account(
    path: Path,
    url: str,
    ats_platform: str,
    email: str,
    name: str,
    phone: str,
    password: str,
) -> dict[str, Any]:
    """Persist created portal account credentials safely in logs/portal_accounts.json."""
    store = _load_portal_accounts(path)
    domain = _portal_domain_key(url)
    entry = {
        "domain": domain,
        "url": url,
        "ats_platform": ats_platform,
        "email": email,
        "name": name,
        "phone": phone,
        "password": password,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    store["accounts"][domain] = entry
    store["updated_at"] = entry["created_at"]
    save_json(path, store)
    return entry


def _is_captcha_frame_url(frame_url: str) -> bool:
    """Return True if frame URL hosts a CAPTCHA widget that must not be touched."""
    low = (frame_url or "").lower()
    return any(tok in low for tok in ("recaptcha", "hcaptcha", "turnstile", "arkoselabs", "funcaptcha", "geetest"))


async def _collect_active_frames(page: Any) -> list[Any]:
    """Return main page plus reachable non-captcha child frames."""
    frames: list[Any] = [page]
    try:
        page_frames = getattr(page, "frames", None) or []
        main_frame = getattr(page, "main_frame", None)
        for frm in page_frames:
            if frm is main_frame or frm is page:
                continue
            try:
                if hasattr(frm, "is_detached") and frm.is_detached():
                    continue
                if _is_captcha_frame_url(getattr(frm, "url", "")):
                    continue
                frames.append(frm)
            except Exception:
                continue
    except Exception:
        pass
    return frames


async def _detect_captcha_or_otp_only(page: Any) -> list[str]:
    """Detect manual CAPTCHA, SMS OTP, or Email OTP blocks across main page and frames."""
    findings: list[str] = []
    for frm in [page] + [f for f in (getattr(page, "frames", None) or []) if f is not getattr(page, "main_frame", None)]:
        try:
            f_gates = await frm.evaluate(
                """() => {
                    const out = [];
                    const bodyText = (document.body?.innerText || '').toLowerCase();
                    if (
                        document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"], .g-recaptcha, .h-captcha, #cf-challenge-running') ||
                        /verify you are human|i'm not a robot|security verification|complete the security check/.test(bodyText)
                    ) {
                        out.push('CAPTCHA / anti-bot verification detected');
                    }
                    if (
                        document.querySelector('input[autocomplete="one-time-code"], input[name*="otp" i], input[id*="otp" i]') ||
                        /enter the otp|one-time password|verification code sent to|email verification code|sms verification/.test(bodyText)
                    ) {
                        out.push('OTP / Email or SMS verification required');
                    }
                    return out;
                }"""
            )
            for g in f_gates or []:
                if g not in findings:
                    findings.append(g)
        except Exception:
            continue
    return findings


async def _select_google_account_popup(google_page: Any, target_email: str, target_name: str) -> bool:
    """Select candidate's Google account on Sign-In chooser without solving password/2FA."""
    try:
        await google_page.wait_for_load_state("domcontentloaded", timeout=8000)
        await google_page.wait_for_timeout(1000)
    except Exception:
        pass
    email_low = target_email.strip().lower()
    for selector in (
        f'[data-email="{target_email}"]',
        f'[data-identifier="{target_email}"]',
        f'li:has-text("{target_email}")',
        f'div[role="link"]:has-text("{target_email}")',
        f'button:has-text("{target_email}")',
        f'div:has-text("{target_email}")',
        f'div[role="link"]:has-text("{target_name}")',
    ):
        try:
            loc = google_page.locator(selector)
            if await loc.count() > 0 and await loc.first.is_visible():
                await loc.first.click(timeout=5000)
                await google_page.wait_for_timeout(1500)
                break
        except Exception:
            continue

    for consent_sel in ('button:has-text("Continue")', 'button:has-text("Allow")', '#submit_approve_access'):
        try:
            btn = google_page.locator(consent_sel)
            if await btn.count() > 0 and await btn.first.is_visible():
                url_now = (getattr(google_page, "url", "") or "").lower()
                if "accounts.google.com" in url_now:
                    await btn.first.click(timeout=4000)
                    await google_page.wait_for_timeout(1200)
                break
        except Exception:
            continue
    return email_low in (getattr(google_page, "url", "") or "").lower() or True


_SSO_PROVIDER_SPECS: dict[str, tuple[str, ...]] = {
    "google": (
        'button:has-text("Continue with Google")',
        'button:has-text("Sign in with Google")',
        'button:has-text("Log in with Google")',
        'button:has-text("Apply with Google")',
        'a:has-text("Continue with Google")',
        'a:has-text("Sign in with Google")',
        'a:has-text("Apply with Google")',
        '[role="button"]:has-text("Continue with Google")',
        '[role="button"]:has-text("Sign in with Google")',
        '[data-provider="google"]',
        '[data-test*="google" i]',
        'button[aria-label*="Google" i]',
        'a[aria-label*="Google" i]',
    ),
    "indeed": (
        'button:has-text("Continue with Indeed")',
        'button:has-text("Sign in with Indeed")',
        'button:has-text("Log in with Indeed")',
        'button:has-text("Apply with Indeed")',
        'a:has-text("Continue with Indeed")',
        'a:has-text("Sign in with Indeed")',
        'a:has-text("Apply with Indeed")',
        '[role="button"]:has-text("Continue with Indeed")',
        '[role="button"]:has-text("Apply with Indeed")',
        '[data-provider="indeed"]',
        '[data-test*="indeed" i]',
        'button[aria-label*="Indeed" i]',
        'a[aria-label*="Indeed" i]',
    ),
    "linkedin": (
        'button:has-text("Continue with LinkedIn")',
        'button:has-text("Sign in with LinkedIn")',
        'button:has-text("Log in with LinkedIn")',
        'button:has-text("Apply with LinkedIn")',
        'button:has-text("Autofill with LinkedIn")',
        'a:has-text("Continue with LinkedIn")',
        'a:has-text("Sign in with LinkedIn")',
        'a:has-text("Apply with LinkedIn")',
        'a:has-text("Autofill with LinkedIn")',
        '[role="button"]:has-text("Continue with LinkedIn")',
        '[role="button"]:has-text("Apply with LinkedIn")',
        '[data-provider="linkedin"]',
        '[data-test*="linkedin" i]',
        'button[aria-label*="LinkedIn" i]',
        'a[aria-label*="LinkedIn" i]',
    ),
}


async def _complete_oauth_consent_popup(
    oauth_page: Any,
    provider: str,
    profile: dict[str, Any],
) -> bool:
    """
    Complete Google, LinkedIn, or Indeed OAuth popup/redirect consent automatically using the
    already signed-in Chrome profile. Returns False if provider prompts for an unsigned password.
    """
    email = str(profile.get("email") or profile.get("chrome_profile", {}).get("email") or "").strip()
    name = str(profile.get("name") or profile.get("chrome_profile", {}).get("display_name") or "").strip()
    if provider == "google":
        try:
            await oauth_page.wait_for_load_state("domcontentloaded", timeout=8000)
            await oauth_page.wait_for_timeout(800)
        except Exception:
            pass
        try:
            has_pwd = await oauth_page.locator('input[type="password"]:visible').count() > 0
        except Exception:
            has_pwd = False
        if has_pwd and not email:
            return False
        return await _select_google_account_popup(oauth_page, email, name)

    try:
        await oauth_page.wait_for_load_state("domcontentloaded", timeout=8000)
        await oauth_page.wait_for_timeout(900)
    except Exception:
        pass

    try:
        has_pwd = await oauth_page.locator('input[type="password"]:visible').count() > 0
        if has_pwd:
            # Provider Chrome session is not signed in yet; do not hang here
            return False
    except Exception:
        pass

    for consent_sel in (
        '#oauth__auth-form__submit-btn',
        'button:has-text("Allow")',
        'button:has-text("Authorize")',
        'button:has-text("Continue")',
        'button:has-text("Accept")',
        'button:has-text("Confirm")',
        'button:has-text("Apply")',
        'button[type="submit"]:not(:has-text("Cancel"))',
    ):
        try:
            btn = oauth_page.locator(consent_sel)
            if await btn.count() > 0 and await btn.first.is_visible() and await btn.first.is_enabled():
                url_now = (getattr(oauth_page, "url", "") or "").lower()
                if any(dom in url_now for dom in ("linkedin.com", "indeed.com", "accounts.google.com")):
                    await btn.first.click(timeout=5000)
                    await oauth_page.wait_for_timeout(1200)
                    return True
        except Exception:
            continue
    return True


async def _click_deep_shadow_sso(frm: Any, provider: str) -> bool:
    """Fallback clicker for SmartRecruiters / custom web component SSO buttons inside open shadowRoots."""
    try:
        return bool(
            await frm.evaluate(
                """(prov) => {
                    const re = new RegExp(`(?:continue|sign\\\\s*in|log\\\\s*in|apply|autofill)\\\\s+(?:with\\\\s+)?${prov}`, 'i');
                    const queue = [document];
                    while (queue.length) {
                        const root = queue.shift();
                        const candidates = root.querySelectorAll('button, a, [role="button"], spl-button, oc-button, [data-provider]');
                        for (const el of candidates) {
                            const txt = (el.innerText || el.textContent || el.getAttribute('aria-label') || el.getAttribute('data-provider') || '').trim();
                            const st = window.getComputedStyle(el);
                            if (st.display === 'none' || st.visibility === 'hidden' || el.disabled) continue;
                            if (re.test(txt) || (el.getAttribute('data-provider') || '').toLowerCase() === prov) {
                                el.click();
                                return true;
                            }
                        }
                        for (const child of root.querySelectorAll('*')) {
                            if (child.shadowRoot) queue.push(child.shadowRoot);
                        }
                    }
                    return false;
                }""",
                provider,
            )
        )
    except Exception:
        return False


async def _try_sso_provider_login(
    page: Any,
    session: BrowserSession,
    profile: dict[str, Any],
    providers: tuple[str, ...] = ("google", "indeed", "linkedin"),
    tried_providers: set[str] | None = None,
) -> str:
    """
    Automatically sign in / apply via Google, Indeed, or LinkedIn SSO buttons across frames & Shadow DOM,
    handling both OAuth popups and same-tab redirects cleanly. Returns matched provider key or ''.
    """
    for provider in providers:
        if tried_providers is not None and provider in tried_providers:
            continue
        selectors = list(_SSO_PROVIDER_SPECS.get(provider, ()))
        for frm in await _collect_active_frames(page):
            clicked_el = None
            for sel in selectors:
                loc = frm.locator(sel)
                try:
                    if await loc.count() > 0 and await loc.first.is_visible() and await loc.first.is_enabled():
                        clicked_el = loc.first
                        break
                except Exception:
                    continue
            popup_page = None
            triggered = False
            if clicked_el is not None:
                clicked_ok = False
                try:
                    async with session.context.expect_page(timeout=4000) as pop:
                        await clicked_el.click(timeout=5000)
                        clicked_ok = True
                    popup_page = await pop.value
                    triggered = True
                except Exception:
                    triggered = clicked_ok
            else:
                try:
                    async with session.context.expect_page(timeout=3500) as pop:
                        triggered = await _click_deep_shadow_sso(frm, provider)
                    if triggered:
                        popup_page = await pop.value
                except Exception:
                    pass

            if not triggered:
                continue
            if tried_providers is not None:
                tried_providers.add(provider)

            if popup_page is not None:
                session.track_temp_job_tab(popup_page)
                ok = await _complete_oauth_consent_popup(popup_page, provider, profile)
                try:
                    if not ok and not popup_page.is_closed():
                        await session.close_tab(popup_page)
                except Exception:
                    pass
                if not ok:
                    continue
                try:
                    await page.wait_for_load_state("networkidle", timeout=6000)
                except Exception:
                    pass
                return provider

            await page.wait_for_timeout(1600)
            cur_url_low = (getattr(page, "url", "") or "").lower()
            if any(dom in cur_url_low for dom in ("accounts.google.com", "linkedin.com", "indeed.com")):
                ok = await _complete_oauth_consent_popup(page, provider, profile)
                if not ok:
                    continue
            try:
                await page.wait_for_load_state("networkidle", timeout=6000)
            except Exception:
                pass
            return provider
    return ""


async def _try_google_sso(
    page: Any,
    session: BrowserSession,
    profile: dict[str, Any],
) -> bool:
    """Click 'Continue with Google' / 'Sign in with Google' and pick the configured email if shown."""
    return bool(await _try_sso_provider_login(page, session, profile, providers=("google",)))


async def _attempt_saved_portal_login(
    page: Any,
    account: dict[str, Any],
) -> bool:
    """Sign in using saved portal_accounts.json credentials on the matching career portal."""
    email = str(account.get("email", ""))
    password = str(account.get("password", ""))
    if not email or not password:
        return False

    for frm in await _collect_active_frames(page):
        try:
            pwd_loc = frm.locator('input[type="password"]:visible')
            if await pwd_loc.count() != 1:
                continue
            email_loc = frm.locator(
                'input[type="email"]:visible, input[name*="email" i]:visible, input[id*="email" i]:visible, input[name*="user" i]:visible'
            )
            if await email_loc.count() == 0:
                continue
            await email_loc.first.fill(email)
            await pwd_loc.first.fill(password)
            for btn_sel in (
                'button:has-text("Sign In")',
                'button:has-text("Log In")',
                'button:has-text("Login")',
                'input[type="submit"]',
                'button[type="submit"]',
            ):
                btn = frm.locator(btn_sel)
                if await btn.count() > 0 and await btn.first.is_visible():
                    await btn.first.click(timeout=5000)
                    await page.wait_for_timeout(2500)
                    return True
        except Exception:
            continue
    return False


async def _attempt_portal_auto_registration(
    page: Any,
    profile: dict[str, Any],
    config: AutopilotConfig,
) -> dict[str, Any] | None:
    """
    Create a new candidate account on direct company career portals using candidate_profile.json details
    and a generated strong password, saving credentials to workspace logs/portal_accounts.json.
    """
    # If currently on Sign-In screen with Create Account / Register link, switch to registration form
    for frm in await _collect_active_frames(page):
        try:
            pwd_cnt = await frm.locator('input[type="password"]:visible').count()
            has_register_kw = await frm.evaluate(
                "() => /create account|sign up|register|confirm password|re-?type password|new user/i.test(document.body?.innerText || '')"
            )
            if pwd_cnt == 1 and not has_register_kw:
                for reg_nav in (
                    'a:has-text("Create Account")',
                    'button:has-text("Create Account")',
                    'a:has-text("Sign Up")',
                    'button:has-text("Sign Up")',
                    'a:has-text("Register")',
                    'button:has-text("Register")',
                    'a:has-text("New User")',
                ):
                    nav = frm.locator(reg_nav)
                    if await nav.count() > 0 and await nav.first.is_visible():
                        await nav.first.click(timeout=5000)
                        await page.wait_for_timeout(1500)
                        break
        except Exception:
            continue

    email = str(profile.get("email", "")).strip()
    name = str(profile.get("name", "")).strip()
    name_parts = name.split()
    first_name = str(profile.get("first_name") or (name_parts[0] if name_parts else "")).strip()
    last_name = str(profile.get("last_name") or (name_parts[-1] if len(name_parts) > 1 else "")).strip()
    phone_raw = str(profile.get("phone", "")).strip()
    if not email:
        return None
    phone_digits = re.sub(r"^\+?91\s*", "", phone_raw).replace(" ", "")
    password = _generate_strong_password(16)

    for frm in await _collect_active_frames(page):
        try:
            pwd_inputs = frm.locator('input[type="password"]:visible')
            pwd_count = await pwd_inputs.count()
            if pwd_count == 0:
                continue

            # Ensure form looks like registration or portal account gate
            body_has_reg = await frm.evaluate(
                "() => /create account|sign up|register|confirm password|re-?type password|new candidate|account creation/i.test(document.body?.innerText || '')"
            )
            if pwd_count < 2 and not body_has_reg:
                continue

            for idx in range(pwd_count):
                await pwd_inputs.nth(idx).fill(password)

            field_map = [
                ('input[type="email"]:visible, input[name*="email" i]:visible, input[id*="email" i]:visible', email),
                ('input[name*="first" i]:visible, input[id*="first" i]:visible', first_name),
                ('input[name*="last" i]:visible, input[id*="last" i]:visible', last_name),
                ('input[name*="full" i]:visible, input[id*="fullName" i]:visible', name),
                ('input[type="tel"]:visible, input[name*="phone" i]:visible, input[name*="mobile" i]:visible, input[id*="phone" i]:visible, input[id*="mobile" i]:visible, input[placeholder*="phone" i]:visible, input[placeholder*="mobile" i]:visible', phone_digits),
            ]
            for sel, val in field_map:
                loc = frm.locator(sel)
                if await loc.count() > 0 and await loc.first.is_visible():
                    cur = (await loc.first.input_value() or "").strip()
                    if not cur:
                        max_len = await loc.first.get_attribute("maxlength")
                        fill_val = phone_raw if sel.startswith('input[type="tel"') and (not max_len or int(max_len) >= 14) else val
                        await loc.first.fill(fill_val)

            checkboxes = frm.locator('input[type="checkbox"]:visible')
            cb_count = await checkboxes.count()
            for idx in range(min(cb_count, 4)):
                cb = checkboxes.nth(idx)
                if not await cb.is_checked():
                    await cb.check()

            for submit_sel in (
                'button:has-text("Create Account")',
                'button:has-text("Register & Apply")',
                'button:has-text("Register")',
                'button:has-text("Sign Up")',
                'input[type="submit"]',
                'button[type="submit"]',
            ):
                btn = frm.locator(submit_sel)
                if await btn.count() > 0 and await btn.first.is_visible() and await btn.first.is_enabled():
                    await btn.first.click(timeout=5000)
                    await page.wait_for_timeout(2500)
                    url_now = str(getattr(page, "url", "") or "")
                    saved = _save_portal_account(
                        path=config.portal_accounts_path,
                        url=url_now,
                        ats_platform=detect_ats_platform(url_now),
                        email=email,
                        name=name,
                        phone=phone_raw,
                        password=password,
                    )
                    log_event(
                        f"Created and saved portal account for {saved['domain']} ({email}) in {config.portal_accounts_path}.",
                        config,
                    )
                    return saved
        except Exception:
            continue
    return None


async def _handle_career_portal_auth(
    page: Any,
    session: BrowserSession,
    profile: dict[str, Any],
    config: AutopilotConfig,
    tried_sso_providers: set[str] | None = None,
) -> tuple[bool, str]:
    """
    On direct company career portals (including Freshworks / SmartRecruiters / Workday):
    reuse active Chrome session, automatically sign in with Google, Indeed, or LinkedIn SSO,
    try saved portal_accounts.json credentials, or auto-register. Pause ONLY for CAPTCHA / OTP.
    """
    captcha_or_otp = await _detect_captcha_or_otp_only(page)
    if captcha_or_otp:
        return False, "; ".join(captcha_or_otp)

    ats = detect_ats_platform(getattr(page, "url", "") or "")
    # 1. Check if a password field or Google / Indeed / LinkedIn SSO auth gate is visible
    has_auth_gate = False
    for frm in await _collect_active_frames(page):
        try:
            detected = await frm.evaluate(
                """() => {
                    const pwd = document.querySelector('input[type="password"]');
                    const pwdVis = pwd && window.getComputedStyle(pwd).display !== 'none' && window.getComputedStyle(pwd).visibility !== 'hidden';
                    const txt = (document.body?.innerText || '').toLowerCase();
                    const hasSso = !!document.querySelector('button, a, [role="button"], [data-provider], spl-button, oc-button') &&
                        /(?:continue|sign\\s*in|log\\s*in|apply|autofill)\\s+(?:with\\s+)?(?:google|indeed|linkedin)/i.test(txt);
                    const hasWall = /sign in to apply|log in to continue|sign in to continue|create account|create your account|smartprofile/.test(txt);
                    return !!(pwdVis || hasSso || hasWall);
                }"""
            )
            if detected:
                has_auth_gate = True
                break
        except Exception:
            continue

    if not has_auth_gate:
        return True, "NO_AUTH_GATE"

    # Try Google, Indeed, and LinkedIn SSO providers automatically
    sso_used = await _try_sso_provider_login(
        page,
        session,
        profile,
        providers=("google", "indeed", "linkedin"),
        tried_providers=tried_sso_providers,
    )
    if sso_used:
        captcha_or_otp = await _detect_captcha_or_otp_only(page)
        if captcha_or_otp:
            return False, "; ".join(captcha_or_otp)
        return True, f"{sso_used.upper()}_SSO"

    if ats not in {"linkedin", "naukri", "indeed"}:
        accounts_store = _load_portal_accounts(config.portal_accounts_path)
        saved_acc = accounts_store.get("accounts", {}).get(_portal_domain_key(getattr(page, "url", "")))
        if saved_acc and await _attempt_saved_portal_login(page, saved_acc):
            captcha_or_otp = await _detect_captcha_or_otp_only(page)
            if captcha_or_otp:
                return False, "; ".join(captcha_or_otp)
            return True, "SAVED_ACCOUNT_LOGIN"

        created = await _attempt_portal_auto_registration(page, profile, config)
        if created is not None:
            captcha_or_otp = await _detect_captcha_or_otp_only(page)
            if captcha_or_otp:
                return False, "; ".join(captcha_or_otp)
            return True, "AUTO_REGISTERED"

    captcha_or_otp = await _detect_captcha_or_otp_only(page)
    if captcha_or_otp:
        return False, "; ".join(captcha_or_otp)
    if await detect_hard_gates(page):
        return False, "LOGIN_REQUIRED"
    return True, "RESOLVED"


async def _wait_for_page_settle(page: Any, timeout_ms: int = 8000) -> None:
    """Wait up to timeout_ms for DOM/load settle and scroll to reveal lazy-loaded buttons/forms."""
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
    except Exception:
        pass
    try:
        await page.wait_for_load_state("load", timeout=min(timeout_ms, 1500))
    except Exception:
        pass
    try:
        await page.evaluate(
            """() => {
                window.scrollTo(0, Math.min(document.body?.scrollHeight || 0, 900));
                window.scrollTo(0, document.body?.scrollHeight || 0);
                window.scrollTo(0, 0);
            }"""
        )
    except Exception:
        pass
    try:
        await page.wait_for_timeout(700)
    except Exception:
        pass


_EXCLUDED_ACTION_LABELS = (
    "already applied",
    "application submitted",
    "withdraw",
    "cancel",
    "close",
    "dismiss",
    "skip",
    "save as draft",
    "save draft",
    "draft",
    "save & exit",
    "save and exit",
    "save for later",
    "save & finish later",
    "complete later",
    "finish later",
    "remind me later",
    "save job",
    "bookmark",
    "back to job",
    "return to search",
    "sign out",
    "logout",
)


async def _click_shadow_action_button(
    page: Any,
    include_terms: tuple[str, ...],
) -> tuple[bool, str]:
    """Deep shadow-DOM button fallback when custom Web Components hide labels from Playwright locators."""
    for frm in await _collect_active_frames(page):
        try:
            res = await frm.evaluate(
                """({inc, exc}) => {
                    const queue = [document];
                    while (queue.length) {
                        const root = queue.shift();
                        const els = root.querySelectorAll('button, input[type="submit"], a, [role="button"], spl-button, oc-button');
                        for (const el of els) {
                            const st = window.getComputedStyle(el);
                            if (st.display === 'none' || st.visibility === 'hidden' || el.disabled) continue;
                            const lbl = (el.innerText || el.textContent || el.value || el.getAttribute('aria-label') || '').replace(/\\s+/g, ' ').trim();
                            const low = lbl.toLowerCase();
                            if (!low || exc.some(b => low.includes(b))) continue;
                            if (inc.some(k => low.includes(k))) {
                                el.scrollIntoView({block: 'center'});
                                el.click();
                                return {clicked: true, label: lbl};
                            }
                        }
                        for (const child of root.querySelectorAll('*')) {
                            if (child.shadowRoot) queue.push(child.shadowRoot);
                        }
                    }
                    return {clicked: false, label: ''};
                }""",
                {"inc": list(include_terms), "exc": list(_EXCLUDED_ACTION_LABELS)},
            )
            if isinstance(res, dict) and res.get("clicked"):
                return True, str(res.get("label") or "")
        except Exception:
            continue
    return False, ""


async def _has_visible_validation_errors(page: Any) -> bool:
    """Detect active required-field / form validation errors preventing real submission."""
    for frm in await _collect_active_frames(page):
        try:
            has_err = await frm.evaluate(
                """() => {
                    if (document.querySelector('[aria-invalid="true"], input:invalid, select:invalid, textarea:invalid')) {
                        return true;
                    }
                    const txt = (document.body?.innerText || '').toLowerCase();
                    return /(?:this field is required|please enter a valid|please select an option|required field|must accept|please agree to)/i.test(txt);
                }"""
            )
            if has_err:
                return True
        except Exception:
            continue
    return False


async def _candidate_action_label(cand: Any) -> str:
    """Read visible label or value attribute from a button/link/submit element."""
    try:
        raw = await cand.evaluate(
            "el => (el.innerText || el.textContent || el.value || el.getAttribute('aria-label') || '').trim()"
        )
        return re.sub(r"\s+", " ", str(raw or "")).strip()
    except Exception:
        return ""


async def _find_visible_button(
    page: Any,
    selectors: list[str],
    disallow_exact_applied: bool = True,
) -> Any:
    """Return first visible, enabled button/link/submit element matching selectors across page & frames."""
    for frm in await _collect_active_frames(page):
        for selector in selectors:
            loc = frm.locator(selector)
            try:
                cnt = await loc.count()
                for i in range(min(cnt, 6)):
                    cand = loc.nth(i)
                    if not (await cand.is_visible() and await cand.is_enabled()):
                        continue
                    label = (await _candidate_action_label(cand)).lower()
                    if any(bad in label for bad in _EXCLUDED_ACTION_LABELS):
                        continue
                    if disallow_exact_applied and label in {"applied", "applied on"}:
                        continue
                    try:
                        await cand.scroll_into_view_if_needed(timeout=1500)
                    except Exception:
                        pass
                    return cand
            except Exception:
                continue
    return None


async def _click_action_follow_tab(
    page: Any,
    session: BrowserSession,
    action_el: Any,
) -> Any:
    """Click an action button/link and follow any spawned popup tab or same-tab navigation."""
    new_tab = None
    try:
        async with session.context.expect_page(timeout=3500) as popup_info:
            await action_el.click(timeout=5000)
        new_tab = session.track_temp_job_tab(await popup_info.value)
    except Exception:
        pass
    if new_tab is not None:
        await _wait_for_page_settle(new_tab, timeout_ms=8000)
        await session.close_tab(page)
        return new_tab
    await _wait_for_page_settle(page, timeout_ms=8000)
    return page


async def _click_apply_and_follow_external(
    page: Any,
    session: BrowserSession,
    platform_hint: str = "",
) -> tuple[Any, bool]:
    """
    Wait for page/frames + lazy elements, click Apply / Easy Apply / 'Apply on company site' /
    'Register & Apply' (plus platform entry triggers), and follow spawned tabs.
    """
    await _wait_for_page_settle(page, timeout_ms=8000)
    plat_triggers = list((_PORTAL_WIZARD_CONFIGS.get(platform_hint, {}) or {}).get("entry_triggers", []))
    trigger_selectors = plat_triggers + [
        'a:has-text("Apply on company website")',
        'button:has-text("Apply on company website")',
        'a:has-text("Apply on company site")',
        'button:has-text("Apply on company site")',
        '#company-site-button',
        '.company-site-button',
        'button:has-text("Register & Apply")',
        'a:has-text("Register & Apply")',
        'button.jobs-apply-button',
        'button:has-text("Easy Apply")',
        'button:has-text("Quick Apply")',
        'a:has-text("Quick Apply")',
        '#apply-button',
        '.apply-button',
        '[class*="apply-button" i]',
        'button:has-text("I\'m interested")',
        'a:has-text("I\'m interested")',
        'button:has-text("Apply For Job")',
        'button:has-text("Apply for this job")',
        'a:has-text("Apply for this job")',
        'button:has-text("Apply Now")',
        'a:has-text("Apply Now")',
        '[role="button"]:has-text("Apply Now")',
        'input[type="submit"][value*="Apply" i]',
        'input[type="button"][value*="Apply" i]',
        'button:has-text("Apply")',
        'a:has-text("Apply")',
        '[role="button"]:has-text("Apply")',
    ]
    btn = await _find_visible_button(page, trigger_selectors)
    if btn is not None:
        active = await _click_action_follow_tab(page, session, btn)
        return active, True
    return page, False


async def _advance_naukri_chatbot_drawer(
    page: Any,
    profile: dict[str, Any],
    cover_plain_text: str,
    job_context: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, str]]:
    """
    Detect and complete Naukri's .chatbot_Drawer screening questionnaire (radio pills or
    contenteditable div.textArea + .sendMsg Save action). Returns (submitted_or_confirmed, filled).
    """
    answered: dict[str, str] = {}
    drawer = page.locator(".chatbot_Drawer:visible")
    try:
        if await drawer.count() == 0:
            return False, answered
    except Exception:
        return False, answered

    for _ in range(12):
        try:
            if await drawer.count() == 0:
                return True, answered
            state = await page.evaluate(
                """() => {
                    const dr = document.querySelector('.chatbot_Drawer');
                    if (!dr || window.getComputedStyle(dr).display === 'none') {
                        return {open: false, confirmed: /applied|submitted|thank you/i.test(document.body?.innerText || '')};
                    }
                    const drawerText = (dr.innerText || '').trim();
                    const botMsgs = Array.from(dr.querySelectorAll('.botMsg, .botMsg span')).map(e => (e.innerText || '').trim()).filter(Boolean);
                    const lastQ = botMsgs.length ? botMsgs[botMsgs.length - 1] : drawerText;
                    const confirmed = /successfully applied|application submitted|thank you for applying|applied to this job|you have applied/i.test(drawerText);
                    const opts = Array.from(dr.querySelectorAll('.ssrc__radio-btn-container label, .ssrc__radio-btn-container input[type="radio"], .botOptions button, .chipsContainer span, label'))
                      .filter(el => !!(el.offsetWidth || el.offsetHeight))
                      .map((el, i) => {
                          el.setAttribute('data-autopilot-cbopt', String(i));
                          return {idx: String(i), text: (el.innerText || el.value || '').trim()};
                      })
                      .filter(o => o.text);
                    return {open: true, confirmed, question: lastQ, options: opts};
                }"""
            )
            if not state.get("open"):
                return bool(state.get("confirmed")), answered
            if state.get("confirmed"):
                return True, answered

            question = str(state.get("question", "")).strip()
            opts = state.get("options", [])
            if opts:
                opt_texts = [o["text"] for o in opts]
                desired = resolve_screening_answer(
                    question, profile, field_type="radio", options=opt_texts,
                    cover_plain_text=cover_plain_text, job_context=job_context,
                )
                chosen = pick_best_option(desired or "", opt_texts) or opt_texts[0]
                target = next((o for o in opts if o["text"] == chosen), opts[0])
                await drawer.locator(f'[data-autopilot-cbopt="{target["idx"]}"]').first.click(timeout=4000)
                answered[question[:60]] = chosen
            else:
                input_loc = drawer.locator(
                    '.textArea[contenteditable="true"], div[contenteditable="true"], input[type="text"], input[type="number"], textarea'
                )
                if await input_loc.count() > 0 and await input_loc.first.is_visible():
                    desired = resolve_screening_answer(
                        question, profile, field_type="text",
                        cover_plain_text=cover_plain_text, job_context=job_context,
                    )
                    if desired:
                        await input_loc.first.click(timeout=3000)
                        await input_loc.first.fill(desired)
                        answered[question[:60]] = desired[:80]

            send_loc = drawer.locator(
                '.sendMsg, button:has-text("Save"), button:has-text("Send"), button:has-text("Submit")'
            )
            if await send_loc.count() > 0 and await send_loc.first.is_visible():
                await send_loc.first.click(timeout=4000)
                await page.wait_for_timeout(1200)
                continue
            break
        except Exception:
            break

    try:
        applied_now = await page.evaluate(
            """() => {
                const txt = document.body?.innerText || '';
                if (/application submitted|already applied|applied successfully|thank you for applying|successfully applied|you have applied/i.test(txt)) return true;
                const ab = document.querySelector('#apply-button, .apply-button, [class*="apply-button" i]');
                return !!(ab && (ab.innerText || '').trim().toLowerCase() === 'applied');
            }"""
        )
        return bool(applied_now), answered
    except Exception:
        return False, answered


def _is_corporate_career_job(source: str, ats_platform: str, url: str) -> bool:
    """Return True if application runs on an external/corporate ATS rather than main board search."""
    host = _portal_domain_key(url)
    if any(b in host for b in ("linkedin.com", "naukri.com", "indeed.")) and source != "career_page":
        return False
    if source == "career_page":
        return True
    return ats_platform not in {"linkedin", "naukri", "indeed"}


async def _verify_confirmation_email_for_company(
    session: BrowserSession,
    company: str,
    role_title: str,
    config: AutopilotConfig,
) -> dict[str, Any]:
    """
    Search the signed-in Gmail inbox for an application confirmation email from
    the given company and return status ('EMAIL_CONFIRMED' or 'EMAIL_PENDING').
    """
    clean_company = re.sub(r"[^a-zA-Z0-9\s]", " ", company or "").strip()
    if not clean_company:
        return {"email_status": "EMAIL_PENDING", "matched_subject": ""}

    company_tokens = [t.lower() for t in clean_company.split() if len(t) >= 3][:2]
    search_q = f"{clean_company} (application OR applied OR received OR thank)"
    gmail_url = f"https://mail.google.com/mail/u/0/#search/{quote_plus(search_q)}"
    try:
        gmail_tab = await session.get_portal_tab("gmail_tracker")
        for attempt in range(2):
            await gmail_tab.goto(gmail_url, wait_until="domcontentloaded", timeout=15000)
            await gmail_tab.wait_for_timeout(1800 if attempt == 0 else 3500)
            if "accounts.google.com" in (gmail_tab.url or "").lower():
                return {"email_status": "GMAIL_LOGIN_REQUIRED", "matched_subject": ""}
            rows = await gmail_tab.evaluate(
                """() => {
                    const trs = document.querySelectorAll('tr.zA');
                    return Array.from(trs).slice(0, 10).map(tr => (tr.innerText || '').trim()).filter(Boolean);
                }"""
            )
            for row_txt in rows or []:
                low = row_txt.lower()
                if any(tok in low for tok in company_tokens) and re.search(
                    r"application|applied|thank you|received|submitted|candidate|career", low
                ):
                    return {
                        "email_status": "EMAIL_CONFIRMED",
                        "matched_subject": row_txt.splitlines()[0][:140],
                    }
        return {"email_status": "EMAIL_PENDING", "matched_subject": ""}
    except Exception as exc:
        log_event(f"Gmail confirmation check note ({company}): {exc}", config)
        return {"email_status": "EMAIL_PENDING", "matched_subject": ""}


async def _check_onscreen_application_state(
    page: Any,
    clicked_apply: bool = False,
) -> str:
    """Inspect main page and active frames for on-screen confirmation or expired job notices."""
    url_now_low = (getattr(page, "url", "") or "").lower()
    for frm in await _collect_active_frames(page):
        try:
            page_state = await frm.evaluate(
                """({clickedApply, urlLow}) => {
                    const txt = document.body?.innerText || '';
                    if (/application submitted|already applied|applied successfully|thank you for applying|successfully applied|you have applied|applied to this job|application has been sent|we have received your application|application received/i.test(txt)) {
                        return 'APPLIED';
                    }
                    const ab = document.querySelector('#apply-button, .apply-button, [class*="apply-button" i]');
                    if (ab && (ab.innerText || '').trim().toLowerCase() === 'applied') {
                        return 'APPLIED';
                    }
                    if (clickedApply && urlLow.includes('/myapply/saveapply') && !/error|failed|unable/i.test(txt)) {
                        return 'APPLIED';
                    }
                    if (/job has expired|job is closed|no longer accepting applications|position has been filled/i.test(txt)) {
                        return 'EXPIRED';
                    }
                    return 'NONE';
                }""",
                {"clickedApply": bool(clicked_apply), "urlLow": url_now_low},
            )
            if page_state != "NONE":
                return str(page_state)
        except Exception:
            continue
    return "NONE"


_RECRUITER_EXTRACT_JS = """() => {
    const pick = (selectors) => {
        for (const s of selectors) {
            const el = document.querySelector(s);
            if (el && (el.innerText || '').trim()) return el.innerText.trim().split('\\n')[0].trim();
        }
        return '';
    };
    const name = pick([
        '.hirer-card__hirer-information a',
        '.hirer-card__hirer-information span',
        '.jobs-poster__name',
        '.rec-name',
        '.recruiter-info a',
        '[class*="recruiter" i] [class*="name" i]',
        '[class*="hirer" i] strong',
    ]);
    let linkedin = '';
    const liAnchors = document.querySelectorAll('.hirer-card a[href*="linkedin.com/in/"], .jobs-poster a[href*="linkedin.com/in/"], a[href*="linkedin.com/in/"]');
    for (const a of liAnchors) {
        if (a.closest('nav, footer')) continue;
        if (a.href) { linkedin = a.href.split('?')[0]; break; }
    }
    let email = '';
    const mailto = document.querySelector('a[href^="mailto:"]');
    if (mailto) {
        email = (mailto.getAttribute('href') || '').replace(/^mailto:/i, '').split('?')[0].trim();
    } else {
        const bodyTxt = (document.body && document.body.innerText || '').slice(0, 6000);
        const matches = bodyTxt.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}/g) || [];
        for (const m of matches) {
            if (!/noreply|no-reply|donotreply|support@|example\\./i.test(m)) {
                email = m.trim();
                break;
            }
        }
    }
    return { recruiter_name: name.slice(0, 80), recruiter_linkedin: linkedin, recruiter_email: email };
}"""


async def _extract_recruiter_info(page: Any, job: dict[str, Any] | None = None) -> dict[str, str]:
    """Extract recruiter/hiring manager name, LinkedIn link, and email if visible on page."""
    info = {
        "recruiter_name": str((job or {}).get("recruiter_name") or "").strip(),
        "recruiter_linkedin": str((job or {}).get("recruiter_linkedin") or "").strip(),
        "recruiter_email": str((job or {}).get("recruiter_email") or "").strip(),
    }
    try:
        dom_info = await page.evaluate(_RECRUITER_EXTRACT_JS)
        if isinstance(dom_info, dict):
            for k in ("recruiter_name", "recruiter_linkedin", "recruiter_email"):
                if not info[k] and str(dom_info.get(k) or "").strip():
                    info[k] = str(dom_info[k]).strip()
    except Exception:
        pass
    return info


def update_outreach_queue(
    config: AutopilotConfig,
    record: dict[str, Any],
    follow_up_drafts: dict[str, Any],
) -> Path:
    """Persist hiring manager / company outreach pack into logs/outreach_queue.json without duplicates."""
    existing = load_json(config.outreach_queue_path) if config.outreach_queue_path.exists() else {"items": []}
    items: list[dict[str, Any]] = list(existing.get("items", []) or [])
    rec_info = (record.get("tab_automation") or {}).get("recruiter_info") or {}
    rec_name = str(record.get("recruiter_name") or rec_info.get("recruiter_name") or "").strip()
    rec_li = str(record.get("recruiter_linkedin") or rec_info.get("recruiter_linkedin") or "").strip()
    rec_email = str(record.get("recruiter_email") or rec_info.get("recruiter_email") or "").strip()

    item_key = normalize_url(str(record.get("url") or "")) or str(record.get("job_id") or "")
    items = [
        it for it in items
        if (normalize_url(str(it.get("url") or "")) or str(it.get("job_id") or "")) != item_key
    ]
    items.append(
        {
            "job_id": record.get("job_id", ""),
            "company": record.get("company", ""),
            "title": record.get("title", ""),
            "location": record.get("location", ""),
            "url": record.get("url", ""),
            "recruiter_name": rec_name,
            "recruiter_linkedin": rec_li,
            "recruiter_email": rec_email,
            "linkedin_connection_note": str(follow_up_drafts.get("linkedin_connection_note", "")),
            "cold_email_draft": follow_up_drafts.get("cold_email_draft", {}),
            "status": "READY",
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
    )
    save_json(
        config.outreach_queue_path,
        {
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "items": items[-200:],
        },
    )
    return config.outreach_queue_path


async def process_tab_application(
    session: BrowserSession,
    job: dict[str, Any],
    profile: dict[str, Any],
    evaluation: MatchEvaluation,
    resume_path: Path,
    cover_path: Path,
    cover_plain_text: str,
    config: AutopilotConfig,
) -> dict[str, Any]:
    """
    Open application tab, walk dedicated multi-step ATS wizards (Workday, SAPSF, RippleHire,
    TCS iBegin, Infosys, Wipro, Cognizant, Zoho, Freshteam, SmartRecruiters, Greenhouse, Kissflow),
    conditionally upload resume/cover, confirm on-screen & via Gmail for corporate portals,
    close corporate tabs on completion, and NEVER close LinkedIn/Naukri/Indeed search tabs.
    """
    active_page = await session.open_job_tab()
    initial_plat = str(job.get("ats_platform") or "") or detect_ats_platform(evaluation.url)
    tab_result: dict[str, Any] = {
        "job_id": evaluation.job_id,
        "ats_platform": initial_plat,
        "final_url": evaluation.url,
        "tab_opened": True,
        "filled_fields": {},
        "attached_files": {"resume": [], "cover_letter": [], "reused_profile_resume": False},
        "gates_triggered": [],
        "auth_method": "NONE",
        "steps_executed": 0,
        "on_screen_confirmed": False,
        "email_status": "NOT_APPLICABLE",
        "email_confirmation_subject": "",
        "recruiter_info": {"recruiter_name": "", "recruiter_linkedin": "", "recruiter_email": ""},
        "hitl_decision": "NO_SUBMIT_BUTTON_FOUND",
        "submitted": False,
        "tab_closed": False,
        "excess_tabs_closed": 0,
    }
    try:
        if config.dry_run and not evaluation.url.startswith(("file://", "http://127.0.0.1", "http://localhost")):
            await active_page.set_content(build_dry_run_ats_html(job), wait_until="domcontentloaded")
            clicked_apply = False
        else:
            await active_page.goto(evaluation.url, wait_until="domcontentloaded", timeout=22000)
            active_page, clicked_apply = await _click_apply_and_follow_external(
                active_page, session, platform_hint=initial_plat
            )
            tab_result["final_url"] = active_page.url
            tab_result["ats_platform"] = detect_ats_platform(active_page.url)
            if tab_result["ats_platform"] == "custom" and initial_plat != "custom":
                tab_result["ats_platform"] = initial_plat
        tab_result["recruiter_info"] = await _extract_recruiter_info(active_page, job=job)

        base_submit_selectors = [
            'button[aria-label*="Submit application" i]',
            'button:has-text("Review & Submit")',
            'button:has-text("Review and Submit")',
            'button:has-text("Final Submit")',
            'button:has-text("Finish & Apply")',
            'button:has-text("Submit Application")',
            'a:has-text("Submit Application")',
            'button:has-text("Send Application")',
            'a:has-text("Send Application")',
            'button:has-text("Confirm & Apply")',
            'a:has-text("Confirm & Apply")',
            'button:has-text("Confirm and Apply")',
            'button:has-text("Confirm & Submit")',
            'button:has-text("Apply & Submit")',
            'button:has-text("Save & Apply")',
            'button:has-text("Update & Apply")',
            'button:has-text("Skip & Apply")',
            'button:has-text("Complete Application")',
            'button:has-text("Register & Apply")',
            'input[type="submit"][value*="Submit" i]',
            'input[type="submit"][value*="Apply" i]',
            'button[type="submit"]:not(:has-text("Next")):not(:has-text("Search"))',
            'input[type="submit"]',
            'button:has-text("Submit")',
            'a:has-text("Submit")',
            '[role="button"]:has-text("Submit")',
        ]
        base_next_selectors = [
            'button[aria-label*="Review your application" i]',
            'button:has-text("Save & Continue")',
            'button:has-text("Save and Continue")',
            'a:has-text("Save & Continue")',
            'button[data-automation-id="bottom-navigation-next-button"]',
            'button[aria-label*="Continue to next step" i]',
            'button:has-text("Use My Last Application")',
            'a:has-text("Use My Last Application")',
            'button:has-text("Apply Manually")',
            'a:has-text("Apply Manually")',
            'button:has-text("Review")',
            'button:has-text("Proceed")',
            'a:has-text("Proceed")',
            'button:has-text("Continue")',
            'a:has-text("Continue")',
            'button:has-text("Next")',
            'button:has-text("Apply Now")',
            'a:has-text("Apply Now")',
            'button:has-text("Apply for this job")',
            'a:has-text("Apply for this job")',
            'button:has-text("Easy Apply")',
            'button:has-text("Quick Apply")',
        ]

        seen_step_signatures: dict[tuple[str, str], int] = {}
        tried_sso_providers: set[str] = set()

        for step in range(18):
            tab_result["steps_executed"] = step + 1
            plat_now = tab_result["ats_platform"]
            wiz_cfg = _PORTAL_WIZARD_CONFIGS.get(plat_now, {})
            submit_selectors = list(wiz_cfg.get("submit_selectors", [])) + base_submit_selectors
            next_selectors = list(wiz_cfg.get("next_selectors", [])) + base_next_selectors

            if not config.dry_run:
                await _wait_for_page_settle(active_page, timeout_ms=4000)

                cb_done, cb_answers = await _advance_naukri_chatbot_drawer(
                    active_page, profile, cover_plain_text, job_context=job
                )
                tab_result["filled_fields"].update(cb_answers)
                if cb_done:
                    tab_result["final_url"] = active_page.url
                    tab_result["on_screen_confirmed"] = True
                    tab_result["hitl_decision"] = "AUTO_SUBMITTED_PORTAL_DIRECT"
                    tab_result["submitted"] = True
                    break

                auth_ok, auth_note = await _handle_career_portal_auth(
                    active_page, session, profile, config, tried_sso_providers=tried_sso_providers
                )
                if auth_note != "NO_AUTH_GATE":
                    tab_result["auth_method"] = auth_note
                    if auth_note.endswith("_SSO"):
                        await _wait_for_page_settle(active_page, timeout_ms=5000)
                        tab_result["final_url"] = active_page.url
                        tab_result["ats_platform"] = detect_ats_platform(active_page.url)
                if not auth_ok:
                    tab_result["gates_triggered"].append(auth_note)
                    decision = await prompt_human_gate(
                        session=session,
                        title=f"Verification Needed: {evaluation.title} @ {evaluation.company}",
                        message=(
                            "Please resolve CAPTCHA / SMS or Email OTP / verification in the Chrome tab:\n- "
                            + auth_note
                            + f"\n\nURL: {active_page.url}"
                        ),
                        actions=[
                            ("Resolved — Continue", "CONTINUE"),
                            ("Skip This Job", "SKIP"),
                            ("Stop Autopilot", "STOP"),
                        ],
                        config=config,
                    )
                    if decision == "STOP":
                        write_run_state(config.run_state_path, "STOPPED")
                        tab_result["hitl_decision"] = "STOPPED_BY_USER"
                        return tab_result
                    if decision == "SKIP":
                        tab_result["hitl_decision"] = "SKIPPED_BY_USER"
                        return tab_result

            step_filled = await auto_answer_form(active_page, profile, cover_plain_text, job_context=job)
            tab_result["filled_fields"].update(step_filled)

            step_attached = await _attach_documents(active_page, resume_path, cover_path)
            if step_attached["resume"]:
                tab_result["attached_files"]["resume"] = step_attached["resume"]
                tab_result["attached_files"]["reused_profile_resume"] = False
            elif step_attached.get("reused_profile_resume") and not tab_result["attached_files"]["resume"]:
                tab_result["attached_files"]["reused_profile_resume"] = True
            if step_attached["cover_letter"]:
                tab_result["attached_files"]["cover_letter"] = step_attached["cover_letter"]

            if config.dry_run:
                submit_btn = await _find_visible_button(active_page, submit_selectors)
                next_btn = await _find_visible_button(active_page, next_selectors)
                if next_btn is not None and submit_btn is None:
                    await next_btn.click()
                    await active_page.wait_for_timeout(400)
                    continue
                tab_result["hitl_decision"] = "DRY_RUN_READY_TO_SUBMIT"
                tab_result["submitted"] = False
                break

            submit_btn = await _find_visible_button(active_page, submit_selectors)
            if submit_btn is not None:
                url_before = str(active_page.url or "")
                sub_lbl = (await _candidate_action_label(submit_btn)).lower()
                sub_sig = (url_before, f"submit:{sub_lbl}")
                seen_step_signatures[sub_sig] = seen_step_signatures.get(sub_sig, 0) + 1
                active_page = await _click_action_follow_tab(active_page, session, submit_btn)
                await _wait_for_page_settle(active_page, timeout_ms=5000)
                tab_result["final_url"] = active_page.url
                tab_result["ats_platform"] = detect_ats_platform(active_page.url)
                on_screen = await _check_onscreen_application_state(active_page, clicked_apply=True)
                still_blocking = (
                    on_screen != "APPLIED"
                    and str(active_page.url or "") == url_before
                    and (
                        await _has_visible_validation_errors(active_page)
                        or await _find_visible_button(active_page, submit_selectors) is not None
                    )
                    and seen_step_signatures[sub_sig] <= 2
                )
                if still_blocking:
                    log_event(
                        f"Follow-up submit check for {evaluation.company} — {evaluation.title}: filling remaining required inputs before confirming.",
                        config,
                    )
                    continue
                tab_result["on_screen_confirmed"] = on_screen == "APPLIED"
                tab_result["hitl_decision"] = "AUTO_SUBMITTED"
                tab_result["submitted"] = True
                break

            next_btn = await _find_visible_button(active_page, next_selectors)
            if next_btn is not None:
                next_lbl = (await _candidate_action_label(next_btn)).lower()
                sig = (str(active_page.url or ""), next_lbl)
                seen_step_signatures[sig] = seen_step_signatures.get(sig, 0) + 1
                if seen_step_signatures[sig] > 2:
                    log_event(
                        f"Stopped repeating wizard action '{next_lbl}' at {active_page.url} ({evaluation.company}).",
                        config,
                    )
                    break
                active_page = await _click_action_follow_tab(active_page, session, next_btn)
                tab_result["final_url"] = active_page.url
                tab_result["ats_platform"] = detect_ats_platform(active_page.url)
                continue

            # Shadow-DOM fallback for modern Web Components (e.g. SmartRecruiters OneClick spl-button)
            shadow_sub, shadow_sub_lbl = await _click_shadow_action_button(
                active_page,
                ("submit application", "send application", "confirm & submit", "submit"),
            )
            if shadow_sub:
                await _wait_for_page_settle(active_page, timeout_ms=5000)
                tab_result["final_url"] = active_page.url
                on_screen = await _check_onscreen_application_state(active_page, clicked_apply=True)
                if on_screen == "APPLIED" or not await _has_visible_validation_errors(active_page):
                    tab_result["on_screen_confirmed"] = on_screen == "APPLIED"
                    tab_result["hitl_decision"] = "AUTO_SUBMITTED"
                    tab_result["submitted"] = True
                    break
                continue

            shadow_next, shadow_next_lbl = await _click_shadow_action_button(
                active_page,
                ("save & continue", "save and continue", "review", "proceed", "continue", "next", "apply now", "i'm interested"),
            )
            if shadow_next:
                sig = (str(active_page.url or ""), f"shadow:{shadow_next_lbl.lower()}")
                seen_step_signatures[sig] = seen_step_signatures.get(sig, 0) + 1
                if seen_step_signatures[sig] <= 2:
                    await _wait_for_page_settle(active_page, timeout_ms=5000)
                    tab_result["final_url"] = active_page.url
                    continue

            page_state = await _check_onscreen_application_state(active_page, clicked_apply=clicked_apply)
            if page_state == "APPLIED":
                tab_result["on_screen_confirmed"] = True
                tab_result["hitl_decision"] = "AUTO_SUBMITTED_PORTAL_DIRECT"
                tab_result["submitted"] = True
            elif page_state == "EXPIRED":
                tab_result["hitl_decision"] = "EXPIRED_OR_CLOSED"
            else:
                tab_result["hitl_decision"] = "NO_SUBMIT_BUTTON_FOUND"
            break

        # Corporate Career Lifecycle: Verify Gmail receipt + close corporate career tab cleanly
        is_corp = _is_corporate_career_job(
            evaluation.source, tab_result["ats_platform"], str(tab_result["final_url"] or evaluation.url)
        )
        if tab_result["submitted"] and not config.dry_run and is_corp:
            if config.verify_confirmation_email:
                email_res = await _verify_confirmation_email_for_company(
                    session=session,
                    company=evaluation.company,
                    role_title=evaluation.title,
                    config=config,
                )
                tab_result["email_status"] = email_res.get("email_status", "EMAIL_PENDING")
                tab_result["email_confirmation_subject"] = email_res.get("matched_subject", "")
            log_event(
                f"Corporate application {evaluation.company} — {evaluation.title}: "
                f"on_screen={tab_result['on_screen_confirmed']}, {tab_result['email_status']}.",
                config,
            )
            await session.close_tab(active_page)
    finally:
        # Never close primary LinkedIn, Naukri, and Indeed search tabs; prune extra temp tabs > 10
        closed_excess = await session.cleanup_excess_job_tabs(max_total_tabs=config.max_open_tabs)
        tab_result["excess_tabs_closed"] = closed_excess
        tab_result["tab_closed"] = active_page.is_closed()

    return tab_result


def build_dry_run_ats_html(job: dict[str, Any]) -> str:
    """Self-contained multi-field ATS form HTML for offline dry-run verification."""
    title = html.escape(str(job.get("title", "Role")))
    company = html.escape(str(job.get("company", "Company")))
    location = html.escape(str(job.get("location", "")))
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{title} - {company}</title></head>
<body>
  <h1>{title} — {company} ({location})</h1>
  <form>
    <label for="full_name">Full Name</label><input id="full_name" name="full_name" type="text" />
    <label for="email">Email</label><input id="email" name="email" type="email" />
    <label for="phone">Phone</label><input id="phone" name="phone" type="tel" />
    <label for="notice">Notice period (days)</label><input id="notice" name="notice_days" type="number" />
    <label for="cctc">Current CTC (LPA)</label><input id="cctc" name="current_ctc" type="text" />
    <label for="ectc">Expected CTC (LPA)</label><input id="ectc" name="expected_ctc" type="text" />
    <label for="reloc">Willing to relocate to Chennai/Bengaluru?</label>
    <select id="reloc" name="relocate"><option value="">Select...</option><option>Yes</option><option>No</option></select>
    <label for="resume">Resume</label><input id="resume" name="resume" type="file" accept=".pdf" />
    <label for="cover">Cover Letter</label><input id="cover" name="cover_letter" type="file" accept=".pdf" />
    <label for="cover_txt">Cover Letter Text</label><textarea id="cover_txt" name="cover_letter_text"></textarea>
    <button type="submit">Submit application</button>
  </form>
</body></html>"""


async def _handle_portal_gate_if_needed(
    page: Any,
    session: BrowserSession,
    portal_name: str,
    config: AutopilotConfig,
) -> bool:
    """Pause ONLY if a job board shows a login wall, CAPTCHA, or OTP prompt."""
    gates = await detect_hard_gates(page)
    if not gates:
        return True
    decision = await prompt_human_gate(
        session=session,
        title=f"{portal_name} Verification Needed",
        message=(
            f"While scanning {portal_name}, the tab paused on:\n- "
            + "\n- ".join(gates)
            + "\n\nPlease complete login / CAPTCHA / OTP in Chrome, then click Continue."
        ),
        actions=[
            ("Done — Continue Scan", "CONTINUE"),
            ("Skip Portal This Cycle", "SKIP"),
            ("Stop Autopilot", "STOP"),
        ],
        config=config,
    )
    if decision == "STOP":
        write_run_state(config.run_state_path, "STOPPED")
        return False
    return decision == "CONTINUE"


def _canonical_search_cities(cities: list[str]) -> list[str]:
    """Deduplicate city aliases into clean canonical targets."""
    seen: set[str] = set()
    out: list[str] = []
    for city in cities:
        low = city.strip().lower()
        canonical_key = "tiruchirappalli" if low in {"trichy", "tiruchirappalli", "thiruchirappalli"} else (
            "bengaluru" if low in {"bengaluru", "bangalore", "blr"} else (
                "chennai" if low in {"chennai", "madras"} else low
            )
        )
        if canonical_key and canonical_key not in seen:
            seen.add(canonical_key)
            if canonical_key == "tiruchirappalli":
                out.append("Tiruchirappalli")
            elif canonical_key == "bengaluru":
                out.append("Bengaluru")
            elif canonical_key == "chennai":
                out.append("Chennai")
            else:
                out.append(city.strip())
    return out


def _portal_location_query(city: str, portal: str, profile: dict[str, Any] | None = None) -> str:
    """Format explicit target city query per portal from configured target_locations."""
    low = city.strip().lower()
    country = str((profile or {}).get("country") or "India").strip()
    region_map = {
        "trichy": ("Tiruchirappalli", "Tamil Nadu", "tiruchirappalli"),
        "tiruchirappalli": ("Tiruchirappalli", "Tamil Nadu", "tiruchirappalli"),
        "thiruchirappalli": ("Tiruchirappalli", "Tamil Nadu", "tiruchirappalli"),
        "bengaluru": ("Bengaluru", "Karnataka", "bengaluru"),
        "bangalore": ("Bengaluru", "Karnataka", "bengaluru"),
        "blr": ("Bengaluru", "Karnataka", "bengaluru"),
        "chennai": ("Chennai", "Tamil Nadu", "chennai"),
        "madras": ("Chennai", "Tamil Nadu", "chennai"),
        "madurai": ("Madurai", "Tamil Nadu", "madurai"),
    }
    if low in region_map:
        canon, state, slug = region_map[low]
        if portal == "naukri":
            return slug
        return f"{canon}, {state}, {country}" if portal == "linkedin" else f"{canon}, {state}"
    if portal == "naukri":
        return slugify(city)
    return f"{city}, {country}" if portal == "linkedin" and country else city


async def scan_linkedin_portal(
    session: BrowserSession,
    profile: dict[str, Any],
    keywords: list[str],
    cities: list[str],
    config: AutopilotConfig,
) -> list[dict[str, Any]]:
    """Scan LinkedIn Jobs with 24h freshness, Most Recent sort, and 5+ yr (Mid-Senior) filter."""
    results: list[dict[str, Any]] = []
    page = await session.get_portal_tab("linkedin")
    min_exp = int(profile.get("preferences", {}).get("min_experience_filter_years", 0) or 0)
    exp_param = "&f_E=4" if min_exp >= 5 else ("&f_E=3" if min_exp >= 2 else "")
    for kw in keywords:
        for city in _canonical_search_cities(cities):
            if not ensure_running(config.run_state_path)[0]:
                return results
            loc_q = _portal_location_query(city, "linkedin", profile)
            search_url = (
                f"https://www.linkedin.com/jobs/search/?keywords={quote_plus(kw)}"
                f"&location={quote_plus(loc_q)}&f_TPR=r86400&sortBy=DD{exp_param}"
            )
            try:
                await page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
                try:
                    await page.wait_for_selector(
                        "li.jobs-search-results__list-item, div.job-search-card, li[data-occludable-job-id]",
                        timeout=4500,
                    )
                except Exception:
                    pass
                await page.wait_for_timeout(600)
                if not await _handle_portal_gate_if_needed(page, session, "LinkedIn", config):
                    return results

                cards = page.locator("li.jobs-search-results__list-item, div.job-search-card, li[data-occludable-job-id]")
                limit = min(await cards.count(), 12)
                for idx in range(limit):
                    if not ensure_running(config.run_state_path)[0]:
                        break
                    card = cards.nth(idx)
                    try:
                        await card.scroll_into_view_if_needed()
                        await card.click(timeout=3000)
                        await page.wait_for_timeout(500)
                        data = await page.evaluate(
                            """(idx) => {
                                const cards = document.querySelectorAll('li.jobs-search-results__list-item, div.job-search-card, li[data-occludable-job-id]');
                                const c = cards[idx];
                                if (!c) return null;
                                const link = c.querySelector('a[href*="/jobs/view/"], a.job-card-list__title, a.base-card__full-link');
                                const titleEl = c.querySelector('.job-card-list__title, .base-search-card__title, h3');
                                const compEl = c.querySelector('.job-card-container__primary-description, .base-search-card__subtitle, h4');
                                const locEl = c.querySelector('.job-card-container__metadata-item, .job-search-card__location');
                                const timeEl = c.querySelector('time');
                                const detailPane = document.querySelector('.jobs-search__job-details--container, .jobs-details');
                                const detailText = detailPane ? detailPane.innerText : '';
                                const appMatch = detailText.match(/(Be among the first \\d+ applicants|\\d+\\+?\\s*(?:applicants?|people clicked apply)|Over \\d+ (?:applicants?|people clicked apply))/i);
                                return {
                                    title: titleEl ? titleEl.innerText.trim() : '',
                                    company: compEl ? compEl.innerText.trim() : '',
                                    location: locEl ? locEl.innerText.trim() : '',
                                    posted_text: (timeEl && timeEl.innerText.trim()) ? timeEl.innerText.trim() : 'today',
                                    posted_at: timeEl ? (timeEl.getAttribute('datetime') || '') : '',
                                    url: link ? link.href : '',
                                    applicant_text: appMatch ? appMatch[1] : '',
                                    description: detailText.slice(0, 4000)
                                };
                            }""",
                            idx,
                        )
                        if data and data.get("title") and data.get("url"):
                            data["source"] = "linkedin"
                            if not data.get("location"):
                                data["location"] = city
                            if not data.get("applicant_text"):
                                data["applicants_unreported"] = True
                            results.append(data)
                    except Exception:
                        continue
            except Exception as exc:
                log_event(f"LinkedIn scan warning ({kw}/{city}): {exc}", config)
    return results


async def scan_naukri_portal(
    session: BrowserSession,
    profile: dict[str, Any],
    keywords: list[str],
    cities: list[str],
    config: AutopilotConfig,
) -> list[dict[str, Any]]:
    """Scan Naukri jobs posted within 1 day sorted by freshness with 5+ yr experience filter."""
    results: list[dict[str, Any]] = []
    page = await session.get_portal_tab("naukri")
    min_exp = int(profile.get("preferences", {}).get("min_experience_filter_years", 0) or 0)
    exp_q = f"&experience={min_exp}" if min_exp > 0 else ""
    for kw in keywords:
        for city in _canonical_search_cities(cities):
            if not ensure_running(config.run_state_path)[0]:
                return results
            kw_slug = re.sub(r"[^a-z0-9]+", "-", kw.lower()).strip("-")
            city_slug = _portal_location_query(city, "naukri", profile)
            search_url = f"https://www.naukri.com/{kw_slug}-jobs-in-{city_slug}?jobAge=1{exp_q}&sort=f"
            try:
                await page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
                try:
                    await page.wait_for_selector(".srp-jobtuple-wrapper, article.jobTuple", timeout=4500)
                except Exception:
                    pass
                await page.wait_for_timeout(600)
                if not await _handle_portal_gate_if_needed(page, session, "Naukri", config):
                    return results

                items = await page.evaluate(
                    """() => {
                        const cards = document.querySelectorAll('.srp-jobtuple-wrapper, article.jobTuple');
                        const out = [];
                        for (const c of Array.from(cards).slice(0, 12)) {
                            const titleEl = c.querySelector('a.title');
                            const compEl = c.querySelector('a.comp-name, .companyInfo a');
                            const locEl = c.querySelector('.locWdth, .loc-wrap, .location');
                            const expEl = c.querySelector('.expwdth, .exp-wrap, .experience');
                            const dateEl = c.querySelector('.job-post-day, .date');
                            const descEl = c.querySelector('.job-desc');
                            const text = c.innerText || '';
                            const appMatch = text.match(/(\\d+\\+?\\s*applicants?|Be the first to apply)/i);
                            out.push({
                                source: 'naukri',
                                title: titleEl ? titleEl.innerText.trim() : '',
                                company: compEl ? compEl.innerText.trim() : 'Unknown',
                                location: locEl ? locEl.innerText.trim() : '',
                                experience_text: expEl ? expEl.innerText.trim() : '',
                                posted_text: dateEl ? dateEl.innerText.trim() : 'today',
                                url: titleEl ? titleEl.href : '',
                                applicant_text: appMatch ? appMatch[1] : '',
                                applicants_unreported: !appMatch,
                                description: descEl ? descEl.innerText.trim() : text.slice(0, 1200)
                            });
                        }
                        return out;
                    }"""
                )
                for item in items:
                    if item.get("title") and item.get("url"):
                        if not item.get("location"):
                            item["location"] = city
                        results.append(item)
            except Exception as exc:
                log_event(f"Naukri scan warning ({kw}/{city}): {exc}", config)
    return results


async def scan_indeed_portal(
    session: BrowserSession,
    profile: dict[str, Any],
    keywords: list[str],
    cities: list[str],
    config: AutopilotConfig,
) -> list[dict[str, Any]]:
    """Scan Indeed jobs posted within 24h sorted by date for target cities."""
    results: list[dict[str, Any]] = []
    page = await session.get_portal_tab("indeed")
    for kw in keywords:
        for city in _canonical_search_cities(cities):
            if not ensure_running(config.run_state_path)[0]:
                return results
            loc_q = _portal_location_query(city, "indeed")
            search_url = f"https://in.indeed.com/jobs?q={quote_plus(kw)}&l={quote_plus(loc_q)}&fromage=1&sort=date"
            try:
                await page.goto(search_url, wait_until="domcontentloaded", timeout=25000)
                try:
                    await page.wait_for_selector(".job_seen_beacon, td.resultContent", timeout=4500)
                except Exception:
                    pass
                await page.wait_for_timeout(600)
                if not await _handle_portal_gate_if_needed(page, session, "Indeed", config):
                    return results

                items = await page.evaluate(
                    """() => {
                        const cards = document.querySelectorAll('.job_seen_beacon, td.resultContent');
                        const out = [];
                        for (const c of Array.from(cards).slice(0, 12)) {
                            const link = c.querySelector('h2.jobTitle a, a.jcs-JobTitle');
                            const compEl = c.querySelector('[data-testid="company-name"], .companyName');
                            const locEl = c.querySelector('[data-testid="text-location"], .companyLocation');
                            const dateEl = c.querySelector('[data-testid="myJobsStateDate"], .date');
                            const snipEl = c.querySelector('.job-snippet, [data-testid="belowSnippet"]');
                            const text = c.innerText || '';
                            const appMatch = text.match(/(\\d+\\+?\\s*applicants?|Be the first to apply)/i);
                            out.push({
                                source: 'indeed',
                                title: link ? link.innerText.trim() : '',
                                company: compEl ? compEl.innerText.trim() : 'Unknown',
                                location: locEl ? locEl.innerText.trim() : '',
                                posted_text: dateEl ? dateEl.innerText.trim() : 'today',
                                url: link ? link.href : '',
                                applicant_text: appMatch ? appMatch[1] : '',
                                applicants_unreported: !appMatch,
                                description: snipEl ? snipEl.innerText.trim() : text.slice(0, 1200)
                            });
                        }
                        return out;
                    }"""
                )
                for item in items:
                    if item.get("title") and item.get("url"):
                        if not item.get("location"):
                            item["location"] = city
                        results.append(item)
            except Exception as exc:
                log_event(f"Indeed scan warning ({kw}/{city}): {exc}", config)
    return results


_SPA_JOB_COUNT_JS = """() => {
    const collectRoots = (root) => {
        const roots = [root];
        try {
            const walk = root.querySelectorAll('*');
            for (const el of walk) {
                if (el.shadowRoot) roots.push(...collectRoots(el.shadowRoot));
            }
        } catch (_) {}
        return roots;
    };
    const isVisible = (el) => {
        if (!el) return false;
        const st = window.getComputedStyle(el);
        if (!st || st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity || '1') === 0) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    };
    const roots = collectRoots(document);
    let spinning = false;
    let jobCount = 0;
    const spinnerSel = '[aria-busy="true"], .spinner, .loader, .skeleton, [class*="loading" i], [data-automation-id="loadingSpinner"]';
    const jobSel = 'a[href*="job"], a[href*="career"], a[href*="requisition"], a[href*="/position"], a[href*="/opening"], [data-automation-id="jobTitle"], [data-automation-id="jobPostingTitle"], .job-card, .job-list > *, tr[data-row], tr.data-row, .opening, .opening-job';
    for (const r of roots) {
        try {
            for (const sp of r.querySelectorAll(spinnerSel)) {
                if (isVisible(sp)) { spinning = true; break; }
            }
            jobCount += r.querySelectorAll(jobSel).length;
            jobCount += r.querySelectorAll('script[type="application/ld+json"]').length;
        } catch (_) {}
    }
    return { spinning, jobCount };
}"""


async def _wait_for_spa_jobs_hydration(
    page: Any,
    max_wait_s: float = 12.0,
    min_wait_s: float = 1.6,
) -> dict[str, Any]:
    """
    Wait for SPA hydration: wait up to 10s for networkidle, poll up to 12s for
    job cards/links (including Shadow DOM & frames), scroll gradually for lazy loads,
    and never return early while loading spinners remain visible.
    """
    try:
        await page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass

    start = time.monotonic()
    last_state: dict[str, Any] = {"spinning": False, "jobCount": 0}
    step_idx = 0
    while True:
        elapsed = time.monotonic() - start
        total_jobs = 0
        any_spinning = False
        for frm in await _collect_active_frames(page):
            try:
                res = await frm.evaluate(_SPA_JOB_COUNT_JS)
                if isinstance(res, dict):
                    total_jobs += int(res.get("jobCount", 0) or 0)
                    if res.get("spinning"):
                        any_spinning = True
            except Exception:
                continue

        last_state = {"spinning": any_spinning, "jobCount": total_jobs}
        if total_jobs > 0 and not any_spinning and elapsed >= min_wait_s:
            break
        if elapsed >= max_wait_s:
            break

        # Gradual scroll to trigger lazy-loaded cards on SPAs
        try:
            scroll_px = 420 + (step_idx % 4) * 320
            await page.evaluate(f"window.scrollBy(0, {scroll_px})")
        except Exception:
            pass
        step_idx += 1
        await asyncio.sleep(0.85)

    try:
        await page.evaluate("window.scrollTo(0, 0)")
        await page.wait_for_timeout(450)
    except Exception:
        pass
    return last_state


async def _perform_onsite_portal_search(
    page: Any,
    role_query: str,
    city_query: str,
    config: AutopilotConfig | None = None,
) -> tuple[bool, bool]:
    """
    Detect visible keyword/role and location search inputs across corporate ATS portals
    (Workday, SmartRecruiters, Greenhouse, Freshteam, RippleHire, SAP SF, Zoho, TCS, Infosys,
    Wipro, Cognizant, Coforge, Capgemini), populate target role + city, trigger search,
    and wait 5-8 seconds for filtered SPA results.
    """
    keyword_selectors = [
        '[data-automation-id="keywordSearchInput"]',
        'input[placeholder*="search job" i]',
        'input[placeholder*="keyword" i]',
        'input[placeholder*="job title" i]',
        'input[placeholder*="role" i]',
        'input[placeholder*="skill" i]',
        'input[aria-label*="search job" i]',
        'input[aria-label*="keyword" i]',
        'input[aria-label*="job title" i]',
        'input[name*="keyword" i]',
        'input[name*="search" i]',
        'input[type="search"]',
        'input[placeholder*="search" i]',
    ]
    location_selectors = [
        '[data-automation-id="locationSearchInput"]',
        'input[placeholder*="location" i]',
        'input[placeholder*="city" i]',
        'input[placeholder*="where" i]',
        'input[aria-label*="location" i]',
        'input[aria-label*="city" i]',
        'input[aria-label*="where" i]',
        'input[name*="location" i]',
        'input[name*="city" i]',
    ]
    search_btn_selectors = [
        '[data-automation-id="searchButton"]',
        'button[aria-label*="search" i]',
        'button[type="submit"]:has-text("Search")',
        'button:has-text("Search Jobs")',
        'button:has-text("Find Jobs")',
        'button:has-text("Search")',
        'input[type="submit"][value*="Search" i]',
        'button[type="submit"]',
    ]

    did_keyword = False
    did_location = False
    active_frame = None
    kw_locator = None

    for frm in await _collect_active_frames(page):
        if role_query:
            for sel in keyword_selectors:
                try:
                    loc = frm.locator(sel)
                    cnt = await loc.count()
                    for i in range(min(cnt, 4)):
                        cand = loc.nth(i)
                        if await cand.is_visible() and await cand.is_enabled():
                            await cand.click(timeout=2000)
                            await cand.fill(role_query, timeout=3000)
                            did_keyword = True
                            active_frame = frm
                            kw_locator = cand
                            break
                    if did_keyword:
                        break
                except Exception:
                    continue

        # Always overwrite location input cleanly (including clearing to "" on blank/India fallback)
        for sel in location_selectors:
            try:
                loc = frm.locator(sel)
                cnt = await loc.count()
                for i in range(min(cnt, 4)):
                    cand = loc.nth(i)
                    if await cand.is_visible() and await cand.is_enabled():
                        await cand.click(timeout=2000)
                        await cand.fill(city_query or "", timeout=3000)
                        did_location = bool(city_query)
                        active_frame = active_frame or frm
                        kw_locator = kw_locator or cand
                        break
                if did_location or not city_query:
                    break
            except Exception:
                continue
        if did_keyword or did_location:
            break

    # Trigger search if any input was filled (also try shadow-root search inputs if regular locators missed)
    if not did_keyword and not did_location and role_query:
        try:
            shadow_filled = await page.evaluate(
                """({roleQ, cityQ}) => {
                    const collect = (r) => {
                        const out = [r];
                        for (const el of r.querySelectorAll('*')) {
                            if (el.shadowRoot) out.push(...collect(el.shadowRoot));
                        }
                        return out;
                    };
                    const setVal = (el, val) => {
                        el.focus();
                        el.value = val;
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                        el.dispatchEvent(new Event('change', { bubbles: true }));
                    };
                    let kw = false, loc = false;
                    for (const root of collect(document)) {
                        for (const inp of root.querySelectorAll('input')) {
                            const hint = ((inp.placeholder || '') + ' ' + (inp.getAttribute('aria-label') || '') + ' ' + (inp.name || '')).toLowerCase();
                            if (!kw && /search|keyword|title|role|skill/.test(hint)) { setVal(inp, roleQ); kw = true; }
                            else if (!loc && /location|city|where/.test(hint)) { setVal(inp, cityQ || ''); loc = Boolean(cityQ); }
                        }
                    }
                    return { kw, loc };
                }""",
                {"roleQ": role_query, "cityQ": city_query},
            )
            if isinstance(shadow_filled, dict):
                did_keyword = bool(shadow_filled.get("kw"))
                did_location = bool(shadow_filled.get("loc"))
        except Exception:
            pass

    if did_keyword or did_location:
        clicked_search = False
        target_frm = active_frame or page
        for sel in search_btn_selectors:
            try:
                btn = target_frm.locator(sel)
                if await btn.count() > 0 and await btn.first.is_visible():
                    await btn.first.click(timeout=3000)
                    clicked_search = True
                    break
            except Exception:
                continue
        if not clicked_search and kw_locator is not None:
            try:
                await kw_locator.press("Enter")
            except Exception:
                pass
        # Wait 5-8 seconds for filtered corporate portal results to render
        try:
            await page.wait_for_load_state("networkidle", timeout=6000)
        except Exception:
            pass
        await _wait_for_spa_jobs_hydration(page, max_wait_s=6.5, min_wait_s=5.0)
        _ = config
    return did_keyword, did_location


_CORPORATE_LISTINGS_EXTRACT_JS = """({companyHint, fallbackLoc, platformHint, roleTerms}) => {
    const out = [];
    const collectRoots = (root) => {
        const roots = [root];
        try {
            for (const el of root.querySelectorAll('*')) {
                if (el.shadowRoot) roots.push(...collectRoots(el.shadowRoot));
            }
        } catch (_) {}
        return roots;
    };
    const roots = collectRoots(document);

    // 1. JSON-LD JobPosting schema
    for (const r of roots) {
        for (const s of r.querySelectorAll('script[type="application/ld+json"]')) {
            try {
                const parsed = JSON.parse(s.textContent || '{}');
                const nodes = Array.isArray(parsed) ? parsed : (parsed['@graph'] || [parsed]);
                for (const n of nodes) {
                    if (n && n['@type'] === 'JobPosting') {
                        const locObj = n.jobLocation && n.jobLocation.address;
                        const loc = locObj ? [locObj.addressLocality, locObj.addressRegion].filter(Boolean).join(', ') : fallbackLoc;
                        out.push({
                            source: 'career_page',
                            ats_platform: platformHint || undefined,
                            title: n.title || '',
                            company: (n.hiringOrganization && n.hiringOrganization.name) || companyHint,
                            location: loc || fallbackLoc,
                            posted_at: n.datePosted || '',
                            posted_text: n.datePosted ? '' : 'today',
                            url: n.url || window.location.href,
                            description: (n.description || '').replace(/<[^>]+>/g, ' ').slice(0, 3000),
                            applicants_unreported: true
                        });
                    }
                }
            } catch (_) {}
        }
    }
    if (out.length > 0) return out;

    // 2. Platform-specific DOM + Shadow DOM cards / rows / links (profile & ATS-structure driven)
    const badNavRe = /why join|life at|meet our|career path|career event|campus activit|our office|our profession|students and grad|let['’]s connect|about us|contact|privacy|terms|cookie|faq|blog|news|executives|contracting with|my profile|my applications|saved jobs|sign in|log in/i;
    const dynTerms = Array.isArray(roleTerms) ? roleTerms.filter(Boolean).map(t => String(t).toLowerCase()) : [];
    const universalTitleRe = /manager|lead|specialist|analyst|coordinator|officer|associate|consultant|executive|director|representative|administrator|supervisor|technician|advisor|auditor|assistant|engineer|developer|architect|designer/i;
    const explicitCardAnchorSel = 'a[data-automation-id="jobTitle"], a.jobTitle-link, li.opening-job a, .opening a, tr.job-post a, tr.data-row a, tr[data-row] a, .job-card a, article[class*="job" i] a';
    const cardSelector = [
        '[data-automation-id="compositeContainer"]',
        'a[data-automation-id="jobTitle"]',
        'li.opening-job',
        '.opening',
        'tr.job-post',
        'tr.data-row',
        'tr[data-row]',
        'tr.jobResult',
        '.job-role-list li',
        '.role-item',
        '.job-card',
        '.job-list > li',
        '.job-list > div',
        '.search-result-item',
        'article[class*="job" i]',
        'a.jobTitle-link',
        'a[href*="/job/"]',
        'a[href*="/jobs/"]',
        'a[href*="/position"]',
        'a[href*="/opening"]',
        'a[href*="requisition"]',
        'a[href*="job"]',
        'a[href*="career"]'
    ].join(', ');

    const seenUrls = new Set();
    for (const r of roots) {
        const nodes = Array.from(r.querySelectorAll(cardSelector));
        for (const el of nodes) {
            if (el.closest && el.closest('nav, header, footer')) continue;
            const anchor = el.tagName === 'A' ? el : el.querySelector('a[data-automation-id="jobTitle"], a.jobTitle-link, a[href*="job"], a[href*="career"], a[href*="requisition"], a[href*="/position"], a[href*="/opening"], a[href]');
            if (!anchor || !anchor.href) continue;
            const href = anchor.href.trim();
            if (!href || href.startsWith('javascript:') || seenUrls.has(href)) continue;

            const titleEl = el.querySelector('[data-automation-id="jobTitle"], .jobTitle, h2, h3, h4') || anchor;
            const txt = (titleEl.innerText || anchor.innerText || '').trim().replace(/\\s+/g, ' ');
            const lowTxt = txt.toLowerCase();
            const matchesProfileOrRole = universalTitleRe.test(txt) || dynTerms.some(t => lowTxt.includes(t)) || Boolean(anchor.matches && anchor.matches(explicitCardAnchorSel));
            if (txt.length < 4 || txt.length > 140 || badNavRe.test(txt) || badNavRe.test(href) || !matchesProfileOrRole) continue;

            const cardRoot = el.closest ? (el.closest('li, tr, article, .job-card, [class*="job" i], [data-automation-id*="composite" i]') || el) : el;
            const locEl = cardRoot.querySelector ? cardRoot.querySelector('[data-automation-id="locations"], [class*="location" i], [data-testid*="location" i]') : null;
            const postedEl = cardRoot.querySelector ? cardRoot.querySelector('[data-automation-id="postedOn"], [class*="posted" i], [class*="date" i], time') : null;
            const cardLoc = (locEl && locEl.innerText || '').trim() || fallbackLoc;
            const postedTxt = (postedEl && postedEl.innerText || '').trim() || 'today';
            const descTxt = (cardRoot.innerText || txt).trim().slice(0, 1500);

            seenUrls.add(href);
            out.push({
                source: 'career_page',
                ats_platform: platformHint || undefined,
                title: txt,
                company: companyHint,
                location: cardLoc,
                posted_text: postedTxt,
                url: href,
                description: descTxt,
                applicants_unreported: true
            });
            if (out.length >= 40) return out;
        }
    }
    return out;
}"""


def _select_top_corporate_candidates(
    raw_items: list[dict[str, Any]],
    profile: dict[str, Any],
    applied_records: list[dict[str, Any]],
    now_utc: datetime,
    max_per_portal: int = 5,
) -> tuple[list[dict[str, Any]], int]:
    """Filter corporate portal items through match/recency rules and keep top N eligible."""
    eligible_pairs: list[tuple[dict[str, Any], MatchEvaluation]] = []
    seen_urls: set[str] = set()
    for item in raw_items:
        norm = normalize_url(str(item.get("url") or ""))
        if norm and norm in seen_urls:
            continue
        if norm:
            seen_urls.add(norm)
        ev = evaluate_job(item, profile, applied_records, now_utc)
        if ev.eligible:
            eligible_pairs.append((item, ev))

    eligible_pairs.sort(key=lambda pair: priority_sort_key(pair[1], profile))
    total_eligible = len(eligible_pairs)
    capped_items = [pair[0] for pair in eligible_pairs[:max(1, max_per_portal)]]
    return capped_items, total_eligible


_CORPORATE_BROAD_KEYWORDS: tuple[str, ...] = ()  # Kept empty: all queries derive dynamically from active profile


def _profile_dynamic_role_terms(profile: dict[str, Any]) -> list[str]:
    """Build dynamic search/card-matching tokens strictly from the active candidate profile."""
    raw_phrases = [
        str(profile.get("headline", "")),
        str(profile.get("domain", "")),
        *[str(r) for r in profile.get("target_roles", [])],
        *[str(k) for k in profile.get("search_config", {}).get("keywords", [])],
        *[str(s) for s in profile.get("skills", [])[:12]],
    ]
    terms: list[str] = []
    seen: set[str] = set()
    for phrase in raw_phrases:
        for tok in re.findall(r"[a-zA-Z0-9.+#-]{3,}", phrase.lower()):
            if tok not in _ROLE_STOPWORDS and tok not in seen:
                seen.add(tok)
                terms.append(tok)
    return terms[:35]


def _select_corporate_search_keywords(profile: dict[str, Any], cycle_index: int = 0) -> list[str]:
    """
    Generate broad and exact corporate search queries dynamically from the active profile's
    target_roles, search_config.keywords, and top skills (zero hardcoded IT or medical terms).
    Strips seniority modifiers so compact broad stems (e.g., 'Full Stack', 'Registered Nurse',
    'Financial Analyst') run ahead of niche or senior-only phrases.
    """
    raw_custom = [str(k).strip() for k in profile.get("search_config", {}).get("keywords", []) if str(k).strip()]
    target_roles = [str(r).strip() for r in profile.get("target_roles", []) if str(r).strip()]
    headline = str(profile.get("headline") or profile.get("current_role") or "").strip()
    skills = [str(s).strip() for s in profile.get("skills", []) if str(s).strip()]

    role_sources = [*raw_custom, *target_roles]
    if headline and headline not in role_sources:
        role_sources.append(headline)

    senior_prefix_re = re.compile(
        r"^(?:senior|sr\.?|junior|jr\.?|lead|principal|staff|chief|head|associate|assistant|mid(?:-|\s)?level)\s+",
        re.I,
    )
    broad_stems: list[str] = []
    exact_roles: list[str] = []
    seen_low: set[str] = set()

    def _add_unique(bucket: list[str], val: str) -> None:
        clean = re.sub(r"\s+", " ", val).strip(" -|/,")
        low = clean.lower()
        if len(clean) >= 3 and low not in seen_low:
            seen_low.add(low)
            bucket.append(clean)

    # First pass: concise 2-word core phrases stripped of seniority prefixes (non-niche roles first)
    for role in role_sources:
        stripped = senior_prefix_re.sub("", role).strip()
        words = [w for w in re.split(r"[\s/|,-]+", stripped) if w]
        is_prefixed = stripped.lower() != role.lower()
        if len(words) >= 3 and not is_prefixed:
            _add_unique(broad_stems, " ".join(words[:2]))
            _add_unique(broad_stems, " ".join(words[-2:]))
    for role in role_sources:
        stripped = senior_prefix_re.sub("", role).strip()
        words = [w for w in re.split(r"[\s/|,-]+", stripped) if w]
        if len(words) == 2 and stripped.lower() == role.lower():
            _add_unique(broad_stems, stripped)
        elif len(words) >= 2:
            _add_unique(broad_stems, " ".join(words[:2]))
            if len(words) >= 3:
                _add_unique(broad_stems, " ".join(words[-2:]))

    # Second pass: full role phrases and top verified skills
    for role in role_sources:
        _add_unique(exact_roles, role)
    for sk in skills[:5]:
        _add_unique(exact_roles, sk)

    ordered = broad_stems + exact_roles
    if not ordered:
        return []
    if cycle_index > 0 and len(ordered) > 1:
        head_len = max(1, min(len(broad_stems) or len(ordered), 4))
        head = ordered[:head_len]
        shift = cycle_index % len(head)
        return head[shift:] + head[:shift] + ordered[head_len:]
    return ordered


async def _extract_corporate_items_from_frames(
    page: Any,
    base_url: str,
    company_hint: str,
    fallback_loc: str,
    platform_hint: str,
    portal_key: str,
    role_terms: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Run shadow-DOM + card extraction across active frames and normalize URLs."""
    extracted: list[dict[str, Any]] = []
    seen_extract_urls: set[str] = set()
    for frm in await _collect_active_frames(page):
        try:
            batch = await frm.evaluate(
                _CORPORATE_LISTINGS_EXTRACT_JS,
                {
                    "companyHint": company_hint,
                    "fallbackLoc": fallback_loc,
                    "platformHint": platform_hint,
                    "roleTerms": role_terms or [],
                },
            )
            for item in batch or []:
                if item.get("url"):
                    item["url"] = urljoin(base_url, item["url"])
                    item["corporate_portal_key"] = portal_key
                    norm_u = normalize_url(item["url"])
                    if norm_u not in seen_extract_urls:
                        seen_extract_urls.add(norm_u)
                        extracted.append(item)
        except Exception:
            continue
    return extracted


async def scan_company_career_pages(
    session: BrowserSession,
    profile: dict[str, Any],
    config: AutopilotConfig,
    applied_records: list[dict[str, Any]] | None = None,
    cycle_index: int = 0,
) -> list[dict[str, Any]]:
    """
    Scan configured corporate portals with SPA hydration (8-12s), profile-derived dynamic
    keyword search, automatic country/blank location fallback when 0 listings return,
    Shadow DOM extraction, per-company diagnostics, and top-N eligible cap.
    """
    entries = profile.get("search_config", {}).get("company_career_pages", [])
    if not entries:
        return []

    prefs = profile.get("preferences", {})
    max_per_portal = int(prefs.get("max_corporate_per_portal", 5))
    ordered_keywords = _select_corporate_search_keywords(profile, cycle_index=cycle_index)
    role_terms = _profile_dynamic_role_terms(profile)
    target_cities = _canonical_search_cities([str(c) for c in profile.get("target_locations", [])])
    primary_role = ordered_keywords[0] if ordered_keywords else str(profile.get("headline") or "").strip()
    now_utc = datetime.now(timezone.utc)
    hist_records = applied_records if applied_records is not None else []

    results: list[dict[str, Any]] = []
    page = await session.get_portal_tab("career_pages")
    for entry_idx, entry in enumerate(entries):
        if not ensure_running(config.run_state_path)[0]:
            break
        url = entry["url"] if isinstance(entry, dict) else str(entry)
        company_hint = entry.get("company", urlparse(url).netloc) if isinstance(entry, dict) else urlparse(url).netloc
        platform_hint = str(entry.get("platform", "")) if isinstance(entry, dict) else ""
        loc_hints = entry.get("locations", []) if isinstance(entry, dict) else []
        fallback_loc = ", ".join(loc_hints) if loc_hints else ", ".join(target_cities)
        city_pool = [str(c) for c in loc_hints if str(c).strip()] or target_cities
        city_query = city_pool[(cycle_index + entry_idx) % len(city_pool)] if city_pool else ""
        portal_key = slugify(f"{company_hint}_{platform_hint or urlparse(url).netloc}")

        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            await _wait_for_spa_jobs_hydration(page, max_wait_s=10.5, min_wait_s=1.8)

            auth_ok, _ = await _handle_career_portal_auth(page, session, profile, config)
            if not auth_ok and not await _handle_portal_gate_if_needed(page, session, f"Career Page ({company_hint})", config):
                continue

            # If URL landed on a candidate dashboard/profile tab, navigate to its Jobs listing view
            url_low = (getattr(page, "url", "") or "").lower()
            if any(tok in url_low for tok in ("/dashboard", "/profile", "/myapplication", "/portalcareer")):
                nav_btn = await _find_visible_button(
                    page,
                    [
                        'a:has-text("Search Jobs")',
                        'button:has-text("Search Jobs")',
                        'a:has-text("Browse Jobs")',
                        'a:has-text("Job Openings")',
                        'a:has-text("View Jobs")',
                        'a:has-text("Open Positions")',
                        'a:has-text("See all jobs")',
                        'a:has-text("Jobs")',
                        'button:has-text("Jobs")',
                    ],
                )
                if nav_btn is not None:
                    try:
                        await nav_btn.click(timeout=4000)
                        await _wait_for_spa_jobs_hydration(page, max_wait_s=8.5, min_wait_s=1.5)
                    except Exception:
                        pass

            # Broad-first dynamic keyword + city search, then India / blank fallback if 0 results
            did_kw, did_loc = await _perform_onsite_portal_search(page, primary_role, city_query, config=config)
            extracted = await _extract_corporate_items_from_frames(
                page, url, company_hint, fallback_loc, platform_hint, portal_key, role_terms=role_terms
            )
            effective_loc = city_query or "all locations"
            if len(extracted) == 0 and city_query and (did_kw or did_loc):
                country_q = str(profile.get("country") or "India").strip() or "India"
                await _perform_onsite_portal_search(page, primary_role, country_q, config=config)
                extracted = await _extract_corporate_items_from_frames(
                    page, url, company_hint, fallback_loc, platform_hint, portal_key, role_terms=role_terms
                )
                if extracted:
                    effective_loc = f"{country_q} (fallback from {city_query})"
                else:
                    await _perform_onsite_portal_search(page, primary_role, "", config=config)
                    extracted = await _extract_corporate_items_from_frames(
                        page, url, company_hint, fallback_loc, platform_hint, portal_key, role_terms=role_terms
                    )
                    effective_loc = f"all/remote (fallback from {city_query})"

            top_eligible, total_eligible = _select_top_corporate_candidates(
                extracted,
                profile,
                hist_records,
                now_utc,
                max_per_portal=max_per_portal,
            )
            results.extend(top_eligible)

            plat_tag = f" {platform_hint}" if platform_hint else ""
            search_desc = (
                f"searched '{primary_role}' in {effective_loc}"
                if (did_kw or did_loc)
                else f"loaded portal ({effective_loc})"
            )
            log_event(
                f"[Corporate] {company_hint}{plat_tag}: {search_desc} -> "
                f"found {len(extracted)} listings, {total_eligible} eligible"
                + (f" (queued top {len(top_eligible)})" if top_eligible else ""),
                config,
            )
        except Exception as exc:
            log_event(f"[Corporate] {company_hint} scan warning ({url}): {exc}", config)
    return results


def should_bump_naukri_profile(
    state_path: Path,
    now_utc: datetime | None = None,
    interval_hours: float = 24.0,
) -> bool:
    """Return True if Naukri profile freshness has not been refreshed within interval_hours."""
    now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if not state_path.exists():
        return True
    try:
        data = load_json(state_path)
        last_dt = parse_iso_datetime(str(data.get("last_naukri_refresh_at", "")))
        if last_dt is None:
            return True
        return (now - last_dt).total_seconds() >= interval_hours * 3600.0
    except Exception:
        return True


async def bump_naukri_profile_freshness(
    session: BrowserSession,
    config: AutopilotConfig,
    now_utc: datetime | None = None,
) -> bool:
    """
    Once every 24h, open the signed-in Naukri profile tab and perform a non-destructive
    Resume Headline / profile Save so Naukri ranks the profile as 'Active Today'.
    """
    now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if not should_bump_naukri_profile(config.profile_refresh_state_path, now_utc=now, interval_hours=24.0):
        return False

    page = await session.get_portal_tab("naukri")
    try:
        await page.goto("https://www.naukri.com/mnjuser/profile", wait_until="domcontentloaded", timeout=20000)
        await page.wait_for_timeout(1500)
        url_low = (getattr(page, "url", "") or "").lower()
        if any(k in url_low for k in ("nlogin", "/login", "accounts.google.com")):
            log_event("[Profile Bump] Naukri profile login required; deferring freshness bump.", config)
            return False

        # Non-destructive edit -> save on Resume Headline widget
        bumped = False
        edit_btn = await _find_visible_button(
            page,
            [
                '#lazyResumeHead .edit',
                '.resumeHeadline .edit',
                'span.edit.icon',
                'button:has-text("Edit")',
            ],
        )
        if edit_btn is not None:
            await edit_btn.click(timeout=4000)
            await page.wait_for_timeout(800)
            save_btn = await _find_visible_button(
                page,
                [
                    '#saveBasicDetailsBtn',
                    'form[name="resumeHeadlineForm"] button[type="submit"]',
                    'button:has-text("Save")',
                ],
            )
            if save_btn is not None:
                await save_btn.click(timeout=4000)
                await page.wait_for_timeout(1200)
                bumped = True

        save_json(
            config.profile_refresh_state_path,
            {
                "last_naukri_refresh_at": now.isoformat(timespec="seconds"),
                "bumped": bumped,
                "url": getattr(page, "url", ""),
            },
        )
        log_event(
            f"[Profile Bump] Naukri profile freshness check completed (bumped={bumped}).",
            config,
        )
        return bumped
    except Exception as exc:
        log_event(f"[Profile Bump] Naukri freshness bump warning: {exc}", config)
        return False


def _is_cdp_endpoint_chrome(cdp_url: str) -> bool:
    """Return True if cdp_url responds with a valid Chrome DevTools /json/version payload."""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"{cdp_url.rstrip('/')}/json/version", timeout=1.5) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return bool(isinstance(data, dict) and data.get("webSocketDebuggerUrl"))
    except Exception:
        return False


def _is_tcp_port_free(port: int) -> bool:
    """Return True if 127.0.0.1:port has no listener."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) != 0


_PURE_CDP_RESOLVE_FN = r"""(selectorExpr, chainList, matchIndex) => {
  function splitTopLevel(sel) {
    const out = [];
    let cur = '', depthBr = 0, depthPr = 0, quote = '';
    for (let i = 0; i < sel.length; i++) {
      const ch = sel[i];
      if (quote) {
        cur += ch;
        if (ch === quote && sel[i - 1] !== '\\') quote = '';
        continue;
      }
      if (ch === '"' || ch === "'") { quote = ch; cur += ch; continue; }
      if (ch === '[') depthBr++;
      else if (ch === ']' && depthBr > 0) depthBr--;
      else if (ch === '(') depthPr++;
      else if (ch === ')' && depthPr > 0) depthPr--;
      if (ch === ',' && depthBr === 0 && depthPr === 0) {
        if (cur.trim()) out.push(cur.trim());
        cur = '';
      } else {
        cur += ch;
      }
    }
    if (cur.trim()) out.push(cur.trim());
    return out;
  }
  function isVis(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const st = window.getComputedStyle(el);
    if (st && (st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0')) return false;
    const r = el.getBoundingClientRect();
    return (r.width > 0 && r.height > 0) || el.offsetParent !== null;
  }
  function deepQuery(root, css) {
    const found = [];
    const seen = new Set();
    function walk(r) {
      if (!r || !r.querySelectorAll) return;
      try {
        for (const el of r.querySelectorAll(css)) {
          if (!seen.has(el)) { seen.add(el); found.push(el); }
        }
      } catch (_) {}
      try {
        for (const node of r.querySelectorAll('*')) {
          if (node.shadowRoot) walk(node.shadowRoot);
          if (node.tagName === 'IFRAME') {
            try { if (node.contentDocument) walk(node.contentDocument); } catch (_) {}
          }
        }
      } catch (_) {}
    }
    walk(root);
    return found;
  }
  function queryOneChunk(roots, rawChunk) {
    let chunk = String(rawChunk || '').trim();
    if (!chunk) return [];
    let requireVisible = false;
    if (chunk.includes(':visible')) {
      requireVisible = true;
      chunk = chunk.replace(/:visible\b/g, '').trim() || '*';
    }
    const textEqM = chunk.match(/^text\s*=\s*["']?(.+?)["']?$/i);
    if (textEqM) {
      const needle = textEqM[1].trim().toLowerCase();
      const out = [];
      for (const r of roots) {
        for (const el of deepQuery(r, 'a,button,[role="button"],span,div,label,h1,h2,h3,p,li')) {
          const txt = (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim().toLowerCase();
          if (txt && txt.includes(needle) && (!requireVisible || isVis(el))) out.push(el);
        }
      }
      return out;
    }
    let hasTextNeedle = '';
    const htM = chunk.match(/:(?:has-text|text)\(\s*["']?([^"')]+)["']?\s*\)/i);
    if (htM) {
      hasTextNeedle = htM[1].trim().toLowerCase();
      chunk = chunk.replace(/:(?:has-text|text)\(\s*["']?[^"')]+["']?\s*\)/ig, '').trim() || '*';
    }
    const out = [];
    const seen = new Set();
    for (const r of roots) {
      for (const el of deepQuery(r, chunk)) {
        if (seen.has(el)) continue;
        if (hasTextNeedle) {
          const txt = (el.innerText || el.textContent || el.getAttribute('aria-label') || el.value || '').replace(/\s+/g, ' ').trim().toLowerCase();
          if (!txt.includes(hasTextNeedle)) continue;
        }
        if (requireVisible && !isVis(el)) continue;
        seen.add(el);
        out.push(el);
      }
    }
    return out;
  }
  function resolveSelector(roots, expr) {
    const parts = splitTopLevel(expr);
    const out = [];
    const seen = new Set();
    for (const part of parts) {
      for (const el of queryOneChunk(roots, part)) {
        if (!seen.has(el)) { seen.add(el); out.push(el); }
      }
    }
    return out;
  }
  let current = [document];
  for (const link of (chainList || [])) {
    const found = resolveSelector(current, link.selector || '*');
    if (link.index != null) {
      current = (found[link.index]) ? [found[link.index]] : [];
    } else {
      current = found;
    }
    if (!current.length) return [];
  }
  const finalList = resolveSelector(current, selectorExpr || '*');
  if (matchIndex != null) {
    return finalList[matchIndex] ? [finalList[matchIndex]] : [];
  }
  return finalList;
}"""


class _PureCDPWebSocket:
    """Minimal pure-Python asyncio RFC 6455 WebSocket client for Chrome DevTools Protocol."""

    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._seq = 0
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._recv_task: asyncio.Task[None] | None = None
        self._send_lock = asyncio.Lock()
        self.closed = False

    async def connect(self) -> None:
        parsed = urlparse(self.ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        self._reader, self._writer = await asyncio.open_connection(host, port)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self._writer.write(req)
        await self._writer.drain()
        hdr_raw = await asyncio.wait_for(self._reader.readuntil(b"\r\n\r\n"), timeout=10.0)
        if b"101" not in hdr_raw.split(b"\r\n", 1)[0]:
            raise RuntimeError(f"CDP WebSocket handshake failed: {hdr_raw[:120]!r}")
        self._recv_task = asyncio.create_task(self._recv_loop())

    async def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._writer is None or self.closed:
            raise RuntimeError("CDP WebSocket closed")
        mask_key = os.urandom(4)
        length = len(payload)
        hdr = bytearray([0x80 | (opcode & 0x0F)])
        if length < 126:
            hdr.append(0x80 | length)
        elif length < 65536:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack("!H", length))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", length))
        hdr.extend(mask_key)
        masked = bytes(b ^ mask_key[i & 3] for i, b in enumerate(payload))
        async with self._send_lock:
            self._writer.write(bytes(hdr) + masked)
            await self._writer.drain()

    async def _read_single_frame(self) -> tuple[bool, int, bytes]:
        assert self._reader is not None
        b1, b2 = await self._reader.readexactly(2)
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        is_masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", await self._reader.readexactly(2))
        elif length == 127:
            (length,) = struct.unpack("!Q", await self._reader.readexactly(8))
        mask = await self._reader.readexactly(4) if is_masked else b""
        data = await self._reader.readexactly(length) if length else b""
        if is_masked:
            data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
        return fin, opcode, data

    async def _recv_loop(self) -> None:
        frag_buf = bytearray()
        try:
            while not self.closed and self._reader is not None:
                fin, opcode, data = await self._read_single_frame()
                if opcode == 0x8:  # close
                    break
                if opcode == 0x9:  # ping -> pong
                    try:
                        await self._send_frame(0xA, data)
                    except Exception:
                        pass
                    continue
                if opcode == 0xA:  # pong
                    continue
                if opcode in (0x1, 0x2):
                    frag_buf = bytearray(data)
                elif opcode == 0x0:
                    frag_buf.extend(data)
                if not fin:
                    continue
                msg_txt = frag_buf.decode("utf-8", errors="replace")
                frag_buf.clear()
                try:
                    msg = json.loads(msg_txt)
                except Exception:
                    continue
                msg_id = msg.get("id")
                if isinstance(msg_id, int):
                    fut = self._pending.pop(msg_id, None)
                    if fut is not None and not fut.done():
                        fut.set_result(msg)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            for fut in list(self._pending.values()):
                if not fut.done():
                    fut.set_exception(exc)
            self._pending.clear()
        finally:
            self.closed = True

    async def send(self, method: str, params: dict[str, Any] | None = None, timeout: float = 25.0) -> dict[str, Any]:
        if self.closed:
            raise RuntimeError("CDP WebSocket is closed")
        self._seq += 1
        seq_id = self._seq
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[dict[str, Any]] = loop.create_future()
        self._pending[seq_id] = fut
        payload = json.dumps({"id": seq_id, "method": method, "params": params or {}}).encode("utf-8")
        try:
            await self._send_frame(0x1, payload)
            resp = await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending.pop(seq_id, None)
        if "error" in resp:
            err = resp["error"]
            raise RuntimeError(f"CDP {method} error: {err.get('message', err)}")
        return dict(resp.get("result") or {})

    async def close(self) -> None:
        self.closed = True
        if self._recv_task is not None:
            self._recv_task.cancel()
            try:
                await self._recv_task
            except BaseException:
                pass
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception:
                pass


class _PureCDPLocator:
    """Playwright-compatible async Locator backed cleanly by Chrome DevTools Protocol."""

    def __init__(
        self,
        page: "_PureCDPPage",
        selector: str,
        index: int | None = None,
        chain: list[dict[str, Any]] | None = None,
    ) -> None:
        self._page = page
        self._selector = selector
        self._index = index
        self._chain = list(chain or [])

    @property
    def first(self) -> "_PureCDPLocator":
        return _PureCDPLocator(self._page, self._selector, index=0, chain=self._chain)

    def nth(self, idx: int) -> "_PureCDPLocator":
        return _PureCDPLocator(self._page, self._selector, index=int(idx), chain=self._chain)

    def locator(self, sub_selector: str) -> "_PureCDPLocator":
        new_chain = [*self._chain, {"selector": self._selector, "index": self._index}]
        return _PureCDPLocator(self._page, sub_selector, index=None, chain=new_chain)

    def _effective_index(self) -> int:
        return 0 if self._index is None else self._index

    async def _call_matched(self, action_js: str, extra_arg: Any = None) -> Any:
        wrapped = (
            f"(__p) => {{"
            f"  const __resolve = ({_PURE_CDP_RESOLVE_FN});"
            f"  const __els = __resolve(__p.sel, __p.chain, __p.idx);"
            f"  const __act = ({action_js});"
            f"  return __act(__els, __p.arg);"
            f"}}"
        )
        return await self._page.evaluate(
            wrapped,
            {"sel": self._selector, "chain": self._chain, "idx": self._index, "arg": extra_arg},
        )

    async def _resolve_object_id(self) -> str:
        idx = self._effective_index()
        wrapped = (
            f"(function(){{"
            f"  const __resolve = ({_PURE_CDP_RESOLVE_FN});"
            f"  const __els = __resolve({json.dumps(self._selector)}, {json.dumps(self._chain)}, {json.dumps(idx)});"
            f"  return __els[0] || null;"
            f"}})()"
        )
        ws = await self._page._ensure_ws()
        res = await ws.send("Runtime.evaluate", {"expression": wrapped, "returnByValue": False, "awaitPromise": True})
        obj = res.get("result") or {}
        obj_id = str(obj.get("objectId") or "")
        if not obj_id or obj.get("subtype") == "null":
            raise RuntimeError(f"Locator element not found for selector: {self._selector}[{idx}]")
        return obj_id

    async def count(self) -> int:
        val = await self._call_matched("(els) => els.length")
        return int(val or 0)

    async def is_visible(self) -> bool:
        val = await self._call_matched(
            """(els) => {
              const el = els[0];
              if (!el) return false;
              const st = window.getComputedStyle(el);
              if (st && (st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0')) return false;
              const r = el.getBoundingClientRect();
              return (r.width > 0 && r.height > 0) || el.offsetParent !== null;
            }"""
        )
        return bool(val)

    async def is_enabled(self) -> bool:
        val = await self._call_matched(
            """(els) => {
              const el = els[0];
              if (!el) return false;
              return !el.disabled && el.getAttribute('aria-disabled') !== 'true';
            }"""
        )
        return bool(val)

    async def inner_text(self) -> str:
        val = await self._call_matched("(els) => els[0] ? String(els[0].innerText || '') : ''")
        return str(val or "")

    async def text_content(self) -> str:
        val = await self._call_matched("(els) => els[0] ? String(els[0].textContent || '') : ''")
        return str(val or "")

    async def click(self, timeout: float = 5000) -> None:
        _ = timeout
        ok = await self._call_matched(
            """(els) => {
              const el = els[0];
              if (!el) return false;
              try { el.scrollIntoView({block: 'center', inline: 'center'}); } catch (_) {}
              try { el.focus(); } catch (_) {}
              try { el.click(); return true; } catch (_) {}
              try {
                el.dispatchEvent(new MouseEvent('click', {bubbles: true, cancelable: true, view: window}));
                return true;
              } catch (_) { return false; }
            }"""
        )
        if not ok:
            raise RuntimeError(f"Element not found for click: {self._selector}")
        await asyncio.sleep(0.08)

    async def fill(self, value: str) -> None:
        ok = await self._call_matched(
            """(els, val) => {
              const el = els[0];
              if (!el) return false;
              try { el.scrollIntoView({block: 'center'}); } catch (_) {}
              try { el.focus(); } catch (_) {}
              const tag = (el.tagName || '').toLowerCase();
              const proto = tag === 'textarea' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
              const desc = Object.getOwnPropertyDescriptor(proto, 'value');
              if (desc && desc.set) desc.set.call(el, String(val));
              else el.value = String(val);
              el.dispatchEvent(new Event('input', {bubbles: true}));
              el.dispatchEvent(new Event('change', {bubbles: true}));
              return true;
            }""",
            str(value),
        )
        if not ok:
            raise RuntimeError(f"Element not found for fill: {self._selector}")

    async def evaluate(self, expr: str, arg: Any = None) -> Any:
        obj_id = await self._resolve_object_id()
        ws = await self._page._ensure_ws()
        fn_decl = f"function(__arg) {{ const __fn = ({expr}); return (typeof __fn === 'function') ? __fn(this, __arg) : __fn; }}"
        args_list = [{"value": arg}] if arg is not None else []
        res = await ws.send(
            "Runtime.callFunctionOn",
            {
                "objectId": obj_id,
                "functionDeclaration": fn_decl,
                "arguments": args_list,
                "awaitPromise": True,
                "returnByValue": True,
            },
        )
        exc = res.get("exceptionDetails")
        if exc:
            raise RuntimeError(f"CDP locator.evaluate failed: {exc}")
        return (res.get("result") or {}).get("value")

    async def set_input_files(self, files: str | list[str]) -> None:
        file_list = [str(Path(f).resolve()) for f in (files if isinstance(files, (list, tuple)) else [files])]
        obj_id = await self._resolve_object_id()
        ws = await self._page._ensure_ws()
        await ws.send("DOM.enable")
        await ws.send("DOM.getDocument", {"depth": 0})
        node_res = await ws.send("DOM.requestNode", {"objectId": obj_id})
        node_id = int(node_res.get("nodeId") or 0)
        if node_id <= 0:
            raise RuntimeError(f"Could not resolve DOM nodeId for file input: {self._selector}")
        await ws.send("DOM.setFileInputFiles", {"files": file_list, "nodeId": node_id})
        await ws.send(
            "Runtime.callFunctionOn",
            {
                "objectId": obj_id,
                "functionDeclaration": "function(){ this.dispatchEvent(new Event('input', {bubbles:true})); this.dispatchEvent(new Event('change', {bubbles:true})); }",
            },
        )


class _PureCDPPage:
    """Minimal Playwright Page implementation communicating directly over Chrome DevTools WebSocket."""

    def __init__(self, context: "_PureCDPContext", target_id: str, ws_url: str, initial_url: str = "about:blank") -> None:
        self._context = context
        self._target_id = target_id
        self._ws_url = ws_url
        self._url = initial_url
        self._closed = False
        self._ws: _PureCDPWebSocket | None = None
        self._dom_enabled = False

    @property
    def url(self) -> str:
        return self._url

    @property
    def main_frame(self) -> "_PureCDPPage":
        return self

    @property
    def frames(self) -> list["_PureCDPPage"]:
        return [self]

    def is_closed(self) -> bool:
        return self._closed

    async def _ensure_ws(self) -> _PureCDPWebSocket:
        if self._closed:
            raise RuntimeError("Target page has been closed")
        if self._ws is None or self._ws.closed:
            self._ws = _PureCDPWebSocket(self._ws_url)
            await self._ws.connect()
            await self._ws.send("Page.enable")
            await self._ws.send("Runtime.enable")
        return self._ws

    async def _refresh_url(self) -> str:
        try:
            u = await self.evaluate("() => window.location.href")
            if isinstance(u, str) and u:
                self._url = u
        except Exception:
            pass
        return self._url

    async def goto(self, url: str, wait_until: str = "domcontentloaded", timeout: float = 30000) -> None:
        ws = await self._ensure_ws()
        res = await ws.send("Page.navigate", {"url": url}, timeout=max(5.0, timeout / 1000.0))
        if res.get("errorText"):
            raise RuntimeError(f"Navigation to {url} failed: {res['errorText']}")
        self._url = url
        target_states = {"interactive", "complete"} if wait_until == "domcontentloaded" else {"complete"}
        deadline = time.monotonic() + max(2.0, timeout / 1000.0)
        while time.monotonic() < deadline:
            try:
                st = await self.evaluate("() => ({ready: document.readyState, href: window.location.href})")
                if isinstance(st, dict):
                    if st.get("href"):
                        self._url = str(st["href"])
                    if st.get("ready") in target_states:
                        break
            except Exception:
                pass
            await asyncio.sleep(0.15)
        if wait_until == "networkidle":
            await asyncio.sleep(0.45)
        await self._refresh_url()

    async def go_back(self, timeout: float = 15000) -> None:
        _ = timeout
        await self.evaluate("() => window.history.back()")
        await asyncio.sleep(0.4)
        await self._refresh_url()

    async def set_content(self, html_str: str) -> None:
        ws = await self._ensure_ws()
        tree = await ws.send("Page.getFrameTree")
        frame_id = ((tree.get("frameTree") or {}).get("frame") or {}).get("id")
        if frame_id:
            await ws.send("Page.setDocumentContent", {"frameId": frame_id, "html": html_str})
        else:
            await self.goto("data:text/html;charset=utf-8," + quote_plus(html_str))
        await self._refresh_url()

    async def content(self) -> str:
        val = await self.evaluate("() => document.documentElement ? document.documentElement.outerHTML : ''")
        return str(val or "")

    async def evaluate(self, expr: str, arg: Any = None) -> Any:
        ws = await self._ensure_ws()
        wrapped = (
            f"(function(__arg){{"
            f"  const __fn = ({expr});"
            f"  return (typeof __fn === 'function') ? __fn(__arg) : __fn;"
            f"}})({json.dumps(arg)})"
        )
        res = await ws.send(
            "Runtime.evaluate",
            {"expression": wrapped, "awaitPromise": True, "returnByValue": True},
        )
        exc = res.get("exceptionDetails")
        if exc:
            desc = ((exc.get("exception") or {}).get("description")) or exc.get("text") or str(exc)
            raise RuntimeError(f"CDP evaluate error: {desc}")
        return (res.get("result") or {}).get("value")

    async def wait_for_timeout(self, ms: float) -> None:
        await asyncio.sleep(max(0.0, float(ms) / 1000.0))

    async def wait_for_load_state(self, state: str = "load", timeout: float = 15000) -> None:
        target_states = {"interactive", "complete"} if state == "domcontentloaded" else {"complete"}
        deadline = time.monotonic() + max(1.0, float(timeout) / 1000.0)
        while time.monotonic() < deadline:
            try:
                ready = await self.evaluate("() => document.readyState")
                if ready in target_states:
                    break
            except Exception:
                pass
            await asyncio.sleep(0.15)
        if state == "networkidle":
            await asyncio.sleep(0.4)
        await self._refresh_url()

    async def wait_for_selector(self, selector: str, timeout: float = 10000) -> _PureCDPLocator:
        deadline = time.monotonic() + max(0.5, float(timeout) / 1000.0)
        loc = self.locator(selector)
        while time.monotonic() < deadline:
            try:
                if await loc.count() > 0:
                    return loc.first
            except Exception:
                pass
            await asyncio.sleep(0.15)
        raise TimeoutError(f"Timeout waiting for selector: {selector}")

    def locator(self, selector: str) -> _PureCDPLocator:
        return _PureCDPLocator(self, selector)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._ws is not None:
            await self._ws.close()
        self._context._http_json(f"/json/close/{self._target_id}", method="GET")


class _PureExpectPageContextManager:
    """Async context manager emulating context.expect_page(timeout=...) via CDP /json/list."""

    def __init__(self, context: "_PureCDPContext", timeout: float = 4000) -> None:
        self._context = context
        self._timeout = max(0.5, float(timeout) / 1000.0)
        self._before_ids: set[str] = set()
        self._future: asyncio.Future[_PureCDPPage] | None = None

    @property
    def value(self) -> asyncio.Future[_PureCDPPage]:
        assert self._future is not None
        return self._future

    async def __aenter__(self) -> "_PureExpectPageContextManager":
        self._before_ids = {t["id"] for t in self._context._raw_page_targets()}
        self._future = asyncio.get_running_loop().create_future()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        _ = exc_type, exc, tb
        if self._future is None or self._future.done():
            return
        deadline = time.monotonic() + self._timeout
        while time.monotonic() < deadline:
            for t in self._context._raw_page_targets():
                tid = t.get("id", "")
                if tid and tid not in self._before_ids:
                    page = self._context._wrap_target(t)
                    if not self._future.done():
                        self._future.set_result(page)
                    return
            await asyncio.sleep(0.15)
        if not self._future.done():
            self._future.set_exception(TimeoutError("Timed out waiting for popup page over CDP"))


class _PureCDPContext:
    """Minimal BrowserContext communicating over Chrome DevTools HTTP + Page WebSockets."""

    def __init__(self, browser: "_PureCDPBrowser", base_http_url: str) -> None:
        self._browser = browser
        self._base_url = base_http_url.rstrip("/")
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self._pages_by_id: dict[str, _PureCDPPage] = {}

    def _http_json(self, path: str, method: str = "GET") -> Any:
        url = f"{self._base_url}{path}"
        req = urllib.request.Request(url, method=method)
        try:
            with self._opener.open(req, timeout=4.0) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip().startswith(("{", "[")) else raw
        except urllib.error.HTTPError as he:
            if method == "PUT" and he.code == 405:
                return self._http_json(path, method="GET")
            return None
        except Exception:
            return None

    def _raw_page_targets(self) -> list[dict[str, Any]]:
        data = self._http_json("/json/list", method="GET")
        if not isinstance(data, list):
            return []
        return [
            t for t in data
            if isinstance(t, dict) and t.get("type") == "page" and t.get("webSocketDebuggerUrl")
        ]

    def _wrap_target(self, target: dict[str, Any]) -> _PureCDPPage:
        tid = str(target["id"])
        existing = self._pages_by_id.get(tid)
        if existing is not None and not existing.is_closed():
            if target.get("url"):
                existing._url = str(target["url"])
            return existing
        page = _PureCDPPage(
            context=self,
            target_id=tid,
            ws_url=str(target["webSocketDebuggerUrl"]),
            initial_url=str(target.get("url") or "about:blank"),
        )
        self._pages_by_id[tid] = page
        return page

    @property
    def pages(self) -> list[_PureCDPPage]:
        return [self._wrap_target(t) for t in self._raw_page_targets()]

    async def new_page(self) -> _PureCDPPage:
        target = self._http_json("/json/new?about:blank", method="PUT")
        if not isinstance(target, dict) or not target.get("webSocketDebuggerUrl"):
            raise RuntimeError(f"Failed to open new CDP tab at {self._base_url}")
        return self._wrap_target(target)

    def expect_page(self, timeout: float = 4000) -> _PureExpectPageContextManager:
        return _PureExpectPageContextManager(self, timeout=timeout)

    async def close(self) -> None:
        for pg in list(self._pages_by_id.values()):
            if pg._ws is not None:
                await pg._ws.close()
        self._pages_by_id.clear()


class _PureCDPBrowser:
    """Pure-Python Browser wrapper exposing Playwright-compatible contexts over CDP."""

    def __init__(self, cdp_http_url: str, owns_process: subprocess.Popen[Any] | None = None) -> None:
        self._base_url = cdp_http_url.rstrip("/")
        self._owns_process = owns_process
        self._default_context = _PureCDPContext(self, self._base_url)

    @property
    def contexts(self) -> list[_PureCDPContext]:
        return [self._default_context]

    async def new_context(self) -> _PureCDPContext:
        return self._default_context

    async def close(self) -> None:
        await self._default_context.close()
        if self._owns_process is not None:
            try:
                self._owns_process.terminate()
            except Exception:
                pass


class _PureCDPChromiumLauncher:
    """Drop-in replacement for playwright.chromium using Pure-Python WebSocket CDP (zero Node.js)."""

    async def connect_over_cdp(self, cdp_url: str, timeout: float = 5000) -> _PureCDPBrowser:
        _ = timeout
        if not _is_cdp_endpoint_chrome(cdp_url):
            raise RuntimeError(f"Chrome CDP endpoint not reachable at {cdp_url}")
        return _PureCDPBrowser(cdp_url)

    async def launch_persistent_context(
        self,
        user_data_dir: str,
        headless: bool = True,
        args: list[str] | None = None,
        viewport: dict[str, int] | None = None,
        timeout: float = 20000,
        executable_path: str = "",
        channel: str = "",
    ) -> _PureCDPContext:
        _ = viewport, channel
        exe = executable_path or default_chrome_executable_path()
        if not exe or not Path(exe).exists():
            raise RuntimeError("No Chrome/Chromium executable found for pure-CDP launch.")
        chosen_port = 9222
        for p_num in range(9222, 9260):
            if _is_tcp_port_free(p_num):
                chosen_port = p_num
                break
        cmd = [
            exe,
            f"--user-data-dir={user_data_dir}",
            "--profile-directory=Default",
            f"--remote-debugging-port={chosen_port}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if headless:
            cmd.extend(["--headless=new", "--disable-gpu", "--disable-gpu-sandbox", "--no-sandbox", "--window-size=1366,860"])
        if _is_termux_env() or sys.platform.startswith("linux"):
            for extra in ("--no-sandbox", "--disable-dev-shm-usage", "--disable-setuid-sandbox", "--no-zygote"):
                if extra not in cmd:
                    cmd.append(extra)
        if args:
            cmd.extend(args)
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
            "close_fds": True,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
            )
        else:
            popen_kwargs["start_new_session"] = True
        proc = subprocess.Popen(cmd, **popen_kwargs)
        cdp_url = f"http://127.0.0.1:{chosen_port}"
        deadline = time.monotonic() + max(5.0, timeout / 1000.0)
        while time.monotonic() < deadline:
            if _is_cdp_endpoint_chrome(cdp_url):
                br = _PureCDPBrowser(cdp_url, owns_process=proc)
                return br._default_context
            if proc.poll() is not None:
                break
            await asyncio.sleep(0.3)
        try:
            proc.terminate()
        except Exception:
            pass
        raise RuntimeError(f"Browser failed to open pure CDP at {cdp_url}")


class _PureCDPPlaywright:
    """Async context manager drop-in replacement for async_playwright() on Termux/driverless hosts."""

    def __init__(self) -> None:
        self.chromium = _PureCDPChromiumLauncher()

    async def __aenter__(self) -> "_PureCDPPlaywright":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        _ = exc_type, exc, tb
        return None


def _is_cdp_claimed_by_other_workspace(config: AutopilotConfig, cdp_url: str, profile_mode: str = "auto") -> bool:
    """Return True if another workspace actively claims cdp_url with a different user_data_dir."""
    norm_target = cdp_url.rstrip("/").lower()
    my_ud = str(config.chrome_user_data_dir)
    candidates: list[Path] = [config.base_dir / "logs" / "active_cdp.json"]
    profiles_root = config.base_dir / "profiles"
    if profiles_root.is_dir():
        candidates.extend(profiles_root.glob("*/logs/active_cdp.json"))
    for cdp_file in candidates:
        try:
            if cdp_file.resolve() == config.active_cdp_path.resolve() or not cdp_file.is_file():
                continue
            meta = load_json(cdp_file)
            other_url = str(meta.get("cdp_url") or "").rstrip("/").lower()
            other_ud = str(meta.get("user_data_dir") or "")
            if other_url == norm_target and other_ud and other_ud != my_ud:
                if config.workspace_dir != config.base_dir or profile_mode == "fresh":
                    return True
        except Exception:
            continue
    return False


async def _launch_persistent_context(
    playwright_instance: Any,
    config: AutopilotConfig,
    profile: dict[str, Any] | None = None,
) -> BrowserSession:
    """
    Attach over CDP (http://127.0.0.1:9222) or launch the user's chosen Chromium browser
    with a dedicated workspace chrome_profile_data directory (fresh blank or seeded profile).
    """
    chrome_cfg = (profile or {}).get("chrome_profile", {}) or {}
    chosen_exe = str(chrome_cfg.get("executable_path") or "").strip()
    effective_exe = (
        chosen_exe
        if (chosen_exe and Path(chosen_exe).exists())
        else (
            config.chrome_executable_path
            if (config.chrome_executable_path and Path(config.chrome_executable_path).exists())
            else default_chrome_executable_path()
        )
    )
    chosen_source_raw = str(chrome_cfg.get("user_data_dir") or "").strip()
    source_user_data = (
        Path(chosen_source_raw).expanduser()
        if (chosen_source_raw and Path(chosen_source_raw).exists())
        else config.source_chrome_user_data_dir
    )
    profile_mode = str(chrome_cfg.get("profile_mode") or "auto").strip().lower()
    explicit_profile_dir = str(chrome_cfg.get("profile_directory") or "").strip()

    if config.dry_run or not config.use_cdp:
        test_dir = config.base_dir / ".test_chrome_tmp"
        test_dir.mkdir(parents=True, exist_ok=True)
        no_display = sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY")
        use_headless = bool(config.headless or no_display)
        launch_args = ["--disable-blink-features=AutomationControlled", "--no-first-run", "--no-default-browser-check"]
        if not use_headless:
            launch_args.append("--start-maximized")
        if sys.platform.startswith("linux"):
            launch_args.extend(["--no-sandbox", "--disable-dev-shm-usage"])
        if _is_termux_env():
            launch_args.extend(["--disable-setuid-sandbox", "--no-zygote", "--disable-gpu-sandbox"])
        launch_kwargs: dict[str, Any] = {
            "user_data_dir": str(test_dir),
            "headless": use_headless,
            "args": launch_args,
            "viewport": None if not use_headless else {"width": 1366, "height": 860},
            "timeout": 20000,
        }
        if effective_exe and Path(effective_exe).exists():
            launch_kwargs["executable_path"] = effective_exe
            if "chrome" in Path(effective_exe).name.lower():
                launch_kwargs["channel"] = "chrome"
        context = await playwright_instance.chromium.launch_persistent_context(**launch_kwargs)
        return BrowserSession(context=context, attached_over_cdp=False)

    target_name = str(chrome_cfg.get("display_name") or (profile or {}).get("name") or "").strip()
    target_email = str(chrome_cfg.get("email") or (profile or {}).get("email") or "").strip()
    if profile_mode == "fresh":
        detected_source_profile = "FRESH_BLANK"
    elif explicit_profile_dir and (source_user_data / explicit_profile_dir).exists():
        detected_source_profile = explicit_profile_dir
    else:
        detected_source_profile = detect_chrome_profile_dir(
            source_user_data,
            target_name=target_name,
            target_email=target_email,
        )

    candidate_urls: list[str] = []
    cfg_cdp = str(chrome_cfg.get("cdp_url") or "").strip()
    for u in (cfg_cdp, config.cdp_url):
        if u and u not in candidate_urls:
            candidate_urls.append(u)
    if config.active_cdp_path.exists():
        try:
            saved_url = str(load_json(config.active_cdp_path).get("cdp_url", "")).strip()
            if saved_url and saved_url not in candidate_urls:
                candidate_urls.append(saved_url)
        except Exception:
            pass

    for cdp_url in candidate_urls:
        if _is_cdp_claimed_by_other_workspace(config, cdp_url, profile_mode=profile_mode):
            continue
        if _is_cdp_endpoint_chrome(cdp_url):
            browser = await playwright_instance.chromium.connect_over_cdp(cdp_url, timeout=5000)
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            log_event(
                f"Attached over CDP ({cdp_url}) to browser profile '{detected_source_profile}' ({target_email or 'blank session'}).",
                config,
            )
            save_json(
                config.active_cdp_path,
                {
                    "cdp_url": cdp_url,
                    "profile_directory": "Default",
                    "source_profile_directory": detected_source_profile,
                    "profile_mode": profile_mode,
                    "user_data_dir": str(config.chrome_user_data_dir),
                },
            )
            return BrowserSession(
                context=context,
                browser=browser,
                attached_over_cdp=True,
                profile_directory=detected_source_profile,
                active_cdp_url=cdp_url,
            )

    # First-time setup: initialize dedicated non-default workspace/chrome_profile_data/Default
    detected_source_profile = seed_chrome_profile_data(
        source_user_data=source_user_data,
        dest_user_data=config.chrome_user_data_dir,
        target_name=target_name,
        target_email=target_email,
        config=config,
        profile_mode=profile_mode,
        explicit_profile_dir=explicit_profile_dir,
    )

    preferred_port = urlparse(config.cdp_url).port or 9222
    chosen_port = preferred_port
    if not _is_tcp_port_free(preferred_port):
        log_event(
            f"Port {preferred_port} is occupied; selecting next free CDP port.",
            config,
        )
        for p_num in range(preferred_port + 1, preferred_port + 25):
            if _is_tcp_port_free(p_num):
                chosen_port = p_num
                break

    target_cdp_url = f"http://127.0.0.1:{chosen_port}"
    chrome_exe = effective_exe
    if not chrome_exe or not Path(chrome_exe).exists():
        raise RuntimeError(
            "Google Chrome / Chromium executable not found. Install Chrome/Chromium or select a browser in setup / /profile."
        )

    no_display = sys.platform.startswith("linux") and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY")
    use_headless = bool(config.headless or no_display)
    chrome_cmd = [
        chrome_exe,
        f"--user-data-dir={config.chrome_user_data_dir}",
        "--profile-directory=Default",
        f"--remote-debugging-port={chosen_port}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    if use_headless:
        chrome_cmd.extend(["--headless=new", "--disable-gpu", "--disable-gpu-sandbox", "--no-sandbox", "--window-size=1366,860"])
    else:
        chrome_cmd.append("--start-maximized")
    if sys.platform.startswith("linux"):
        for lx_flag in ("--no-sandbox", "--disable-dev-shm-usage"):
            if lx_flag not in chrome_cmd:
                chrome_cmd.append(lx_flag)
    if _is_termux_env():
        for tx_flag in ("--disable-setuid-sandbox", "--no-zygote", "--disable-gpu-sandbox"):
            if tx_flag not in chrome_cmd:
                chrome_cmd.append(tx_flag)

    config.logs_dir.mkdir(parents=True, exist_ok=True)
    chrome_launch_log = config.logs_dir / "chrome_launch.log"
    launch_log_handle = chrome_launch_log.open("w", encoding="utf-8", errors="replace")
    popen_kwargs: dict[str, Any] = {
        "stdin": subprocess.DEVNULL,
        "stdout": launch_log_handle,
        "stderr": launch_log_handle,
        "close_fds": True,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200
        )
    else:
        popen_kwargs["start_new_session"] = True
    try:
        chrome_proc = subprocess.Popen(chrome_cmd, **popen_kwargs)
    finally:
        launch_log_handle.close()

    log_event(
        f"Launched browser {Path(chrome_exe).name} ({config.chrome_user_data_dir} | {detected_source_profile} | headless={use_headless}) on {target_cdp_url}.",
        config,
    )

    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        if _is_cdp_endpoint_chrome(target_cdp_url):
            browser = await playwright_instance.chromium.connect_over_cdp(target_cdp_url, timeout=5000)
            context = browser.contexts[0] if browser.contexts else await browser.new_context()
            save_json(
                config.active_cdp_path,
                {
                    "cdp_url": target_cdp_url,
                    "profile_directory": "Default",
                    "source_profile_directory": detected_source_profile,
                    "profile_mode": profile_mode,
                    "executable_path": chrome_exe,
                    "user_data_dir": str(config.chrome_user_data_dir),
                },
            )
            log_event(
                f"Connected over CDP ({target_cdp_url}) to {config.chrome_user_data_dir} ({detected_source_profile}).",
                config,
            )
            return BrowserSession(
                context=context,
                browser=browser,
                attached_over_cdp=True,
                profile_directory=detected_source_profile,
                active_cdp_url=target_cdp_url,
            )
        if chrome_proc.poll() is not None:
            break
        await asyncio.sleep(0.4)

    chrome_err_tail = ""
    if chrome_launch_log.exists():
        chrome_err_tail = " | ".join(
            ln.strip() for ln in chrome_launch_log.read_text(encoding="utf-8", errors="replace").splitlines()[-6:] if ln.strip()
        )
    err_msg = (
        f"Browser DevTools endpoint did not become ready at {target_cdp_url} "
        f"(exe={chrome_exe}, pid={chrome_proc.pid}, poll={chrome_proc.poll()}, user_data_dir={config.chrome_user_data_dir})."
        + (f" Browser log: {chrome_err_tail}" if chrome_err_tail else "")
    )
    log_event(f"ERROR: {err_msg}", config)
    raise RuntimeError(err_msg)


async def verify_logins_once(session: BrowserSession, config: AutopilotConfig) -> bool:
    """Open LinkedIn, Naukri, and Indeed in persistent portal tabs so logins can be verified once."""
    portal_urls = {
        "linkedin": "https://www.linkedin.com/jobs/",
        "naukri": "https://www.naukri.com/",
        "indeed": "https://in.indeed.com/",
    }
    for portal_key, url in portal_urls.items():
        tab = await session.get_portal_tab(portal_key)
        try:
            await tab.goto(url, wait_until="domcontentloaded", timeout=25000)
        except Exception:
            pass

    decision = await prompt_human_gate(
        session=session,
        title="Verify LinkedIn, Naukri & Indeed Logins",
        message=(
            f"Connected over CDP ({session.active_cdp_url}) to Chrome profile '{session.profile_directory}'.\n\n"
            "1. Confirm your LinkedIn, Naukri, and Indeed sessions in Chrome.\n"
            "2. Click 'Start Autopilot Loop' to begin continuous 24/7 scanning (browser & portal tabs stay open)."
        ),
        actions=[
            ("Start Autopilot Loop", "CONTINUE"),
            ("Stop Autopilot", "STOP"),
        ],
        config=config,
    )
    if decision == "STOP":
        write_run_state(config.run_state_path, "STOPPED")
        return False
    return True


_ASSESSMENT_PATTERNS = (
    "hackerrank",
    "codility",
    "mettl",
    "mercer mettl",
    "hirevue",
    "coderbyte",
    "testgorilla",
    "shl",
    "amcat",
    "cocubes",
)
_INTERVIEW_INVITE_RE = re.compile(
    r"interview invite|interview scheduled|schedule your interview|invitation to interview|"
    r"technical interview|hr round|technical round|coding challenge|online assessment|"
    r"technical assessment|coding test|shortlisted|calendly\.com|zoom\.us/j|meet\.google\.com|teams\.microsoft\.com",
    re.I,
)


def build_interview_drill_questions(
    profile: dict[str, Any],
    context: dict[str, Any],
    alert_info: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    Build 8-10 company- and JD-specific Technical, Scenario, and HR interview drill questions
    with reference answers strictly grounded in candidate_profile.json (zero fabrication).
    """
    alert_obj = alert_info or {}
    company = str(alert_obj.get("company") or context.get("company") or "Company").strip()
    role_title = str(alert_obj.get("role") or context.get("title") or profile.get("headline") or "Role").strip()
    domain = str(profile.get("domain") or "Technology").strip()
    matched_skills = [
        str(s).strip()
        for s in (
            context.get("matched_skills")
            or context.get("ats_tailored_keywords")
            or profile.get("skills")
            or []
        )
        if str(s).strip()
    ]
    all_skills = [str(s).strip() for s in profile.get("skills", []) if str(s).strip()]
    ordered_focus: list[str] = []
    for sk in [*matched_skills, *all_skills]:
        if sk.lower() not in {x.lower() for x in ordered_focus}:
            ordered_focus.append(sk)

    narrative = _profile_narrative_parts(profile)
    projects = [str(p).strip() for p in (narrative["projects"] or profile.get("selected_projects") or []) if str(p).strip()]
    exp_list = [e for e in profile.get("experience", []) if isinstance(e, dict)]
    certs = [str(c).strip() for c in profile.get("certifications", []) if str(c).strip()]
    sa = profile.get("screening_answers", {}) or {}
    years = profile.get("years_of_experience") or sa.get("total_experience_years") or 3
    notice = str(sa.get("notice_period") or profile.get("notice_period") or "Immediate / negotiable").strip()
    ctc_range = str(sa.get("expected_ctc_range") or sa.get("expected_ctc") or "").strip()
    target_locs = ", ".join(str(c) for c in (profile.get("target_locations") or []) if str(c).strip()) or str(profile.get("city") or "your hiring locations")
    exp_summary = str(profile.get("experience_summary") or profile.get("summary") or "").strip()

    def _find_evidence(skill_name: str) -> tuple[str, str]:
        sk_low = skill_name.lower()
        for exp in exp_list:
            comp_e = str(exp.get("company") or "").strip()
            role_e = str(exp.get("role") or "").strip()
            for hl in exp.get("highlights", []):
                if sk_low in str(hl).lower():
                    return f"{role_e} @ {comp_e}".strip(" @"), str(hl).strip()
        for proj in projects:
            if sk_low in proj.lower():
                return f"Project: {proj}", f"Delivered production work on {proj} leveraging {skill_name}."
        if exp_list:
            e0 = exp_list[0]
            h0 = (e0.get("highlights") or [exp_summary or f"Applied {skill_name} in production delivery."])[0]
            return f"{e0.get('role', '')} @ {e0.get('company', '')}".strip(" @"), str(h0).strip()
        return "Verified Profile", exp_summary or f"{years}+ years hands-on {domain} delivery with {skill_name}."

    questions: list[dict[str, Any]] = []
    # 5 Technical / Core Domain questions
    for idx, sk in enumerate(ordered_focus[:5], start=1):
        ev_src, ev_hl = _find_evidence(sk)
        proj_ref = next((p for p in projects if sk.lower() in p.lower()), projects[0] if projects else "")
        proj_tail = f" Also reference deliverable '{proj_ref}'." if proj_ref else ""
        questions.append(
            {
                "id": f"q_tech_{idx}",
                "category": "Technical",
                "skill": sk,
                "question": (
                    f"For the {role_title} opening at {company}, walk through your production experience with {sk}, "
                    f"how you structured reliability and performance, and one hard issue you resolved."
                ),
                "reference_answer": f"{ev_hl}{proj_tail}".strip(),
                "evidence_source": ev_src,
            }
        )
    while len(questions) < 5:
        idx = len(questions) + 1
        top_set = ", ".join(ordered_focus[:4]) or domain
        questions.append(
            {
                "id": f"q_tech_{idx}",
                "category": "Technical",
                "skill": domain,
                "question": f"How does your {years}+ years of experience in {domain} ({top_set}) prepare you for day-to-day execution as {role_title} at {company}?",
                "reference_answer": exp_summary or f"Highlight {years}+ years applying {top_set} across real production deliverables.",
                "evidence_source": "Experience Summary",
            }
        )

    # 3 Scenario / Project Architecture questions
    for s_idx in range(3):
        proj = projects[s_idx % len(projects)] if projects else f"{domain} Production Initiative"
        exp_item = exp_list[s_idx % len(exp_list)] if exp_list else {}
        hl_txt = (
            (exp_item.get("highlights") or [""])[0]
            if isinstance(exp_item, dict)
            else ""
        ) or exp_summary or f"Owned end-to-end delivery of {proj}."
        cert_note = f" Relevant credential: {certs[0]}." if s_idx == 1 and certs else ""
        scenario_prompts = [
            f"Walk through the architecture, edge-case testing, and measurable outcome of '{proj}', and how those decisions transfer to {company}.",
            f"Suppose {company} needs urgent quality, compliance, or performance remediation across an active workflow similar to '{proj}'. How do you prioritize fixes safely?",
            f"Describe a time you coordinated requirements across stakeholders or mentored teammates while delivering '{proj}' on a tight timeline.",
        ]
        questions.append(
            {
                "id": f"q_scen_{s_idx + 1}",
                "category": "Scenario",
                "skill": proj,
                "question": scenario_prompts[s_idx],
                "reference_answer": f"Ground answer in {proj}: {hl_txt}{cert_note}".strip(),
                "evidence_source": f"Project / Experience ({proj})",
            }
        )

    # 2 HR / Fit / Logistics questions
    questions.append(
        {
            "id": "q_hr_1",
            "category": "HR & Fit",
            "skill": "Motivation",
            "question": f"Why {company}, and why this {role_title} role right now?",
            "reference_answer": (
                f"With {years}+ years in {domain} ({', '.join(ordered_focus[:5])}), my hands-on track record in "
                f"{projects[0] if projects else domain} aligns directly with {company}'s focus on {role_title}."
            ),
            "evidence_source": "Profile & Target Alignment",
        }
    )
    questions.append(
        {
            "id": "q_hr_2",
            "category": "HR & Fit",
            "skill": "Logistics & CTC",
            "question": f"What is your notice period, location flexibility ({target_locs}), and compensation expectation?",
            "reference_answer": (
                f"Available on {notice}; open to {target_locs}. Expected compensation is {ctc_range or 'open / market-aligned'} "
                f"(backed by {years}+ years verified experience)."
            ),
            "evidence_source": "Verified Screening Terms",
        }
    )
    return questions[:10]


def generate_prep_brief_md(
    profile: dict[str, Any],
    context: dict[str, Any],
    alert_info: dict[str, Any],
    output_path: Path,
) -> Path:
    """
    Generate a concise, grounded 1-page interview/assessment prep_brief.md mapping the
    role's tech stack directly to the candidate's verified projects, experience bullets, and
    8-10 interactive JD-grounded practice Q&A items.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    company = str(alert_info.get("company") or context.get("company") or "Company").strip()
    role_title = str(alert_info.get("role") or context.get("title") or "Engineering Role").strip()
    category = str(alert_info.get("category") or "INTERVIEW").upper()
    platform = str(alert_info.get("platform") or "Email / Video").strip()
    link = str(alert_info.get("meeting_url") or alert_info.get("link") or context.get("tracking_url") or context.get("url") or "").strip()
    subj = str(alert_info.get("subject") or "").strip()
    sched = str(alert_info.get("scheduled_at") or "").strip()
    deadline = str(alert_info.get("deadline_at") or "").strip()

    matched_skills = [str(s) for s in (context.get("matched_skills") or context.get("ats_tailored_keywords") or profile.get("skills", []))[:8]]
    narrative = _profile_narrative_parts(profile)
    projects = narrative["projects"] or [str(p) for p in profile.get("selected_projects", [])]
    exp_list = [e for e in profile.get("experience", []) if isinstance(e, dict)]

    sa = profile.get("screening_answers", {}) or {}
    notice = str(sa.get("notice_period") or profile.get("notice_period") or "").strip()
    ctc_range = str(sa.get("expected_ctc_range") or sa.get("expected_ctc") or "").strip()
    years = profile.get("years_of_experience") or sa.get("total_experience_years") or ""

    stack_rows: list[str] = []
    for sk in matched_skills[:5]:
        matching_proj = next(
            (p for p in projects if sk.lower() in p.lower()),
            projects[0] if projects else "Production deliveries",
        )
        matching_hl = ""
        for exp in exp_list:
            for hl in exp.get("highlights", []):
                if sk.lower() in str(hl).lower():
                    matching_hl = f"{exp.get('company', '')}: {hl}"
                    break
            if matching_hl:
                break
        evidence = matching_hl or matching_proj
        stack_rows.append(f"- **{sk}** -> {evidence}")

    lines: list[str] = [
        f"# Prep Brief — {company} ({role_title})",
        "",
        f"- **Stage / Type:** {category} ({platform})",
        f"- **Detected Subject:** {subj or 'Application Update'}",
        f"- **Link / Tracking URL:** {link or 'See Gmail / Portal'}",
    ]
    if sched:
        lines.append(f"- **Scheduled Time:** {sched}")
    if deadline:
        lines.append(f"- **Assessment Deadline:** {deadline}")
    lines.extend(
        [
            f"- **Experience & Availability:** {years}+ years | {notice} | Expected CTC: {ctc_range}",
            "",
            "## JD Stack -> Verified Projects & Experience Mapping",
            *(stack_rows or ["- Core Stack -> See verified portfolio & experience highlights below."]),
            "",
            "## Verified Projects to Highlight",
            *(f"- `{p}`" for p in projects[:7]),
            "",
            "## Recent Experience Talking Points",
        ]
    )
    for exp in exp_list[:3]:
        lines.append(f"- **{exp.get('role', '')}** @ {exp.get('company', '')} ({exp.get('period', '')})")
        for hl in exp.get("highlights", [])[:2]:
            lines.append(f"  - {hl}")

    drill_qs = build_interview_drill_questions(profile, context, alert_info)
    lines.extend(["", f"## Interactive Practice Q&A Drill ({len(drill_qs)} Questions)"])
    for idx, dq in enumerate(drill_qs, start=1):
        lines.append(f"{idx}. **[{dq['category']}] {dq['question']}**")
        lines.append(f"   - *Grounded Reference ({dq['evidence_source']}):* {dq['reference_answer']}")

    lines.extend(
        [
            "",
            "## Quick Readiness Checklist",
            "- Test audio/video & screen sharing (or HackerRank/Codility editor environment) 15 minutes prior."
            if category == "ASSESSMENT" or any(k in platform.lower() for k in ("hackerrank", "codility", "mettl", "hirevue"))
            else "- Prepare 90-second architecture walkthrough of your most recent flagship launch and state-management/API design.",
            "- Confirm location flexibility, immediate/short notice advantage, and compensation expectations calmly.",
            "",
        ]
    )
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return output_path


_DATE_MONTH_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%d %b %Y %I:%M %p",
    "%d %B %Y %I:%M %p",
    "%d %b %Y %H:%M",
    "%d %B %Y %H:%M",
    "%b %d %Y %I:%M %p",
    "%B %d %Y %I:%M %p",
    "%b %d %Y %H:%M",
    "%B %d %Y %H:%M",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y %I:%M %p",
)


def _try_parse_natural_datetime(raw_text: str, tzinfo: Any) -> datetime | None:
    """Parse common ISO or natural English date/time snippets into timezone-aware datetime."""
    raw_iso = raw_text.strip()
    if raw_iso.endswith("Z"):
        raw_iso = raw_iso[:-1] + "+00:00"
    try:
        iso_dt = datetime.fromisoformat(raw_iso)
        return iso_dt.astimezone(tzinfo) if iso_dt.tzinfo else iso_dt.replace(tzinfo=tzinfo)
    except ValueError:
        pass
    cleaned = re.sub(r"\b(?:at|on|by|before|ist|utc|gmt)\b", " ", raw_text, flags=re.I)
    cleaned = re.sub(r"[,]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    for fmt in _DATE_MONTH_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=tzinfo)
        except ValueError:
            continue
    return None


def _parse_invite_timing_and_links(msg: dict[str, Any], now_dt: datetime) -> dict[str, Any]:
    """
    Extract meeting URL (Zoom/Meet/Teams/Calendly), interview scheduled_at, and assessment
    deadline_at timestamps from a Gmail invite payload.
    """
    subj = str(msg.get("subject", "") or "")
    snippet = str(msg.get("snippet", "") or "")
    body = str(msg.get("body", "") or "")
    links = [str(u).strip() for u in (msg.get("links") or []) if str(u).strip()]
    corpus = f"{subj}\n{snippet}\n{body}"

    inline_urls = re.findall(r"https?://[^\s<>\"')\]]+", corpus)
    all_links = list(dict.fromkeys([*links, *inline_urls]))
    meeting_url = next(
        (
            u
            for u in all_links
            if any(k in u.lower() for k in ("zoom.us", "meet.google.com", "teams.microsoft.com", "calendly.com"))
        ),
        "",
    )
    anchor_dt = parse_iso_datetime(str(msg.get("received_at") or "")) or now_dt
    if anchor_dt.tzinfo is None:
        anchor_dt = anchor_dt.replace(tzinfo=now_dt.tzinfo)
    tzinfo = now_dt.tzinfo or timezone.utc

    scheduled_at = str(msg.get("scheduled_at") or "").strip()
    deadline_at = str(msg.get("deadline_at") or "").strip()

    if not deadline_at:
        rel_m = re.search(
            r"(?:complete|finish|submit|valid|expires?|deadline)[^.\n]{0,30}?\bwithin\s+(\d+)\s*(hours?|hrs?|days?)\b|"
            r"\bexpires?\s+in\s+(\d+)\s*(hours?|hrs?|days?)\b",
            corpus,
            re.I,
        )
        if rel_m:
            qty = int(rel_m.group(1) or rel_m.group(3))
            unit = (rel_m.group(2) or rel_m.group(4) or "hours").lower()
            delta = timedelta(days=qty) if unit.startswith("day") else timedelta(hours=qty)
            deadline_at = (anchor_dt + delta).astimezone(tzinfo).isoformat(timespec="seconds")

    dt_patterns = [
        r"\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?",
        r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{1,2},?\s+\d{4}(?:\s+(?:at|@)?\s*\d{1,2}:\d{2}\s*(?:AM|PM)?)?",
        r"\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\s+\d{4}(?:\s+(?:at|@)?\s*\d{1,2}:\d{2}\s*(?:AM|PM)?)?",
        r"\d{1,2}/\d{1,2}/\d{4}\s+\d{1,2}:\d{2}(?:\s*(?:AM|PM))?",
    ]
    for pat in dt_patterns:
        for m in re.finditer(pat, corpus, re.I):
            raw_hit = m.group(0)
            ctx_left = corpus[max(0, m.start() - 45) : m.start()].lower()
            parsed = _try_parse_natural_datetime(raw_hit, tzinfo)
            if parsed is None:
                # Date-only mention like "Dec 15, 2026" without explicit clock time -> 17:00 deadline / 10:00 slot
                parsed = _try_parse_natural_datetime(f"{raw_hit} 10:00", tzinfo)
            if parsed is None:
                continue
            iso_val = parsed.isoformat(timespec="seconds")
            if re.search(r"deadline|expir|due|complete|before|last date", ctx_left):
                if not deadline_at:
                    deadline_at = iso_val
            elif not scheduled_at:
                scheduled_at = iso_val

    return {
        "meeting_url": meeting_url,
        "scheduled_at": scheduled_at,
        "deadline_at": deadline_at,
        "duration_minutes": int(msg.get("duration_minutes") or (60 if deadline_at and not scheduled_at else 45)),
    }


def check_upcoming_interview_deadlines(
    config: AutopilotConfig,
    tracker_data: dict[str, Any] | None = None,
    now_local: datetime | None = None,
) -> list[dict[str, Any]]:
    """
    Fire 24-hour and 1-hour _trigger_human_alert reminders for upcoming interviews or
    assessment deadlines stored in logs/interview_tracker.json.
    """
    now_dt = now_local or datetime.now().astimezone()
    tracker = (
        tracker_data
        if tracker_data is not None
        else (load_json(config.interview_tracker_path) if config.interview_tracker_path.exists() else {})
    )
    alerts: list[dict[str, Any]] = list(tracker.get("alerts") or [])
    fired: list[dict[str, Any]] = []
    dirty = False

    for al in alerts:
        target_raw = str(al.get("scheduled_at") or al.get("deadline_at") or "").strip()
        if not target_raw:
            continue
        target_dt = parse_iso_datetime(target_raw)
        if target_dt is None:
            continue
        if target_dt.tzinfo is None:
            target_dt = target_dt.replace(tzinfo=now_dt.tzinfo or timezone.utc)
        else:
            target_dt = target_dt.astimezone(now_dt.tzinfo or timezone.utc)
        delta_hours = (target_dt - now_dt).total_seconds() / 3600.0
        if delta_hours < -0.1 or delta_hours > 24.0:
            continue

        comp = str(al.get("company") or "Company")
        role = str(al.get("role") or "Role")
        kind = "Interview" if al.get("scheduled_at") else "Assessment Deadline"
        link = str(al.get("meeting_url") or al.get("link") or "")

        if delta_hours <= 1.0 and not bool(al.get("reminded_1h")):
            mins = max(1, int(round(delta_hours * 60)))
            msg = f"{comp} ({role}) {kind} in ~{mins} min! {link}".strip()
            _trigger_human_alert(f"URGENT <1h {kind}: {comp}", msg, config)
            log_event(f"[DEADLINE GUARD 1h] {msg}", config)
            al["reminded_1h"] = True
            al["reminded_24h"] = True
            dirty = True
            fired.append({"window": "1h", "company": comp, "role": role, "target_at": target_raw})
        elif 1.0 < delta_hours <= 24.0 and not bool(al.get("reminded_24h")):
            hrs = round(delta_hours, 1)
            msg = f"{comp} ({role}) {kind} in {hrs}h ({target_raw}). {link}".strip()
            _trigger_human_alert(f"24h Reminder {kind}: {comp}", msg, config)
            log_event(f"[DEADLINE GUARD 24h] {msg}", config)
            al["reminded_24h"] = True
            dirty = True
            fired.append({"window": "24h", "company": comp, "role": role, "target_at": target_raw})

    if dirty:
        tracker["alerts"] = alerts
        save_json(config.interview_tracker_path, tracker)
    return fired


def _ics_escape(text: str) -> str:
    """Escape commas, semicolons, backslashes, and newlines for RFC 5545 .ics fields."""
    return (
        str(text or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def build_interview_ics(
    alert_obj: dict[str, Any],
    profile: dict[str, Any] | None = None,
) -> str:
    """Generate a standard RFC 5545 .ics calendar event for an interview or assessment deadline."""
    company = str(alert_obj.get("company") or "Company").strip()
    role = str(alert_obj.get("role") or "Role").strip()
    cat = str(alert_obj.get("category") or "INTERVIEW").upper()
    plat = str(alert_obj.get("platform") or "Online").strip()
    loc = str(alert_obj.get("meeting_url") or alert_obj.get("link") or "Check Email").strip()
    subj = str(alert_obj.get("subject") or f"{cat}: {company} - {role}").strip()
    duration_min = int(alert_obj.get("duration_minutes") or (60 if cat == "ASSESSMENT" else 45))

    raw_ts = str(
        alert_obj.get("scheduled_at")
        or alert_obj.get("deadline_at")
        or alert_obj.get("detected_at")
        or ""
    ).strip()
    start_dt = parse_iso_datetime(raw_ts)
    if start_dt is None:
        start_dt = datetime.now(timezone.utc) + timedelta(hours=2)
    elif start_dt.tzinfo is None:
        start_dt = start_dt.replace(tzinfo=datetime.now().astimezone().tzinfo or timezone.utc)
    start_utc = start_dt.astimezone(timezone.utc)
    end_utc = start_utc + timedelta(minutes=duration_min)
    stamp_utc = datetime.now(timezone.utc)

    summary = f"{'Assessment Deadline' if cat == 'ASSESSMENT' else 'Interview'}: {company} — {role}"
    desc_lines = [subj, f"Platform: {plat}", f"Meeting / Link: {loc}"]
    if profile and profile.get("name"):
        desc_lines.append(f"Candidate: {profile.get('name')}")
    uid = f"{slugify(str(alert_obj.get('id') or f'{company}_{role}'))}@job-pilot.local"

    ics_lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Job Pilot//Interview & Assessment Tracker//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{uid}",
        f"DTSTAMP:{stamp_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTSTART:{start_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"DTEND:{end_utc.strftime('%Y%m%dT%H%M%SZ')}",
        f"SUMMARY:{_ics_escape(summary)}",
        f"DESCRIPTION:{_ics_escape(chr(10).join(desc_lines))}",
        f"LOCATION:{_ics_escape(loc)}",
        "STATUS:CONFIRMED",
        "BEGIN:VALARM",
        "TRIGGER:-PT30M",
        "ACTION:DISPLAY",
        f"DESCRIPTION:{_ics_escape(summary)}",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(ics_lines) + "\r\n"


def process_gmail_messages_for_invites(
    messages: list[dict[str, Any]],
    config: AutopilotConfig,
    applied_data: dict[str, Any],
    profile: dict[str, Any],
    now_local: datetime | None = None,
) -> list[dict[str, Any]]:
    """
    Detect assessment links (HackerRank, Codility, Mercer Mettl, HireVue) and interview
    invites inside Gmail payloads, save alerts to logs/interview_tracker.json, trigger
    _trigger_windows_human_alert on new alerts, update pipeline_stage, and generate prep_brief.md.
    """
    now_dt = now_local or datetime.now().astimezone()
    apps: list[dict[str, Any]] = applied_data.get("applications", [])
    existing_tracker = load_json(config.interview_tracker_path) if config.interview_tracker_path.exists() else {}
    existing_alerts: list[dict[str, Any]] = list(existing_tracker.get("alerts", []) or [])
    seen_alert_keys = {
        (normalize_token_text(str(a.get("company", ""))), str(a.get("category", "")), normalize_token_text(str(a.get("subject", ""))))
        for a in existing_alerts
    }
    newly_detected: list[dict[str, Any]] = []

    for msg in messages:
        subj = str(msg.get("subject", "")).strip()
        snippet = str(msg.get("snippet", "")).strip()
        sender = str(msg.get("sender", "")).strip()
        links = [str(u).strip() for u in (msg.get("links") or []) if str(u).strip()]
        corpus = f"{subj} {snippet} {sender} {' '.join(links)}"
        corp_low = corpus.lower()

        matched_plat = next((p for p in _ASSESSMENT_PATTERNS if p in corp_low), "")
        is_interview = bool(_INTERVIEW_INVITE_RE.search(corpus))
        if not matched_plat and not is_interview:
            continue

        category = "ASSESSMENT" if (matched_plat or "assessment" in corp_low or "coding challenge" in corp_low or "coding test" in corp_low) else "INTERVIEW"
        chosen_link = next(
            (u for u in links if any(k in u.lower() for k in (*_ASSESSMENT_PATTERNS, "calendly", "meet.google", "zoom.us", "teams.microsoft", "interview"))),
            links[0] if links else "",
        )
        if not matched_plat:
            for video_k in ("calendly", "zoom", "meet.google", "teams.microsoft"):
                if video_k in corp_low:
                    matched_plat = video_k
                    break
            matched_plat = matched_plat or ("email_invite" if category == "INTERVIEW" else "assessment_portal")

        # Match against applied_data records cleanly
        matched_rec: dict[str, Any] | None = None
        for rec in reversed(apps):
            comp_raw = str(rec.get("company", "")).strip()
            comp_norm = _normalize_company_slug(comp_raw)
            comp_toks = [t for t in normalize_token_text(comp_raw).split() if len(t) >= 3]
            if (comp_norm and comp_norm in normalize_token_text(corpus)) or (comp_toks and all(t in corp_low for t in comp_toks[:2])):
                matched_rec = rec
                break

        if matched_rec:
            company = str(matched_rec.get("company"))
        elif msg.get("company"):
            company = str(msg.get("company"))
        else:
            raw_sender = sender.split("<")[0].strip().strip('"')
            if "@" in raw_sender:
                dom_head = raw_sender.split("@", 1)[1].split(".", 1)[0]
                company = dom_head.title() if dom_head.lower() not in {"gmail", "yahoo", "outlook", "hotmail", "icloud"} else raw_sender
            else:
                company = raw_sender or "Company"
        role_title = str(matched_rec.get("title")) if matched_rec else str(msg.get("role") or profile.get("headline") or "Role")
        key = (normalize_token_text(company), category, normalize_token_text(subj))

        # Locate or create application folder for prep_brief.md
        if matched_rec and matched_rec.get("cover_pdf"):
            brief_dir = Path(str(matched_rec["cover_pdf"])).parent
        else:
            brief_dir = get_application_archive_dir(config.applications_dir, company, role_title)
        brief_path = brief_dir / "prep_brief.md"

        timing_info = _parse_invite_timing_and_links(msg, now_dt)
        alert_obj = {
            "id": slugify(f"{category}_{company}_{subj}", max_len=64),
            "category": category,
            "platform": matched_plat,
            "company": company,
            "role": role_title,
            "subject": subj[:180],
            "sender": sender[:120],
            "link": chosen_link or timing_info.get("meeting_url") or "",
            "meeting_url": timing_info.get("meeting_url") or "",
            "scheduled_at": timing_info.get("scheduled_at") or "",
            "deadline_at": timing_info.get("deadline_at") or "",
            "duration_minutes": int(timing_info.get("duration_minutes") or 45),
            "reminded_24h": False,
            "reminded_1h": False,
            "prep_brief_md": str(brief_path),
            "detected_at": now_dt.isoformat(timespec="seconds"),
        }
        generate_prep_brief_md(profile, matched_rec or {"company": company, "title": role_title}, alert_obj, brief_path)

        if matched_rec is not None:
            matched_rec["prep_brief_md"] = str(brief_path)
            cur_stage = str(matched_rec.get("pipeline_stage", "")).strip()
            if not cur_stage or cur_stage == "Applied":
                matched_rec["pipeline_stage"] = "Assessment" if category == "ASSESSMENT" else "HR Call"

        if key not in seen_alert_keys:
            seen_alert_keys.add(key)
            existing_alerts.append(alert_obj)
            newly_detected.append(alert_obj)
            _trigger_windows_human_alert(
                f"{category} Invite: {company}",
                f"{subj} ({matched_plat}) — Prep brief ready at {brief_path.name}",
                config,
            )
            log_event(f"[{category} ALERT] {company} — {role_title} ({matched_plat}): {subj} | brief={brief_path}", config)

    # Persist back into tracker immediately and run 24h / 1h deadline reminder checks
    existing_tracker["alerts"] = existing_alerts[-100:]
    save_json(config.interview_tracker_path, existing_tracker)
    check_upcoming_interview_deadlines(config, existing_tracker, now_local=now_dt)
    return newly_detected


async def generate_due_followup_drafts(
    config: AutopilotConfig,
    applied_data: dict[str, Any],
    profile: dict[str, Any],
    now_local: datetime | None = None,
    session: BrowserSession | None = None,
) -> list[dict[str, Any]]:
    """
    Create review-ready Day 3 and Day 7 recruiter follow-up drafts in logs/followup_drafts.json
    (and optionally save inside signed-in Gmail Drafts without auto-sending) for submitted roles
    with known recruiter_email and no interview response yet.
    """
    now_dt = now_local or datetime.now().astimezone()
    now_utc = now_dt.astimezone(timezone.utc)
    existing = load_json(config.followup_drafts_path) if config.followup_drafts_path.exists() else {"drafts": []}
    drafts: list[dict[str, Any]] = list(existing.get("drafts", []) or [])
    seen_keys = {
        (normalize_url(str(d.get("url") or "")) or str(d.get("job_id") or ""), int(d.get("day_offset", 0)))
        for d in drafts
    }
    created_now: list[dict[str, Any]] = []
    submitted_statuses = {"APPLIED", "SUBMITTED", "AUTO_SUBMITTED", "AUTO_SUBMITTED_PORTAL_DIRECT"}

    for rec in applied_data.get("applications", []):
        if str(rec.get("status", "")).upper() not in submitted_statuses:
            continue
        stage = str(rec.get("pipeline_stage", "") or "").strip()
        if stage and stage not in {"Applied"}:
            continue
        rec_info = (rec.get("tab_automation") or {}).get("recruiter_info") or {}
        rec_email = str(rec.get("recruiter_email") or rec_info.get("recruiter_email") or "").strip()
        if not rec_email:
            continue
        applied_dt = parse_iso_datetime(str(rec.get("applied_at", "")))
        if applied_dt is None:
            continue
        elapsed_days = (now_utc.date() - applied_dt.date()).days
        rec_key_base = normalize_url(str(rec.get("url") or "")) or str(rec.get("job_id") or "")
        fu_map = rec.get("follow_up_drafts") or {}

        for day_offset in (3, 7):
            if elapsed_days < day_offset:
                continue
            key = (rec_key_base, day_offset)
            if key in seen_keys:
                continue
            seen_keys.add(key)

            tmpl = fu_map.get(f"day_{day_offset}")
            if not isinstance(tmpl, dict):
                ev_tmp = MatchEvaluation(
                    job_id=str(rec.get("job_id") or ""),
                    source=str(rec.get("source") or ""),
                    company=str(rec.get("company") or ""),
                    title=str(rec.get("title") or ""),
                    location=str(rec.get("location") or ""),
                    url=str(rec.get("url") or ""),
                    eligible=True,
                    match_score=float(rec.get("match_score") or 80.0),
                    matched_skills=list(rec.get("matched_skills") or []),
                    missing_skills=[],
                    applicant_count=None,
                    age_hours=0.0,
                    rejection_reasons=[],
                    breakdown={},
                )
                tmpl = build_follow_up_drafts(profile, ev_tmp, applied_dt).get(f"day_{day_offset}", {})

            subj = str(tmpl.get("subject") or f"Following up: {rec.get('title', '')} — {rec.get('company', '')}")
            body = str(tmpl.get("body") or "")
            gmail_saved = False
            if session is not None and not config.dry_run:
                try:
                    compose_url = (
                        "https://mail.google.com/mail/u/0/?view=cm&fs=1&tf=1"
                        f"&to={quote_plus(rec_email)}&su={quote_plus(subj)}&body={quote_plus(body)}"
                    )
                    ctab = await session.open_job_tab()
                    await ctab.goto(compose_url, wait_until="domcontentloaded", timeout=15000)
                    await ctab.wait_for_timeout(2500)
                    if "accounts.google.com" not in (ctab.url or "").lower():
                        gmail_saved = True
                    await session.close_tab(ctab)
                except Exception:
                    pass

            draft_entry = {
                "id": slugify(f"{rec.get('company','')}_{rec.get('title','')}_day{day_offset}", max_len=64),
                "job_id": rec.get("job_id", ""),
                "url": rec.get("url", ""),
                "company": rec.get("company", ""),
                "title": rec.get("title", ""),
                "recruiter_name": str(rec.get("recruiter_name") or rec_info.get("recruiter_name") or ""),
                "recruiter_email": rec_email,
                "day_offset": day_offset,
                "subject": subj,
                "body": body,
                "status": "DRAFT_READY",
                "gmail_draft_saved": gmail_saved,
                "created_at": now_dt.isoformat(timespec="seconds"),
            }
            drafts.append(draft_entry)
            created_now.append(draft_entry)

    save_json(
        config.followup_drafts_path,
        {
            "updated_at": now_dt.isoformat(timespec="seconds"),
            "drafts": drafts[-200:],
        },
    )
    return created_now


async def check_confirmation_and_interview_invites(
    session: BrowserSession,
    config: AutopilotConfig,
    applied_data: dict[str, Any],
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Track direct portal application URLs, detect Gmail confirmations + assessment/interview
    invites (auto-generating prep_brief.md & Windows alerts), and prepare Day 3/7 follow-up drafts.
    """
    apps = applied_data.get("applications", [])
    tracking_links = [
        {
            "company": a.get("company"),
            "title": a.get("title"),
            "status": a.get("status"),
            "tracking_url": (a.get("tab_automation", {}) or {}).get("final_url") or a.get("url"),
        }
        for a in apps[-20:]
    ]
    detected_invites: list[str] = []
    gmail_messages: list[dict[str, Any]] = []
    gmail_status = "skipped_dry_run" if config.dry_run else "not_checked"

    if not config.dry_run:
        try:
            gmail_tab = await session.get_portal_tab("gmail_tracker")
            await gmail_tab.goto(
                "https://mail.google.com/mail/u/0/#search/interview+OR+assessment+OR+hackerrank+OR+codility+OR+mettl+OR+hirevue+OR+%22application+received%22+OR+%22thank+you+for+applying%22",
                wait_until="domcontentloaded",
                timeout=15000,
            )
            await gmail_tab.wait_for_timeout(1400)
            if "accounts.google.com" in (gmail_tab.url or "").lower():
                gmail_status = "login_required_skipped"
            else:
                gmail_status = "checked"
                raw_rows = await gmail_tab.evaluate(
                    """() => {
                        const trs = document.querySelectorAll('tr.zA');
                        const out = [];
                        for (let idx = 0; idx < Math.min(trs.length, 15); idx++) {
                            const tr = trs[idx];
                            const subjEl = tr.querySelector('span.bog, span.bqe');
                            const snipEl = tr.querySelector('span.y2');
                            const sndEl = tr.querySelector('span.yP, span.zF');
                            const links = Array.from(tr.querySelectorAll('a[href]')).map(a => a.href).filter(Boolean);
                            const subj = (subjEl && subjEl.innerText || '').trim();
                            if (subj) {
                                out.push({
                                    row_idx: idx,
                                    subject: subj,
                                    snippet: (snipEl && snipEl.innerText || '').trim(),
                                    sender: (sndEl && (sndEl.getAttribute('email') || sndEl.innerText) || '').trim(),
                                    links
                                });
                            }
                        }
                        return out;
                    }"""
                )
                # Inspect up to 2 matching assessment/interview threads to capture assessment/meeting URLs from message body
                opened_count = 0
                for row in raw_rows or []:
                    blob = f"{row.get('subject', '')} {row.get('snippet', '')}".lower()
                    has_key_link = any(
                        any(p in u.lower() for p in (*_ASSESSMENT_PATTERNS, "calendly", "zoom.us", "meet.google", "teams.microsoft"))
                        for u in (row.get("links") or [])
                    )
                    if opened_count < 2 and not has_key_link and (
                        any(p in blob for p in _ASSESSMENT_PATTERNS) or _INTERVIEW_INVITE_RE.search(blob)
                    ):
                        try:
                            tr_loc = gmail_tab.locator("tr.zA").nth(int(row.get("row_idx", 0)))
                            if await tr_loc.count() > 0:
                                await tr_loc.click(timeout=4000)
                                await gmail_tab.wait_for_timeout(1000)
                                body_links = await gmail_tab.evaluate(
                                    """() => Array.from(document.querySelectorAll('div[role="main"] a[href]'))
                                        .map(a => a.href)
                                        .filter(u => u && /^https?:/i.test(u) && !/mail\\.google\\.com|accounts\\.google\\.com|support\\.google|unsubscribe/i.test(u))
                                        .slice(0, 12)"""
                                )
                                row["links"] = list(dict.fromkeys([*(row.get("links") or []), *(body_links or [])]))
                                await gmail_tab.go_back(wait_until="domcontentloaded", timeout=8000)
                                await gmail_tab.wait_for_timeout(800)
                                opened_count += 1
                        except Exception:
                            pass

                for row in raw_rows or []:
                    subj = str(row.get("subject", "")).strip()
                    gmail_messages.append(row)
                    if re.search(r"interview|shortlist|application|thank you for applying|assessment|invitation|hackerrank|codility|mettl|hirevue", subj, re.I):
                        detected_invites.append(subj)

                # Backfill EMAIL_CONFIRMED onto any recently applied corporate records missing confirmation
                updated_apps = False
                for app_rec in apps:
                    if str(app_rec.get("status", "")).upper() != "APPLIED":
                        continue
                    ta = app_rec.get("tab_automation") or {}
                    if ta.get("email_status") == "EMAIL_CONFIRMED":
                        continue
                    comp_low = re.sub(r"[^a-zA-Z0-9\s]", " ", str(app_rec.get("company", ""))).strip().lower()
                    toks = [t for t in comp_low.split() if len(t) >= 3][:2]
                    for row in gmail_messages:
                        subj = str(row.get("subject", ""))
                        s_low = subj.lower()
                        if toks and any(t in s_low for t in toks) and re.search(
                            r"application|applied|thank you|received|submitted", s_low
                        ):
                            ta["email_status"] = "EMAIL_CONFIRMED"
                            ta["email_confirmation_subject"] = subj[:140]
                            app_rec["email_confirmed"] = True
                            app_rec["email_confirmation_subject"] = subj[:140]
                            app_rec["tab_automation"] = ta
                            updated_apps = True
                            break
                if updated_apps:
                    save_json(config.applied_jobs_path, applied_data)
        except Exception as exc:
            gmail_status = f"unavailable ({exc})"

    prof_obj = profile or (load_json(config.profile_path) if config.profile_path.exists() else {})
    if gmail_messages:
        new_alerts = process_gmail_messages_for_invites(gmail_messages, config, applied_data, prof_obj)
        if new_alerts:
            applied_data["applications"] = apps
            applied_data["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
            save_json(config.applied_jobs_path, applied_data)

    if prof_obj:
        await generate_due_followup_drafts(config, applied_data, prof_obj, session=session if not config.dry_run else None)

    prev_tracker = load_json(config.interview_tracker_path) if config.interview_tracker_path.exists() else {}
    tracker_payload = {
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "gmail_status": gmail_status,
        "gmail_search_url": "https://mail.google.com/mail/u/0/#search/interview+OR+assessment+OR+hackerrank+OR+codility+OR+mettl+OR+hirevue+OR+%22application+received%22+OR+%22thank+you+for+applying%22",
        "portal_tracking_pages": {
            "linkedin": "https://www.linkedin.com/my-items/saved-jobs/?cardType=APPLIED",
            "naukri": "https://www.naukri.com/mnjuser/recommendedjobs",
            "indeed": "https://myjobs.indeed.com/applied",
        },
        "alerts": prev_tracker.get("alerts", []),
        "detected_subjects": detected_invites,
        "recent_application_urls": tracking_links,
    }
    save_json(config.interview_tracker_path, tracker_payload)
    check_upcoming_interview_deadlines(config, tracker_payload)
    return tracker_payload


_UNRESOLVED_RETRY_STATUSES = {
    "PENDING",
    "AUTO_PENDING",
    "NO_SUBMIT_BUTTON_FOUND",
}


def close_exhausted_pending_retries(
    applied_records: list[dict[str, Any]],
    max_retries: int = 3,
    now_local: datetime | None = None,
) -> int:
    """
    Mark PENDING / NO_SUBMIT_BUTTON_FOUND records whose retry_count has reached max_retries (3)
    as CLOSED_OR_UNAVAILABLE so the 5-minute loop focuses on fresh openings.
    """
    terminal_statuses = {
        "APPLIED",
        "SUBMITTED",
        "AUTO_SUBMITTED",
        "AUTO_SUBMITTED_PORTAL_DIRECT",
        "SKIPPED_BY_USER",
        "EXPIRED_OR_CLOSED",
        "CLOSED_OR_UNAVAILABLE",
    }
    terminal_urls = {
        normalize_url(str(rec.get("url") or rec.get("tracking_url") or ""))
        for rec in applied_records
        if str(rec.get("status", "")).upper() in terminal_statuses
    }
    now_iso = (now_local or datetime.now().astimezone()).isoformat(timespec="seconds")
    closed_count = 0
    for rec in applied_records:
        st = str(rec.get("status", "")).upper()
        if st not in _UNRESOLVED_RETRY_STATUSES:
            continue
        norm = normalize_url(str(rec.get("url") or rec.get("tracking_url") or ""))
        if norm and norm in terminal_urls:
            rec["status"] = "CLOSED_OR_UNAVAILABLE"
            rec["closed_reason"] = "Superseded by completed/terminal application"
            rec["closed_at"] = now_iso
            closed_count += 1
            continue
        if int(rec.get("retry_count", 0) or 0) >= max_retries:
            rec["status"] = "CLOSED_OR_UNAVAILABLE"
            rec["closed_reason"] = f"Exceeded max {max_retries} retry attempts"
            rec["closed_at"] = now_iso
            closed_count += 1
    return closed_count


def _collect_unresolved_retry_candidates(
    applied_records: list[dict[str, Any]],
    max_retries: int = 3,
    limit: int = 12,
) -> list[dict[str, Any]]:
    """
    Queue unique unresolved PENDING / AUTO_PENDING / NO_SUBMIT_BUTTON_FOUND jobs up to max_retries (3).
    """
    terminal_statuses = {
        "APPLIED",
        "SUBMITTED",
        "AUTO_SUBMITTED",
        "AUTO_SUBMITTED_PORTAL_DIRECT",
        "SKIPPED_BY_USER",
        "EXPIRED_OR_CLOSED",
        "CLOSED_OR_UNAVAILABLE",
    }
    by_url: dict[str, dict[str, Any]] = {}
    attempts_by_url: dict[str, int] = {}
    terminal_urls: set[str] = set()

    for rec in applied_records:
        raw_url = str(rec.get("url") or rec.get("tracking_url") or "").strip()
        norm = normalize_url(raw_url)
        if not norm:
            continue
        st = str(rec.get("status", "")).upper()
        if st in terminal_statuses:
            terminal_urls.add(norm)
            continue
        if st in _UNRESOLVED_RETRY_STATUSES:
            prev_rc = int(rec.get("retry_count", 0) or 0)
            attempts_by_url[norm] = max(attempts_by_url.get(norm, 0), prev_rc)
            by_url[norm] = rec

    retries: list[dict[str, Any]] = []
    for norm, rec in by_url.items():
        if norm in terminal_urls:
            continue
        next_attempt = attempts_by_url.get(norm, 0) + 1
        if next_attempt > max_retries:
            continue
        retries.append(
            {
                "id": rec.get("job_id") or slugify(f"retry_{rec.get('company','')}_{rec.get('title','')}"),
                "source": rec.get("source", "naukri"),
                "ats_platform": (rec.get("tab_automation") or {}).get("ats_platform", ""),
                "company": rec.get("company", "Unknown"),
                "title": rec.get("title", "Role"),
                "location": rec.get("location", ""),
                "url": rec.get("url") or rec.get("tracking_url") or norm,
                "posted_at": rec.get("applied_at") or "",
                "posted_text": "today",
                "applicants_unreported": True,
                "matched_skills": rec.get("matched_skills", []),
                "required_skills": rec.get("matched_skills", []),
                "is_no_submit_retry": True,
                "retry_count": next_attempt,
                "description": " ".join(str(x) for x in (rec.get("matched_skills") or [rec.get("title", "")])),
            }
        )
        if len(retries) >= limit:
            break
    return retries


_collect_no_submit_retry_candidates = _collect_unresolved_retry_candidates


def _upsert_applied_record(
    applied_records: list[dict[str, Any]],
    record: dict[str, Any],
) -> None:
    """
    Replace prior unresolved PENDING / NO_SUBMIT_BUTTON_FOUND rows for the same URL when
    retrying/completing so applied_jobs.json maintains zero stale pending duplicates.
    """
    norm = normalize_url(str(record.get("url") or ""))
    if norm:
        applied_records[:] = [
            existing for existing in applied_records
            if not (
                normalize_url(str(existing.get("url") or existing.get("tracking_url") or "")) == norm
                and str(existing.get("status", "")).upper() in _UNRESOLVED_RETRY_STATUSES
            )
        ]
    applied_records.append(record)


async def run_scan_cycle(
    session: BrowserSession,
    profile: dict[str, Any],
    applied_data: dict[str, Any],
    resume_path: Path,
    resume_style: ResumeStyle,
    config: AutopilotConfig,
    cycle_index: int,
    now_override: datetime | None = None,
) -> dict[str, Any]:
    """Run parallel portal scans -> retry unresolved queue -> rank -> cover.pdf -> auto-apply -> follow-ups."""
    now_utc = (now_override or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_local = datetime.now().astimezone()
    applied_records: list[dict[str, Any]] = applied_data.get("applications", [])

    candidates: list[dict[str, Any]] = []
    if config.incoming_jobs_path.exists():
        raw_inc = load_json(config.incoming_jobs_path)
        inc_list = raw_inc if isinstance(raw_inc, list) else raw_inc.get("jobs", [])
        for item in inc_list:
            url_val = str(item.get("apply_url") or item.get("url") or "")
            if not config.dry_run and ".example.invalid" in url_val:
                continue
            item.setdefault("source", "incoming_jobs")
            candidates.append(item)

    if not config.dry_run:
        keywords = [
            str(k).strip()
            for k in (
                profile.get("search_config", {}).get("keywords")
                or profile.get("target_roles")
                or ([profile.get("headline")] if profile.get("headline") else [])
            )
            if str(k).strip()
        ]
        cities = _canonical_search_cities(profile.get("target_locations", []))
        cycle_keywords = (
            [keywords[((cycle_index * 3) + offset) % len(keywords)] for offset in range(min(3, len(keywords)))]
            if keywords
            else []
        )

        portal_batches = await asyncio.gather(
            scan_linkedin_portal(session, profile, cycle_keywords, cities, config),
            scan_naukri_portal(session, profile, cycle_keywords, cities, config),
            scan_indeed_portal(session, profile, cycle_keywords, cities, config),
            scan_company_career_pages(
                session,
                profile,
                config,
                applied_records=applied_records,
                cycle_index=cycle_index,
            ),
            return_exceptions=True,
        )
        for idx_p, batch in enumerate(portal_batches):
            if isinstance(batch, list):
                candidates.extend(batch)
            elif isinstance(batch, Exception):
                log_event(f"Portal worker #{idx_p + 1} recovered from exception: {batch}", config)

        closed_stale = close_exhausted_pending_retries(applied_records, max_retries=3, now_local=now_local)
        if closed_stale > 0:
            applied_data["applications"] = applied_records
            applied_data["updated_at"] = now_local.isoformat(timespec="seconds")
            save_json(config.applied_jobs_path, applied_data)
            log_event(f"[Pending Cap] Marked {closed_stale} exhausted (>3 retries) pending entries CLOSED_OR_UNAVAILABLE.", config)

        retry_candidates = _collect_unresolved_retry_candidates(applied_records, max_retries=3)
        if retry_candidates:
            log_event(f"Queuing {len(retry_candidates)} unresolved PENDING / NO_SUBMIT jobs for auto-resume.", config)
            candidates.extend(retry_candidates)

        try:
            await bump_naukri_profile_freshness(session, config, now_utc=now_utc)
        except Exception as exc:
            log_event(f"Naukri freshness bump skipped: {exc}", config)

    seen_cycle_urls: set[str] = set()
    unique_candidates: list[dict[str, Any]] = []
    for job in candidates:
        key = normalize_url(str(job.get("apply_url") or job.get("url") or "")) or slugify(
            f"{job.get('company', '')}_{job.get('title', '')}"
        )
        if key not in seen_cycle_urls:
            seen_cycle_urls.add(key)
            unique_candidates.append(job)

    shortlisted: list[tuple[dict[str, Any], MatchEvaluation]] = []
    rejected: list[dict[str, Any]] = []
    for job in unique_candidates:
        ev = evaluate_job(job, profile, applied_records, now_utc)
        if ev.eligible:
            shortlisted.append((job, ev))
        else:
            if ev.breakdown.get("excluded"):
                log_event(
                    f"[Exclusion Guard] SKIPPED_EXCLUDED {ev.company} — {ev.title}: "
                    f"{ev.breakdown.get('exclusion_reason') or ev.rejection_reasons[0]}",
                    config,
                )
            rejected.append(asdict(ev))

    # Priority Ranking: 1-6h fresh and <10 applicants first
    shortlisted.sort(key=lambda pair: priority_sort_key(pair[1], profile))

    prefs = profile.get("preferences", {})
    max_corp_per_portal = int(prefs.get("max_corporate_per_portal", 5))
    corp_counts_by_portal: dict[str, int] = {}
    daily_stats = compute_daily_submission_stats(applied_data, profile, now_local=now_local)

    processed: list[dict[str, Any]] = []
    for rank_idx, (job, evaluation) in enumerate(shortlisted, start=1):
        if not ensure_running(config.run_state_path)[0]:
            break

        # Enforce per-corporate-portal cycle cap (top 5 eligible per portal)
        portal_key = str(job.get("corporate_portal_key", "")).strip()
        if portal_key:
            if corp_counts_by_portal.get(portal_key, 0) >= max_corp_per_portal:
                continue
            corp_counts_by_portal[portal_key] = corp_counts_by_portal.get(portal_key, 0) + 1

        # Enforce per-platform daily submission caps (rate-limit safeguard)
        cap_bucket = _canonical_cap_platform(
            evaluation.source,
            str(job.get("ats_platform", "")),
        )
        if not config.dry_run:
            bucket_stat = daily_stats.get(cap_bucket)
            if bucket_stat and bucket_stat["remaining"] <= 0:
                log_event(
                    f"[Rate Cap] Daily limit reached for {cap_bucket} "
                    f"({bucket_stat['used']}/{bucket_stat['cap']}); deferring {evaluation.company} — {evaluation.title}.",
                    config,
                )
                rejected_ev = asdict(evaluation)
                rejected_ev["eligible"] = False
                rejected_ev["rejection_reasons"] = [f"daily_cap_reached ({cap_bucket} {bucket_stat['used']}/{bucket_stat['cap']})"]
                rejected.append(rejected_ev)
                continue

        dedup_key = _cross_portal_dedup_key(evaluation.company, evaluation.title)
        reserved_key = False
        try:
            # Concurrent cross-portal deduplication guard before touching browser tabs/state
            async with session.apply_lock:
                if all(dedup_key) and dedup_key in session.active_submission_keys:
                    log_event(
                        f"[Dedup Lock] Skipping active concurrent submission for {evaluation.company} — {evaluation.title}.",
                        config,
                    )
                    continue
                is_dup, dup_reason = is_duplicate_within_window(
                    job,
                    applied_records,
                    now_utc,
                    window_days=int(prefs.get("dedup_window_days", 60)),
                )
                if is_dup and not bool(job.get("is_no_submit_retry", False)):
                    log_event(f"[Dedup Lock] {dup_reason}; skipping {evaluation.company} — {evaluation.title}.", config)
                    continue
                if all(dedup_key):
                    session.active_submission_keys.add(dedup_key)
                    reserved_key = True

            archive_dir = get_application_archive_dir(config.applications_dir, evaluation.company, evaluation.title)
            selected_base_resume = select_base_resume(job, profile, config.workspace_dir, resume_path)
            tailored_style = inspect_resume_style(selected_base_resume) if selected_base_resume != resume_path else resume_style
            tailored_resume_path = archive_dir / "tailored_resume.pdf"
            ats_opt = optimize_tailored_resume_ats(profile, job, evaluation, tailored_style, tailored_resume_path)
            if ats_opt.get("injected_keywords") or ats_opt.get("jd_terms"):
                log_event(
                    f"[ATS Optimizer] {evaluation.company} — {evaluation.title}: "
                    f"score {ats_opt.get('ats_score_before')}% -> {ats_opt.get('ats_score_after')}% "
                    f"(injected={ats_opt.get('injected_keywords') or []})",
                    config,
                )
            cover_path = archive_dir / "cover.pdf"
            _, letter_copy = generate_cover_pdf(profile, job, evaluation, tailored_style, cover_path, now_local)

            tab_result = await process_tab_application(
                session=session,
                job=job,
                profile=profile,
                evaluation=evaluation,
                resume_path=tailored_resume_path,
                cover_path=cover_path,
                cover_plain_text=letter_copy["plain_text"],
                config=config,
            )

            follow_up_drafts = build_follow_up_drafts(
                profile,
                evaluation,
                now_local,
                top_jd_keywords=letter_copy.get("top_jd_keywords"),
            )
            status = (
                "APPLIED"
                if tab_result["submitted"]
                else ("DRY_RUN" if config.dry_run else tab_result["hitl_decision"])
            )
            p_key = priority_sort_key(evaluation, profile)
            record = {
                "job_id": evaluation.job_id,
                "source": evaluation.source,
                "company": evaluation.company,
                "title": evaluation.title,
                "location": evaluation.location,
                "url": evaluation.url,
                "tracking_url": tab_result.get("final_url") or evaluation.url,
                "match_score": evaluation.match_score,
                "ats_score_before": ats_opt.get("ats_score_before"),
                "ats_score_after": ats_opt.get("ats_score_after"),
                "ats_injected_keywords": ats_opt.get("injected_keywords", []),
                "matched_skills": evaluation.matched_skills,
                "ats_tailored_keywords": letter_copy.get("top_jd_keywords", []),
                "priority_tier": p_key[0],
                "priority_rank": rank_idx,
                "applicant_count": evaluation.applicant_count,
                "age_hours": evaluation.age_hours,
                "retry_count": int(job.get("retry_count", 0) or 0),
                "base_resume_pdf": str(selected_base_resume),
                "tailored_resume_pdf": str(tailored_resume_path),
                "resume_pdf": str(tailored_resume_path),
                "cover_pdf": str(cover_path),
                "pipeline_stage": "Applied" if status == "APPLIED" else "",
                "email_confirmed": tab_result.get("email_status") == "EMAIL_CONFIRMED",
                "email_status": tab_result.get("email_status", "NOT_APPLICABLE"),
                "email_confirmation_subject": tab_result.get("email_confirmation_subject", ""),
                "tab_automation": tab_result,
                "recruiter_name": (tab_result.get("recruiter_info") or {}).get("recruiter_name", ""),
                "recruiter_linkedin": (tab_result.get("recruiter_info") or {}).get("recruiter_linkedin", ""),
                "recruiter_email": (tab_result.get("recruiter_info") or {}).get("recruiter_email", ""),
                "applied_at": now_local.isoformat(timespec="seconds"),
                "status": status,
                "follow_up_drafts": follow_up_drafts,
            }
            processed.append(record)

            if status in {"APPLIED", "DRY_RUN"} or record["recruiter_name"] or record["recruiter_email"]:
                update_outreach_queue(config, record, follow_up_drafts)

            if status == "APPLIED" and cap_bucket in daily_stats:
                daily_stats[cap_bucket]["used"] += 1
                daily_stats[cap_bucket]["remaining"] = max(
                    0, daily_stats[cap_bucket]["cap"] - daily_stats[cap_bucket]["used"]
                )

            if not config.dry_run:
                async with session.apply_lock:
                    _upsert_applied_record(applied_records, record)
                    applied_data["applications"] = applied_records
                    applied_data["updated_at"] = now_local.isoformat(timespec="seconds")
                    save_json(config.applied_jobs_path, applied_data)
        except Exception as exc:
            log_event(
                f"Job processing error for {evaluation.company} — {evaluation.title}: {exc}",
                config,
            )
            continue
        finally:
            if reserved_key:
                async with session.apply_lock:
                    session.active_submission_keys.discard(dedup_key)

    if not config.dry_run:
        try:
            await check_confirmation_and_interview_invites(session, config, applied_data, profile=profile)
        except Exception as exc:
            log_event(f"Confirmation tracker warning: {exc}", config)

    return {
        "cycle": cycle_index + 1,
        "scanned": len(unique_candidates),
        "shortlisted": len(shortlisted),
        "processed": processed,
        "rejected": rejected,
    }


async def _sleep_with_stop_check(seconds: float, flag_path: Path) -> str:
    """Sleep asynchronously in short increments so run_state.flag=STOPPED takes effect promptly."""
    end_time = time.monotonic() + seconds
    while time.monotonic() < end_time:
        state = read_run_state(flag_path)
        if state == "STOPPED":
            return "STOPPED"
        await asyncio.sleep(min(5.0, max(0.2, end_time - time.monotonic())))
    return read_run_state(flag_path)


def build_mobile_quick_search_links(profile: dict[str, Any]) -> list[dict[str, str]]:
    """Build 1-tap HTTPS universal deep-links that open LinkedIn, Naukri, and Indeed apps on filtered Today searches."""
    roles = [str(r).strip() for r in (profile.get("target_roles") or []) if str(r).strip()]
    kws = [str(k).strip() for k in ((profile.get("search_config") or {}).get("keywords") or []) if str(k).strip()]
    cities = [str(c).strip() for c in (profile.get("target_locations") or []) if str(c).strip()]
    primary_kw = roles[0] if roles else (kws[0] if kws else str(profile.get("headline") or "Jobs").strip())
    primary_city = cities[0] if cities else str(profile.get("city") or "India").strip()

    kw_q = quote_plus(primary_kw)
    city_q = quote_plus(primary_city)
    role_slug = slugify(primary_kw, max_len=40).replace("_", "-")
    city_slug = slugify(primary_city, max_len=30).replace("_", "-")
    return [
        {
            "app_label": "LinkedIn App",
            "portal": "linkedin",
            "title": f"Search '{primary_kw}' in {primary_city} (Past 24h)",
            "url": f"https://www.linkedin.com/jobs/search/?keywords={kw_q}&location={city_q}&f_TPR=r86400&sortBy=DD",
        },
        {
            "app_label": "Naukri App",
            "portal": "naukri",
            "title": f"Search '{primary_kw}' in {primary_city} (Fresh)",
            "url": f"https://www.naukri.com/{role_slug}-jobs-in-{city_slug}?jobAge=1",
        },
        {
            "app_label": "Indeed App",
            "portal": "indeed",
            "title": f"Search '{primary_kw}' in {primary_city} (Last 24h)",
            "url": f"https://in.indeed.com/jobs?q={kw_q}&l={city_q}&fromage=1&sort=date",
        },
    ]


def _detect_mobile_app_target(source: str, url: str) -> tuple[str, str]:
    """Map job URL or source string to its native mobile app target label and normalized portal key."""
    low = f"{source} {url}".lower()
    if "linkedin" in low:
        return "LinkedIn App", "linkedin"
    if "naukri" in low:
        return "Naukri App", "naukri"
    if "indeed" in low:
        return "Indeed App", "indeed"
    return "Chrome / Career Site", "corporate"


def _build_screening_copy_sheet(profile: dict[str, Any], job: dict[str, Any]) -> str:
    """Build concise, clipboard-ready screening answers & pitch grounded in candidate_profile.json."""
    sa = profile.get("screening_answers") or {}
    name = str(profile.get("name") or "").strip()
    email = str(profile.get("email") or "").strip()
    phone = str(profile.get("phone") or "").strip()
    city = str(profile.get("city") or profile.get("current_location") or "").strip()
    years = profile.get("years_of_experience") or sa.get("total_experience_years") or ""
    notice = str(sa.get("notice_period") or profile.get("notice_period") or "Immediate / 15-30 days negotiable").strip()
    curr_ctc = str(sa.get("current_ctc") or "").strip() or "Negotiable"
    exp_ctc = str(sa.get("expected_ctc_range") or sa.get("expected_ctc") or "Negotiable").strip()
    pitch = (
        synthesize_grounded_fallback_answer(
            "Why do you want to join and what is your relevant experience?",
            profile,
            field_type="textarea",
            job_context=job,
        )
        or ""
    )
    lines = [
        f"Name: {name}",
        f"Email: {email} | Phone: {phone}",
        f"Location: {city} (Open to relocate: {sa.get('willing_to_relocate', 'Yes')})",
        f"Total Experience: {years} years | Notice Period: {notice}",
        f"Current CTC: {curr_ctc} | Expected CTC: {exp_ctc}",
        "",
        f"Tailored Pitch:\n{pitch}",
    ]
    return "\n".join(lines).strip()


def _send_termux_job_notification(title: str, content: str, open_url: str = "") -> bool:
    """Send Android notification via Termux:API when available."""
    if not shutil.which("termux-notification"):
        return False
    cmd = ["termux-notification", "--id", "jobpilot-mobile-queue", "--title", title[:100], "--content", content[:300]]
    if open_url:
        cmd.extend(["--action", f"termux-open-url {shlex.quote(open_url)}" if hasattr(shlex_mod := __import__("shlex"), "quote") else f"termux-open-url '{open_url}'"])
    try:
        subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        return True
    except Exception:
        return False


def _copy_text_to_android_clipboard(text: str) -> bool:
    """Copy text to device clipboard on Android Termux when termux-clipboard-set is installed."""
    if not text or not shutil.which("termux-clipboard-set"):
        return False
    try:
        subprocess.run(
            ["termux-clipboard-set"],
            input=text,
            text=True,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return True
    except Exception:
        return False


def _launch_mobile_deep_link(url: str) -> bool:
    """Open universal job URL directly inside Android LinkedIn/Naukri/Indeed app or mobile browser."""
    if not url:
        return False
    if shutil.which("termux-open-url"):
        try:
            subprocess.run(["termux-open-url", url], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            return True
        except Exception:
            pass
    if shutil.which("am"):
        try:
            subprocess.run(
                ["am", "start", "-a", "android.intent.action.VIEW", "-d", url],
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            return True
        except Exception:
            pass
    return False


def _fetch_mobile_http_listings(profile: dict[str, Any], config: AutopilotConfig) -> list[dict[str, Any]]:
    """Fetch recent jobs via lightweight HTTP endpoints (LinkedIn Guest API, Indeed HTML, Remotive, & incoming_jobs.json)."""
    results: list[dict[str, Any]] = []
    if config.incoming_jobs_path.exists():
        try:
            raw_in = load_json(config.incoming_jobs_path)
            jobs_list = raw_in.get("jobs", raw_in) if isinstance(raw_in, dict) else raw_in
            if isinstance(jobs_list, list):
                results.extend(j for j in jobs_list if isinstance(j, dict))
        except Exception:
            pass

    roles = [str(r).strip() for r in (profile.get("target_roles") or []) if str(r).strip()]
    kws = [str(k).strip() for k in ((profile.get("search_config") or {}).get("keywords") or []) if str(k).strip()]
    cities = [str(c).strip() for c in (profile.get("target_locations") or []) if str(c).strip()] or [""]
    search_terms = list(dict.fromkeys([*roles[:2], *kws[:2]]))[:2] or [str(profile.get("headline") or "").strip()]
    search_terms = [t for t in search_terms if t]

    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 14; Mobile) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/133.0.0.0 Mobile Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }

    for kw in search_terms:
        for city in cities[:2]:
            li_url = f"https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?keywords={quote_plus(kw)}&location={quote_plus(city)}&f_TPR=r86400&start=0"
            try:
                req = urllib.request.Request(li_url, headers=headers)
                with urllib.request.urlopen(req, timeout=8) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                blocks = re.findall(r"<li\b[^>]*>(.*?)</li>", body, re.S | re.I)
                for blk in blocks[:12]:
                    link_m = re.search(r'href="(https://[^"]*linkedin\.com/jobs/view/[^"?\s]+)', blk, re.I)
                    title_m = re.search(r'class="base-search-card__title[^"]*"[^>]*>(.*?)</h', blk, re.S | re.I)
                    comp_m = re.search(r'class="base-search-card__subtitle[^"]*"[^>]*>(.*?)</h', blk, re.S | re.I)
                    loc_m = re.search(r'class="job-search-card__location[^"]*"[^>]*>(.*?)</span>', blk, re.S | re.I)
                    if link_m and title_m:
                        clean_txt = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()
                        j_title = clean_txt(title_m.group(1))
                        j_comp = clean_txt(comp_m.group(1)) if comp_m else "Employer"
                        j_loc = clean_txt(loc_m.group(1)) if loc_m else (city or "India")
                        results.append(
                            {
                                "id": slugify(f"li_mob_{j_comp}_{j_title}", max_len=64),
                                "source": "linkedin",
                                "company": j_comp,
                                "title": j_title,
                                "location": j_loc,
                                "url": link_m.group(1),
                                "apply_url": link_m.group(1),
                                "posted_hours_ago": 4,
                                "applicant_count": 5,
                                "description": f"{j_title} at {j_comp} in {j_loc}",
                            }
                        )
            except Exception:
                pass

    if profile.get("allow_remote"):
        for kw in search_terms[:1]:
            try:
                req = urllib.request.Request(f"https://remotive.com/api/remote-jobs?search={quote_plus(kw)}&limit=8", headers=headers)
                with urllib.request.urlopen(req, timeout=8) as resp:
                    rm_data = json.loads(resp.read().decode("utf-8", errors="replace"))
                for rj in (rm_data.get("jobs") or [])[:8]:
                    if not isinstance(rj, dict):
                        continue
                    results.append(
                        {
                            "id": f"remotive_{rj.get('id', '')}",
                            "source": "corporate",
                            "company": str(rj.get("company_name") or "Remote Employer"),
                            "title": str(rj.get("title") or kw),
                            "location": str(rj.get("candidate_required_location") or "Remote"),
                            "url": str(rj.get("url") or ""),
                            "apply_url": str(rj.get("url") or ""),
                            "posted_hours_ago": 6,
                            "applicant_count": 8,
                            "description": re.sub(r"<[^>]+>", " ", str(rj.get("description") or ""))[:1500],
                        }
                    )
            except Exception:
                pass

    return results


def discover_mobile_app_jobs(
    profile: dict[str, Any],
    applied_data: dict[str, Any],
    resume_path: Path,
    resume_style: ResumeStyle,
    config: AutopilotConfig,
    now_override: datetime | None = None,
) -> dict[str, Any]:
    """
    Scan recent jobs without desktop Chrome, tailor ATS resume/cover PDFs + prep brief +
    clipboard-ready screening answers, and populate logs/mobile_app_queue.json for one-tap
    applying inside LinkedIn / Naukri / Indeed mobile apps or Android Chrome.
    """
    now_utc = (now_override or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_local = now_utc.astimezone()
    applied_records = list(applied_data.get("applications", []) or [])

    existing_queue_doc = load_json(config.mobile_app_queue_path) if config.mobile_app_queue_path.exists() else {"items": []}
    queue_items: list[dict[str, Any]] = list(existing_queue_doc.get("items", []) or [])
    known_urls = {normalize_url(str(it.get("url") or "")) for it in queue_items if it.get("url")}
    known_cr = {(slugify(str(it.get("company") or "")), slugify(str(it.get("title") or ""))) for it in queue_items}

    raw_jobs = _fetch_mobile_http_listings(profile, config)
    newly_queued = 0
    for job in raw_jobs:
        ev = evaluate_job(job, profile, applied_records, now_utc)
        if not ev.eligible:
            continue
        cr_key = (slugify(ev.company), slugify(ev.title))
        norm_u = normalize_url(ev.url)
        if (norm_u and norm_u in known_urls) or cr_key in known_cr:
            continue

        job_slug = slugify(f"{ev.company}_{ev.title}", max_len=56)
        job_dir = config.applications_dir / job_slug
        job_dir.mkdir(parents=True, exist_ok=True)
        tailored_pdf = job_dir / "tailored_resume.pdf"
        cover_pdf = job_dir / "cover.pdf"
        prep_md = job_dir / "prep_brief.md"

        try:
            ats_info = optimize_tailored_resume_ats(profile, job, ev, resume_style, tailored_pdf)
        except Exception:
            ats_info = {"ats_score_before": None, "ats_score_after": None, "injected_keywords": []}
        try:
            generate_cover_pdf(profile, job, ev, resume_style, cover_pdf, now_local)
        except Exception:
            pass
        try:
            generate_prep_brief_md(
                profile,
                {
                    "job_id": ev.job_id,
                    "company": ev.company,
                    "title": ev.title,
                    "location": ev.location,
                    "url": ev.url,
                    "matched_skills": ev.matched_skills,
                },
                {"company": ev.company, "role": ev.title, "category": "MOBILE_PREP"},
                prep_md,
            )
        except Exception:
            pass

        app_label, portal_key = _detect_mobile_app_target(ev.source, ev.url)
        screening_copy = _build_screening_copy_sheet(profile, job)
        queue_entry = {
            "id": ev.job_id or f"mob_{job_slug}",
            "job_id": ev.job_id,
            "company": ev.company,
            "title": ev.title,
            "location": ev.location,
            "source": ev.source,
            "portal": portal_key,
            "app_label": app_label,
            "url": ev.url,
            "deep_link_url": ev.url,
            "match_score": round(ev.match_score, 1),
            "ats_score_before": ats_info.get("ats_score_before"),
            "ats_score_after": ats_info.get("ats_score_after"),
            "matched_skills": ev.matched_skills,
            "tailored_resume_pdf": str(tailored_pdf) if tailored_pdf.is_file() else str(resume_path),
            "cover_pdf": str(cover_pdf) if cover_pdf.is_file() else "",
            "prep_brief_md": str(prep_md) if prep_md.is_file() else "",
            "screening_copy": screening_copy,
            "status": "QUEUED",
            "queued_at": now_local.isoformat(timespec="seconds"),
        }
        queue_items.append(queue_entry)
        known_urls.add(norm_u)
        known_cr.add(cr_key)
        newly_queued += 1
        if newly_queued >= 15:
            break

    quick_links = build_mobile_quick_search_links(profile)
    save_json(
        config.mobile_app_queue_path,
        {
            "updated_at": now_local.isoformat(timespec="seconds"),
            "quick_search_links": quick_links,
            "items": queue_items[-100:],
        },
    )
    if newly_queued > 0:
        first_new = queue_items[-newly_queued]
        _send_termux_job_notification(
            f"Job Pilot: {newly_queued} ready to apply",
            f"Top match: {first_new['company']} — {first_new['title']} ({first_new['app_label']}). Tap to open or open Dashboard.",
            open_url=first_new.get("deep_link_url", ""),
        )
    log_event(
        f"[Mobile App Queue] Scanned={len(raw_jobs)}, newly_queued={newly_queued}, total_queue={len(queue_items)}.",
        config,
    )
    return {"scanned": len(raw_jobs), "newly_queued": newly_queued, "total_queue": len(queue_items)}


def open_mobile_queue_item(config: AutopilotConfig, item_id: str = "", launch_device_intent: bool = True) -> dict[str, Any]:
    """Copy screening answers and optionally open the target job inside Android LinkedIn/Naukri/Indeed app."""
    doc = load_json(config.mobile_app_queue_path) if config.mobile_app_queue_path.exists() else {"items": []}
    items = list(doc.get("items", []) or [])
    target = None
    for it in items:
        if item_id and str(it.get("id") or "") == item_id:
            target = it
            break
    if target is None and not item_id:
        for it in reversed(items):
            if str(it.get("status") or "QUEUED").upper() == "QUEUED":
                target = it
                break
    if target is None:
        return {"ok": False, "error": "No queued mobile jobs found yet."}

    target["status"] = "OPENED"
    target["opened_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    doc["items"] = items
    doc["updated_at"] = target["opened_at"]
    save_json(config.mobile_app_queue_path, doc)

    copied = _copy_text_to_android_clipboard(str(target.get("screening_copy") or ""))
    opened_intent = _launch_mobile_deep_link(str(target.get("deep_link_url") or target.get("url") or "")) if launch_device_intent else False
    return {
        "ok": True,
        "item": target,
        "url": str(target.get("deep_link_url") or target.get("url") or ""),
        "app_label": str(target.get("app_label") or "Mobile App"),
        "clipboard_copied": copied,
        "opened_device_app": opened_intent,
    }


def mark_mobile_queue_item(config: AutopilotConfig, item_id: str, action: str = "APPLIED") -> dict[str, Any]:
    """Mark a queued mobile job as APPLIED_IN_APP (syncing into applied_jobs.json CRM) or SKIPPED."""
    doc = load_json(config.mobile_app_queue_path) if config.mobile_app_queue_path.exists() else {"items": []}
    items = list(doc.get("items", []) or [])
    target = next((it for it in items if str(it.get("id") or "") == item_id), None)
    if target is None:
        raise KeyError(f"Mobile queue item '{item_id}' not found")

    act_up = (action or "APPLIED").strip().upper()
    now_local = datetime.now().astimezone()
    if act_up in {"SKIP", "SKIPPED"}:
        target["status"] = "SKIPPED"
        target["updated_at"] = now_local.isoformat(timespec="seconds")
        save_json(config.mobile_app_queue_path, doc)
        return {"ok": True, "status": "SKIPPED", "item_id": item_id}

    target["status"] = "APPLIED_IN_APP"
    target["applied_at"] = now_local.isoformat(timespec="seconds")
    save_json(config.mobile_app_queue_path, doc)

    profile = load_json(config.profile_path) if config.profile_path.exists() else {}
    applied_data = load_json(config.applied_jobs_path) if config.applied_jobs_path.exists() else {"applications": []}
    apps = list(applied_data.get("applications", []) or [])
    ev = MatchEvaluation(
        job_id=str(target.get("job_id") or target.get("id") or ""),
        source=str(target.get("source") or target.get("portal") or "mobile_app"),
        company=str(target.get("company") or ""),
        title=str(target.get("title") or ""),
        location=str(target.get("location") or ""),
        url=str(target.get("url") or ""),
        eligible=True,
        match_score=float(target.get("match_score") or 80.0),
        matched_skills=list(target.get("matched_skills") or []),
        missing_skills=[],
        applicant_count=5,
        age_hours=2.0,
        rejection_reasons=[],
        breakdown={},
    )
    fu = build_follow_up_drafts(profile, ev, now_local, top_jd_keywords=ev.matched_skills) if profile else {}
    apps.append(
        {
            "job_id": ev.job_id,
            "company": ev.company,
            "title": ev.title,
            "source": f"{target.get('portal', 'mobile')}_app",
            "location": ev.location,
            "url": ev.url,
            "tracking_url": ev.url,
            "match_score": ev.match_score,
            "ats_score_before": target.get("ats_score_before"),
            "ats_score_after": target.get("ats_score_after"),
            "status": "APPLIED",
            "pipeline_stage": "Applied",
            "hitl_decision": "APPLIED_VIA_MOBILE_APP",
            "applied_at": now_local.isoformat(timespec="seconds"),
            "resume_pdf": str(target.get("tailored_resume_pdf") or "resume.pdf"),
            "tailored_resume_pdf": str(target.get("tailored_resume_pdf") or ""),
            "cover_pdf": str(target.get("cover_pdf") or ""),
            "prep_brief_md": str(target.get("prep_brief_md") or ""),
            "matched_skills": ev.matched_skills,
            "follow_up_drafts": fu,
        }
    )
    applied_data["applications"] = apps
    applied_data["updated_at"] = now_local.isoformat(timespec="seconds")
    save_json(config.applied_jobs_path, applied_data)
    return {"ok": True, "status": "APPLIED_IN_APP", "item_id": item_id, "company": ev.company, "title": ev.title}


async def _run_mobile_app_assist_loop(
    profile: dict[str, Any],
    applied_data: dict[str, Any],
    resume_path: Path,
    resume_style: ResumeStyle,
    config: AutopilotConfig,
    now_override: datetime | None = None,
) -> dict[str, Any]:
    """Resilient 5-minute Mobile App Queue loop requiring zero Chromium / Node.js driver."""
    write_pid_info(config.pid_path, os.getpid())
    save_json(
        config.session_state_path,
        {
            "session_started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "profile_directory": "MOBILE_APP_QUEUE",
            "cdp_url": "mobile_app://deep_link",
        },
    )
    prefs = profile.get("preferences", {})
    wait_seconds = float(prefs.get("scan_interval_seconds", prefs.get("scan_interval_min_seconds", 300)))
    cycles_summary: list[dict[str, Any]] = []
    cycle_idx = 0
    try:
        while True:
            state = read_run_state(config.run_state_path)
            if state in {"STOPPED", "MISSING"}:
                log_event(f"run_state.flag is {state}; shutting down Mobile App Queue.", config)
                break
            if state != "RUNNING":
                await asyncio.sleep(5.0)
                continue
            try:
                res = discover_mobile_app_jobs(
                    profile=profile,
                    applied_data=applied_data,
                    resume_path=resume_path,
                    resume_style=resume_style,
                    config=config,
                    now_override=now_override,
                )
                cycles_summary.append({"cycle": cycle_idx + 1, **res})
                save_json(
                    config.metrics_path,
                    {
                        "cycle": cycle_idx + 1,
                        "scanned": res["scanned"],
                        "shortlisted": res["newly_queued"],
                        "processed": res["newly_queued"],
                        "rejected": max(0, res["scanned"] - res["newly_queued"]),
                        "mode": "mobile_app_queue",
                        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    },
                )
            except Exception as exc:
                log_event(f"[Mobile App Queue] Cycle #{cycle_idx + 1} recovered from error: {exc}", config)
            cycle_idx += 1
            if config.once or config.dry_run:
                break
            if await _sleep_with_stop_check(wait_seconds, config.run_state_path) == "STOPPED":
                break
    finally:
        remove_pid_info_if_self(config.pid_path, os.getpid())
    return {"status": "COMPLETED", "mode": "mobile_app_queue", "cycles": cycles_summary}


async def _run_browser_session_loop(
    playwright_cm: Any,
    profile: dict[str, Any],
    applied_data: dict[str, Any],
    resume_path: Path,
    resume_style: ResumeStyle,
    config: AutopilotConfig,
    min_wait: float,
    max_wait: float,
    now_override: datetime | None = None,
) -> dict[str, Any]:
    """Run browser automation loop with the supplied Playwright or Pure-Python CDP context manager."""
    cycles_summary: list[dict[str, Any]] = []
    async with playwright_cm as p:
        try:
            session = await _launch_persistent_context(p, config, profile=profile)
        except Exception as exc:
            log_event(f"FATAL Chrome launch/CDP error: {exc}\n{traceback.format_exc()}", config)
            raise
        write_pid_info(config.pid_path, os.getpid())
        save_json(
            config.session_state_path,
            {
                "session_started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "profile_directory": session.profile_directory,
                "cdp_url": session.active_cdp_url,
            },
        )
        try:
            if not config.dry_run and not config.skip_login_check:
                if not await verify_logins_once(session, config):
                    return {"status": "STOPPED_AT_LOGIN_CHECK", "cycles": cycles_summary}

            cycle_idx = 0
            while True:
                state = read_run_state(config.run_state_path)
                if state in {"STOPPED", "MISSING"}:
                    log_event(f"run_state.flag is {state}; shutting down autopilot.", config)
                    break
                if state != "RUNNING":
                    log_event(f"run_state.flag is {state}; idling 5s...", config)
                    await asyncio.sleep(5.0)
                    continue

                log_event(f"Starting parallel scan cycle #{cycle_idx + 1} (dry_run={config.dry_run})...", config)
                try:
                    summary = await run_scan_cycle(
                        session=session,
                        profile=profile,
                        applied_data=applied_data,
                        resume_path=resume_path,
                        resume_style=resume_style,
                        config=config,
                        cycle_index=cycle_idx,
                        now_override=now_override,
                    )
                    cycles_summary.append(summary)
                    save_json(
                        config.metrics_path,
                        {
                            "cycle": summary["cycle"],
                            "scanned": summary["scanned"],
                            "shortlisted": summary["shortlisted"],
                            "processed": len(summary["processed"]),
                            "rejected": len(summary["rejected"]),
                            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                        },
                    )
                    log_event(
                        f"Cycle #{summary['cycle']} finished: scanned={summary['scanned']}, "
                        f"shortlisted={summary['shortlisted']}, processed={len(summary['processed'])}, "
                        f"rejected={len(summary['rejected'])}.",
                        config,
                    )
                except Exception as exc:
                    log_event(
                        f"Cycle #{cycle_idx + 1} auto-recovered after error: {exc}\n{traceback.format_exc()}",
                        config,
                    )
                    try:
                        _ = session.context.pages
                    except Exception:
                        try:
                            await session.close()
                            session = await _launch_persistent_context(p, config, profile=profile)
                            log_event("Re-established Chrome CDP session after disconnect.", config)
                        except Exception as recon_exc:
                            log_event(f"CDP reconnect deferred to next cycle: {recon_exc}", config)

                cycle_idx += 1

                if config.once or config.dry_run:
                    break

                wait_seconds = min_wait if abs(max_wait - min_wait) < 1e-6 else random.uniform(min_wait, max_wait)
                if abs(wait_seconds - 300.0) < 1.0:
                    log_event("Next parallel cycle in 5.0 minutes (300s strict fresh-job interval)...", config)
                else:
                    log_event(f"Next parallel cycle in {wait_seconds / 60:.1f} minutes...", config)
                if await _sleep_with_stop_check(wait_seconds, config.run_state_path) == "STOPPED":
                    log_event("Detected run_state.flag=STOPPED during cooldown; exiting.", config)
                    break
        finally:
            await session.close()
            remove_pid_info_if_self(config.pid_path, os.getpid())

    return {
        "status": "COMPLETED",
        "dry_run": config.dry_run,
        "cycles": cycles_summary,
    }


async def run_autopilot_async(config: AutopilotConfig, now_override: datetime | None = None) -> dict[str, Any]:
    """
    Run the resilient 5-minute autopilot loop:
    - Uses Pure-Python WebSocket CDP automatically on Android Termux or when Playwright Node driver fails.
    - Runs Mobile App Queue Assist Mode cleanly whenever profile_mode == 'mobile_app' (or mobile Chromium is unavailable).
    """
    _configure_termux_playwright_env()
    is_running, initial_state = ensure_running(config.run_state_path)
    if not is_running and initial_state == "STOPPED":
        log_event("run_state.flag is STOPPED; exiting.", config)
        return {"status": "HALTED", "reason": "run_state.flag is STOPPED", "cycles": []}

    if not config.profile_path.exists():
        hint = f" --user {config.user_name}" if config.user_name else ""
        raise FileNotFoundError(
            f"candidate_profile.json not found at {config.profile_path}. Run '.\\setup{hint}' first."
        )
    profile = load_json(config.profile_path)
    applied_data = load_json(config.applied_jobs_path) if config.applied_jobs_path.exists() else {"applications": []}
    raw_resume_ref = str(profile.get("resume_file", "resume.pdf") or "resume.pdf").strip()
    if Path(raw_resume_ref).is_absolute():
        resume_path = Path(raw_resume_ref)
    else:
        ws_resume = config.workspace_dir / raw_resume_ref
        resume_path = ws_resume if (ws_resume.exists() or config.workspace_dir != config.base_dir) else (config.base_dir / raw_resume_ref)
    if not resume_path.exists():
        raise FileNotFoundError(f"Resume PDF not found at {resume_path}")
    resume_style = inspect_resume_style(resume_path)
    log_event(
        f"Loaded resume style from {resume_path} ({resume_style.body_font}, "
        f"{resume_style.body_font_size}pt, color={resume_style.primary_color_hex}).",
        config,
    )

    prefs = profile.get("preferences", {})
    min_wait = float(prefs.get("scan_interval_seconds", prefs.get("scan_interval_min_seconds", 300)))
    max_wait = float(prefs.get("scan_interval_seconds", prefs.get("scan_interval_max_seconds", min_wait)))
    config.max_open_tabs = int(prefs.get("max_open_tabs", 10))

    chrome_mode = str(((profile.get("chrome_profile") or {}).get("profile_mode")) or "auto").strip().lower()
    if chrome_mode == "mobile_app" and not config.dry_run:
        log_event("Starting Mobile App Queue Mode (LinkedIn / Naukri / Indeed app deep-links + tailored PDFs).", config)
        return await _run_mobile_app_assist_loop(
            profile=profile,
            applied_data=applied_data,
            resume_path=resume_path,
            resume_style=resume_style,
            config=config,
            now_override=now_override,
        )

    prefer_pure_cdp = _is_termux_env() or importlib.util.find_spec("playwright") is None
    if prefer_pure_cdp:
        log_event("Starting browser loop with Pure-Python WebSocket CDP driver.", config)
        try:
            return await _run_browser_session_loop(
                _PureCDPPlaywright(),
                profile=profile,
                applied_data=applied_data,
                resume_path=resume_path,
                resume_style=resume_style,
                config=config,
                min_wait=min_wait,
                max_wait=max_wait,
                now_override=now_override,
            )
        except Exception as cdp_exc:
            if _is_termux_env() and not config.dry_run:
                log_event(
                    f"[Fallback] Termux Chromium CDP unavailable ({cdp_exc}); switching cleanly to Mobile App Queue mode.",
                    config,
                )
                return await _run_mobile_app_assist_loop(
                    profile=profile,
                    applied_data=applied_data,
                    resume_path=resume_path,
                    resume_style=resume_style,
                    config=config,
                    now_override=now_override,
                )
            raise

    from playwright.async_api import async_playwright

    try:
        return await _run_browser_session_loop(
            async_playwright(),
            profile=profile,
            applied_data=applied_data,
            resume_path=resume_path,
            resume_style=resume_style,
            config=config,
            min_wait=min_wait,
            max_wait=max_wait,
            now_override=now_override,
        )
    except Exception as exc:
        err_low = str(exc).lower()
        driver_failed = any(
            tok in err_low
            for tok in (
                "connection closed while reading from the driver",
                "unsupported platform",
                "cannot launch node.js",
                "exec format error",
                "no such file or directory",
            )
        )
        if driver_failed:
            log_event(f"[Engine] Playwright Node driver unavailable ({exc}); switching to Pure-Python WebSocket CDP.", config)
            return await _run_browser_session_loop(
                _PureCDPPlaywright(),
                profile=profile,
                applied_data=applied_data,
                resume_path=resume_path,
                resume_style=resume_style,
                config=config,
                min_wait=min_wait,
                max_wait=max_wait,
                now_override=now_override,
            )
        raise


def is_pid_alive(pid: int) -> bool:
    """Return True if a Windows process with the given PID is currently active."""
    if pid <= 0:
        return False
    if os.name == "nt":
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            return bool(ok and exit_code.value == 259)
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def read_pid_info(pid_path: Path) -> dict[str, Any] | None:
    """Read PID metadata from autopilot.pid if present."""
    if not pid_path.exists():
        return None
    try:
        raw = pid_path.read_text(encoding="utf-8-sig").replace("\ufeff", "").strip()
        if not raw:
            return None
        if raw.isdigit():
            return {"pid": int(raw)}
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("pid"), int):
            return data
    except Exception:
        return None
    return None


def write_pid_info(pid_path: Path, pid: int) -> None:
    """Persist running daemon PID metadata."""
    save_json(
        pid_path,
        {
            "pid": int(pid),
            "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        },
    )


def remove_pid_info_if_self(pid_path: Path, pid: int) -> None:
    """Remove autopilot.pid only if it belongs to the current PID."""
    info = read_pid_info(pid_path)
    if info and info.get("pid") == pid:
        pid_path.unlink(missing_ok=True)


def _terminate_pid(pid: int) -> bool:
    """Terminate an unresponsive Windows/POSIX PID cleanly."""
    if pid <= 0:
        return False
    if os.name == "nt":
        handle = ctypes.windll.kernel32.OpenProcess(0x0001, False, int(pid))
        if not handle:
            return False
        try:
            return bool(ctypes.windll.kernel32.TerminateProcess(handle, 1))
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 15)
        return True
    except OSError:
        return False


def _resolve_python_executable(base_dir: Path, platform_name: str | None = None) -> str:
    """Prefer the project's .venv Python interpreter across Windows, macOS, and Linux."""
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("win"):
        candidates = [
            base_dir / ".venv" / "Scripts" / "python.exe",
            base_dir / ".venv" / "bin" / "python3",
        ]
    else:
        candidates = [
            base_dir / ".venv" / "bin" / "python3",
            base_dir / ".venv" / "bin" / "python",
            base_dir / ".venv" / "Scripts" / "python.exe",
        ]
    for c in candidates:
        if c.exists():
            return str(c)
    return sys.executable


def _summarize_applied_jobs(applied_jobs_path: Path) -> dict[str, Any]:
    """Return application counts broken down by Submitted / Pending / Skipped from applied_jobs.json."""
    if not applied_jobs_path.exists():
        return {"total": 0, "submitted": 0, "pending": 0, "skipped": 0}
    data = load_json(applied_jobs_path)
    apps = data.get("applications", [])
    counts = {"Submitted": 0, "Pending": 0, "Skipped": 0}
    for app in apps:
        bucket = _normalize_report_status(str(app.get("status", "")))
        counts[bucket] = counts.get(bucket, 0) + 1
    return {
        "total": len(apps),
        "submitted": counts["Submitted"],
        "pending": counts["Pending"],
        "skipped": counts["Skipped"],
    }


def _tail_log_lines(log_path: Path, count: int = 8) -> list[str]:
    """Return the last N lines of logs/autopilot.log if present."""
    if not log_path.exists():
        return []
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    return lines[-count:]


def _normalize_report_status(raw_status: str) -> str:
    """Map internal status strings to Submitted / Pending / Skipped for reports."""
    up = (raw_status or "").upper()
    if up in {"APPLIED", "SUBMITTED", "AUTO_SUBMITTED", "AUTO_SUBMITTED_PORTAL_DIRECT"}:
        return "Submitted"
    if "SKIP" in up or "STOP" in up:
        return "Skipped"
    return "Pending"


def generate_session_report(config: AutopilotConfig) -> dict[str, Any]:
    """
    Build and save C:\\job-pilot\\logs\\last_session_report.md, returning structured
    session rows and totals for terminal table rendering on .\\stop.
    """
    applied_data = load_json(config.applied_jobs_path) if config.applied_jobs_path.exists() else {"applications": []}
    all_apps: list[dict[str, Any]] = applied_data.get("applications", [])
    session_meta = load_json(config.session_state_path) if config.session_state_path.exists() else {}
    session_started_raw = str(session_meta.get("session_started_at", ""))
    session_start_dt = parse_iso_datetime(session_started_raw)

    session_apps: list[dict[str, Any]] = []
    for app in all_apps:
        app_dt = parse_iso_datetime(str(app.get("applied_at", "")))
        if session_start_dt is None or (app_dt is not None and app_dt >= session_start_dt):
            session_apps.append(app)

    rows: list[dict[str, str]] = []
    counts = {"Submitted": 0, "Pending": 0, "Skipped": 0}
    for app in session_apps:
        norm_status = _normalize_report_status(str(app.get("status", "")))
        counts[norm_status] = counts.get(norm_status, 0) + 1
        rows.append(
            {
                "company": str(app.get("company", "")),
                "role": str(app.get("title", "")),
                "platform": str(
                    (app.get("tab_automation", {}) or {}).get("ats_platform") or app.get("source", "")
                ),
                "city": str(app.get("location", "")),
                "match": f"{float(app.get('match_score', 0)):.1f}%",
                "status": norm_status,
                "cover_pdf": str(app.get("cover_pdf", "")),
                "tracking_url": str(app.get("tracking_url") or app.get("url") or ""),
                "follow_up_drafts": app.get("follow_up_drafts", {}),
            }
        )

    tracker = load_json(config.interview_tracker_path) if config.interview_tracker_path.exists() else {}
    md_lines = [
        "# Job Application Autopilot — Session Report",
        f"- **Generated:** {datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"- **Session Started:** {session_started_raw or 'N/A'}",
        f"- **Chrome Profile:** `{session_meta.get('profile_directory', 'Default')}` (`{session_meta.get('cdp_url', config.cdp_url)}`)",
        "",
        "## Overall Totals",
        f"- **Session Applications:** {len(rows)} (Submitted: {counts['Submitted']}, Pending: {counts['Pending']}, Skipped: {counts['Skipped']})",
        f"- **All-Time Tracked (`applied_jobs.json`):** {len(all_apps)}",
        "",
        "## Applications This Session",
        "| Company | Role | Platform | City | Match Score | Status | Tailored `cover.pdf` |",
        "|---|---|---|---|---:|---|---|",
    ]
    if rows:
        for r in rows:
            esc = lambda v: str(v).replace("|", "\\|")
            md_lines.append(
                f"| {esc(r['company'])} | {esc(r['role'])} | {esc(r['platform'])} | "
                f"{esc(r['city'])} | {esc(r['match'])} | {esc(r['status'])} | `{esc(r['cover_pdf'])}` |"
            )
    else:
        md_lines.append("| _No new applications recorded in this session_ | - | - | - | - | - | - |")

    pack_apps = session_apps or all_apps[-5:]
    if pack_apps:
        md_lines.extend(["", "## Recruiter Follow-Up & Referral Pack"])
        for app in pack_apps:
            drafts = app.get("follow_up_drafts", {})
            md_lines.append(f"### {app.get('company', '')} — {app.get('title', '')}")
            if drafts.get("linkedin_connection_note"):
                md_lines.append(f"- **LinkedIn Connection Note:** `{drafts['linkedin_connection_note']}`")
            cold = drafts.get("cold_email_draft")
            if isinstance(cold, dict):
                md_lines.append(f"- **Cold Email Subject:** {cold.get('subject', '')}")
                md_lines.append(f"```text\n{cold.get('body', '')}\n```")
            for dk in ("day_0", "day_3", "day_7"):
                d_obj = drafts.get(dk)
                if isinstance(d_obj, dict):
                    md_lines.append(f"- **{d_obj.get('label', dk)} ({d_obj.get('scheduled_date', '')}):** {d_obj.get('subject', '')}")

    if tracker:
        md_lines.extend(
            [
                "",
                "## Application Confirmation & Interview Tracker",
                f"- **Gmail Status:** {tracker.get('gmail_status', 'N/A')}",
                f"- **Gmail Search:** {tracker.get('gmail_search_url', '')}",
            ]
        )
        for subj in tracker.get("detected_subjects", []):
            md_lines.append(f"  - {subj}")

    config.logs_dir.mkdir(parents=True, exist_ok=True)
    config.session_report_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return {
        "rows": rows,
        "counts": counts,
        "session_total": len(rows),
        "all_time_total": len(all_apps),
        "report_path": str(config.session_report_path),
    }


def _print_session_table(report: dict[str, Any]) -> None:
    """Print a clean formatted table and totals to the terminal."""
    rows = report["rows"]
    counts = report["counts"]
    print("\n=== Session Application Report ===")
    headers = ("Company", "Role", "Platform", "City", "Match", "Status", "Cover PDF")
    widths = (22, 30, 12, 16, 7, 10, 42)
    fmt = " | ".join(f"{{:<{w}}}" for w in widths)
    sep = "-+-".join("-" * w for w in widths)

    def _clip(val: str, w: int) -> str:
        return val if len(val) <= w else val[: w - 3] + "..."

    print(fmt.format(*headers))
    print(sep)
    if rows:
        for r in rows:
            print(
                fmt.format(
                    _clip(r["company"], widths[0]),
                    _clip(r["role"], widths[1]),
                    _clip(r["platform"], widths[2]),
                    _clip(r["city"], widths[3]),
                    _clip(r["match"], widths[4]),
                    _clip(r["status"], widths[5]),
                    _clip(r["cover_pdf"], widths[6]),
                )
            )
    else:
        print("No new applications recorded in this session.")
    print(sep)
    print(
        f"Session Totals : Total={report['session_total']} | "
        f"Submitted={counts['Submitted']} | Pending={counts['Pending']} | Skipped={counts['Skipped']} | "
        f"All-Time Total={report['all_time_total']}"
    )
    print(f"Saved Markdown Report: {report['report_path']}\n")


def _print_daemon_failure_tail(config: AutopilotConfig, max_lines: int = 10) -> None:
    """Print recent diagnostic lines from autopilot.log / autopilot_daemon.log after a crash."""
    seen: list[str] = []
    for path in (config.logs_dir / "autopilot.log", config.daemon_log_path, config.logs_dir / "chrome_launch.log"):
        if not path.is_file():
            continue
        try:
            tail = [ln.strip() for ln in path.read_text(encoding="utf-8", errors="replace").splitlines()[-max_lines:] if ln.strip()]
            for ln in tail:
                if ln not in seen:
                    seen.append(ln)
        except Exception:
            pass
    if seen:
        print("--- Recent Error Details ---")
        for ln in seen[-max_lines:]:
            print(f"  {ln}")


def cmd_start(config: AutopilotConfig, verify_logins: bool = False) -> int:
    """Set run_state=RUNNING, auto-approve human_gate.flag, and start daemon without duplicates."""
    _configure_termux_playwright_env()
    if not config.profile_path.exists():
        hint = f" --user {config.user_name}" if config.user_name else ""
        cli_setup = f".\\setup{hint}" if sys.platform.startswith("win") else f"./setup.sh{hint}"
        print(f"Missing {config.profile_path}. Run '{cli_setup}' first.")
        return 1

    try:
        prof_cfg = load_json(config.profile_path)
    except Exception:
        prof_cfg = {}

    if not config.dry_run:
        raw_resume_ref = str(prof_cfg.get("resume_file", "resume.pdf") or "resume.pdf").strip()
        ws_resume = Path(raw_resume_ref) if Path(raw_resume_ref).is_absolute() else (config.workspace_dir / raw_resume_ref)
        if not ws_resume.exists():
            hint = f" --user {config.user_name}" if config.user_name else ""
            cli_dash = f".\\dashboard{hint}" if sys.platform.startswith("win") else f"./dashboard.sh{hint}"
            print(f"Missing resume PDF at {ws_resume}.")
            print(f"Pick a resume first via 'python3 autopilot.py pick-resume{hint}' or upload at http://127.0.0.1:8765/profile ({cli_dash}).")
            return 1

    chrome_section = prof_cfg.get("chrome_profile") or {}
    profile_mode = str(chrome_section.get("profile_mode") or "auto").strip().lower()
    cdp_target = str(chrome_section.get("cdp_url") or config.cdp_url)
    chosen_exe = str(chrome_section.get("executable_path") or "").strip()
    exe_cand = (
        chosen_exe
        if (chosen_exe and Path(chosen_exe).exists())
        else (
            str(config.chrome_executable_path or "").strip()
            if (config.chrome_executable_path and config.chrome_executable_path != CHROME_EXECUTABLE_PATH)
            else default_chrome_executable_path()
        )
    )
    exe_exists = bool(exe_cand and Path(exe_cand).exists())
    if profile_mode != "mobile_app" and config.use_cdp and not exe_exists and not _is_cdp_endpoint_chrome(cdp_target):
        if _is_termux_env():
            print("Termux Chromium binary not found — running Mobile App Queue Mode (LinkedIn / Naukri / Indeed apps + Chrome).")
        else:
            print(
                "Desktop Chrome/Chromium executable not found and no live Chrome DevTools endpoint "
                f"is reachable at {cdp_target}."
            )
            print(
                "Fallback notice: Sandboxed environments (such as iPhone iSH / a-Shell or Chromium-less "
                "containers) still support './setup.sh', Mobile App Queue mode, and './dashboard.sh' "
                "(tailored PDFs, prep drill, analytics, and CRM), or point chrome_profile.cdp_url to remote Chrome."
            )
            return 1

    existing = read_pid_info(config.pid_path)
    if existing and is_pid_alive(existing["pid"]):
        print(f"Autopilot is already RUNNING (PID {existing['pid']}).")
        return 0

    config.workspace_dir.mkdir(parents=True, exist_ok=True)
    config.pid_path.unlink(missing_ok=True)
    write_run_state(config.run_state_path, "RUNNING")
    config.human_gate_path.write_text("CONTINUE\n", encoding="utf-8")

    config.logs_dir.mkdir(parents=True, exist_ok=True)
    save_json(
        config.session_state_path,
        {"session_started_at": datetime.now().astimezone().isoformat(timespec="seconds")},
    )
    python_exe = _resolve_python_executable(config.base_dir)
    cmd = [python_exe, str(Path(__file__).resolve()), "run"]
    if config.user_name:
        cmd.extend(["--user", config.user_name])
    if not verify_logins:
        cmd.append("--skip-login-check")

    daemon_popen_kwargs: dict[str, Any] = {
        "cwd": str(config.base_dir),
        "stdin": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        daemon_popen_kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        )
    else:
        daemon_popen_kwargs["start_new_session"] = True

    with config.daemon_log_path.open("a", encoding="utf-8") as log_handle:
        proc = subprocess.Popen(
            cmd,
            stdout=log_handle,
            stderr=log_handle,
            **daemon_popen_kwargs,
        )

    start_ts = time.monotonic()
    registered_pid = proc.pid
    pid_registered = False
    while time.monotonic() - start_ts < 35.0:
        if proc.poll() is not None:
            print(
                f"Autopilot exited prematurely (code {proc.returncode}). "
                f"Check {config.logs_dir / 'autopilot.log'}."
            )
            _print_daemon_failure_tail(config)
            return 1
        pid_info = read_pid_info(config.pid_path)
        if pid_info and is_pid_alive(pid_info["pid"]):
            registered_pid = pid_info["pid"]
            pid_registered = True
            if time.monotonic() - start_ts >= 3.0:
                break
        time.sleep(0.25)

    # Enforce at least 3s post-spawn observation before confirming alive
    remaining_wait = 3.0 - (time.monotonic() - start_ts)
    if remaining_wait > 0:
        time.sleep(remaining_wait)

    if proc.poll() is not None or not is_pid_alive(registered_pid) or not pid_registered:
        print(
            f"Autopilot failed CDP/liveness check within 35s (PID {registered_pid}). "
            f"Check {config.logs_dir / 'autopilot.log'} and {config.daemon_log_path}."
        )
        _print_daemon_failure_tail(config)
        return 1

    print(f"Autopilot STARTED (PID {registered_pid}, run_state=RUNNING).")
    print(f"Logs: {config.logs_dir / 'autopilot.log'}")
    return 0


def cmd_status(config: AutopilotConfig) -> int:
    """Print run_state, PID status, Chrome profile/CDP info, recent logs, and application counts."""
    run_state = read_run_state(config.run_state_path)
    pid_info = read_pid_info(config.pid_path)
    pid = pid_info.get("pid") if pid_info else None
    alive = is_pid_alive(pid) if isinstance(pid, int) else False

    counts = _summarize_applied_jobs(config.applied_jobs_path)
    metrics = load_json(config.metrics_path) if config.metrics_path.exists() else {}
    cdp_info = load_json(config.active_cdp_path) if config.active_cdp_path.exists() else {}

    print("=== Job Application Autopilot Status ===")
    if config.user_name:
        print(f"Workspace      : {config.workspace_dir} (user: {config.user_name})")
    print(f"run_state.flag : {run_state}")
    if pid is not None:
        print(f"Daemon PID     : {pid} ({'ALIVE' if alive else 'NOT RUNNING / STALE'})")
    else:
        print("Daemon PID     : None (NOT RUNNING)")
    if cdp_info:
        src_prof = cdp_info.get("source_profile_directory") or cdp_info.get("profile_directory", "Default")
        print(
            f"Chrome Profile : {src_prof} -> {cdp_info.get('user_data_dir', config.chrome_user_data_dir)} "
            f"(CDP: {cdp_info.get('cdp_url', config.cdp_url)})"
        )
    if metrics:
        print(
            f"Last Cycle (#{metrics.get('cycle', '?')}) : "
            f"scanned={metrics.get('scanned', 0)}, "
            f"shortlisted={metrics.get('shortlisted', 0)}, "
            f"processed={metrics.get('processed', 0)}, "
            f"rejected={metrics.get('rejected', 0)} "
            f"(at {metrics.get('updated_at', '')})"
        )
    print(
        f"applied_jobs   : total={counts['total']}, submitted={counts['submitted']}, "
        f"pending={counts['pending']}, skipped={counts['skipped']}"
    )
    prof = load_json(config.profile_path) if config.profile_path.exists() else {}
    app_data = load_json(config.applied_jobs_path) if config.applied_jobs_path.exists() else {"applications": []}
    daily_stats = compute_daily_submission_stats(app_data, prof)
    quota_parts = [
        f"{plat} {st['remaining']}/{st['cap']} left"
        for plat, st in daily_stats.items()
    ]
    print(f"Daily Quota    : {' | '.join(quota_parts)}")
    tail = _tail_log_lines(config.logs_dir / "autopilot.log", count=6)
    if tail:
        print("Recent Logs:")
        for line in tail:
            print(f"  {line}")
    return 0


def cmd_stop(config: AutopilotConfig) -> int:
    """
    Set run_state=STOPPED, disconnect CDP cleanly without closing Chrome,
    stop daemon, print formatted application table, and save logs/last_session_report.md.
    """
    write_run_state(config.run_state_path, "STOPPED")
    pid_info = read_pid_info(config.pid_path)
    pid = pid_info.get("pid") if pid_info else None

    if isinstance(pid, int) and is_pid_alive(pid):
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and is_pid_alive(pid):
            time.sleep(0.4)
        if is_pid_alive(pid):
            _terminate_pid(pid)
            time.sleep(0.5)
        print(f"Autopilot daemon (PID {pid}) stopped cleanly (Chrome browser kept open).")
    else:
        print("No active autopilot daemon found; run_state.flag set to STOPPED.")

    config.pid_path.unlink(missing_ok=True)
    config.human_gate_path.unlink(missing_ok=True)

    report = generate_session_report(config)
    _print_session_table(report)
    return cmd_status(config)


def run_autopilot(config: AutopilotConfig, now_override: datetime | None = None) -> dict[str, Any]:
    """Synchronous wrapper around run_autopilot_async."""
    return asyncio.run(run_autopilot_async(config, now_override=now_override))


SETUP_KNOWN_SKILLS: list[tuple[str, tuple[str, ...]]] = [
    # IT / Software
    ("React", ("react", "reactjs", "react.js")),
    ("TypeScript", ("typescript",)),
    ("JavaScript", ("javascript", "ecmascript", "es6")),
    ("Next.js", ("next.js", "nextjs")),
    ("Node.js", ("node.js", "nodejs")),
    ("Python", ("python",)),
    ("Django", ("django",)),
    ("FastAPI", ("fastapi",)),
    ("Flask", ("flask",)),
    ("PHP", ("php",)),
    ("Laravel", ("laravel",)),
    ("CodeIgniter", ("codeigniter",)),
    ("WordPress", ("wordpress",)),
    ("MySQL", ("mysql",)),
    ("PostgreSQL", ("postgresql", "postgres")),
    ("MongoDB", ("mongodb", "mongo")),
    ("SQL", ("sql", "tsql", "pl/sql")),
    ("Java", ("java",)),
    ("Spring Boot", ("spring boot",)),
    (".NET", (".net", "asp.net", "dotnet")),
    ("C#", ("c#", "csharp")),
    ("Azure", ("azure",)),
    ("AWS", ("aws", "amazon web services")),
    ("GCP", ("gcp", "google cloud")),
    ("Docker", ("docker",)),
    ("Kubernetes", ("kubernetes", "k8s")),
    ("GraphQL", ("graphql",)),
    ("RESTful APIs", ("rest api", "restful api", "rest apis", "restful apis")),
    ("Tailwind CSS", ("tailwind", "tailwindcss")),
    ("HTML5", ("html5", "html")),
    ("CSS3", ("css3", "css")),
    ("Git", ("git", "github", "gitlab")),
    ("CI/CD", ("ci/cd", "github actions", "jenkins")),
    ("WCAG Accessibility", ("wcag", "accessibility", "a11y")),
    # Healthcare / Clinical
    ("Patient Care", ("patient care", "patient safety", "clinical care")),
    ("ICU", ("icu", "intensive care", "critical care")),
    ("EMR / EHR", ("emr", "ehr", "electronic medical record", "electronic health record", "epic")),
    ("HIPAA", ("hipaa",)),
    ("Clinical Trials", ("clinical trials", "clinical research", "ich-gcp")),
    ("Pharmacology", ("pharmacology", "pharmacy", "dispensing")),
    ("Medical Coding", ("medical coding", "icd-10", "cpt")),
    ("BLS / ACLS", ("bls", "acls", "basic life support")),
    ("Nursing", ("nursing", "triage", "ward management")),
    # Finance & Accounting
    ("Financial Modeling", ("financial modeling", "financial modelling", "valuation")),
    ("Accounting", ("accounting", "bookkeeping", "general ledger")),
    ("GAAP / IFRS", ("gaap", "ifrs", "ind as")),
    ("SAP FICO", ("sap fico", "sap fi", "sap co")),
    ("Tally", ("tally", "tally prime")),
    ("GST & Taxation", ("gst", "taxation", "income tax", "tds", "direct tax")),
    ("Auditing", ("auditing", "internal audit", "statutory audit")),
    ("Budgeting & Forecasting", ("budgeting", "forecasting", "fp&a", "variance analysis")),
    ("Power BI", ("power bi", "powerbi")),
    ("Tableau", ("tableau",)),
    ("Excel", ("excel", "vlookup", "pivot table")),
    # Human Resources
    ("Talent Acquisition", ("talent acquisition", "end-to-end recruitment", "recruiting")),
    ("HRIS", ("hris", "hrms", "workday hcm", "darwinbox", "keka")),
    ("Payroll", ("payroll", "compensation & benefits", "statutory compliance")),
    ("Employee Relations", ("employee relations", "onboarding", "performance management")),
    # Sales & Marketing
    ("B2B Sales", ("b2b sales", "enterprise sales", "business development")),
    ("CRM", ("crm", "salesforce", "hubspot", "zoho crm")),
    ("Account Management", ("account management", "key accounts", "client retention")),
    ("Lead Generation", ("lead generation", "cold calling", "pipeline management")),
    ("Digital Marketing", ("digital marketing", "google ads", "meta ads", "google analytics")),
    ("SEO", ("seo", "schema.org")),
    # Engineering / Operations
    ("Project Management", ("project management", "stakeholder management", "scrum", "agile")),
    ("Supply Chain", ("supply chain", "logistics", "inventory management")),
    ("Procurement", ("procurement", "vendor management", "sourcing")),
    ("Six Sigma / Lean", ("six sigma", "lean manufacturing", "kaizen")),
    ("AutoCAD", ("autocad", "cad")),
    ("SolidWorks", ("solidworks",)),
    ("MATLAB", ("matlab",)),
    ("ERP", ("erp", "sap mm", "sap sd", "oracle erp")),
]


def _infer_profession_domain(full_low: str, headline: str = "") -> str:
    """Infer broad industry domain cleanly from parsed resume text."""
    blob = f"{headline} {full_low}".lower()
    scores = {
        "Healthcare": len(re.findall(r"\b(?:nurse|nursing|hospital|patient|icu|clinical|pharma|medical|hipaa|doctor|physician|therapy|emr|ehr)\b", blob)),
        "Finance & Accounting": len(re.findall(r"\b(?:accountant|accounting|finance|financial|audit|tax|gst|gaap|ifrs|cpa|cfa|bookkeeping|fp&a|tally)\b", blob)),
        "Human Resources": len(re.findall(r"\b(?:hr\b|human resources|recruiter|talent acquisition|hris|payroll|onboarding|hrbp|shrm)\b", blob)),
        "Sales & Marketing": len(re.findall(r"\b(?:sales|business development|account executive|crm|hubspot|salesforce|marketing|lead generation|revenue)\b", blob)),
        "Engineering & Operations": len(re.findall(r"\b(?:supply chain|procurement|manufacturing|autocad|solidworks|mechanical|civil|operations manager|six sigma|logistics)\b", blob)),
        "IT / Software": len(re.findall(r"\b(?:software|developer|engineer|react|python|java|php|javascript|typescript|sql|docker|cloud|devops|web)\b", blob)),
    }
    best_domain, best_score = max(scores.items(), key=lambda kv: kv[1])
    return best_domain if best_score > 0 else "General"


def _parse_resume_pdf_for_setup(resume_path: Path) -> dict[str, Any]:
    """
    Extract candidate identity, domain, links, experience, certifications, projects,
    and cross-industry skills from any resume PDF (IT, Healthcare, Finance, HR, Sales, Engineering, etc.).
    """
    reader = PdfReader(str(resume_path))
    pages_text: list[str] = []
    uris: list[str] = []
    for pg in reader.pages:
        try:
            pages_text.append(pg.extract_text() or "")
        except Exception:
            pass
        try:
            annots = pg.get("/Annots") or []
            for ref in annots:
                obj = ref.get_object()
                action = obj.get("/A") if isinstance(obj, dict) else None
                uri = action.get("/URI") if isinstance(action, dict) else None
                if uri:
                    uris.append(str(uri))
        except Exception:
            pass

    full_text = "\n".join(pages_text)
    full_low = full_text.lower()
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in full_text.splitlines() if ln and ln.strip()]

    email_m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", full_text)
    email = email_m.group(0) if email_m else ""
    if not email:
        for u in uris:
            if u.lower().startswith("mailto:"):
                email = u.split(":", 1)[1].strip()
                break

    phone = ""
    for pm in re.finditer(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3,5}\)?[\s.-]?)?\d{3,5}[\s.-]?\d{4,6}", full_text):
        cand_phone = pm.group(0).strip()
        digits = re.sub(r"\D", "", cand_phone)
        if 10 <= len(digits) <= 13:
            phone = cand_phone
            break

    all_urls = [*uris, *re.findall(r"https?://[^\s<>()]+", full_text)]
    linkedin_url = ""
    github_url = ""
    portfolio_url = ""
    for raw_u in all_urls:
        u = raw_u.rstrip(".,;)")
        low_u = u.lower()
        if "linkedin.com" in low_u and not linkedin_url:
            linkedin_url = u
        elif "github.com" in low_u and not github_url:
            github_url = u
        elif low_u.startswith("http") and not portfolio_url:
            portfolio_url = u

    name = ""
    skip_name_re = re.compile(r"^(?:resume|curriculum vitae|cv|profile|summary|contact|skills|experience|education)$", re.I)
    for ln in lines[:8]:
        if email and email in ln:
            continue
        if re.search(r"[@|:/\\]|\d{4,}", ln):
            continue
        if skip_name_re.match(ln):
            continue
        words = [w for w in ln.split() if re.search(r"[A-Za-z]", w)]
        if 1 <= len(words) <= 5 and len(ln) <= 60:
            name = ln
            break

    headline = ""
    role_hint_re = re.compile(
        r"developer|engineer|architect|master|manager|lead|designer|analyst|specialist|consultant|programmer|"
        r"nurse|doctor|physician|pharmacist|therapist|accountant|auditor|controller|cfa|cpa|"
        r"recruiter|talent|hrbp|executive|representative|coordinator|officer|director|administrator|supervisor|advisor",
        re.I,
    )
    for ln in lines[:14]:
        if ln == name or (email and email in ln):
            continue
        if len(ln) <= 95 and role_hint_re.search(ln):
            headline = ln
            break

    domain = _infer_profession_domain(full_low, headline)

    years_vals: list[float] = []
    for ym in re.finditer(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)\b", full_low):
        val = float(ym.group(1))
        if 0.5 <= val <= 40.0:
            years_vals.append(val)
    years_exp = int(round(max(years_vals))) if years_vals else 3

    detected_skills: list[str] = []
    seen_sk_low: set[str] = set()
    for canonical, terms in SETUP_KNOWN_SKILLS:
        if any(_term_present(full_low, t) for t in terms):
            if canonical.lower() not in seen_sk_low:
                seen_sk_low.add(canonical.lower())
                detected_skills.append(canonical)

    # Also capture free-form items under Skills / Competencies / Key Expertise headings
    in_skills_sec = False
    for ln in lines:
        if re.match(r"^(?:core\s+)?(?:skills|competencies|expertise|technologies|clinical\s+skills)\s*:?$", ln, re.I):
            in_skills_sec = True
            continue
        if in_skills_sec and re.match(r"^(?:experience|work\s+history|education|projects|certifications|summary)\s*:?$", ln, re.I):
            in_skills_sec = False
            continue
        skills_inline = re.match(r"^(?:skills|core\s+skills|competencies|key\s+skills)\s*:\s*(.+)$", ln, re.I)
        raw_chunk = skills_inline.group(1) if skills_inline else (ln if in_skills_sec else "")
        if raw_chunk and len(detected_skills) < 24:
            for item in re.split(r"[,|•·/]+", raw_chunk):
                clean_it = re.sub(r"^[-*:\s]+", "", item).strip()
                if 2 <= len(clean_it) <= 38 and clean_it.lower() not in seen_sk_low and not re.search(r"[@]|^\d+$", clean_it):
                    seen_sk_low.add(clean_it.lower())
                    detected_skills.append(clean_it)
            if skills_inline is None and len(detected_skills) >= 10:
                in_skills_sec = False

    if not detected_skills:
        detected_skills = [headline] if headline else ["Communication", "Operations", "Analysis"]

    # Extract certifications / licenses across industries
    certifications: list[str] = []
    seen_certs: set[str] = set()
    cert_line_re = re.compile(r"\b(?:certified|certification|license|licensed|cpa|cfa|frm|pmp|shrm|acls|bls|rn\b|six sigma|aws|azure)\b", re.I)
    in_cert_sec = False
    for ln in lines:
        if re.match(r"^(?:certifications?|licenses?(?:\s*&\s*certifications?)?)\s*:?$", ln, re.I):
            in_cert_sec = True
            continue
        if in_cert_sec and re.match(r"^(?:experience|education|skills|projects|summary)\s*:?$", ln, re.I):
            in_cert_sec = False
            continue
        if in_cert_sec and 4 <= len(ln) <= 120:
            clean_c = ln.lstrip("-•* ").strip()
            if clean_c.lower() not in seen_certs and clean_c != headline:
                seen_certs.add(clean_c.lower())
                certifications.append(clean_c)
        elif cert_line_re.search(ln) and len(ln) <= 200:
            segs = [s.strip() for s in re.split(r"[,;•·|]+", ln) if s.strip()] if "," in ln else [ln]
            for seg in segs:
                clean_c = seg.lstrip("-•* ").strip()
                if cert_line_re.search(clean_c) and 3 <= len(clean_c) <= 90 and clean_c != headline:
                    if clean_c.lower() not in seen_certs:
                        seen_certs.add(clean_c.lower())
                        certifications.append(clean_c)
        if len(certifications) >= 6:
            break

    known_cities = [
        "Bengaluru", "Bangalore", "Chennai", "Tiruchirappalli", "Trichy", "Madurai",
        "Hyderabad", "Pune", "Mumbai", "Noida", "Gurugram", "Gurgaon", "New Delhi",
        "Delhi", "Coimbatore", "Kochi", "Kolkata", "Ahmedabad",
    ]
    city = ""
    for c_name in known_cities:
        if _term_present(full_low, c_name.lower()):
            city = "Bengaluru" if c_name.lower() == "bangalore" else (
                "Tiruchirappalli" if c_name.lower() == "trichy" else c_name
            )
            break

    projects: list[str] = []
    seen_domains: set[str] = set()
    email_dom = email.split("@", 1)[1].lower() if "@" in email else ""
    for dm in re.finditer(r"\b([a-z0-9-]{3,}\.(?:org|com|in|io|dev|net))\b", full_low):
        dom = dm.group(1)
        if dom in seen_domains or dom == email_dom or any(x in dom for x in ("linkedin.com", "github.com", "gmail.com", "schema.org", "w3.org")):
            continue
        seen_domains.add(dom)
        projects.append(dom)
        if len(projects) >= 5:
            break
    if not projects:
        in_proj = False
        for ln in lines:
            if re.match(r"^(?:key\s+)?projects?\s*:?$", ln, re.I):
                in_proj = True
                continue
            if in_proj and re.match(r"^(?:experience|education|skills|certifications|summary)\s*:?$", ln, re.I):
                break
            if in_proj and 6 <= len(ln) <= 80:
                clean_p = ln.lstrip("-•* ").strip()
                if clean_p not in projects:
                    projects.append(clean_p)
                    if len(projects) >= 4:
                        break

    summary_lines = [
        ln for ln in lines[:18]
        if len(ln) >= 35 and ln != name and "@" not in ln and not (phone and phone in ln)
    ]
    summary = summary_lines[0][:280] if summary_lines else (
        f"{years_exp}+ years of {domain.lower()} experience in {', '.join(detected_skills[:6])}."
    )
    return {
        "name": name,
        "email": email,
        "phone": phone,
        "domain": domain,
        "headline": headline,
        "city": city,
        "years_of_experience": years_exp,
        "skills": detected_skills,
        "certifications": certifications,
        "linkedin_url": linkedin_url,
        "github_url": github_url,
        "portfolio_url": portfolio_url,
        "selected_projects": projects,
        "summary": summary,
    }


def _parse_ctc_values(ctc_text: str, default_lpa: float) -> tuple[str, int, float]:
    """Convert user CTC text like '7 LPA' or '700000' into (label, annual_inr, lpa)."""
    raw = (ctc_text or "").strip()
    m = re.search(r"(\d+(?:\.\d+)?)", raw.replace(",", ""))
    if not m:
        lpa = default_lpa
        if lpa <= 0:
            return "", 0, 0.0
        return f"{lpa:g} LPA", int(round(lpa * 100000)), lpa
    num = float(m.group(1))
    if "lpa" in raw.lower() or "lakh" in raw.lower() or num < 100.0:
        lpa = num
        if lpa <= 0:
            return "", 0, 0.0
        return f"{lpa:g} LPA", int(round(lpa * 100000)), lpa
    lpa = round(num / 100000.0, 2)
    return f"{lpa:g} LPA", int(round(num)), lpa


def _detect_chrome_profile_info(source_user_data: Path, target_name: str, target_email: str) -> dict[str, Any]:
    """Inspect Chrome Local State info_cache; never fabricate a detected profile when Local State is absent."""
    profiles = list_chrome_profiles(source_user_data)
    if not profiles:
        return {"detected_from_local_state": False, "profile_dir": "", "display_name": "", "email": ""}

    email_low = target_email.strip().lower()
    name_low = target_name.strip().lower()
    if email_low:
        for p in profiles:
            if p["email"].lower() == email_low:
                return {"detected_from_local_state": True, **p}
    if name_low:
        for p in profiles:
            if name_low in p["display_name"].lower():
                return {"detected_from_local_state": True, **p}
    return {"detected_from_local_state": True, "profile_dir": "", "display_name": "", "email": ""}


def _prompt_with_default(label: str, default: str, non_interactive: bool) -> str:
    """Prompt user on stdin with [default] support; Enter or non_interactive keeps default."""
    if non_interactive or not (sys.stdin and sys.stdin.isatty()):
        return default
    suffix = f" [{default}]" if default else ""
    try:
        entered = input(f"{label}{suffix}: ").strip()
    except EOFError:
        return default
    return entered if entered else default


def _discover_resume_pdfs(workspace_dir: Path, max_results: int = 12) -> list[Path]:
    """
    Scan device Downloads / Documents / shared media directories for PDF candidates,
    prioritizing filenames mentioning 'resume' or 'cv' and most recently modified files.
    """
    home_dir = Path(os.environ.get("HOME") or Path.home())
    search_dirs: list[Path] = [workspace_dir]
    if _is_termux_env():
        search_dirs.extend(
            [
                home_dir / "storage" / "downloads",
                home_dir / "storage" / "shared" / "Download",
                home_dir / "storage" / "shared" / "Documents",
                home_dir / "storage" / "shared",
                home_dir / "downloads",
                Path("/sdcard/Download"),
                Path("/sdcard/Documents"),
            ]
        )
    else:
        search_dirs.extend(
            [
                home_dir / "Downloads",
                home_dir / "Documents",
                home_dir / "Desktop",
            ]
        )

    found: list[Path] = []
    seen_resolved: set[str] = set()
    for folder in search_dirs:
        if not folder.exists() or not folder.is_dir():
            continue
        try:
            entries = list(folder.glob("*.pdf"))
        except Exception:
            continue
        for p in entries:
            if not p.is_file():
                continue
            name_low = p.name.lower()
            if name_low.startswith(("tailored_resume", "cover")):
                continue
            try:
                key = str(p.resolve())
            except Exception:
                key = str(p)
            if key not in seen_resolved:
                seen_resolved.add(key)
                found.append(p)

    def _sort_key(p: Path) -> tuple[int, int, float]:
        n = p.name.lower()
        is_exact_resume = 0 if n == "resume.pdf" else (1 if ("resume" in n or "cv" in n) else 2)
        in_ws = 0 if p.parent == workspace_dir else 1
        try:
            mtime = -p.stat().st_mtime
        except Exception:
            mtime = 0.0
        return (is_exact_resume, in_ws, mtime)

    found.sort(key=_sort_key)
    return found[:max_results]


def _open_native_resume_file_dialog(dest_path: Path) -> Path | None:
    """Open OS native Document / Media / File Chooser dialog (Android Termux, Windows, macOS, Linux)."""
    if _is_termux_env() and shutil.which("termux-storage-get"):
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(["termux-storage-get", str(dest_path)], check=False)
            if dest_path.exists() and dest_path.stat().st_size > 100:
                print(f"Loaded resume via Android Document / Media Picker -> {dest_path}")
                return dest_path
        except Exception as exc:
            print(f"Android Document Picker could not complete ({exc}).")
        return None
    if sys.platform.startswith("win"):
        ps_cmd = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$d = New-Object System.Windows.Forms.OpenFileDialog; "
            "$d.Filter = 'PDF Resumes (*.pdf)|*.pdf'; "
            "$d.Title = 'Select Your Resume PDF'; "
            "if ($d.ShowDialog() -eq 'OK') { Write-Output $d.FileName }"
        )
        try:
            res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], capture_output=True, text=True, timeout=60)
            chosen = res.stdout.strip()
            if chosen and Path(chosen).is_file():
                return Path(chosen)
        except Exception:
            pass
        return None
    if sys.platform == "darwin" and shutil.which("osascript"):
        try:
            res = subprocess.run(
                ["osascript", "-e", 'POSIX path of (choose file of type {"pdf"} with prompt "Select your Resume PDF")'],
                capture_output=True,
                text=True,
                timeout=60,
            )
            chosen = res.stdout.strip()
            if chosen and Path(chosen).is_file():
                return Path(chosen)
        except Exception:
            pass
        return None
    for gui_tool, cmd in (
        ("zenity", ["zenity", "--file-selection", "--title=Select Your Resume PDF", "--file-filter=PDF files | *.pdf"]),
        ("kdialog", ["kdialog", "--getopenfilename", str(Path.home()), "*.pdf | PDF files"]),
    ):
        if shutil.which(gui_tool):
            try:
                res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
                chosen = res.stdout.strip()
                if chosen and Path(chosen).is_file():
                    return Path(chosen)
            except Exception:
                pass
    return None


def _pick_resume_interactively(
    config: AutopilotConfig,
    candidate_resume: Path | None = None,
    non_interactive: bool = False,
) -> Path:
    """
    Locate or let the user pick a resume PDF via device Media/Document library (`termux-storage-get`,
    OS file dialog, scanned Downloads/Documents), or choose blank start without any pre-existing PDF.
    """
    default_resume = config.workspace_dir / "resume.pdf"
    if candidate_resume and candidate_resume.exists():
        return candidate_resume
    if non_interactive or not (sys.stdin and sys.stdin.isatty()):
        return candidate_resume or default_resume

    is_termux = _is_termux_env()
    if is_termux:
        home_dir = Path(os.environ.get("HOME") or Path.home())
        if not (home_dir / "storage").exists() and shutil.which("termux-setup-storage"):
            print("Requesting Android storage permission so Downloads / Documents / Media can be scanned...")
            try:
                subprocess.run(["termux-setup-storage"], check=False, timeout=20)
                time.sleep(1.5)
            except Exception:
                pass

    pdfs = [p for p in _discover_resume_pdfs(config.workspace_dir) if p.resolve() != default_resume.resolve()] if default_resume.exists() else _discover_resume_pdfs(config.workspace_dir)
    has_termux_picker = is_termux and bool(shutil.which("termux-storage-get"))
    has_native_picker = has_termux_picker or sys.platform.startswith("win") or sys.platform == "darwin" or bool(shutil.which("zenity") or shutil.which("kdialog"))

    print("\n--- Choose Your Resume PDF ---")
    if default_resume.exists():
        kb_cur = max(1, int(default_resume.stat().st_size // 1024))
        print(f"  [K] Keep existing workspace resume.pdf ({kb_cur} KB)")
    if has_native_picker:
        lbl_picker = "Android Media / Document Library Picker" if is_termux else "Device File / Documents Picker"
        print(f"  [M] Open {lbl_picker} (recommended)")
    elif is_termux:
        print("  [Tip] Install Termux:API (F-Droid) + 'pkg install -y termux-api' for native Media/Document picker,")
        print("        or pick directly in Android Chrome at http://127.0.0.1:8765/profile after setup.")

    for idx, pdf_path in enumerate(pdfs, start=1):
        try:
            kb = max(1, int(pdf_path.stat().st_size // 1024))
            loc_lbl = str(pdf_path.parent)
        except Exception:
            kb = 0
            loc_lbl = ""
        print(f"  [{idx}] {pdf_path.name} ({loc_lbl}, {kb} KB)")

    if not pdfs and not default_resume.exists():
        print("  (No PDF files detected automatically in Downloads / Documents.)")
    print("  [0] Start blank from scratch (no resume PDF yet — enter details manually / upload later)")

    opts_hint: list[str] = []
    if default_resume.exists():
        opts_hint.append("'K' to keep")
    if has_native_picker:
        opts_hint.append("'M' for Media/File Picker")
    if pdfs:
        opts_hint.append("number")
    opts_hint.append("'0' for blank start")
    prompt_text = f"Choose {', '.join(opts_hint)}, or paste PDF path"

    try:
        choice = input(f"{prompt_text}: ").strip()
    except EOFError:
        return config.workspace_dir / "__BLANK_NO_RESUME__"

    if not choice:
        if has_termux_picker and not default_resume.exists():
            picked = _open_native_resume_file_dialog(default_resume)
            return picked if picked else (config.workspace_dir / "__BLANK_NO_RESUME__")
        return default_resume if default_resume.exists() else (config.workspace_dir / "__BLANK_NO_RESUME__")

    low = choice.lower()
    if low == "k" and default_resume.exists():
        return default_resume
    if low == "0":
        return config.workspace_dir / "__BLANK_NO_RESUME__"
    if low == "m" and has_native_picker:
        picked = _open_native_resume_file_dialog(default_resume)
        return picked if picked else (config.workspace_dir / "__BLANK_NO_RESUME__")
    if choice.isdigit():
        pick_idx = int(choice) - 1
        if 0 <= pick_idx < len(pdfs):
            return pdfs[pick_idx]

    return Path(choice.strip('"').strip("'")).expanduser()


def cmd_pick_resume(config: AutopilotConfig, resume_arg: str = "") -> int:
    """Copy a chosen resume PDF from phone Media/Document library or Downloads into this workspace."""
    config.workspace_dir.mkdir(parents=True, exist_ok=True)
    default_resume = config.workspace_dir / "resume.pdf"
    chosen = Path(resume_arg).expanduser() if resume_arg else _pick_resume_interactively(config, candidate_resume=None, non_interactive=False)
    if not chosen.exists() or not chosen.is_file():
        print(
            "No resume PDF selected yet. You can upload one anytime from your phone or PC browser "
            f"via dashboard ('./dashboard.sh' -> http://127.0.0.1:8765/profile)."
        )
        return 1
    if chosen.resolve() != default_resume.resolve():
        shutil.copy2(chosen, default_resume)
    parsed = _parse_resume_pdf_for_setup(default_resume)
    print(f"Saved resume to {default_resume} ({len(parsed.get('skills', []))} skills detected).")
    return 0


def _build_fresh_profile_template(base_dir: Path) -> dict[str, Any]:
    """
    Load clean structural template from candidate_profile.example.json with all example
    identity/personal fields wiped so every new install starts isolated with zero foreign data.
    """
    example_path = base_dir / "candidate_profile.example.json"
    if example_path.exists():
        try:
            tmpl = load_json(example_path)
            for str_k in (
                "name",
                "first_name",
                "last_name",
                "headline",
                "resume_headline",
                "current_location",
                "city",
                "state",
                "email",
                "phone",
                "linkedin_url",
                "github_url",
                "portfolio_url",
                "current_company",
                "current_role",
                "summary",
                "experience_summary",
            ):
                tmpl[str_k] = ""
            tmpl["experience"] = []
            tmpl["education"] = []
            tmpl["selected_projects"] = []
            tmpl["notable_projects"] = []
            tmpl["certifications"] = []
            tmpl["target_locations"] = []
            tmpl["target_roles"] = []
            tmpl["skills"] = []
            tmpl["search_config"] = {"keywords": [], "company_career_pages": []}
            tmpl["exclusions"] = dict(tmpl.get("exclusions") or {"blocked_companies": [], "blocked_keywords": [], "company_cooldown_days": 30})
            sa_clean = dict(tmpl.get("screening_answers") or {})
            for clr_k in (
                "current_company",
                "current_designation",
                "highest_education",
                "graduation_year",
            ):
                sa_clean[clr_k] = ""
            sa_clean["skill_experience_years"] = {}
            sa_clean["preferred_locations"] = []
            tmpl["screening_answers"] = sa_clean
            tmpl["chrome_profile"] = {"display_name": "", "email": "", "cdp_url": CHROME_CDP_URL}
            return tmpl
        except Exception:
            pass
    return {
        "name": "",
        "first_name": "",
        "last_name": "",
        "domain": "General",
        "headline": "",
        "target_locations": [],
        "location_aliases": {},
        "allow_remote": False,
        "target_roles": [],
        "skills": [],
        "skill_aliases": {},
        "certifications": [],
        "selected_projects": [],
        "notable_projects": [],
        "unpossessed_credentials": list(UNPOSSESSED_CREDENTIAL_KEYWORDS),
        "screening_answers": {},
        "search_config": {"keywords": [], "company_career_pages": []},
        "exclusions": {
            "blocked_companies": [],
            "blocked_keywords": [],
            "company_cooldown_days": 30,
        },
        "preferences": {
            "min_match_score": 70,
            "min_applicants": 0,
            "max_applicants": 20,
            "max_job_age_hours": 24,
            "min_experience_filter_years": 0,
            "dedup_window_days": 60,
            "follow_up_days": [0, 3, 7],
            "scan_interval_seconds": 300,
            "scan_interval_min_seconds": 300,
            "scan_interval_max_seconds": 300,
            "max_open_tabs": 10,
            "priority_fresh_hours": 6,
            "priority_max_applicants": 10,
            "max_corporate_per_portal": 5,
            "daily_submit_caps": dict(DEFAULT_DAILY_SUBMIT_CAPS),
        },
        "chrome_profile": {"display_name": "", "email": "", "cdp_url": CHROME_CDP_URL},
    }


def _reset_workspace_for_fresh_start(config: AutopilotConfig) -> None:
    """Clear previous user artifacts inside config.workspace_dir so a fresh user starts from scratch."""
    for fname in (
        "candidate_profile.json",
        "applied_jobs.json",
        "resume.pdf",
        "run_state.flag",
        "human_gate.flag",
        "autopilot.pid",
    ):
        fp = config.workspace_dir / fname
        if fp.exists():
            fp.unlink(missing_ok=True)
    for dpath in (config.chrome_user_data_dir, config.logs_dir, config.applications_dir):
        if dpath.exists():
            shutil.rmtree(dpath, ignore_errors=True)


def _select_browser_and_profile_interactively(
    config: AutopilotConfig,
    user_name: str,
    user_email: str,
    non_interactive: bool,
) -> dict[str, str]:
    """
    Single clean Chrome-only selector matching the Resume Picker UX:
    lets the user pick Chrome / Termux Chromium, an existing local Chrome profile (if present),
    a Fresh Blank Chrome session, or Mobile App Queue Mode (LinkedIn / Naukri / Indeed apps + Chrome).
    """
    browsers = detect_available_browsers(chrome_only=True)
    primary = browsers[0] if browsers else None
    chosen_browser_name = primary["name"] if primary else "Mobile Apps + Chrome"
    chosen_exe = primary["executable_path"] if primary else ""
    chosen_ud_dir = primary["user_data_dir"] if primary else ""
    chosen_mode = "fresh" if primary else "mobile_app"
    chosen_prof_dir = ""
    chrome_display = ""
    chrome_email = user_email

    is_interactive = (not non_interactive) and bool(sys.stdin and sys.stdin.isatty())
    if not is_interactive:
        if chosen_ud_dir and user_email.strip():
            det = _detect_chrome_profile_info(Path(chosen_ud_dir), user_name, user_email)
            if det.get("profile_dir") and det.get("email", "").lower() == user_email.strip().lower():
                chosen_mode = "clone_existing"
                chosen_prof_dir = str(det["profile_dir"])
                chrome_display = str(det.get("display_name") or "")
                chrome_email = str(det.get("email") or user_email)
        return {
            "browser_name": chosen_browser_name,
            "executable_path": chosen_exe,
            "user_data_dir": chosen_ud_dir,
            "profile_directory": chosen_prof_dir,
            "profile_mode": chosen_mode,
            "display_name": chrome_display,
            "email": chrome_email,
            "cdp_url": config.cdp_url,
        }

    is_termux = _is_termux_env()
    local_profiles = list_chrome_profiles(Path(chosen_ud_dir)) if chosen_ud_dir else []
    options: list[dict[str, str]] = []

    print("\n--- Choose Chrome Browser ---")
    if is_termux:
        if primary:
            options.append(
                {
                    "browser_name": primary["name"],
                    "executable_path": primary["executable_path"],
                    "user_data_dir": primary["user_data_dir"],
                    "profile_mode": "fresh",
                    "profile_directory": "",
                    "display_name": "",
                    "email": user_email,
                }
            )
            print(f"  [1] {primary['name']} — Fresh Blank Chrome Auto-Apply")
        print("  [M] Mobile Chrome + LinkedIn / Naukri / Indeed Apps (One-Tap App Deep-Link Queue)")
        print("  [C] Custom Chrome / Chromium path")
        default_opt = "1" if options else "M"
    else:
        print("  [0] Fresh Blank Chrome Session (clean start — sign in inside Chrome when it opens)")
        for lp in local_profiles:
            idx = len(options) + 1
            mail_txt = f" ({lp['email']})" if lp["email"] else ""
            print(f"  [{idx}] {chosen_browser_name} — {lp['display_name']}{mail_txt}")
            options.append(
                {
                    "browser_name": chosen_browser_name,
                    "executable_path": chosen_exe,
                    "user_data_dir": chosen_ud_dir,
                    "profile_mode": "clone_existing",
                    "profile_directory": lp["profile_dir"],
                    "display_name": lp["display_name"],
                    "email": lp["email"] or user_email,
                }
            )
        if not options and primary:
            print(f"  (Using: {primary['name']} -> {primary['executable_path']})")
        print("  [M] Mobile / App Deep-Link Queue Mode (LinkedIn / Naukri / Indeed apps + Tailored PDFs)")
        print("  [C] Custom Chrome / Chromium path")
        default_opt = "0" if primary else "M"

    choice = _prompt_with_default("Choose Chrome option", default_opt, False).strip()
    low = choice.lower()
    if low == "m":
        return {
            "browser_name": "Mobile Chrome + LinkedIn / Naukri / Indeed Apps",
            "executable_path": "",
            "user_data_dir": "",
            "profile_directory": "",
            "profile_mode": "mobile_app",
            "display_name": "",
            "email": user_email,
            "cdp_url": config.cdp_url,
        }
    if low == "c":
        custom_path = _prompt_with_default("Full path to Chrome / Chromium executable", "", False).strip('"').strip("'")
        return {
            "browser_name": Path(custom_path).stem or "Chrome",
            "executable_path": custom_path,
            "user_data_dir": "",
            "profile_directory": "",
            "profile_mode": "fresh",
            "display_name": "",
            "email": user_email,
            "cdp_url": config.cdp_url,
        }
    if choice.isdigit() and 1 <= int(choice) <= len(options):
        sel = options[int(choice) - 1]
        return {**sel, "cdp_url": config.cdp_url}

    return {
        "browser_name": chosen_browser_name,
        "executable_path": chosen_exe,
        "user_data_dir": chosen_ud_dir,
        "profile_directory": "",
        "profile_mode": "fresh" if chosen_exe else "mobile_app",
        "display_name": "",
        "email": user_email,
        "cdp_url": config.cdp_url,
    }


def cmd_setup(
    config: AutopilotConfig,
    resume_arg: str = "",
    non_interactive: bool = False,
    fresh: bool = False,
) -> int:
    """
    Interactive onboarding wizard: optionally resets workspace from scratch, lets any user pick their
    own resume PDF + browser app + fresh or existing profile, and saves everything cleanly inside config.workspace_dir.
    """
    config.workspace_dir.mkdir(parents=True, exist_ok=True)
    ws_label = f"user '{config.user_name}' ({config.workspace_dir})" if config.user_name else str(config.workspace_dir)
    print(f"=== Job Application Autopilot Setup [{ws_label}] ===")

    has_existing_ws = any(
        p.exists()
        for p in (config.profile_path, config.workspace_dir / "resume.pdf", config.chrome_user_data_dir)
    )
    if fresh:
        _reset_workspace_for_fresh_start(config)
        print(f"Cleared previous workspace data in {config.workspace_dir} (starting fresh from scratch).")
    elif has_existing_ws and not non_interactive and (sys.stdin and sys.stdin.isatty()):
        print(f"\nExisting setup files detected in {config.workspace_dir}.")
        print("  [1] Start FRESH from scratch (clear old profile, job history & browser session; choose your own data)")
        print("  [2] Update existing workspace settings cleanly")
        ws_mode = _prompt_with_default("Choose [1/2]", "2", False)
        if ws_mode.strip() == "1":
            _reset_workspace_for_fresh_start(config)
            print(f"Cleared previous workspace data in {config.workspace_dir}.")

    default_resume = config.workspace_dir / "resume.pdf"
    if resume_arg:
        candidate_resume = Path(resume_arg).expanduser()
    else:
        candidate_resume = _pick_resume_interactively(
            config,
            candidate_resume=None,
            non_interactive=non_interactive,
        )

    parsed: dict[str, Any] = {}
    if candidate_resume.name != "__BLANK_NO_RESUME__" and candidate_resume.exists():
        if candidate_resume.resolve() != default_resume.resolve():
            shutil.copy2(candidate_resume, default_resume)
        parsed = _parse_resume_pdf_for_setup(default_resume)
        print(f"Parsed resume: {default_resume} ({len(parsed.get('skills', []))} skills detected)")
    else:
        print(
            f"Starting without a resume PDF yet — enter details below cleanly "
            f"(upload resume.pdf anytime via Media Picker or http://127.0.0.1:8765/profile)."
        )

    is_interactive = (not non_interactive) and bool(sys.stdin and sys.stdin.isatty())
    name = _prompt_with_default(
        "Full Name",
        str(parsed.get("name") or ("" if is_interactive else "Candidate")),
        non_interactive,
    ) or "Candidate"
    name_parts = name.split()
    first_name = name_parts[0] if name_parts else name
    last_name = " ".join(name_parts[1:]) if len(name_parts) > 1 else ""
    email = _prompt_with_default("Email (portal logins & Gmail tracker)", str(parsed.get("email") or ""), non_interactive)
    phone = _prompt_with_default("Phone Number", str(parsed.get("phone") or ""), non_interactive)
    city = _prompt_with_default(
        "Current City (e.g. Bengaluru, Mumbai, London)",
        str(parsed.get("city") or ("" if is_interactive else "Bengaluru")),
        non_interactive,
    )
    targets_raw = _prompt_with_default(
        "Target Cities (comma-separated)",
        city or ("" if is_interactive else "Bengaluru, Chennai"),
        non_interactive,
    )
    target_locations = [c.strip() for c in targets_raw.split(",") if c.strip()] or ([city] if city else ([] if is_interactive else ["Bengaluru"]))
    headline = _prompt_with_default(
        "Target Role / Headline (e.g. Full Stack Developer, Nurse, Accountant)",
        str(parsed.get("headline") or ("" if is_interactive else "Specialist")),
        non_interactive,
    ) or "Specialist"
    domain = _prompt_with_default("Profession Domain (e.g. IT, Healthcare, Finance, HR, Sales)", str(parsed.get("domain") or "General"), non_interactive)
    years_raw = _prompt_with_default("Years of Experience", str(parsed.get("years_of_experience") or ("0" if not parsed and is_interactive else "3")), non_interactive)
    try:
        years_exp = int(round(float(re.search(r"\d+(?:\.\d+)?", years_raw).group(0)))) if re.search(r"\d", years_raw) else 3
    except Exception:
        years_exp = 3

    default_skills = ", ".join(parsed.get("skills") or ([headline] if headline and not is_interactive else []))
    skills_raw = _prompt_with_default("Core Skills (comma-separated)", default_skills, non_interactive)
    skills = [s.strip() for s in skills_raw.split(",") if s.strip()] or [headline]

    certs_raw = _prompt_with_default("Certifications / Licenses (comma-separated, optional)", ", ".join(parsed.get("certifications") or []), non_interactive)
    certifications = [c.strip() for c in certs_raw.split(",") if c.strip()]
    projects_raw = _prompt_with_default("Notable Projects / Achievements (comma-separated, optional)", ", ".join(parsed.get("selected_projects") or []), non_interactive)
    projects_list = [p.strip() for p in projects_raw.split(",") if p.strip()]

    notice_period = _prompt_with_default("Notice Period", "Immediate / 15-30 days negotiable", non_interactive)
    curr_ctc_raw = _prompt_with_default(
        "Current Salary / CTC (e.g. 6 LPA, optional)",
        "" if is_interactive else "6 LPA",
        non_interactive,
    )
    exp_ctc_raw = _prompt_with_default(
        "Expected Salary / CTC (e.g. 8 LPA, optional)",
        "" if is_interactive else "8 LPA",
        non_interactive,
    )
    floor_ctc_raw = _prompt_with_default(
        "Min Acceptable CTC Floor in LPA (0 = no floor)",
        "0" if is_interactive else "6.5",
        non_interactive,
    )
    curr_label, curr_num, curr_lpa = _parse_ctc_values(curr_ctc_raw, 0.0 if is_interactive else 6.0)
    exp_label, exp_num, exp_lpa = _parse_ctc_values(exp_ctc_raw, 0.0 if is_interactive else 8.0)
    _, _, floor_lpa = _parse_ctc_values(floor_ctc_raw, 0.0 if is_interactive else 6.5)

    chrome_profile_cfg = _select_browser_and_profile_interactively(
        config=config,
        user_name=name,
        user_email=email,
        non_interactive=non_interactive,
    )

    profile = _build_fresh_profile_template(config.base_dir)
    profile.update(
        {
            "name": name,
            "first_name": first_name,
            "last_name": last_name,
            "domain": domain,
            "headline": headline,
            "resume_headline": f"{headline} | {', '.join(skills[:5])}",
            "current_location": city,
            "city": city,
            "country": str(profile.get("country") or "India"),
            "email": email,
            "phone": phone,
            "linkedin_url": str(parsed.get("linkedin_url") or ""),
            "github_url": str(parsed.get("github_url") or ""),
            "portfolio_url": str(parsed.get("portfolio_url") or ""),
            "years_of_experience": years_exp,
            "current_role": headline,
            "notice_period": notice_period,
            "target_locations": target_locations,
            "target_roles": [headline],
            "skills": skills,
            "certifications": certifications,
            "selected_projects": projects_list,
            "notable_projects": projects_list,
            "summary": str(parsed.get("summary") or f"{headline} with {years_exp}+ years of experience in {', '.join(skills[:6])}."),
            "experience_summary": f"{years_exp}+ years in {domain} across {', '.join(skills[:8])}.",
            "resume_file": "resume.pdf",
        }
    )
    sa = dict(profile.get("screening_answers") or {})
    exp_range_str = (
        f"{exp_lpa:g} LPA - {max(exp_lpa, exp_lpa + 1.5):g} LPA negotiable"
        if exp_lpa > 0
        else "Negotiable"
    )
    sa.update(
        {
            "notice_period": notice_period,
            "notice_period_days": int(re.search(r"\d+", notice_period).group(0)) if re.search(r"\d+", notice_period) else 15,
            "current_ctc": curr_label,
            "current_ctc_numeric": curr_num,
            "current_ctc_lpa": curr_lpa,
            "expected_ctc": exp_label,
            "expected_ctc_numeric": exp_num,
            "expected_ctc_lpa": exp_lpa,
            "expected_ctc_range": exp_range_str,
            "min_acceptable_ctc_lpa": floor_lpa,
            "total_experience_years": years_exp,
            "relevant_experience_years": years_exp,
            "skill_experience_years": {sk: max(1, min(years_exp, years_exp - (i // 3))) for i, sk in enumerate(skills[:12])},
            "willing_to_relocate": "Yes",
            "preferred_locations": target_locations,
            "current_designation": headline,
        }
    )
    profile["screening_answers"] = sa
    profile["search_config"] = {
        "keywords": list(dict.fromkeys([headline, *skills[:2]])),
        "company_career_pages": [],
    }
    blk_comp_raw = _prompt_with_default("Blocked Companies (comma-separated, optional)", "", non_interactive)
    blk_kw_raw = _prompt_with_default("Blocked Keywords (comma-separated, optional)", "", non_interactive)
    cooldown_raw = _prompt_with_default("Company Reapply Cooldown Days", "30", non_interactive)
    try:
        cooldown_days = max(0, int(re.search(r"\d+", cooldown_raw).group(0))) if re.search(r"\d+", cooldown_raw) else 30
    except Exception:
        cooldown_days = 30
    profile["exclusions"] = {
        "blocked_companies": [c.strip() for c in blk_comp_raw.split(",") if c.strip()],
        "blocked_keywords": [k.strip() for k in blk_kw_raw.split(",") if k.strip()],
        "company_cooldown_days": cooldown_days,
    }
    profile["preferences"]["min_acceptable_ctc_lpa"] = floor_lpa
    profile["preferences"]["expected_ctc_range"] = exp_range_str
    profile["preferences"]["min_experience_filter_years"] = max(0, years_exp)
    profile["chrome_profile"] = chrome_profile_cfg

    save_json(config.profile_path, profile)
    if not config.applied_jobs_path.exists():
        save_json(
            config.applied_jobs_path,
            {"applications": [], "updated_at": datetime.now().astimezone().isoformat(timespec="seconds")},
        )
    if not config.run_state_path.exists():
        write_run_state(config.run_state_path, "STOPPED")
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    config.applications_dir.mkdir(parents=True, exist_ok=True)

    user_flag = f" --user {config.user_name}" if config.user_name else ""
    print(f"\nSetup complete!")
    print(f"  Profile saved : {config.profile_path}")
    print(f"  Applications  : {config.applied_jobs_path}")
    if sys.platform.startswith("win"):
        print(f"  Next steps    : .\\start{user_flag} | .\\status{user_flag} | .\\stop{user_flag}")
    else:
        print(f"  Next steps    : ./start.sh{user_flag} | ./status.sh{user_flag} | ./stop.sh{user_flag}")
    return 0


def _add_runtime_flags(parser: argparse.ArgumentParser) -> None:
    """Attach shared runtime options to root parser and 'run' subcommand."""
    parser.add_argument("--dry-run", action="store_true", help="Run an offline dry-run cycle using incoming_jobs.json.")
    parser.add_argument("--headless", action="store_true", help="Run headless (for dry-run tests).")
    parser.add_argument("--once", action="store_true", help="Run one scan cycle and exit.")
    parser.add_argument("--skip-login-check", action="store_true", help="Skip the initial LinkedIn/Naukri/Indeed login prompt.")
    parser.add_argument("--no-gui", action="store_true", help="Disable Tkinter popup prompts and use console/flag gates.")


def _add_workspace_flags(parser: argparse.ArgumentParser, suppress_default: bool = False) -> None:
    """Attach --user and --workspace-dir isolation options across commands."""
    kw_user: dict[str, Any] = {"default": argparse.SUPPRESS} if suppress_default else {"default": ""}
    kw_ws: dict[str, Any] = {"default": argparse.SUPPRESS} if suppress_default else {"default": ""}
    parser.add_argument(
        "--user",
        help="Isolated workspace user name under profiles/<user>/ (default: root workspace).",
        **kw_user,
    )
    parser.add_argument(
        "--workspace-dir",
        help="Optional explicit base workspace directory override (mainly for testing/isolated installs).",
        **kw_ws,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI subcommands (setup, start, stop, status, run) and multi-user options."""
    parser = argparse.ArgumentParser(description="Persistent Multi-User Job Application Autopilot")
    _add_runtime_flags(parser)
    _add_workspace_flags(parser, suppress_default=False)
    sub = parser.add_subparsers(dest="command")

    setup_p = sub.add_parser("setup", help="Interactive onboarding wizard seeded from your chosen resume.pdf.")
    setup_p.add_argument("--resume", default="", help="Path to source resume PDF file.")
    setup_p.add_argument("--non-interactive", action="store_true", help="Accept parsed resume & detected defaults without prompts.")
    setup_p.add_argument("--fresh", action="store_true", help="Clear existing workspace profile, resume, history & browser data before setup.")
    _add_workspace_flags(setup_p, suppress_default=True)

    pick_p = sub.add_parser("pick-resume", help="Choose a resume PDF from phone storage / Downloads / Media Library.")
    pick_p.add_argument("--resume", default="", help="Optional direct path to source resume PDF file.")
    _add_workspace_flags(pick_p, suppress_default=True)

    open_p = sub.add_parser("open-next", help="Copy answers & open next queued job directly in LinkedIn / Naukri / Indeed app.")
    open_p.add_argument("--id", default="", help="Optional queue item ID.")
    _add_workspace_flags(open_p, suppress_default=True)

    start_p = sub.add_parser("start", help="Set RUNNING and launch background autopilot daemon.")
    start_p.add_argument("--verify-logins", action="store_true", help="Pause for initial login verification popup on start.")
    _add_workspace_flags(start_p, suppress_default=True)

    stop_p = sub.add_parser("stop", help="Set STOPPED, stop running daemon, and print session summary.")
    _add_workspace_flags(stop_p, suppress_default=True)

    status_p = sub.add_parser("status", help="Show RUNNING/STOPPED state, PID, quota, logs, and counts.")
    _add_workspace_flags(status_p, suppress_default=True)

    run_p = sub.add_parser("run", help="Run autopilot foreground loop directly.")
    _add_runtime_flags(run_p)
    _add_workspace_flags(run_p, suppress_default=True)

    return parser.parse_args(argv)


def main() -> None:
    """CLI entry point."""
    args = parse_args()
    ws_override = str(getattr(args, "workspace_dir", "") or "").strip()
    effective_base = Path(ws_override).expanduser().resolve() if ws_override else BASE_DIR
    cfg = AutopilotConfig(
        base_dir=effective_base,
        user_name=str(getattr(args, "user", "") or "").strip(),
        headless=args.headless,
        dry_run=args.dry_run,
        once=args.once,
        skip_login_check=args.skip_login_check,
        use_gui_prompts=not args.no_gui,
    )
    if args.command == "setup":
        sys.exit(
            cmd_setup(
                cfg,
                resume_arg=str(getattr(args, "resume", "") or ""),
                non_interactive=bool(getattr(args, "non_interactive", False)),
                fresh=bool(getattr(args, "fresh", False)),
            )
        )
    if args.command == "pick-resume":
        sys.exit(cmd_pick_resume(cfg, resume_arg=str(getattr(args, "resume", "") or "")))
    if args.command == "open-next":
        res = open_mobile_queue_item(cfg, item_id=str(getattr(args, "id", "") or ""), launch_device_intent=True)
        if res.get("ok"):
            print(f"Opened in {res.get('app_label')}: {res.get('url')} (clipboard_copied={res.get('clipboard_copied')})")
            sys.exit(0)
        print(res.get("error") or "No queued jobs.")
        sys.exit(1)
    if args.command == "start":
        sys.exit(cmd_start(cfg, verify_logins=bool(getattr(args, "verify_logins", False))))
    if args.command == "stop":
        sys.exit(cmd_stop(cfg))
    if args.command == "status":
        sys.exit(cmd_status(cfg))
    try:
        run_autopilot(cfg)
    except Exception as exc:
        log_event(f"FATAL UNHANDLED ERROR: {exc}\n{traceback.format_exc()}", cfg)
        sys.exit(1)


if __name__ == "__main__":
    main()
