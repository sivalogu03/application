"""
Zero-dependency local & mobile-responsive Web Dashboard & Interview CRM.
Features: Live Control Bar (Start/Stop), Live CAPTCHA / Human Gate Banner,
Pipeline CRM (desktop table + mobile touch cards), Outreach Hub, Browser Profile &
Resume Editor (/profile), Optional LAN Mobile PIN Access (--host 0.0.0.0 --pin),
and Clean Cross-Platform Template ZIP Export (/export-template).
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime
from email.parser import BytesParser
from email.policy import default as email_policy_default
import html
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import re
import secrets
import shutil
import socket
import sys
import threading
from typing import Any
from urllib.parse import parse_qs, urlparse
import webbrowser
import zipfile

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import autopilot  # noqa: E402

PIPELINE_STAGES = (
    "Applied",
    "Assessment",
    "HR Call",
    "Tech Round",
    "Offer",
    "Rejected",
)

TEMPLATE_EXPORT_ALLOWLIST = (
    "autopilot.py",
    "dashboard.py",
    "candidate_profile.example.json",
    ".gitignore",
    ".gitattributes",
    "requirements.txt",
    "install.ps1",
    "install.bat",
    "install.sh",
    "start.ps1",
    "start.bat",
    "start.sh",
    "stop.ps1",
    "stop.bat",
    "stop.sh",
    "status.ps1",
    "status.bat",
    "status.sh",
    "setup.ps1",
    "setup.bat",
    "setup.sh",
    "dashboard.ps1",
    "dashboard.bat",
    "dashboard.sh",
    "update.ps1",
    "update.bat",
    "update.sh",
    "Dockerfile",
    "docker-compose.yml",
    "docker-entrypoint.sh",
    "README.md",
    "GUIDE_WINDOWS.md",
    "GUIDE_MAC.md",
    "GUIDE_ANDROID.md",
    "GUIDE_IPHONE.md",
    "HOW_TO_USE.txt",
)

_PIN_COOKIE_NAME = "jp_pin_session"


def detect_lan_ip() -> str:
    """Return local Wi-Fi/LAN IPv4 address for mobile browser access, or 127.0.0.1."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.3)
            s.connect(("8.8.8.8", 80))
            ip = str(s.getsockname()[0] or "").strip()
            if ip:
                return ip
    except Exception:
        pass
    return "127.0.0.1"


def resolve_effective_pin(host: str, requested_pin: str = "") -> str:
    """
    Resolve effective PIN for dashboard auth:
    - If requested_pin == 'auto' (or host is public 0.0.0.0 / :: with empty pin), generate 6-digit PIN.
    - If explicit PIN string is provided, use it as-is.
    - If bound to localhost only with empty pin, disable PIN auth ('').
    """
    cleaned = (requested_pin or "").strip()
    is_public_bind = host.strip() in {"0.0.0.0", "::"}
    if cleaned.lower() == "none" or cleaned.lower() == "off":
        return ""
    if cleaned.lower() == "auto" or (is_public_bind and not cleaned):
        return f"{secrets.randbelow(1000000):06d}"
    return cleaned


def _safe_rel_artifact(path_val: str, workspace_dir: Path) -> str:
    """Return workspace-relative POSIX path if artifact exists inside workspace_dir, else ''."""
    if not path_val:
        return ""
    try:
        p = Path(path_val)
        resolved = p.resolve() if p.is_absolute() else (workspace_dir / p).resolve()
        ws_resolved = workspace_dir.resolve()
        if not resolved.is_relative_to(ws_resolved) or not resolved.is_file():
            return ""
        return resolved.relative_to(ws_resolved).as_posix()
    except Exception:
        return ""


def _list_chrome_profiles(config: autopilot.AutopilotConfig, profile: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """List browser profiles found inside Local State for this device (never fabricates foreign entries)."""
    chrome_cfg = (profile or {}).get("chrome_profile") or {}
    custom_ud = str(chrome_cfg.get("user_data_dir") or "").strip()
    target_ud = Path(custom_ud).expanduser() if (custom_ud and Path(custom_ud).exists()) else config.source_chrome_user_data_dir
    return [
        {
            "dir": p["profile_dir"],
            "name": p["display_name"],
            "email": p["email"],
        }
        for p in autopilot.list_chrome_profiles(target_ud)
    ]


def _extract_uploaded_pdf(headers: Any, body: bytes) -> bytes:
    """Parse uploaded PDF bytes from multipart/form-data or JSON base64 payload safely."""
    ctype = str(headers.get("Content-Type") or "")
    if "multipart/form-data" in ctype.lower():
        raw_msg = f"Content-Type: {ctype}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1") + body
        msg = BytesParser(policy=email_policy_default).parsebytes(raw_msg)
        for part in msg.iter_parts():
            disp = part.get_content_disposition()
            name = part.get_param("name", header="content-disposition")
            if disp == "form-data" and name in {"resume", "file", "pdf"}:
                payload = part.get_payload(decode=True) or b""
                if not payload.startswith(b"%PDF"):
                    raise ValueError("Uploaded file is not a valid PDF document")
                return payload
        raise ValueError("Missing 'resume' PDF field in multipart upload")

    if "application/json" in ctype.lower():
        obj = json.loads(body.decode("utf-8"))
        b64 = str(obj.get("base64") or "").split(",", 1)[-1]
        payload = base64.b64decode(b64)
        if not payload.startswith(b"%PDF"):
            raise ValueError("Uploaded file is not a valid PDF document")
        return payload

    if body.startswith(b"%PDF"):
        return body
    raise ValueError("Unsupported upload format; expected multipart PDF or base64 JSON")


def build_clean_template_zip(base_dir: Path) -> bytes:
    """Build an in-memory shareable template ZIP containing scripts, Docker setup, and docs with zero personal files."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_name in TEMPLATE_EXPORT_ALLOWLIST:
            fp = base_dir / rel_name
            if fp.is_file():
                zf.write(fp, arcname=f"job-pilot/{rel_name}")
    return buf.getvalue()


def _csv_list(val: Any) -> list[str]:
    if isinstance(val, list):
        return [str(x).strip() for x in val if str(x).strip()]
    return [x.strip() for x in str(val or "").split(",") if x.strip()]


def save_profile_from_editor(
    config: autopilot.AutopilotConfig,
    lock: threading.Lock,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Save edited browser profile inputs cleanly into candidate_profile.json without manual JSON."""
    with lock:
        config.workspace_dir.mkdir(parents=True, exist_ok=True)
        if config.profile_path.exists():
            prof = autopilot.load_json(config.profile_path)
        else:
            prof = autopilot._build_fresh_profile_template(config.base_dir)

        name = str(payload.get("name") or prof.get("name") or "").strip()
        if not name:
            raise ValueError("Full Name is required")
        parts = name.split()
        email = str(payload.get("email") or prof.get("email") or "").strip()
        phone = str(payload.get("phone") or prof.get("phone") or "").strip()
        domain = str(payload.get("domain") or prof.get("domain") or "General").strip()
        headline = str(payload.get("headline") or prof.get("headline") or "Specialist").strip()
        city = str(payload.get("city") or prof.get("city") or "").strip()
        try:
            years = max(0, int(float(payload.get("years_of_experience", prof.get("years_of_experience", 3)))))
        except (TypeError, ValueError):
            years = int(prof.get("years_of_experience", 3) or 3)

        target_locations = _csv_list(payload.get("target_locations")) or list(prof.get("target_locations") or ([city] if city else []))
        target_roles = _csv_list(payload.get("target_roles")) or [headline]
        skills = _csv_list(payload.get("skills")) or list(prof.get("skills") or [])
        certifications = _csv_list(payload.get("certifications"))
        projects = _csv_list(payload.get("selected_projects"))
        exp_summary = str(payload.get("experience_summary") or prof.get("experience_summary") or "").strip()

        prof.update(
            {
                "name": name,
                "first_name": parts[0] if parts else name,
                "last_name": " ".join(parts[1:]) if len(parts) > 1 else "",
                "domain": domain,
                "headline": headline,
                "resume_headline": f"{headline} | {', '.join(skills[:5])}" if skills else headline,
                "email": email,
                "phone": phone,
                "city": city,
                "current_location": str(payload.get("current_location") or (f"{city}, {prof.get('country', 'India')}".strip(", ") if city else prof.get("current_location", ""))),
                "years_of_experience": years,
                "current_role": headline,
                "notice_period": str(payload.get("notice_period") or prof.get("notice_period") or "Immediate / 15-30 days negotiable").strip(),
                "target_locations": target_locations,
                "target_roles": target_roles,
                "skills": skills,
                "certifications": certifications,
                "selected_projects": projects,
                "notable_projects": projects,
                "experience_summary": exp_summary,
                "resume_file": str(prof.get("resume_file") or "resume.pdf"),
            }
        )
        if not prof.get("summary"):
            prof["summary"] = exp_summary or f"{headline} with {years}+ years of experience."

        sa = dict(prof.get("screening_answers") or {})
        curr_label, curr_num, curr_lpa = autopilot._parse_ctc_values(
            str(payload.get("current_ctc") or sa.get("current_ctc") or "6 LPA"), 6.0
        )
        exp_label, exp_num, exp_lpa = autopilot._parse_ctc_values(
            str(payload.get("expected_ctc") or sa.get("expected_ctc") or "8 LPA"), 8.0
        )
        exp_range = str(payload.get("expected_ctc_range") or sa.get("expected_ctc_range") or f"{exp_lpa:g} LPA negotiable").strip()
        try:
            floor_lpa = float(payload.get("min_acceptable_ctc_lpa", sa.get("min_acceptable_ctc_lpa", 0)) or 0)
        except (TypeError, ValueError):
            floor_lpa = 0.0

        notice_txt = prof["notice_period"]
        notice_days_m = re.search(r"\d+", notice_txt)
        sa.update(
            {
                "notice_period": notice_txt,
                "notice_period_days": int(notice_days_m.group(0)) if notice_days_m else int(sa.get("notice_period_days", 15)),
                "current_ctc": curr_label,
                "current_ctc_numeric": curr_num,
                "current_ctc_lpa": curr_lpa,
                "expected_ctc": exp_label,
                "expected_ctc_numeric": exp_num,
                "expected_ctc_lpa": exp_lpa,
                "expected_ctc_range": exp_range,
                "min_acceptable_ctc_lpa": floor_lpa,
                "total_experience_years": years,
                "relevant_experience_years": years,
                "preferred_locations": target_locations,
                "current_designation": headline,
            }
        )
        prof["screening_answers"] = sa

        prefs = dict(prof.get("preferences") or {})
        prefs["min_acceptable_ctc_lpa"] = floor_lpa
        prefs["expected_ctc_range"] = exp_range
        if payload.get("min_experience_filter_years") is not None:
            try:
                prefs["min_experience_filter_years"] = max(0, int(payload.get("min_experience_filter_years") or 0))
            except (TypeError, ValueError):
                pass
        raw_caps = payload.get("daily_submit_caps")
        if isinstance(raw_caps, dict):
            caps = dict(prefs.get("daily_submit_caps") or autopilot.DEFAULT_DAILY_SUBMIT_CAPS)
            for k in ("linkedin", "naukri", "indeed", "corporate"):
                if k in raw_caps and str(raw_caps[k]).strip() != "":
                    try:
                        caps[k] = max(0, int(raw_caps[k]))
                    except (TypeError, ValueError):
                        pass
            prefs["daily_submit_caps"] = caps
        prof["preferences"] = prefs

        sc = dict(prof.get("search_config") or {})
        kw_list = _csv_list(payload.get("search_keywords"))
        sc["keywords"] = kw_list or list(dict.fromkeys([*target_roles[:2], *skills[:2]]))
        if isinstance(payload.get("company_career_pages"), list):
            clean_pages = []
            for item in payload["company_career_pages"]:
                if isinstance(item, dict) and str(item.get("url", "")).strip():
                    clean_pages.append(
                        {
                            "company": str(item.get("company") or urlparse(str(item["url"])).netloc).strip(),
                            "platform": str(item.get("platform") or "custom").strip(),
                            "url": str(item["url"]).strip(),
                            "locations": _csv_list(item.get("locations")) or target_locations,
                        }
                    )
            sc["company_career_pages"] = clean_pages
        prof["search_config"] = sc

        if "exclusions" in payload and isinstance(payload["exclusions"], dict):
            ex_in = payload["exclusions"]
            try:
                cooldown_val = max(0, int(ex_in.get("company_cooldown_days", 30) or 0))
            except (TypeError, ValueError):
                cooldown_val = 30
            prof["exclusions"] = {
                "blocked_companies": _csv_list(ex_in.get("blocked_companies")),
                "blocked_keywords": _csv_list(ex_in.get("blocked_keywords")),
                "company_cooldown_days": cooldown_val,
            }
        elif any(k in payload for k in ("blocked_companies", "blocked_keywords", "company_cooldown_days")):
            old_ex = dict(prof.get("exclusions") or {})
            try:
                cooldown_val = max(
                    0,
                    int(payload.get("company_cooldown_days", old_ex.get("company_cooldown_days", 30)) or 0),
                )
            except (TypeError, ValueError):
                cooldown_val = 30
            prof["exclusions"] = {
                "blocked_companies": _csv_list(payload.get("blocked_companies"))
                if "blocked_companies" in payload
                else list(old_ex.get("blocked_companies") or []),
                "blocked_keywords": _csv_list(payload.get("blocked_keywords"))
                if "blocked_keywords" in payload
                else list(old_ex.get("blocked_keywords") or []),
                "company_cooldown_days": cooldown_val,
            }

        chrome_cfg = dict(prof.get("chrome_profile") or {})
        chrome_mode = str(payload.get("chrome_profile_mode") or chrome_cfg.get("profile_mode") or "fresh").strip().lower()
        if chrome_mode not in {"fresh", "clone_existing", "auto", "mobile_app"}:
            chrome_mode = "fresh"
        if "chrome_browser_name" in payload:
            chrome_cfg["browser_name"] = str(payload.get("chrome_browser_name") or "").strip()
        if "chrome_executable_path" in payload:
            chrome_cfg["executable_path"] = str(payload.get("chrome_executable_path") or "").strip()
        if "chrome_user_data_dir" in payload:
            chrome_cfg["user_data_dir"] = str(payload.get("chrome_user_data_dir") or "").strip()
        chrome_cfg["profile_mode"] = chrome_mode
        if "chrome_profile_directory" in payload:
            chrome_cfg["profile_directory"] = str(payload.get("chrome_profile_directory") or "").strip() if chrome_mode == "clone_existing" else ""
        elif chrome_mode in {"fresh", "mobile_app"}:
            chrome_cfg["profile_directory"] = ""
        if "chrome_display_name" in payload:
            chrome_cfg["display_name"] = str(payload.get("chrome_display_name") or "").strip()
        elif not chrome_cfg.get("display_name") and chrome_mode != "fresh":
            chrome_cfg["display_name"] = name
        if "chrome_email" in payload:
            chrome_cfg["email"] = str(payload.get("chrome_email") or "").strip()
        elif not chrome_cfg.get("email"):
            chrome_cfg["email"] = email
        chrome_cfg["cdp_url"] = str(chrome_cfg.get("cdp_url") or config.cdp_url)
        prof["chrome_profile"] = chrome_cfg

        autopilot.save_json(config.profile_path, prof)
        if not config.applied_jobs_path.exists():
            autopilot.save_json(
                config.applied_jobs_path,
                {"applications": [], "updated_at": datetime.now().astimezone().isoformat(timespec="seconds")},
            )
        if not config.run_state_path.exists():
            autopilot.write_run_state(config.run_state_path, "STOPPED")
        config.logs_dir.mkdir(parents=True, exist_ok=True)
        config.applications_dir.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "profile_path": str(config.profile_path), "profile": prof}


def compute_conversion_analytics(
    applied_data: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    """
    Compute response rate, assessment rate, and interview conversion rate broken down by
    portal, base resume variant, target role/keyword, hour-of-day, and ATS score cohorts.
    """
    apps = list(applied_data.get("applications", []) or [])
    submitted_statuses = {"APPLIED", "SUBMITTED", "AUTO_SUBMITTED", "AUTO_SUBMITTED_PORTAL_DIRECT"}
    progressed_stages = {"Assessment", "HR Call", "Tech Round", "Offer"}
    interview_stages = {"HR Call", "Tech Round", "Offer"}
    responded_stages = progressed_stages | {"Rejected"}

    def _new_bucket() -> dict[str, Any]:
        return {
            "total": 0,
            "responded": 0,
            "assessments": 0,
            "interviews": 0,
            "offers": 0,
            "rejected": 0,
        }

    def _finalize_buckets(raw_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for label, b in raw_map.items():
            tot = max(1, b["total"])
            rows.append(
                {
                    "label": label,
                    "total": b["total"],
                    "responded": b["responded"],
                    "assessments": b["assessments"],
                    "interviews": b["interviews"],
                    "offers": b["offers"],
                    "rejected": b["rejected"],
                    "response_rate": round(100.0 * b["responded"] / tot, 1) if b["total"] else 0.0,
                    "assessment_rate": round(100.0 * b["assessments"] / tot, 1) if b["total"] else 0.0,
                    "interview_rate": round(100.0 * b["interviews"] / tot, 1) if b["total"] else 0.0,
                }
            )
        rows.sort(key=lambda r: (-r["total"], r["label"]))
        return rows

    by_portal: dict[str, dict[str, Any]] = {p: _new_bucket() for p in ("linkedin", "naukri", "indeed", "corporate")}
    by_resume: dict[str, dict[str, Any]] = {}
    by_role: dict[str, dict[str, Any]] = {}
    by_hour: dict[str, dict[str, Any]] = {}
    overall = _new_bucket()

    shortlisted_scores: list[float] = []
    unreturned_scores: list[float] = []
    ats_before_vals: list[float] = []
    ats_after_vals: list[float] = []
    target_roles = [str(r).strip() for r in (profile.get("target_roles") or []) if str(r).strip()]

    for rec in apps:
        st = str(rec.get("status") or "").upper()
        stage = str(rec.get("pipeline_stage") or "").strip()
        if st not in submitted_statuses and stage not in PIPELINE_STAGES:
            continue

        ta = rec.get("tab_automation") or {}
        portal = autopilot._canonical_cap_platform(str(rec.get("source") or ""), str(ta.get("ats_platform") or ""))
        if portal not in by_portal:
            by_portal[portal] = _new_bucket()

        base_raw = str(rec.get("base_resume_pdf") or rec.get("resume_pdf") or "resume.pdf").strip()
        resume_variant = Path(base_raw).name if base_raw else "resume.pdf"
        if resume_variant == "tailored_resume.pdf":
            resume_variant = "resume.pdf"
        by_resume.setdefault(resume_variant, _new_bucket())

        title = str(rec.get("title") or "").strip()
        kws = [str(k).strip() for k in (rec.get("ats_tailored_keywords") or []) if str(k).strip()]
        role_bucket = next((tr for tr in target_roles if tr.lower() in title.lower()), "")
        if not role_bucket:
            role_bucket = kws[0] if kws else (title[:36] or "General")
        by_role.setdefault(role_bucket, _new_bucket())

        dt = autopilot.parse_iso_datetime(str(rec.get("applied_at") or ""))
        hour_bucket = f"{dt.hour:02d}:00" if dt is not None else "Unknown"
        by_hour.setdefault(hour_bucket, _new_bucket())

        is_responded = stage in responded_stages
        is_assessment = stage == "Assessment"
        is_interview = stage in interview_stages
        is_offer = stage == "Offer"
        is_rejected = stage == "Rejected"

        for b in (overall, by_portal[portal], by_resume[resume_variant], by_role[role_bucket], by_hour[hour_bucket]):
            b["total"] += 1
            if is_responded:
                b["responded"] += 1
            if is_assessment:
                b["assessments"] += 1
            if is_interview:
                b["interviews"] += 1
            if is_offer:
                b["offers"] += 1
            if is_rejected:
                b["rejected"] += 1

        try:
            score_val = float(rec.get("ats_score_after") if rec.get("ats_score_after") is not None else rec.get("match_score", 0) or 0)
        except (TypeError, ValueError):
            score_val = 0.0
        if stage in progressed_stages:
            shortlisted_scores.append(score_val)
        elif not is_rejected:
            unreturned_scores.append(score_val)

        if rec.get("ats_score_before") is not None:
            try:
                ats_before_vals.append(float(rec["ats_score_before"]))
            except (TypeError, ValueError):
                pass
        if rec.get("ats_score_after") is not None:
            try:
                ats_after_vals.append(float(rec["ats_score_after"]))
            except (TypeError, ValueError):
                pass

    hour_rows = _finalize_buckets(by_hour)
    hour_rows.sort(key=lambda r: (r["label"] == "Unknown", r["label"]))

    tot = overall["total"]
    overall_summary = {
        "total_applied": tot,
        "responded": overall["responded"],
        "assessments": overall["assessments"],
        "interviews": overall["interviews"],
        "offers": overall["offers"],
        "rejected": overall["rejected"],
        "response_rate": round(100.0 * overall["responded"] / tot, 1) if tot else 0.0,
        "assessment_rate": round(100.0 * overall["assessments"] / tot, 1) if tot else 0.0,
        "interview_rate": round(100.0 * overall["interviews"] / tot, 1) if tot else 0.0,
    }
    return {
        "overall": overall_summary,
        "by_portal": _finalize_buckets(by_portal),
        "by_resume_variant": _finalize_buckets(by_resume),
        "by_role_keyword": _finalize_buckets(by_role)[:20],
        "by_hour": hour_rows,
        "ats_comparison": {
            "shortlisted_count": len(shortlisted_scores),
            "shortlisted_avg_score": round(sum(shortlisted_scores) / len(shortlisted_scores), 1) if shortlisted_scores else 0.0,
            "unreturned_count": len(unreturned_scores),
            "unreturned_avg_score": round(sum(unreturned_scores) / len(unreturned_scores), 1) if unreturned_scores else 0.0,
            "avg_ats_before": round(sum(ats_before_vals) / len(ats_before_vals), 1) if ats_before_vals else None,
            "avg_ats_after": round(sum(ats_after_vals) / len(ats_after_vals), 1) if ats_after_vals else None,
        },
    }


def load_dashboard_state(config: autopilot.AutopilotConfig) -> dict[str, Any]:
    """Assemble live daemon status, human-gate banner, quotas, interview alerts, CRM records, and editor data."""
    run_state = autopilot.read_run_state(config.run_state_path)
    pid_info = autopilot.read_pid_info(config.pid_path)
    pid = pid_info.get("pid") if pid_info else None
    alive = autopilot.is_pid_alive(pid) if isinstance(pid, int) else False

    profile = autopilot.load_json(config.profile_path) if config.profile_path.exists() else {}
    applied_data = (
        autopilot.load_json(config.applied_jobs_path)
        if config.applied_jobs_path.exists()
        else {"applications": []}
    )
    apps = applied_data.get("applications", [])
    daily_quota = autopilot.compute_daily_submission_stats(applied_data, profile)
    summary_counts = autopilot._summarize_applied_jobs(config.applied_jobs_path)
    metrics = autopilot.load_json(config.metrics_path) if config.metrics_path.exists() else {}
    cdp_info = autopilot.load_json(config.active_cdp_path) if config.active_cdp_path.exists() else {}
    tracker = autopilot.load_json(config.interview_tracker_path) if config.interview_tracker_path.exists() else {}
    outreach = autopilot.load_json(config.outreach_queue_path) if config.outreach_queue_path.exists() else {"items": []}
    followups = autopilot.load_json(config.followup_drafts_path) if config.followup_drafts_path.exists() else {"drafts": []}
    human_gate = (
        autopilot.load_json(config.human_gate_state_path)
        if config.human_gate_state_path.exists()
        else {"active": False}
    )
    naukri_bump = (
        autopilot.load_json(config.profile_refresh_state_path)
        if config.profile_refresh_state_path.exists()
        else {}
    )

    records: list[dict[str, Any]] = []
    for idx, rec in enumerate(apps):
        status = str(rec.get("status", ""))
        stage = str(rec.get("pipeline_stage", "") or ("Applied" if status == "APPLIED" else "")).strip()
        fu = rec.get("follow_up_drafts") or {}
        cold = fu.get("cold_email_draft") or {}
        cover_rel = _safe_rel_artifact(str(rec.get("cover_pdf") or ""), config.workspace_dir)
        resume_rel = _safe_rel_artifact(
            str(rec.get("tailored_resume_pdf") or rec.get("resume_pdf") or ""),
            config.workspace_dir,
        )
        brief_cand = str(rec.get("prep_brief_md") or "")
        if not brief_cand and rec.get("cover_pdf"):
            brief_cand = str(Path(str(rec["cover_pdf"])).parent / "prep_brief.md")
        brief_rel = _safe_rel_artifact(brief_cand, config.workspace_dir)
        rec_info = (rec.get("tab_automation") or {}).get("recruiter_info") or {}
        records.append(
            {
                "index": idx,
                "job_id": str(rec.get("job_id") or ""),
                "company": str(rec.get("company") or ""),
                "title": str(rec.get("title") or ""),
                "source": str(rec.get("source") or ""),
                "location": str(rec.get("location") or ""),
                "url": str(rec.get("url") or ""),
                "tracking_url": str(rec.get("tracking_url") or rec.get("url") or ""),
                "match_score": rec.get("match_score", 0),
                "ats_score_before": rec.get("ats_score_before"),
                "ats_score_after": rec.get("ats_score_after"),
                "base_resume_variant": Path(str(rec.get("base_resume_pdf") or rec.get("resume_pdf") or "resume.pdf")).name,
                "status": status,
                "pipeline_stage": stage,
                "crm_notes": str(rec.get("crm_notes") or ""),
                "applied_at": str(rec.get("applied_at") or ""),
                "email_status": str(rec.get("email_status") or ""),
                "cover_rel": cover_rel,
                "resume_rel": resume_rel,
                "prep_brief_rel": brief_rel,
                "recruiter_name": str(rec.get("recruiter_name") or rec_info.get("recruiter_name") or ""),
                "recruiter_email": str(rec.get("recruiter_email") or rec_info.get("recruiter_email") or ""),
                "recruiter_linkedin": str(rec.get("recruiter_linkedin") or rec_info.get("recruiter_linkedin") or ""),
                "linkedin_note": str(fu.get("linkedin_connection_note") or ""),
                "cold_email_subject": str(cold.get("subject") or ""),
                "cold_email_body": str(cold.get("body") or ""),
            }
        )

    records.reverse()
    alerts_out: list[dict[str, Any]] = []
    for al in tracker.get("alerts", []) or []:
        al_copy = dict(al)
        al_copy["prep_brief_rel"] = _safe_rel_artifact(str(al.get("prep_brief_md") or ""), config.workspace_dir)
        alerts_out.append(al_copy)

    chrome_cfg = profile.get("chrome_profile", {}) or {}
    excl_cfg = profile.get("exclusions", {}) or {}
    exclusions_clean = {
        "blocked_companies": [str(x).strip() for x in (excl_cfg.get("blocked_companies") or []) if str(x).strip()],
        "blocked_keywords": [str(x).strip() for x in (excl_cfg.get("blocked_keywords") or []) if str(x).strip()],
        "company_cooldown_days": int(excl_cfg.get("company_cooldown_days", 30) or 0),
    }
    analytics = compute_conversion_analytics(applied_data, profile)
    bname = str(chrome_cfg.get("browser_name") or "Chrome")
    c_mode_low = str(chrome_cfg.get("profile_mode") or "").lower()
    if c_mode_low == "mobile_app":
        chrome_label = "Mobile Apps + Chrome Queue"
    elif c_mode_low == "fresh":
        c_mail = str(chrome_cfg.get("email") or "")
        chrome_label = f"{bname} (Fresh: {c_mail})" if c_mail else f"{bname} (Fresh Blank Profile)"
    else:
        chrome_label = (
            str(cdp_info.get("source_profile_directory") or "")
            or str(chrome_cfg.get("profile_directory") or "")
            or str(chrome_cfg.get("email") or chrome_cfg.get("display_name") or "Fresh Blank Profile")
        )

    mq_doc = (
        autopilot.load_json(config.mobile_app_queue_path)
        if config.mobile_app_queue_path.exists()
        else {"items": [], "quick_search_links": []}
    )
    quick_links = list(mq_doc.get("quick_search_links") or [])
    if not quick_links and profile:
        quick_links = autopilot.build_mobile_quick_search_links(profile)
    mq_items_out: list[dict[str, Any]] = []
    for mq in reversed(list(mq_doc.get("items", []) or [])):
        if str(mq.get("status") or "QUEUED").upper() in {"APPLIED_IN_APP", "SKIPPED"}:
            continue
        mq_copy = dict(mq)
        mq_copy["resume_rel"] = _safe_rel_artifact(str(mq.get("tailored_resume_pdf") or ""), config.workspace_dir)
        mq_copy["cover_rel"] = _safe_rel_artifact(str(mq.get("cover_pdf") or ""), config.workspace_dir)
        mq_copy["prep_brief_rel"] = _safe_rel_artifact(str(mq.get("prep_brief_md") or ""), config.workspace_dir)
        mq_items_out.append(mq_copy)

    return {
        "workspace_dir": str(config.workspace_dir),
        "user_name": config.user_name or "default",
        "candidate_name": str(profile.get("name") or "New Candidate (Setup Required)"),
        "platform": sys.platform,
        "run_state": run_state,
        "daemon_pid": pid,
        "daemon_alive": alive,
        "chrome_profile_label": chrome_label,
        "browsers": autopilot.detect_available_browsers(chrome_only=True),
        "chrome_profiles": _list_chrome_profiles(config, profile),
        "mobile_app_queue": {
            "quick_search_links": quick_links,
            "items": mq_items_out[:40],
            "updated_at": str(mq_doc.get("updated_at") or ""),
        },
        "human_gate": human_gate,
        "summary_counts": summary_counts,
        "daily_quota": daily_quota,
        "analytics": analytics,
        "exclusions": exclusions_clean,
        "last_cycle": metrics,
        "naukri_bump": naukri_bump,
        "alerts": list(reversed(alerts_out)),
        "detected_subjects": tracker.get("detected_subjects", []),
        "outreach_items": list(reversed(outreach.get("items", []) or [])),
        "followup_drafts": list(reversed(followups.get("drafts", []) or [])),
        "applications": records,
        "stages": list(PIPELINE_STAGES),
        "profile_editor": {
            "exists": config.profile_path.exists(),
            "resume_exists": (config.workspace_dir / str(profile.get("resume_file") or "resume.pdf")).exists(),
            "name": profile.get("name", ""),
            "email": profile.get("email", ""),
            "phone": profile.get("phone", ""),
            "domain": profile.get("domain", "General"),
            "headline": profile.get("headline", ""),
            "years_of_experience": profile.get("years_of_experience", 3),
            "city": profile.get("city", ""),
            "target_locations": profile.get("target_locations", []),
            "target_roles": profile.get("target_roles", []),
            "skills": profile.get("skills", []),
            "certifications": profile.get("certifications", []),
            "selected_projects": profile.get("selected_projects") or profile.get("notable_projects") or [],
            "experience_summary": profile.get("experience_summary") or profile.get("summary") or "",
            "notice_period": (profile.get("screening_answers") or {}).get("notice_period") or profile.get("notice_period", ""),
            "current_ctc": (profile.get("screening_answers") or {}).get("current_ctc", ""),
            "expected_ctc": (profile.get("screening_answers") or {}).get("expected_ctc", ""),
            "expected_ctc_range": (profile.get("screening_answers") or {}).get("expected_ctc_range", ""),
            "min_acceptable_ctc_lpa": (profile.get("preferences") or {}).get("min_acceptable_ctc_lpa", 0),
            "min_experience_filter_years": (profile.get("preferences") or {}).get("min_experience_filter_years", 0),
            "daily_submit_caps": (profile.get("preferences") or {}).get("daily_submit_caps", autopilot.DEFAULT_DAILY_SUBMIT_CAPS),
            "exclusions": exclusions_clean,
            "search_keywords": (profile.get("search_config") or {}).get("keywords", []),
            "company_career_pages": (profile.get("search_config") or {}).get("company_career_pages", []),
            "chrome_browser_name": chrome_cfg.get("browser_name", ""),
            "chrome_executable_path": chrome_cfg.get("executable_path", ""),
            "chrome_user_data_dir": chrome_cfg.get("user_data_dir", ""),
            "chrome_profile_mode": chrome_cfg.get("profile_mode", "fresh"),
            "chrome_profile_directory": chrome_cfg.get("profile_directory", ""),
            "chrome_display_name": chrome_cfg.get("display_name", ""),
            "chrome_email": chrome_cfg.get("email", ""),
        },
    }


def reset_workspace_browser_profile(
    config: autopilot.AutopilotConfig,
    lock: threading.Lock,
) -> dict[str, Any]:
    """Reset chrome_profile_data inside config.workspace_dir only so this workspace starts blank."""
    with lock:
        if config.chrome_user_data_dir.exists():
            shutil.rmtree(config.chrome_user_data_dir, ignore_errors=True)
        config.active_cdp_path.unlink(missing_ok=True)
        if config.profile_path.exists():
            prof = autopilot.load_json(config.profile_path)
            chrome_cfg = dict(prof.get("chrome_profile") or {})
            chrome_cfg["profile_mode"] = "fresh"
            chrome_cfg["profile_directory"] = ""
            chrome_cfg["display_name"] = ""
            chrome_cfg["email"] = ""
            prof["chrome_profile"] = chrome_cfg
            autopilot.save_json(config.profile_path, prof)
        return {
            "ok": True,
            "message": f"Cleared saved browser cookies/profile in {config.workspace_dir}. Next Start launches a fresh blank browser.",
        }


def update_pipeline_entry(
    config: autopilot.AutopilotConfig,
    lock: threading.Lock,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Update pipeline_stage and crm_notes on matching applied_jobs.json record safely."""
    stage = str(payload.get("pipeline_stage", "")).strip()
    if stage and stage not in PIPELINE_STAGES:
        raise ValueError(f"Unsupported pipeline stage '{stage}'. Allowed: {', '.join(PIPELINE_STAGES)}")
    notes = str(payload.get("crm_notes", "") or "")
    target_job_id = str(payload.get("job_id", "")).strip()
    target_url = str(payload.get("url", "")).strip()
    target_idx = payload.get("index")

    with lock:
        if not config.applied_jobs_path.exists():
            raise FileNotFoundError(f"applied_jobs.json not found at {config.applied_jobs_path}")
        data = autopilot.load_json(config.applied_jobs_path)
        apps: list[dict[str, Any]] = data.get("applications", [])

        matched_rec: dict[str, Any] | None = None
        if isinstance(target_idx, int) and 0 <= target_idx < len(apps):
            cand = apps[target_idx]
            if (not target_job_id or str(cand.get("job_id", "")) == target_job_id) and (
                not target_url or str(cand.get("url", "")) == target_url
            ):
                matched_rec = cand
        if matched_rec is None:
            for rec in reversed(apps):
                if (target_job_id and str(rec.get("job_id", "")) == target_job_id) or (
                    target_url and autopilot.normalize_url(str(rec.get("url", ""))) == autopilot.normalize_url(target_url)
                ):
                    matched_rec = rec
                    break
        if matched_rec is None:
            raise KeyError("Matching application record not found")

        matched_rec["pipeline_stage"] = stage
        matched_rec["crm_notes"] = notes
        matched_rec["crm_updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        data["updated_at"] = matched_rec["crm_updated_at"]
        autopilot.save_json(config.applied_jobs_path, data)
        return {"ok": True, "pipeline_stage": stage, "crm_notes": notes, "job_id": matched_rec.get("job_id", "")}


def block_company_in_profile(
    config: autopilot.AutopilotConfig,
    lock: threading.Lock,
    company_name: str,
) -> dict[str, Any]:
    """Append company_name to exclusions.blocked_companies inside candidate_profile.json safely."""
    comp = str(company_name or "").strip()
    if not comp:
        raise ValueError("company is required")
    with lock:
        prof = (
            autopilot.load_json(config.profile_path)
            if config.profile_path.exists()
            else autopilot._build_fresh_profile_template(config.base_dir)
        )
        excl = dict(prof.get("exclusions") or {})
        blocked = [str(c).strip() for c in (excl.get("blocked_companies") or []) if str(c).strip()]
        if comp.lower() not in {b.lower() for b in blocked}:
            blocked.append(comp)
        excl["blocked_companies"] = blocked
        excl.setdefault("blocked_keywords", [])
        excl.setdefault("company_cooldown_days", 30)
        prof["exclusions"] = excl
        autopilot.save_json(config.profile_path, prof)
        return {"ok": True, "company": comp, "blocked_companies": blocked}


def load_prep_drill_payload(
    config: autopilot.AutopilotConfig,
    job_id: str = "",
    alert_id: str = "",
) -> dict[str, Any]:
    """
    Build JD-grounded 8-10 interview practice Q&As merged with saved local self-ratings
    from logs/prep_practice_state.json for the selected application or interview alert.
    """
    profile = autopilot.load_json(config.profile_path) if config.profile_path.exists() else {}
    applied_data = (
        autopilot.load_json(config.applied_jobs_path)
        if config.applied_jobs_path.exists()
        else {"applications": []}
    )
    apps = list(applied_data.get("applications", []) or [])
    tracker = autopilot.load_json(config.interview_tracker_path) if config.interview_tracker_path.exists() else {}
    alerts = list(tracker.get("alerts", []) or [])
    practice_state = (
        autopilot.load_json(config.prep_practice_state_path)
        if config.prep_practice_state_path.exists()
        else {"ratings": {}}
    )
    ratings_map: dict[str, Any] = dict(practice_state.get("ratings", {}) or {})

    matched_alert = next((a for a in alerts if alert_id and str(a.get("id", "")) == alert_id), None)
    matched_rec = next((r for r in reversed(apps) if job_id and str(r.get("job_id", "")) == job_id), None)
    if matched_alert and matched_rec is None:
        comp_low = str(matched_alert.get("company") or "").lower()
        matched_rec = next((r for r in reversed(apps) if comp_low and comp_low in str(r.get("company", "")).lower()), None)
    if matched_alert is None and matched_rec is None:
        if alerts:
            matched_alert = alerts[-1]
        elif apps:
            matched_rec = apps[-1]

    context = dict(matched_rec or {})
    if not context and matched_alert:
        context = {"company": matched_alert.get("company", ""), "title": matched_alert.get("role", "")}
    alert_info = dict(matched_alert or {})
    if not alert_info and context:
        alert_info = {"company": context.get("company", "Target Company"), "role": context.get("title", profile.get("headline", "Role"))}

    brief_key = str(
        (matched_alert or {}).get("id")
        or (matched_rec or {}).get("job_id")
        or f"{alert_info.get('company', 'general')}_{alert_info.get('role', 'role')}"
    )
    questions = autopilot.build_interview_drill_questions(profile, context, alert_info)
    saved_for_brief = ratings_map.get(brief_key) or {}
    for q in questions:
        entry = saved_for_brief.get(q["id"])
        q["rating"] = (entry.get("rating") if isinstance(entry, dict) else entry) or "Needs Practice"
        if q["rating"] not in {"Needs Practice", "Ready"}:
            q["rating"] = "Needs Practice"

    brief_path_str = str((matched_alert or {}).get("prep_brief_md") or (matched_rec or {}).get("prep_brief_md") or "")
    brief_md = ""
    if brief_path_str:
        bp = Path(brief_path_str)
        if not bp.is_absolute():
            bp = config.workspace_dir / bp
        if bp.is_file():
            brief_md = bp.read_text(encoding="utf-8", errors="replace")

    targets: list[dict[str, str]] = []
    seen_t: set[str] = set()
    for a in reversed(alerts):
        k = f"alert:{a.get('id', '')}"
        if k not in seen_t:
            seen_t.add(k)
            targets.append({"kind": "alert", "id": str(a.get("id", "")), "label": f"[Alert] {a.get('company', '')} — {a.get('role', '')}"})
    for r in reversed(apps[-50:]):
        jid = str(r.get("job_id", ""))
        k = f"job:{jid}"
        if jid and k not in seen_t:
            seen_t.add(k)
            targets.append({"kind": "job", "id": jid, "label": f"{r.get('company', '')} — {r.get('title', '')}"})

    ready_count = sum(1 for q in questions if q["rating"] == "Ready")
    return {
        "brief_key": brief_key,
        "company": str(alert_info.get("company") or context.get("company") or "General Prep"),
        "role": str(alert_info.get("role") or context.get("title") or profile.get("headline") or "Target Role"),
        "alert": matched_alert,
        "questions": questions,
        "ready_count": ready_count,
        "total_count": len(questions),
        "prep_brief_md": brief_md,
        "targets": targets,
    }


def save_prep_rating(
    config: autopilot.AutopilotConfig,
    lock: threading.Lock,
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Persist 'Needs Practice' / 'Ready' toggle locally inside logs/prep_practice_state.json."""
    brief_key = str(payload.get("brief_key") or "").strip()
    question_id = str(payload.get("question_id") or "").strip()
    rating = str(payload.get("rating") or "").strip()
    if rating not in {"Needs Practice", "Ready"}:
        raise ValueError("rating must be 'Needs Practice' or 'Ready'")
    if not brief_key or not question_id:
        raise ValueError("brief_key and question_id are required")

    with lock:
        state = (
            autopilot.load_json(config.prep_practice_state_path)
            if config.prep_practice_state_path.exists()
            else {"ratings": {}}
        )
        ratings = dict(state.get("ratings") or {})
        brief_map = dict(ratings.get(brief_key) or {})
        now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
        brief_map[question_id] = {"rating": rating, "updated_at": now_iso}
        ratings[brief_key] = brief_map
        state["ratings"] = ratings
        state["updated_at"] = now_iso
        autopilot.save_json(config.prep_practice_state_path, state)
        return {"ok": True, "brief_key": brief_key, "question_id": question_id, "rating": rating}


_SHARED_CSS = """
  :root {
    --bg: #0b1020; --card: #131a2e; --card-alt: #18223b; --border: #263354;
    --text: #e6ecf7; --muted: #93a3c4; --accent: #4f8cff; --ok: #22c55e;
    --warn: #f59e0b; --bad: #ef4444;
  }
  * { box-sizing: border-box; }
  html, body { max-width: 100%; overflow-x: hidden; }
  body { margin: 0; font-family: "Segoe UI", -apple-system, BlinkMacSystemFont, sans-serif; background: var(--bg); color: var(--text); -webkit-font-smoothing: antialiased; }
  header { padding: 14px 20px; border-bottom: 1px solid var(--border); display: flex; flex-wrap: wrap; gap: 12px; justify-content: space-between; align-items: center; background: #0f1629; max-width: 100%; }
  h1 { margin: 0; font-size: 18px; font-weight: 700; line-height: 1.25; }
  nav.top-nav { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 8px; max-width: 100%; }
  nav.top-nav a { color: var(--text); padding: 9px 12px; min-height: 44px; display: inline-flex; align-items: center; border-radius: 8px; border: 1px solid var(--border); background: var(--card-alt); font-size: 13px; text-decoration: none; white-space: nowrap; }
  nav.top-nav a.active { background: var(--accent); border-color: var(--accent); color: #fff; font-weight: 600; }
  .pill { display: inline-flex; align-items: center; gap: 6px; padding: 6px 11px; min-height: 36px; border-radius: 999px; font-size: 12px; font-weight: 600; background: var(--card-alt); border: 1px solid var(--border); max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .ok { color: var(--ok); border-color: rgba(34,197,94,0.4); }
  .bad { color: var(--bad); border-color: rgba(239,68,68,0.4); }
  .warn { color: var(--warn); border-color: rgba(245,158,11,0.4); }
  main { padding: 16px 20px 84px; max-width: 1440px; width: 100%; margin: 0 auto; display: grid; gap: 16px; }
  .grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(195px, 1fr)); gap: 12px; min-width: 0; }
  .grid-3 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; min-width: 0; }
  .grid-2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: 12px; min-width: 0; }
  .crm-scroll { overflow-x: auto; max-height: 680px; width: 100%; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; min-width: 0; max-width: 100%; }
  .card h2 { margin: 0 0 10px; font-size: 13px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.6px; }
  .metric { font-size: 21px; font-weight: 700; word-break: break-word; }
  .sub { font-size: 12.5px; color: var(--muted); margin-top: 4px; word-break: break-word; overflow-wrap: anywhere; }
  .bar { height: 7px; border-radius: 4px; background: #1e2944; margin-top: 8px; overflow: hidden; }
  .bar > span { display: block; height: 100%; background: var(--accent); }
  .tabs { display: flex; gap: 8px; flex-wrap: wrap; }
  button, select, input, textarea { font-family: inherit; font-size: 14px; color: var(--text); background: var(--card-alt); border: 1px solid var(--border); border-radius: 8px; padding: 9px 12px; min-height: 44px; max-width: 100%; touch-action: manipulation; }
  button { cursor: pointer; font-weight: 600; }
  button:hover { border-color: var(--accent); }
  button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
  button.start { background: #15803d; border-color: #22c55e; color: #fff; }
  button.stop { background: #991b1b; border-color: #ef4444; color: #fff; }
  .controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 10px; max-width: 100%; min-width: 0; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid var(--border); vertical-align: top; word-break: break-word; overflow-wrap: anywhere; }
  th { color: var(--muted); font-weight: 600; position: sticky; top: 0; background: var(--card); z-index: 2; }
  a { color: #7cb2ff; text-decoration: none; }
  a:hover { text-decoration: underline; }
  .btn-row { display: flex; flex-wrap: wrap; gap: 8px; }
  .mini { padding: 8px 11px; min-height: 44px; font-size: 13px; }
  .toast { position: fixed; right: 16px; bottom: 82px; background: #1c2c4d; border: 1px solid var(--accent); padding: 11px 15px; border-radius: 8px; display: none; font-size: 13.5px; z-index: 99; max-width: calc(100vw - 32px); }
  .hidden { display: none !important; }
  .alert-item { padding: 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--card-alt); margin-bottom: 8px; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; align-items: center; min-width: 0; max-width: 100%; }
  .alert-item > div { min-width: 0; max-width: 100%; }
  .gate-banner { border: 2px solid var(--warn); background: rgba(245, 158, 11, 0.14); border-radius: 10px; padding: 14px 16px; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 12px; align-items: center; max-width: 100%; }
  .onboard-banner { border: 2px solid var(--accent); background: rgba(79, 140, 255, 0.12); border-radius: 10px; padding: 14px 16px; display: grid; gap: 10px; max-width: 100%; }
  .drop-picker { border: 2px dashed var(--accent); border-radius: 10px; padding: 12px; background: rgba(79, 140, 255, 0.08); display: flex; flex-wrap: wrap; gap: 10px; align-items: center; width: 100%; }
  .drop-picker input[type="file"] { flex: 1 1 220px; min-width: 0; width: 100%; padding: 8px; }
  label.field { display: flex; flex-direction: column; gap: 5px; font-size: 12.5px; color: var(--muted); min-width: 0; }
  label.field input, label.field select, label.field textarea { color: var(--text); width: 100%; min-width: 0; }
  .mobile-dock { display: none; }

  @media (max-width: 768px) {
    header { padding: 12px 12px; gap: 10px; }
    header > div { width: 100%; min-width: 0; }
    h1 { font-size: 16.5px; }
    nav.top-nav { gap: 6px; }
    nav.top-nav a { padding: 8px 10px; font-size: 12.5px; min-height: 40px; flex: 1 1 auto; justify-content: center; }
    header .controls { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; width: 100%; }
    header .controls .pill { grid-column: 1 / -1; justify-content: flex-start; }
    main { padding: 10px 10px 92px; gap: 12px; }
    .grid-4, .grid-3, .grid-2 { grid-template-columns: 1fr; }
    .crm-scroll { overflow-x: visible; max-height: none; }
    button, select, input, textarea { font-size: 16px; min-height: 46px; width: 100%; }
    .btn-row button, .tabs button, .controls button { width: auto; flex: 1 1 calc(50% - 6px); min-width: 0; }
    .crm-table thead { display: none; }
    .crm-table, .crm-table tbody, .crm-table tr, .crm-table td { display: block; width: 100%; min-width: 0; }
    .crm-table tr { background: var(--card-alt); border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; margin-bottom: 12px; }
    .crm-table td { border-bottom: 1px solid rgba(38,51,84,0.6); padding: 8px 0; }
    .crm-table td:last-child { border-bottom: none; }
    .crm-table td::before { content: attr(data-label); display: block; font-size: 11px; text-transform: uppercase; color: var(--muted); font-weight: 700; margin-bottom: 4px; }
    .mobile-dock { position: fixed; left: 0; right: 0; bottom: 0; z-index: 90; background: #0f1629; border-top: 1px solid var(--border); padding: 8px 8px calc(8px + env(safe-area-inset-bottom)); display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 6px; }
    .mobile-dock button, .mobile-dock a button { width: 100%; min-height: 44px; padding: 6px 4px; font-size: 12px; }
  }
"""

_LOGIN_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Mobile PIN Login — Job Pilot</title>
<style>""" + _SHARED_CSS + """
  .login-wrap { min-height: 92vh; display: flex; align-items: center; justify-content: center; padding: 16px; }
  .login-box { width: 100%; max-width: 390px; background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 22px; }
</style>
</head>
<body>
<div class="login-wrap">
  <div class="login-box">
    <h1 style="margin-bottom:6px">Job Pilot Remote Access</h1>
    <p class="sub" style="margin-bottom:16px">Enter the PIN printed in your terminal to unlock the dashboard.</p>
    <form onsubmit="submitPin(event)">
      <label class="field" style="margin-bottom:12px">Access PIN
        <input id="pin-input" type="password" inputmode="numeric" autocomplete="one-time-code" placeholder="Enter PIN" required autofocus />
      </label>
      <button type="submit" class="primary" style="width:100%">Unlock Dashboard</button>
    </form>
    <div id="err" class="sub" style="color:var(--bad); margin-top:10px"></div>
  </div>
</div>
<script>
async function submitPin(e) {
  e.preventDefault();
  const pin = document.getElementById('pin-input').value.trim();
  const resp = await fetch('/api/auth/login', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ pin })
  });
  const data = await resp.json();
  if (resp.ok && data.ok) { window.location.href = '/'; }
  else { document.getElementById('err').textContent = data.error || 'Invalid PIN'; }
}
</script>
</body>
</html>
"""

_DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Job Pilot CRM Dashboard</title>
<style>""" + _SHARED_CSS + """</style>
</head>
<body>
<header>
  <div>
    <h1>Job Application Autopilot CRM</h1>
    <div class="sub" id="ws-meta">Loading workspace...</div>
    <nav class="top-nav">
      <a href="/" class="active">Dashboard &amp; CRM</a>
      <a href="/analytics">Analytics</a>
      <a href="/prep">Interview Prep</a>
      <a href="/profile">Profile &amp; Resume</a>
      <a href="/export-template">Template ZIP</a>
    </nav>
  </div>
  <div class="controls" style="margin:0">
    <span class="pill" id="chrome-pill">Chrome: ...</span>
    <span class="pill" id="run-pill">state: ...</span>
    <span class="pill" id="pid-pill">PID: ...</span>
    <button class="start" onclick="controlDaemon('start')">Start</button>
    <button class="stop" onclick="controlDaemon('stop')">Stop</button>
    <button onclick="loadState()">Refresh</button>
  </div>
</header>
<main>
  <section id="onboard-banner" class="onboard-banner hidden"></section>
  <section id="human-gate-banner" class="gate-banner hidden"></section>
  <section class="grid-4" id="quota-cards"></section>
  <section class="grid-4" id="telemetry-cards"></section>

  <section class="card" id="mobile-queue-card">
    <h2>Mobile App Queue (LinkedIn / Naukri / Indeed Apps &amp; Chrome)</h2>
    <div class="controls" id="mobile-quick-links"></div>
    <div id="mobile-queue-list" class="sub">Tap Scan Now (or run Start) to queue jobs with tailored PDFs &amp; 1-tap App Apply links.</div>
  </section>

  <section class="card" id="alerts-card">
    <h2>Interview &amp; Assessment Alerts</h2>
    <div id="alerts-list" class="sub">No invites or assessments detected yet.</div>
  </section>

  <section class="card">
    <div class="tabs" style="margin-bottom:12px;">
      <button class="primary" id="tab-btn-crm" onclick="showTab('crm')">Pipeline CRM</button>
      <button id="tab-btn-outreach" onclick="showTab('outreach')">Hiring Manager Outreach</button>
      <button id="tab-btn-followups" onclick="showTab('followups')">Day 3/7 Follow-Up Drafts</button>
    </div>

    <div id="panel-crm">
      <div class="controls">
        <input id="search-box" type="text" placeholder="Search company, role, location..." oninput="renderCrm()" style="min-width:0; flex:1 1 200px" />
        <select id="stage-filter" onchange="renderCrm()"><option value="">All Stages</option></select>
        <span class="sub" id="crm-count"></span>
      </div>
      <div class="crm-scroll">
        <table class="crm-table">
          <thead>
            <tr>
              <th>Company &amp; Role</th>
              <th>Portal / City</th>
              <th>Score / Status</th>
              <th>Documents</th>
              <th>Outreach Copy</th>
              <th>Pipeline Stage &amp; Notes</th>
            </tr>
          </thead>
          <tbody id="crm-tbody"></tbody>
        </table>
      </div>
    </div>

    <div id="panel-outreach" class="hidden"><div id="outreach-list" class="sub">No hiring manager outreach items queued yet.</div></div>
    <div id="panel-followups" class="hidden"><div id="followups-list" class="sub">No Day 3/7 follow-up drafts due yet.</div></div>
  </section>
</main>
<div class="mobile-dock">
  <button class="start" onclick="controlDaemon('start')">Start</button>
  <button class="stop" onclick="controlDaemon('stop')">Stop</button>
  <a href="/profile"><button type="button">Profile</button></a>
  <button onclick="loadState()">Refresh</button>
</div>
<div class="toast" id="toast"></div>
<script>
let STATE = null;
function esc(v) { return String(v || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.style.display = 'block';
  clearTimeout(window.__tTimer);
  window.__tTimer = setTimeout(() => { el.style.display = 'none'; }, 2600);
}
async function copyText(txt, label) {
  const val = String(txt || '');
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(val);
      showToast('Copied ' + label);
      return;
    }
  } catch (_) {}
  try {
    const ta = document.createElement('textarea');
    ta.value = val;
    ta.setAttribute('readonly', '');
    ta.style.position = 'fixed';
    ta.style.top = '-9999px';
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    showToast(ok ? ('Copied ' + label) : 'Copy blocked by browser');
  } catch (_) {
    showToast('Copy unavailable in browser context');
  }
}
function showTab(name) {
  for (const k of ['crm', 'outreach', 'followups']) {
    document.getElementById('panel-' + k).classList.toggle('hidden', k !== name);
    document.getElementById('tab-btn-' + k).classList.toggle('primary', k === name);
  }
}
async function controlDaemon(action) {
  showToast((action === 'start' ? 'Starting' : 'Stopping') + ' autopilot...');
  const resp = await fetch('/api/daemon/' + action, { method: 'POST' });
  const data = await resp.json();
  showToast(data.message || (data.ok ? 'Done' : 'Error'));
  await loadState();
}
async function resolveHumanGate(decision) {
  const resp = await fetch('/api/human-gate', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ decision })
  });
  const data = await resp.json();
  showToast(data.message || ('Sent ' + decision));
  await loadState();
}
async function savePipeline(idx) {
  const rec = STATE.applications.find(a => a.index === idx);
  if (!rec) return;
  const stage = document.getElementById('stg-' + idx).value;
  const notes = document.getElementById('note-' + idx).value;
  const resp = await fetch('/api/pipeline', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ index: idx, job_id: rec.job_id, url: rec.url, pipeline_stage: stage, crm_notes: notes })
  });
  const data = await resp.json();
  if (data.ok) { rec.pipeline_stage = stage; rec.crm_notes = notes; showToast('Saved pipeline for ' + rec.company); }
  else { showToast('Save error: ' + (data.error || resp.status)); }
}
function renderOnboardingBanner() {
  const box = document.getElementById('onboard-banner');
  const pe = (STATE && STATE.profile_editor) || {};
  if (pe.exists && pe.resume_exists && (pe.name || pe.email)) {
    box.classList.add('hidden');
    box.innerHTML = '';
    return;
  }
  box.classList.remove('hidden');
  box.innerHTML = `
    <div>
      <span class="pill">FIRST-TIME SETUP (ISOLATED WORKSPACE)</span>
      <strong style="display:block; margin-top:6px;">Choose your Resume PDF from Phone Storage, Media/Documents Picker, or Computer</strong>
      <div class="sub" style="color:var(--text)">Your resume &amp; profile are saved privately inside <code>${esc(STATE.workspace_dir)}</code> (never shared across projects).</div>
    </div>
    <div class="drop-picker">
      <input id="home-resume-file" type="file" accept=".pdf,application/pdf,application/octet-stream" onchange="quickSetupFromHome()" />
      <button class="primary" onclick="quickSetupFromHome()">Parse &amp; Save Profile</button>
      <a href="/profile"><button type="button">Full Profile Editor</button></a>
    </div>`;
}
async function quickSetupFromHome() {
  const fInput = document.getElementById('home-resume-file');
  if (!fInput || !fInput.files.length) { showToast('Select a resume PDF first'); return; }
  const fd = new FormData(); fd.append('resume', fInput.files[0]);
  showToast('Uploading & parsing resume...');
  const resp = await fetch('/api/profile/parse-resume', { method: 'POST', body: fd });
  const data = await resp.json();
  if (!data.ok) { showToast('Error: ' + (data.error || resp.status)); return; }
  const p = data.parsed || {};
  const saveResp = await fetch('/api/profile/save', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({
      name: p.name || '', email: p.email || '', phone: p.phone || '',
      domain: p.domain || 'General', headline: p.headline || 'Specialist',
      years_of_experience: p.years_of_experience ?? 3, city: p.city || '',
      target_locations: p.city || '', target_roles: p.headline || '',
      skills: (p.skills || []).join(', '), certifications: (p.certifications || []).join(', '),
      selected_projects: (p.selected_projects || []).join(', '), experience_summary: p.summary || ''
    })
  });
  const sv = await saveResp.json();
  showToast(sv.ok ? 'Resume saved & profile ready! Review in Profile tab.' : ('Save error: ' + (sv.error || saveResp.status)));
  await loadState();
}
function renderHumanGateBanner() {
  const box = document.getElementById('human-gate-banner');
  const hg = STATE.human_gate || {};
  if (!hg.active) { box.classList.add('hidden'); box.innerHTML = ''; return; }
  box.classList.remove('hidden');
  const vncUrl = `${window.location.protocol}//${window.location.hostname}:6080/vnc.html`;
  box.innerHTML = `
    <div style="flex:1; min-width:220px;">
      <span class="pill warn">ACTION NEEDED IN CHROME</span>
      <strong style="display:block; margin-top:6px;">${esc(hg.title || 'CAPTCHA / OTP Pause')}</strong>
      <div class="sub" style="color:var(--text)">${esc(hg.message || 'Complete verification in Chrome, then tap Resolved.')}</div>
    </div>
    <div class="btn-row">
      <a href="${esc(vncUrl)}" target="_blank"><button class="mini" type="button">Open Web Browser (noVNC)</button></a>
      <button class="mini start" onclick="resolveHumanGate('CONTINUE')">Resolved — Continue</button>
      <button class="mini" onclick="resolveHumanGate('SKIP')">Skip Job</button>
      <button class="mini stop" onclick="resolveHumanGate('STOP')">Stop</button>
    </div>`;
}
function renderQuotas() {
  const box = document.getElementById('quota-cards');
  const q = STATE.daily_quota || {};
  const sc = STATE.summary_counts || {};
  let cards = Object.entries(q).map(([plat, st]) => {
    const pct = st.cap ? Math.min(100, Math.round((st.used / st.cap) * 100)) : 0;
    return `<div class="card"><h2>${esc(plat)} Daily Quota</h2><div class="metric">${st.remaining} / ${st.cap} left</div><div class="sub">${st.used} submitted today</div><div class="bar"><span style="width:${pct}%"></span></div></div>`;
  });
  cards.unshift(`<div class="card"><h2>Applications Overview</h2><div class="metric">${sc.submitted || 0} Submitted</div><div class="sub">Total ${sc.total || 0} | Pending ${sc.pending || 0} | Skipped ${sc.skipped || 0}</div></div>`);
  box.innerHTML = cards.join('');
}
function renderTelemetrySummary() {
  const box = document.getElementById('telemetry-cards');
  const an = STATE.analytics || {};
  const ov = an.overall || {};
  const cmp = an.ats_comparison || {};
  const topPortal = (an.by_portal || [])[0] || {};
  const topVar = (an.by_resume_variant || [])[0] || {};
  box.innerHTML = [
    `<div class="card"><h2>Response Rate</h2><div class="metric">${ov.response_rate || 0}%</div><div class="sub">${ov.responded || 0} responded of ${ov.total_applied || 0} applied (<a href="/analytics">Full Analytics</a>)</div></div>`,
    `<div class="card"><h2>Assessment &amp; Interviews</h2><div class="metric">${ov.assessment_rate || 0}% / ${ov.interview_rate || 0}%</div><div class="sub">${ov.assessments || 0} assessments · ${ov.interviews || 0} interviews · ${ov.offers || 0} offers</div></div>`,
    `<div class="card"><h2>ATS Score vs Outcome</h2><div class="metric">${cmp.shortlisted_avg_score || 0}% vs ${cmp.unreturned_avg_score || 0}%</div><div class="sub">Shortlisted (${cmp.shortlisted_count || 0}) vs Unreturned (${cmp.unreturned_count || 0})</div></div>`,
    `<div class="card"><h2>Top Portal &amp; Variant</h2><div class="metric">${esc(topPortal.label || 'linkedin')} (${topPortal.total || 0})</div><div class="sub">Variant: ${esc(topVar.label || 'resume.pdf')} (${topVar.total || 0})</div></div>`
  ].join('');
}
function renderAlerts() {
  const box = document.getElementById('alerts-list');
  const alerts = STATE.alerts || [];
  if (!alerts.length) { box.innerHTML = '<div class="sub">No assessment links or interview invites detected yet.</div>'; return; }
  box.innerHTML = alerts.slice(0, 12).map(a => {
    const linkTarget = a.meeting_url || a.link;
    const linkBtn = linkTarget ? `<a href="${esc(linkTarget)}" target="_blank"><button class="mini">Open Link</button></a>` : '';
    const briefBtn = a.prep_brief_rel ? `<a href="/artifact?path=${encodeURIComponent(a.prep_brief_rel)}" target="_blank"><button class="mini">Prep Brief</button></a>` : '';
    const drillBtn = `<a href="/prep?alert_id=${encodeURIComponent(a.id || '')}"><button class="mini primary">Prep Drill</button></a>`;
    const icsBtn = `<a href="/api/interview/ics?id=${encodeURIComponent(a.id || '')}"><button class="mini">Download .ics</button></a>`;
    const whenTxt = a.scheduled_at ? ` | Interview: ${esc(a.scheduled_at)}` : (a.deadline_at ? ` | Deadline: ${esc(a.deadline_at)}` : '');
    return `<div class="alert-item"><div><span class="pill warn">${esc(a.category)} (${esc(a.platform)})</span> <strong>${esc(a.company)}</strong> — ${esc(a.role)}<div class="sub">${esc(a.subject)}${whenTxt} | Detected: ${esc(a.detected_at)}</div></div><div class="btn-row">${linkBtn}${drillBtn}${icsBtn}${briefBtn}</div></div>`;
  }).join('');
}
async function blockCompany(idx) {
  const rec = (STATE.applications || []).find(a => a.index === idx);
  if (!rec || !rec.company) return;
  const resp = await fetch('/api/exclusions/block-company', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ company: rec.company })
  });
  const data = await resp.json();
  if (data.ok) showToast('Blocked future jobs from ' + rec.company);
  else showToast('Block failed: ' + (data.error || resp.status));
}
function renderCrm() {
  const q = (document.getElementById('search-box').value || '').toLowerCase();
  const stFilter = document.getElementById('stage-filter').value;
  const rows = (STATE.applications || []).filter(r => (!stFilter || r.pipeline_stage === stFilter) && (!q || (r.company + ' ' + r.title + ' ' + r.location + ' ' + r.source + ' ' + r.status).toLowerCase().includes(q)));
  document.getElementById('crm-count').textContent = `Showing ${rows.length} of ${(STATE.applications || []).length}`;
  const stages = [''].concat(STATE.stages || []);
  document.getElementById('crm-tbody').innerHTML = rows.slice(0, 150).map(r => {
    const docs = [
      r.resume_rel ? `<a href="/artifact?path=${encodeURIComponent(r.resume_rel)}" target="_blank">Resume</a>` : '',
      r.cover_rel ? `<a href="/artifact?path=${encodeURIComponent(r.cover_rel)}" target="_blank">Cover</a>` : '',
      r.prep_brief_rel ? `<a href="/artifact?path=${encodeURIComponent(r.prep_brief_rel)}" target="_blank">Prep Brief</a>` : '',
      r.job_id ? `<a href="/prep?job_id=${encodeURIComponent(r.job_id)}">Prep Drill</a>` : ''
    ].filter(Boolean).join(' · ') || '<span class="sub">—</span>';
    const atsBadge = (r.ats_score_before != null && r.ats_score_after != null)
      ? `<div class="sub">ATS ${esc(r.ats_score_before)}% -&gt; ${esc(r.ats_score_after)}%</div>` : '';
    const opts = stages.map(s => `<option value="${esc(s)}" ${r.pipeline_stage === s ? 'selected' : ''}>${esc(s || '(Select)')}</option>`).join('');
    return `<tr>
      <td data-label="Company & Role"><a href="${esc(r.tracking_url)}" target="_blank"><strong>${esc(r.company)}</strong></a><div>${esc(r.title)}</div><div class="sub">${esc(r.applied_at)}</div></td>
      <td data-label="Portal / City"><div>${esc(r.source)}</div><div class="sub">${esc(r.location)}</div></td>
      <td data-label="Score / Status"><div>${esc(r.match_score)}%</div>${atsBadge}<div class="sub">${esc(r.status)}</div></td>
      <td data-label="Documents">${docs}</td>
      <td data-label="Outreach Copy"><div class="btn-row">
        ${r.linkedin_note ? `<button class="mini" onclick="copyById('li', ${r.index})">Copy LinkedIn Note</button>` : ''}
        ${r.cold_email_body ? `<button class="mini" onclick="copyById('em', ${r.index})">Copy Cold Email</button>` : ''}
        <button class="mini stop" onclick="blockCompany(${r.index})">Block Company</button>
      </div></td>
      <td data-label="Pipeline Stage & Notes"><div class="controls" style="margin:0; gap:6px">
        <select id="stg-${r.index}">${opts}</select>
        <input id="note-${r.index}" type="text" placeholder="Interview notes..." value="${esc(r.crm_notes)}" />
        <button class="mini primary" onclick="savePipeline(${r.index})">Save</button>
      </div></td>
    </tr>`;
  }).join('');
}
function copyById(kind, idx) {
  const rec = (STATE.applications || []).find(a => a.index === idx);
  if (!rec) return;
  if (kind === 'li') copyText(rec.linkedin_note, 'LinkedIn note');
  else copyText('Subject: ' + rec.cold_email_subject + '\\n\\n' + rec.cold_email_body, 'cold email draft');
}
function renderOutreach() {
  const items = STATE.outreach_items || [];
  const box = document.getElementById('outreach-list');
  if (!items.length) { box.innerHTML = '<div class="sub">No hiring manager outreach queued yet.</div>'; return; }
  box.innerHTML = items.slice(0, 60).map((it, i) => `
    <div class="alert-item">
      <div style="flex:1"><strong>${esc(it.company)}</strong> — ${esc(it.title)}
        <div class="sub">Recruiter: ${esc(it.recruiter_name || 'Hiring Team')} ${it.recruiter_email ? '| ' + esc(it.recruiter_email) : ''} ${it.recruiter_linkedin ? '| ' + esc(it.recruiter_linkedin) : ''}</div>
      </div>
      <div class="btn-row"><button class="mini" onclick="copyOutreach(${i}, 'li')">Copy LinkedIn Note</button><button class="mini" onclick="copyOutreach(${i}, 'em')">Copy Cold Email</button></div>
    </div>`).join('');
}
function copyOutreach(idx, kind) {
  const it = (STATE.outreach_items || [])[idx];
  if (!it) return;
  if (kind === 'li') copyText(it.linkedin_connection_note, 'LinkedIn note');
  else { const em = it.cold_email_draft || {}; copyText('Subject: ' + (em.subject || '') + '\\n\\n' + (em.body || ''), 'cold email'); }
}
function renderFollowups() {
  const drafts = STATE.followup_drafts || [];
  const box = document.getElementById('followups-list');
  if (!drafts.length) { box.innerHTML = '<div class="sub">No Day 3/7 follow-up drafts generated yet.</div>'; return; }
  box.innerHTML = drafts.slice(0, 60).map((d, i) => `
    <div class="alert-item">
      <div style="flex:1"><span class="pill">${esc('Day ' + d.day_offset)}</span> <strong>${esc(d.company)}</strong> — ${esc(d.title)}
        <div class="sub">To: ${esc(d.recruiter_email)} | Gmail Draft: ${d.gmail_draft_saved ? 'Saved' : 'Local Ready'}</div>
      </div>
      <div class="btn-row"><button class="mini primary" onclick="copyFollowup(${i})">Copy Follow-Up</button></div>
    </div>`).join('');
}
function renderMobileQueue() {
  const mq = STATE.mobile_app_queue || {};
  const qBox = document.getElementById('mobile-quick-links');
  const lBox = document.getElementById('mobile-queue-list');
  const quick = mq.quick_search_links || [];
  qBox.innerHTML = quick.map(q =>
    `<a href="${esc(q.url)}" target="_blank"><button type="button" class="mini">${esc(q.app_label)}</button></a>`
  ).join('') + `<button type="button" class="mini primary" onclick="scanMobileQueueNow()">Scan &amp; Build App Queue Now</button>`;

  const items = mq.items || [];
  if (!items.length) {
    lBox.innerHTML = '<div class="sub">No queued mobile-app jobs right now. Use the LinkedIn / Naukri / Indeed App buttons above or tap Scan Now.</div>';
    return;
  }
  lBox.innerHTML = items.map((it, i) => {
    const docLinks = [
      it.resume_rel ? `<a href="/artifact?path=${encodeURIComponent(it.resume_rel)}" target="_blank"><button type="button" class="mini">Tailored Resume</button></a>` : '',
      it.cover_rel ? `<a href="/artifact?path=${encodeURIComponent(it.cover_rel)}" target="_blank"><button type="button" class="mini">Cover PDF</button></a>` : '',
      it.prep_brief_rel ? `<a href="/artifact?path=${encodeURIComponent(it.prep_brief_rel)}" target="_blank"><button type="button" class="mini">Prep Brief</button></a>` : ''
    ].join('');
    return `<div class="alert-item">
      <div style="flex:1">
        <span class="pill ok">${esc(it.app_label || 'Mobile App')} · ${esc(it.match_score)}%</span>
        <strong style="display:block; margin-top:4px">${esc(it.company)} — ${esc(it.title)}</strong>
        <div class="sub">${esc(it.location)}${it.ats_score_after != null ? ` | ATS: ${esc(it.ats_score_after)}%` : ''} | Status: ${esc(it.status)}</div>
      </div>
      <div class="btn-row">
        <a href="${esc(it.deep_link_url || it.url)}" target="_blank" onclick="notifyOpenApp('${esc(it.id)}', '${esc(it.deep_link_url || it.url)}')"><button type="button" class="mini primary">Open in ${esc(it.app_label || 'App')}</button></a>
        <button type="button" class="mini" onclick="copyMobAnswers(${i})">Copy Answers</button>
        ${docLinks}
        <button type="button" class="mini start" onclick="markMobileQueue('${esc(it.id)}', 'APPLIED')">Mark Applied in App</button>
        <button type="button" class="mini stop" onclick="markMobileQueue('${esc(it.id)}', 'SKIPPED')">Skip</button>
      </div>
    </div>`;
  }).join('');
}
function copyMobAnswers(idx) {
  const it = ((STATE.mobile_app_queue || {}).items || [])[idx];
  if (it && it.screening_copy) copyText(it.screening_copy, 'screening answers');
}
async function notifyOpenApp(itemId, url) {
  try {
    const it = ((STATE.mobile_app_queue || {}).items || []).find(x => x.id === itemId);
    if (it && it.screening_copy) copyText(it.screening_copy, 'screening answers');
    await fetch('/api/mobile/open-app', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ id: itemId, url })
    });
  } catch (_) {}
}
async function scanMobileQueueNow() {
  showToast('Scanning recent jobs & tailoring PDFs...');
  const resp = await fetch('/api/mobile/scan-now', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}' });
  const data = await resp.json();
  showToast(data.ok ? `Queue ready: ${data.newly_queued} new (${data.total_queue} total)` : ('Scan error: ' + (data.error || resp.status)));
  await loadState();
}
async function markMobileQueue(itemId, action) {
  const resp = await fetch('/api/mobile/mark-applied', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ id: itemId, action })
  });
  const data = await resp.json();
  showToast(data.ok ? (action === 'APPLIED' ? 'Recorded as Applied in CRM!' : 'Skipped') : ('Error: ' + (data.error || resp.status)));
  await loadState();
}
function copyFollowup(idx) { const d = (STATE.followup_drafts || [])[idx]; if (d) copyText('Subject: ' + d.subject + '\\n\\n' + d.body, 'Day ' + d.day_offset + ' follow-up'); }
async function loadState() {
  const resp = await fetch('/api/state');
  if (resp.status === 401) { window.location.href = '/login'; return; }
  STATE = await resp.json();
  document.getElementById('ws-meta').textContent = `${STATE.candidate_name} · ${STATE.platform} · workspace: ${STATE.user_name}`;
  document.getElementById('chrome-pill').textContent = 'Chrome: ' + (STATE.chrome_profile_label || 'Default');
  const runPill = document.getElementById('run-pill');
  runPill.textContent = 'run_state: ' + STATE.run_state;
  runPill.className = 'pill ' + (STATE.run_state === 'RUNNING' ? 'ok' : 'bad');
  const pidPill = document.getElementById('pid-pill');
  pidPill.textContent = 'PID: ' + (STATE.daemon_pid || 'None') + (STATE.daemon_alive ? ' (ALIVE)' : ' (STOPPED)');
  pidPill.className = 'pill ' + (STATE.daemon_alive ? 'ok' : 'warn');

  const filterSel = document.getElementById('stage-filter');
  const curVal = filterSel.value;
  filterSel.innerHTML = '<option value="">All Stages</option>' + (STATE.stages || []).map(s => `<option value="${esc(s)}">${esc(s)}</option>`).join('');
  filterSel.value = curVal;

  renderOnboardingBanner(); renderHumanGateBanner(); renderQuotas(); renderTelemetrySummary(); renderMobileQueue(); renderAlerts(); renderCrm(); renderOutreach(); renderFollowups();
}
loadState();
setInterval(loadState, 15000);
</script>
</body>
</html>
"""

_PROFILE_EDITOR_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Profile &amp; Resume Editor — Job Pilot</title>
<style>""" + _SHARED_CSS + """</style>
</head>
<body>
<header>
  <div>
    <h1>Browser Profile &amp; Resume Editor</h1>
    <div class="sub" id="ws-meta">Configure settings from desktop or mobile without editing JSON.</div>
    <nav class="top-nav">
      <a href="/">Dashboard &amp; CRM</a>
      <a href="/analytics">Analytics</a>
      <a href="/prep">Interview Prep</a>
      <a href="/profile" class="active">Profile &amp; Resume</a>
      <a href="/export-template">Template ZIP</a>
    </nav>
  </div>
  <div class="controls" style="margin:0">
    <button class="primary" onclick="saveProfile()">Save Profile</button>
  </div>
</header>
<main>
  <section class="card">
    <h2>1. Choose Resume PDF from Device / Phone Media Library / Files</h2>
    <div class="drop-picker">
      <input id="resume-file" type="file" accept=".pdf,application/pdf,application/octet-stream" onchange="uploadResume()" />
      <button class="primary" onclick="uploadResume()">Upload &amp; Parse Resume</button>
    </div>
    <div class="sub" id="resume-status" style="margin-top:8px">Tap Choose File to open your phone Media / Document Library or computer Downloads — auto-fills Name, Email, Domain, Skills, Certifications, and Projects locally in this workspace.</div>
  </section>

  <section class="card">
    <h2>2. Personal, Industry Domain &amp; Browser Setup</h2>
    <div class="grid-2">
      <label class="field">Full Name<input id="f-name" type="text" /></label>
      <label class="field">Email Address<input id="f-email" type="email" /></label>
      <label class="field">Phone Number<input id="f-phone" type="tel" /></label>
      <label class="field">Industry Domain
        <select id="f-domain">
          <option>IT / Software</option><option>Healthcare</option><option>Finance &amp; Accounting</option>
          <option>Human Resources</option><option>Sales &amp; Marketing</option><option>Engineering &amp; Operations</option><option>General</option>
        </select>
      </label>
      <label class="field">Target Headline / Current Role<input id="f-headline" type="text" /></label>
      <label class="field">Years of Experience<input id="f-years" type="number" min="0" max="50" /></label>
      <label class="field">Current City<input id="f-city" type="text" /></label>
      <label class="field">Browser App (Detected on This Device)
        <select id="f-browser-select" onchange="pickBrowserApp()"></select>
      </label>
      <label class="field">Browser Executable Path (optional / auto)<input id="f-chrome-exe" type="text" placeholder="Auto-detect Chrome / Chromium" /></label>
      <label class="field">Browser Profile Mode
        <select id="f-chrome-select" onchange="pickChromeProfile()"></select>
      </label>
      <label class="field">Browser Profile Label (optional)<input id="f-chrome-name" type="text" placeholder="e.g. Personal / Work" /></label>
      <label class="field">Google / Portal Login Email (optional)<input id="f-chrome-email" type="email" /></label>
    </div>
    <div class="controls" style="margin-top:12px">
      <button type="button" class="stop" onclick="resetBrowserSession()">Reset Browser Profile / Start Blank Sign-In</button>
      <span class="sub">Clearing the browser profile affects only this workspace so a new user can sign in from scratch.</span>
    </div>
  </section>

  <section class="card">
    <h2>3. Roles, Skills, Certifications &amp; Projects</h2>
    <div class="grid-2">
      <label class="field">Target Cities (comma-separated)<input id="f-cities" type="text" /></label>
      <label class="field">Target Roles (comma-separated)<input id="f-roles" type="text" /></label>
      <label class="field">Core Skills (comma-separated)<input id="f-skills" type="text" /></label>
      <label class="field">Search Keywords (comma-separated)<input id="f-keywords" type="text" /></label>
      <label class="field">Certifications / Licenses (comma-separated)<input id="f-certs" type="text" /></label>
      <label class="field">Notable Projects / Deliverables (comma-separated)<input id="f-projects" type="text" /></label>
    </div>
    <label class="field" style="margin-top:10px">Experience Summary<textarea id="f-summary" rows="3"></textarea></label>
  </section>

  <section class="card">
    <h2>4. Compensation Guardrails &amp; Daily Rate Caps</h2>
    <div class="grid-4">
      <label class="field">Notice Period<input id="f-notice" type="text" /></label>
      <label class="field">Current CTC<input id="f-cctc" type="text" /></label>
      <label class="field">Expected CTC<input id="f-ectc" type="text" /></label>
      <label class="field">Expected CTC Range<input id="f-ectc-range" type="text" /></label>
      <label class="field">Min Acceptable CTC Floor (LPA)<input id="f-floor" type="number" step="0.5" min="0" /></label>
      <label class="field">Min Exp Filter (Years)<input id="f-minexp" type="number" min="0" max="30" /></label>
      <label class="field">Daily Cap — LinkedIn<input id="f-cap-li" type="number" min="1" /></label>
      <label class="field">Daily Cap — Naukri<input id="f-cap-nk" type="number" min="1" /></label>
      <label class="field">Daily Cap — Indeed<input id="f-cap-in" type="number" min="1" /></label>
      <label class="field">Daily Cap — Corporate<input id="f-cap-corp" type="number" min="1" /></label>
    </div>
  </section>

  <section class="card">
    <h2>5. Company, Agency &amp; Keyword Exclusions</h2>
    <div class="grid-3">
      <label class="field">Blocked Companies / Staffing Agencies (comma-separated)<input id="f-excl-companies" type="text" placeholder="e.g. Example Agency, Recruiting Co" /></label>
      <label class="field">Blocked Title / JD Keywords (comma-separated)<input id="f-excl-keywords" type="text" placeholder="e.g. unpaid, internship, night shift" /></label>
      <label class="field">Same-Company Cooldown Days (0 = disabled)<input id="f-excl-cooldown" type="number" min="0" max="365" /></label>
    </div>
  </section>

  <section class="card">
    <h2>6. Direct Company Career Portals (Optional — Leave Empty to Scan Job Boards Only)</h2>
    <div id="portals-table"></div>
    <div class="controls" style="margin-top:10px"><button onclick="addPortalRow()">+ Add Company Portal</button><button class="primary" onclick="saveProfile()">Save candidate_profile.json</button></div>
  </section>
</main>
<div class="mobile-dock">
  <a href="/"><button type="button">CRM Home</button></a>
  <button class="primary" onclick="uploadResume()">Parse PDF</button>
  <button class="start" onclick="saveProfile()">Save</button>
  <button onclick="initEditor()">Reload</button>
</div>
<div class="toast" id="toast"></div>
<script>
let PORTALS = [];
let CHROME_LIST = [];
let BROWSER_LIST = [];
let SELECTED_BROWSER_NAME = '';
let SELECTED_BROWSER_UD = '';
let SELECTED_PROFILE_MODE = 'fresh';
let SELECTED_PROFILE_DIR = '';
function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg; el.style.display = 'block';
  clearTimeout(window.__tTimer); window.__tTimer = setTimeout(() => { el.style.display = 'none'; }, 2800);
}
function renderPortals() {
  const box = document.getElementById('portals-table');
  if (!PORTALS.length) { box.innerHTML = '<div class="sub">No direct company career pages configured. Job Pilot scans LinkedIn, Naukri, and Indeed cleanly.</div>'; return; }
  box.innerHTML = '<table class="crm-table"><thead><tr><th>Company</th><th>Platform</th><th>Career URL</th><th>Locations</th><th></th></tr></thead><tbody>' +
    PORTALS.map((p, i) => `<tr>
      <td data-label="Company"><input value="${(p.company||'').replace(/"/g,'&quot;')}" onchange="PORTALS[${i}].company=this.value" /></td>
      <td data-label="Platform"><input value="${(p.platform||'custom').replace(/"/g,'&quot;')}" onchange="PORTALS[${i}].platform=this.value" /></td>
      <td data-label="Career URL"><input value="${(p.url||'').replace(/"/g,'&quot;')}" onchange="PORTALS[${i}].url=this.value" /></td>
      <td data-label="Locations"><input value="${(Array.isArray(p.locations)?p.locations.join(', '):(p.locations||'')).replace(/"/g,'&quot;')}" onchange="PORTALS[${i}].locations=this.value" /></td>
      <td data-label="Action"><button class="mini stop" onclick="PORTALS.splice(${i},1);renderPortals()">Remove</button></td>
    </tr>`).join('') + '</tbody></table>';
}
function addPortalRow() { PORTALS.push({company: '', platform: 'custom', url: 'https://', locations: document.getElementById('f-cities').value}); renderPortals(); }
function pickBrowserApp() {
  const v = document.getElementById('f-browser-select').value;
  if (v === '' || !BROWSER_LIST[Number(v)]) {
    SELECTED_BROWSER_NAME = '';
    SELECTED_BROWSER_UD = '';
    return;
  }
  const b = BROWSER_LIST[Number(v)];
  SELECTED_BROWSER_NAME = b.name || '';
  SELECTED_BROWSER_UD = b.user_data_dir || '';
  document.getElementById('f-chrome-exe').value = b.executable_path || '';
}
function pickChromeProfile() {
  const v = document.getElementById('f-chrome-select').value;
  if (v === '__mobile_app__') {
    SELECTED_PROFILE_MODE = 'mobile_app';
    SELECTED_PROFILE_DIR = '';
    SELECTED_BROWSER_NAME = 'Mobile Chrome + LinkedIn / Naukri / Indeed Apps';
    document.getElementById('f-chrome-name').value = '';
    return;
  }
  if (v === '__fresh__' || v === '') {
    SELECTED_PROFILE_MODE = 'fresh';
    SELECTED_PROFILE_DIR = '';
    document.getElementById('f-chrome-name').value = '';
    return;
  }
  if (!CHROME_LIST[Number(v)]) return;
  const c = CHROME_LIST[Number(v)];
  SELECTED_PROFILE_MODE = 'clone_existing';
  SELECTED_PROFILE_DIR = c.dir || '';
  document.getElementById('f-chrome-name').value = c.name || '';
  document.getElementById('f-chrome-email').value = c.email || '';
}
async function resetBrowserSession() {
  if (!confirm('Clear saved browser cookies & session in this workspace and start fresh?')) return;
  const resp = await fetch('/api/browser/reset', { method: 'POST' });
  const data = await resp.json();
  showToast(data.message || (data.ok ? 'Browser profile reset!' : 'Reset failed'));
  if (data.ok) await initEditor();
}
async function uploadResume() {
  const fInput = document.getElementById('resume-file');
  if (!fInput.files.length) { showToast('Select a resume PDF first'); return; }
  const fd = new FormData(); fd.append('resume', fInput.files[0]);
  showToast('Uploading & parsing resume.pdf...');
  const resp = await fetch('/api/profile/parse-resume', { method: 'POST', body: fd });
  const data = await resp.json();
  if (!data.ok) { showToast('Parse failed: ' + (data.error || resp.status)); return; }
  const p = data.parsed || {};
  if (p.name) document.getElementById('f-name').value = p.name;
  if (p.email) document.getElementById('f-email').value = p.email;
  if (p.phone) document.getElementById('f-phone').value = p.phone;
  if (p.domain) document.getElementById('f-domain').value = p.domain;
  if (p.headline) document.getElementById('f-headline').value = p.headline;
  if (p.years_of_experience) document.getElementById('f-years').value = p.years_of_experience;
  if (p.city) document.getElementById('f-city').value = p.city;
  if (p.skills && p.skills.length) document.getElementById('f-skills').value = p.skills.join(', ');
  if (p.certifications && p.certifications.length) document.getElementById('f-certs').value = p.certifications.join(', ');
  if (p.selected_projects && p.selected_projects.length) document.getElementById('f-projects').value = p.selected_projects.join(', ');
  if (p.summary) document.getElementById('f-summary').value = p.summary;
  document.getElementById('resume-status').textContent = `Parsed ${fInput.files[0].name}: domain=${p.domain || 'General'}, ${(p.skills || []).length} skills detected.`;
  showToast('Resume parsed & fields populated!');
}
async function saveProfile() {
  const payload = {
    name: document.getElementById('f-name').value,
    email: document.getElementById('f-email').value,
    phone: document.getElementById('f-phone').value,
    domain: document.getElementById('f-domain').value,
    headline: document.getElementById('f-headline').value,
    years_of_experience: document.getElementById('f-years').value,
    city: document.getElementById('f-city').value,
    chrome_browser_name: SELECTED_BROWSER_NAME,
    chrome_executable_path: document.getElementById('f-chrome-exe').value,
    chrome_user_data_dir: SELECTED_BROWSER_UD,
    chrome_profile_mode: SELECTED_PROFILE_MODE,
    chrome_profile_directory: SELECTED_PROFILE_DIR,
    chrome_display_name: document.getElementById('f-chrome-name').value,
    chrome_email: document.getElementById('f-chrome-email').value,
    target_locations: document.getElementById('f-cities').value,
    target_roles: document.getElementById('f-roles').value,
    skills: document.getElementById('f-skills').value,
    search_keywords: document.getElementById('f-keywords').value,
    certifications: document.getElementById('f-certs').value,
    selected_projects: document.getElementById('f-projects').value,
    experience_summary: document.getElementById('f-summary').value,
    notice_period: document.getElementById('f-notice').value,
    current_ctc: document.getElementById('f-cctc').value,
    expected_ctc: document.getElementById('f-ectc').value,
    expected_ctc_range: document.getElementById('f-ectc-range').value,
    min_acceptable_ctc_lpa: document.getElementById('f-floor').value,
    min_experience_filter_years: document.getElementById('f-minexp').value,
    daily_submit_caps: {
      linkedin: document.getElementById('f-cap-li').value,
      naukri: document.getElementById('f-cap-nk').value,
      indeed: document.getElementById('f-cap-in').value,
      corporate: document.getElementById('f-cap-corp').value,
    },
    exclusions: {
      blocked_companies: document.getElementById('f-excl-companies').value,
      blocked_keywords: document.getElementById('f-excl-keywords').value,
      company_cooldown_days: document.getElementById('f-excl-cooldown').value,
    },
    company_career_pages: PORTALS,
  };
  const resp = await fetch('/api/profile/save', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)
  });
  const data = await resp.json();
  if (data.ok) showToast('Saved candidate_profile.json!');
  else showToast('Error: ' + (data.error || resp.status));
}
async function initEditor() {
  const resp = await fetch('/api/state');
  if (resp.status === 401) { window.location.href = '/login'; return; }
  const st = await resp.json();
  document.getElementById('ws-meta').textContent = `Workspace: ${st.user_name} (${st.workspace_dir})`;
  const p = st.profile_editor || {};
  document.getElementById('f-name').value = p.name || '';
  document.getElementById('f-email').value = p.email || '';
  document.getElementById('f-phone').value = p.phone || '';
  document.getElementById('f-domain').value = p.domain || 'General';
  document.getElementById('f-headline').value = p.headline || '';
  document.getElementById('f-years').value = p.years_of_experience ?? 3;
  document.getElementById('f-city').value = p.city || '';
  document.getElementById('f-cities').value = (p.target_locations || []).join(', ');
  document.getElementById('f-roles').value = (p.target_roles || []).join(', ');
  document.getElementById('f-skills').value = (p.skills || []).join(', ');
  document.getElementById('f-keywords').value = (p.search_keywords || []).join(', ');
  document.getElementById('f-certs').value = (p.certifications || []).join(', ');
  document.getElementById('f-projects').value = (p.selected_projects || []).join(', ');
  document.getElementById('f-summary').value = p.experience_summary || '';
  document.getElementById('f-notice').value = p.notice_period || '';
  document.getElementById('f-cctc').value = p.current_ctc || '';
  document.getElementById('f-ectc').value = p.expected_ctc || '';
  document.getElementById('f-ectc-range').value = p.expected_ctc_range || '';
  document.getElementById('f-floor').value = p.min_acceptable_ctc_lpa ?? 0;
  document.getElementById('f-minexp').value = p.min_experience_filter_years ?? 0;
  const caps = p.daily_submit_caps || {};
  document.getElementById('f-cap-li').value = caps.linkedin ?? 35;
  document.getElementById('f-cap-nk').value = caps.naukri ?? 50;
  document.getElementById('f-cap-in').value = caps.indeed ?? 40;
  document.getElementById('f-cap-corp').value = caps.corporate ?? 100;
  const ex = p.exclusions || {};
  document.getElementById('f-excl-companies').value = (ex.blocked_companies || []).join(', ');
  document.getElementById('f-excl-keywords').value = (ex.blocked_keywords || []).join(', ');
  document.getElementById('f-excl-cooldown').value = ex.company_cooldown_days ?? 30;
  document.getElementById('f-chrome-exe').value = p.chrome_executable_path || '';
  document.getElementById('f-chrome-name').value = p.chrome_display_name || '';
  document.getElementById('f-chrome-email').value = p.chrome_email || '';
  BROWSER_LIST = st.browsers || [];
  SELECTED_BROWSER_NAME = p.chrome_browser_name || '';
  SELECTED_BROWSER_UD = p.chrome_user_data_dir || '';
  const bSel = document.getElementById('f-browser-select');
  bSel.innerHTML = '<option value="">-- Auto / Custom Path --</option>' +
    BROWSER_LIST.map((b, idx) => `<option value="${idx}">${b.name} (${b.executable_path})</option>`).join('');
  const bMatchIdx = BROWSER_LIST.findIndex(b => (p.chrome_executable_path && b.executable_path === p.chrome_executable_path));
  bSel.value = bMatchIdx >= 0 ? String(bMatchIdx) : '';

  CHROME_LIST = st.chrome_profiles || [];
  SELECTED_PROFILE_MODE = p.chrome_profile_mode || 'fresh';
  SELECTED_PROFILE_DIR = p.chrome_profile_directory || '';
  const cSel = document.getElementById('f-chrome-select');
  cSel.innerHTML = '<option value="__fresh__">Start Fresh Blank Chrome Profile from Scratch (New Device / Clean Sign-In)</option>' +
    '<option value="__mobile_app__">Mobile Chrome + LinkedIn / Naukri / Indeed Apps (One-Tap App Deep-Link Mode)</option>' +
    CHROME_LIST.map((c, idx) => `<option value="${idx}">${c.dir}: ${c.name} (${c.email})</option>`).join('');
  if (SELECTED_PROFILE_MODE === 'mobile_app') {
    cSel.value = '__mobile_app__';
  } else if (SELECTED_PROFILE_MODE === 'clone_existing' && SELECTED_PROFILE_DIR) {
    const pIdx = CHROME_LIST.findIndex(c => c.dir === SELECTED_PROFILE_DIR);
    cSel.value = pIdx >= 0 ? String(pIdx) : '__fresh__';
  } else {
    cSel.value = '__fresh__';
  }
  PORTALS = Array.isArray(p.company_career_pages) ? p.company_career_pages : [];
  renderPortals();
}
initEditor();
</script>
</body>
</html>
"""

_ANALYTICS_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Conversion Analytics &amp; A/B Telemetry — Job Pilot</title>
<style>""" + _SHARED_CSS + """</style>
</head>
<body>
<header>
  <div>
    <h1>Conversion Analytics &amp; A/B Variant Telemetry</h1>
    <div class="sub" id="ws-meta">Loading analytics...</div>
    <nav class="top-nav">
      <a href="/">Dashboard &amp; CRM</a>
      <a href="/analytics" class="active">Analytics</a>
      <a href="/prep">Interview Prep</a>
      <a href="/profile">Profile &amp; Resume</a>
      <a href="/export-template">Template ZIP</a>
    </nav>
  </div>
  <div class="controls" style="margin:0">
    <button onclick="loadAnalytics()">Refresh</button>
  </div>
</header>
<main>
  <section class="grid-4" id="ov-cards"></section>
  <section class="grid-2">
    <div class="card"><h2>By Portal (LinkedIn / Naukri / Indeed / Corporate)</h2><div style="overflow-x:auto" id="tbl-portal"></div></div>
    <div class="card"><h2>By Base Resume Variant</h2><div style="overflow-x:auto" id="tbl-variant"></div></div>
  </section>
  <section class="grid-2">
    <div class="card"><h2>By Target Role / Primary Keyword</h2><div style="overflow-x:auto" id="tbl-role"></div></div>
    <div class="card"><h2>By Application Hour-of-Day</h2><div style="overflow-x:auto" id="tbl-hour"></div></div>
  </section>
</main>
<div class="mobile-dock">
  <a href="/"><button type="button">CRM</button></a>
  <a href="/prep"><button type="button">Prep</button></a>
  <a href="/profile"><button type="button">Profile</button></a>
  <button onclick="loadAnalytics()">Refresh</button>
</div>
<script>
function esc(v) { return String(v || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function renderTable(id, rows, colLabel) {
  const el = document.getElementById(id);
  if (!rows || !rows.length) { el.innerHTML = '<div class="sub">No application data yet.</div>'; return; }
  el.innerHTML = '<table class="crm-table"><thead><tr><th>' + esc(colLabel) + '</th><th>Applied</th><th>Responded</th><th>Assessments</th><th>Interviews</th></tr></thead><tbody>' +
    rows.map(r => `<tr>
      <td data-label="${esc(colLabel)}"><strong>${esc(r.label)}</strong></td>
      <td data-label="Applied">${r.total}</td>
      <td data-label="Responded">${r.responded} (${r.response_rate}%)</td>
      <td data-label="Assessments">${r.assessments} (${r.assessment_rate}%)</td>
      <td data-label="Interviews">${r.interviews} (${r.interview_rate}%)</td>
    </tr>`).join('') + '</tbody></table>';
}
async function loadAnalytics() {
  const resp = await fetch('/api/analytics');
  if (resp.status === 401) { window.location.href = '/login'; return; }
  const data = await resp.json();
  const an = data.analytics || {};
  const ov = an.overall || {};
  const cmp = an.ats_comparison || {};
  document.getElementById('ws-meta').textContent = `Workspace: ${data.user_name} · ${data.candidate_name}`;
  document.getElementById('ov-cards').innerHTML = [
    `<div class="card"><h2>Total Tracked Applied</h2><div class="metric">${ov.total_applied || 0}</div><div class="sub">Responded: ${ov.responded || 0} · Offers: ${ov.offers || 0}</div></div>`,
    `<div class="card"><h2>Response / Assessment Rate</h2><div class="metric">${ov.response_rate || 0}% / ${ov.assessment_rate || 0}%</div><div class="sub">Rejected: ${ov.rejected || 0}</div></div>`,
    `<div class="card"><h2>Interview Conversion</h2><div class="metric">${ov.interview_rate || 0}%</div><div class="sub">${ov.interviews || 0} HR / Tech / Offer stages</div></div>`,
    `<div class="card"><h2>ATS Score Comparison</h2><div class="metric">${cmp.shortlisted_avg_score || 0}% vs ${cmp.unreturned_avg_score || 0}%</div><div class="sub">Shortlisted (${cmp.shortlisted_count || 0}) vs Unreturned (${cmp.unreturned_count || 0})${cmp.avg_ats_after != null ? ` · Optimized avg: ${cmp.avg_ats_before}% -&gt; ${cmp.avg_ats_after}%` : ''}</div></div>`
  ].join('');
  renderTable('tbl-portal', an.by_portal, 'Portal');
  renderTable('tbl-variant', an.by_resume_variant, 'Resume Variant');
  renderTable('tbl-role', an.by_role_keyword, 'Role / Keyword');
  renderTable('tbl-hour', an.by_hour, 'Hour');
}
loadAnalytics();
</script>
</body>
</html>
"""

_PREP_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>Interactive Interview Drill — Job Pilot</title>
<style>""" + _SHARED_CSS + """
  .q-card { background: var(--card-alt); border: 1px solid var(--border); border-radius: 10px; padding: 14px; margin-bottom: 12px; }
  details { margin-top: 8px; }
  summary { cursor: pointer; color: #7cb2ff; font-weight: 600; min-height: 36px; display: flex; align-items: center; }
  pre.brief-box { white-space: pre-wrap; font-family: inherit; background: var(--card-alt); border: 1px solid var(--border); border-radius: 8px; padding: 12px; line-height: 1.55; max-width: 100%; overflow-x: auto; overflow-wrap: anywhere; }
</style>
</head>
<body>
<header>
  <div>
    <h1>Interactive JD-Grounded Interview Drill</h1>
    <div class="sub" id="prep-meta">Loading drill questions...</div>
    <nav class="top-nav">
      <a href="/">Dashboard &amp; CRM</a>
      <a href="/analytics">Analytics</a>
      <a href="/prep" class="active">Interview Prep</a>
      <a href="/profile">Profile &amp; Resume</a>
      <a href="/export-template">Template ZIP</a>
    </nav>
  </div>
  <div class="controls" style="margin:0">
    <select id="target-select" onchange="selectTarget()"></select>
    <span class="pill ok" id="ready-pill">Ready: 0 / 0</span>
  </div>
</header>
<main>
  <section class="card" id="alert-box"></section>
  <section class="card">
    <h2>8-10 Practice Questions (Strictly Grounded in candidate_profile.json)</h2>
    <div id="questions-list"></div>
  </section>
  <section class="card">
    <h2>Generated Prep Brief Markdown (prep_brief.md)</h2>
    <pre class="brief-box" id="brief-pre">Select an application or interview alert to preview prep_brief.md.</pre>
  </section>
</main>
<div class="mobile-dock">
  <a href="/"><button type="button">CRM</button></a>
  <a href="/analytics"><button type="button">Analytics</button></a>
  <a href="/profile"><button type="button">Profile</button></a>
  <button onclick="loadPrep()">Refresh</button>
</div>
<div class="toast" id="toast"></div>
<script>
let PREP = null;
function esc(v) { return String(v || '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
function showToast(msg) {
  const el = document.getElementById('toast');
  el.textContent = msg; el.style.display = 'block';
  clearTimeout(window.__tTimer); window.__tTimer = setTimeout(() => { el.style.display = 'none'; }, 2400);
}
function selectTarget() {
  const v = document.getElementById('target-select').value;
  if (!v) return;
  const [kind, ...rest] = v.split(':');
  const id = rest.join(':');
  const qs = kind === 'alert' ? ('?alert_id=' + encodeURIComponent(id)) : ('?job_id=' + encodeURIComponent(id));
  loadPrep(qs);
}
async function toggleRating(qId, newRating) {
  const resp = await fetch('/api/prep/rating', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ brief_key: PREP.brief_key, question_id: qId, rating: newRating })
  });
  const data = await resp.json();
  if (!data.ok) { showToast('Save failed: ' + (data.error || resp.status)); return; }
  const q = (PREP.questions || []).find(x => x.id === qId);
  if (q) q.rating = newRating;
  renderPrep();
  showToast('Marked ' + newRating);
}
function renderPrep() {
  document.getElementById('prep-meta').textContent = `${PREP.company} — ${PREP.role}`;
  const qs = PREP.questions || [];
  const readyCount = qs.filter(q => q.rating === 'Ready').length;
  document.getElementById('ready-pill').textContent = `Ready: ${readyCount} / ${qs.length}`;
  const sel = document.getElementById('target-select');
  sel.innerHTML = (PREP.targets || []).map(t => `<option value="${esc(t.kind + ':' + t.id)}">${esc(t.label)}</option>`).join('') || '<option value="">Profile General Drill</option>';

  const al = PREP.alert;
  const alertBox = document.getElementById('alert-box');
  if (al) {
    const linkTarget = al.meeting_url || al.link;
    alertBox.innerHTML = `<div class="alert-item" style="margin:0"><div><span class="pill warn">${esc(al.category)} (${esc(al.platform)})</span> <strong>${esc(al.company)}</strong> — ${esc(al.role)}<div class="sub">${esc(al.subject || '')} ${al.scheduled_at ? '| Scheduled: ' + esc(al.scheduled_at) : ''} ${al.deadline_at ? '| Deadline: ' + esc(al.deadline_at) : ''}</div></div><div class="btn-row">${linkTarget ? `<a href="${esc(linkTarget)}" target="_blank"><button class="mini">Join / Open Link</button></a>` : ''}<a href="/api/interview/ics?id=${encodeURIComponent(al.id || '')}"><button class="mini primary">Download .ics</button></a></div></div>`;
  } else {
    alertBox.innerHTML = `<div class="sub">Practicing for <strong>${esc(PREP.company)}</strong> — ${esc(PREP.role)}. No calendar invite parsed yet for this row.</div>`;
  }

  document.getElementById('questions-list').innerHTML = qs.map((q, idx) => {
    const isReady = q.rating === 'Ready';
    const nextRating = isReady ? 'Needs Practice' : 'Ready';
    return `<div class="q-card">
      <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px; align-items:center;">
        <div><span class="pill">${idx + 1}. ${esc(q.category)}</span> <span class="pill ${isReady ? 'ok' : 'warn'}">${esc(q.rating)}</span></div>
        <button class="mini ${isReady ? '' : 'start'}" onclick="toggleRating('${esc(q.id)}', '${esc(nextRating)}')">Mark ${esc(nextRating)}</button>
      </div>
      <div style="margin-top:8px; font-weight:600; line-height:1.45;">${esc(q.question)}</div>
      <details><summary>Show Verified Grounded Answer (${esc(q.evidence_source)})</summary>
        <div class="sub" style="color:var(--text); margin-top:6px; line-height:1.5;">${esc(q.reference_answer)}</div>
      </details>
    </div>`;
  }).join('');
  document.getElementById('brief-pre').textContent = PREP.prep_brief_md || 'No prep_brief.md generated yet for this role (still using your live verified profile drill above).';
}
async function loadPrep(overrideQs) {
  const qs = overrideQs !== undefined ? overrideQs : window.location.search;
  const resp = await fetch('/api/prep/questions' + (qs || ''));
  if (resp.status === 401) { window.location.href = '/login'; return; }
  PREP = await resp.json();
  renderPrep();
}
loadPrep();
</script>
</body>
</html>
"""


def create_dashboard_server(
    config: autopilot.AutopilotConfig,
    host: str = "127.0.0.1",
    port: int = 8765,
    pin: str = "",
) -> ThreadingHTTPServer:
    """Create the mobile-first local/LAN CRM, Profile Editor, Gate Remote, and Template ZIP server."""
    save_lock = threading.Lock()
    effective_pin = resolve_effective_pin(host, pin)
    valid_tokens: set[str] = set()

    class DashboardHandler(BaseHTTPRequestHandler):
        def _is_authenticated(self) -> bool:
            if not effective_pin:
                return True
            hdr_pin = str(self.headers.get("X-JobPilot-Pin") or "").strip()
            if hdr_pin and secrets.compare_digest(hdr_pin, effective_pin):
                return True
            raw_cookie = self.headers.get("Cookie") or ""
            if raw_cookie:
                try:
                    c = SimpleCookie()
                    c.load(raw_cookie)
                    if _PIN_COOKIE_NAME in c and c[_PIN_COOKIE_NAME].value in valid_tokens:
                        return True
                except Exception:
                    pass
            return False

        def _send_json(self, status_code: int, payload: Any, extra_headers: dict[str, str] | None = None) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            if extra_headers:
                for hk, hv in extra_headers.items():
                    self.send_header(hk, hv)
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, status_code: int, body: str) -> None:
            raw = body.encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/healthz":
                self._send_json(HTTPStatus.OK, {"ok": True, "pin_required": bool(effective_pin)})
                return
            if parsed.path == "/login":
                self._send_html(HTTPStatus.OK, _LOGIN_HTML)
                return

            if not self._is_authenticated():
                if parsed.path.startswith("/api/") or parsed.path in {"/artifact", "/export-template"}:
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "PIN authentication required"})
                    return
                self.send_response(HTTPStatus.FOUND)
                self.send_header("Location", "/login")
                self.end_headers()
                return

            if parsed.path == "/":
                self._send_html(HTTPStatus.OK, _DASHBOARD_HTML)
                return
            if parsed.path == "/analytics":
                self._send_html(HTTPStatus.OK, _ANALYTICS_HTML)
                return
            if parsed.path == "/prep":
                self._send_html(HTTPStatus.OK, _PREP_HTML)
                return
            if parsed.path == "/profile":
                self._send_html(HTTPStatus.OK, _PROFILE_EDITOR_HTML)
                return
            if parsed.path == "/api/state":
                self._send_json(HTTPStatus.OK, load_dashboard_state(config))
                return
            if parsed.path == "/api/analytics":
                profile = autopilot.load_json(config.profile_path) if config.profile_path.exists() else {}
                applied_data = (
                    autopilot.load_json(config.applied_jobs_path)
                    if config.applied_jobs_path.exists()
                    else {"applications": []}
                )
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "user_name": config.user_name or "default",
                        "candidate_name": str(profile.get("name") or "Candidate"),
                        "analytics": compute_conversion_analytics(applied_data, profile),
                    },
                )
                return
            if parsed.path == "/api/prep/questions":
                qs = parse_qs(parsed.query)
                jid = (qs.get("job_id") or [""])[0]
                aid = (qs.get("alert_id") or [""])[0]
                self._send_json(HTTPStatus.OK, load_prep_drill_payload(config, job_id=jid, alert_id=aid))
                return
            if parsed.path == "/api/interview/ics":
                qs = parse_qs(parsed.query)
                aid = (qs.get("id") or [""])[0].strip()
                tracker = autopilot.load_json(config.interview_tracker_path) if config.interview_tracker_path.exists() else {}
                alerts = list(tracker.get("alerts", []) or [])
                alert_obj = next((a for a in alerts if aid and str(a.get("id", "")) == aid), None)
                if alert_obj is None and alerts and not aid:
                    alert_obj = alerts[-1]
                if alert_obj is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Interview alert not found"})
                    return
                profile = autopilot.load_json(config.profile_path) if config.profile_path.exists() else {}
                ics_text = autopilot.build_interview_ics(alert_obj, profile=profile)
                blob = ics_text.encode("utf-8")
                fname = f"{autopilot.slugify(str(alert_obj.get('company') or 'interview'))}_invite.ics"
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/calendar; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)
                return
            if parsed.path == "/export-template":
                tmpl_root = config.base_dir if (config.base_dir / "autopilot.py").is_file() else BASE_DIR
                blob = build_clean_template_zip(tmpl_root)
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", 'attachment; filename="job-pilot-template.zip"')
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)
                return
            if parsed.path == "/artifact":
                qs = parse_qs(parsed.query)
                rel_req = (qs.get("path") or [""])[0]
                try:
                    ws_root = config.workspace_dir.resolve()
                    target = (ws_root / rel_req).resolve()
                    if not target.is_relative_to(ws_root) or not target.is_file():
                        self._send_json(HTTPStatus.FORBIDDEN, {"error": "Artifact path blocked or missing"})
                        return
                    if target.suffix.lower() == ".pdf":
                        blob = target.read_bytes()
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", "application/pdf")
                        self.send_header("Content-Disposition", f'inline; filename="{target.name}"')
                        self.send_header("Content-Length", str(len(blob)))
                        self.end_headers()
                        self.wfile.write(blob)
                        return
                    text = target.read_text(encoding="utf-8", errors="replace")
                    if target.suffix.lower() == ".md":
                        wrapped = (
                            "<!DOCTYPE html><html><head><meta charset='utf-8'>"
                            "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                            f"<title>{html.escape(target.name)}</title>"
                            "<style>body{font-family:Segoe UI,sans-serif;max-width:860px;margin:20px auto;padding:0 14px;background:#0b1020;color:#e6ecf7;white-space:pre-wrap;line-height:1.6}</style>"
                            f"</head><body>{html.escape(text)}</body></html>"
                        )
                        self._send_html(HTTPStatus.OK, wrapped)
                        return
                    self._send_html(HTTPStatus.OK, f"<pre>{html.escape(text)}</pre>")
                except Exception as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length > 16 * 1024 * 1024:
                    self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Payload exceeds 16 MB limit"})
                    return
                body = self.rfile.read(max(0, length))

                if parsed.path == "/api/auth/login":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    supplied = str(payload.get("pin") or "").strip()
                    if not effective_pin or secrets.compare_digest(supplied, effective_pin):
                        tok = secrets.token_hex(24)
                        with save_lock:
                            valid_tokens.add(tok)
                        self._send_json(
                            HTTPStatus.OK,
                            {"ok": True},
                            extra_headers={"Set-Cookie": f"{_PIN_COOKIE_NAME}={tok}; Path=/; HttpOnly; SameSite=Lax"},
                        )
                    else:
                        self._send_json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "Invalid PIN"})
                    return

                if not self._is_authenticated():
                    self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "PIN authentication required"})
                    return

                if parsed.path == "/api/pipeline":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    res = update_pipeline_entry(config, save_lock, payload)
                    self._send_json(HTTPStatus.OK, res)
                    return

                if parsed.path == "/api/exclusions/block-company":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    res = block_company_in_profile(config, save_lock, str(payload.get("company") or ""))
                    self._send_json(HTTPStatus.OK, res)
                    return

                if parsed.path == "/api/prep/rating":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    res = save_prep_rating(config, save_lock, payload)
                    self._send_json(HTTPStatus.OK, res)
                    return

                if parsed.path == "/api/profile/parse-resume":
                    pdf_bytes = _extract_uploaded_pdf(self.headers, body)
                    if b"%PDF" not in pdf_bytes[:1024]:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Please choose a valid .pdf resume file."})
                        return
                    with save_lock:
                        config.workspace_dir.mkdir(parents=True, exist_ok=True)
                        dest_pdf = config.workspace_dir / "resume.pdf"
                        dest_pdf.write_bytes(pdf_bytes)
                    parsed_info = autopilot._parse_resume_pdf_for_setup(dest_pdf)
                    self._send_json(
                        HTTPStatus.OK,
                        {"ok": True, "resume_path": str(dest_pdf), "parsed": parsed_info},
                    )
                    return

                if parsed.path == "/api/profile/save":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    res = save_profile_from_editor(config, save_lock, payload)
                    self._send_json(HTTPStatus.OK, res)
                    return

                if parsed.path == "/api/browser/reset":
                    res = reset_workspace_browser_profile(config, save_lock)
                    self._send_json(HTTPStatus.OK, res)
                    return

                if parsed.path == "/api/mobile/scan-now":
                    with save_lock:
                        prof = autopilot.load_json(config.profile_path) if config.profile_path.exists() else {}
                        if not prof:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Complete setup or upload resume.pdf first."})
                            return
                        applied_d = autopilot.load_json(config.applied_jobs_path) if config.applied_jobs_path.exists() else {"applications": []}
                        r_ref = str(prof.get("resume_file") or "resume.pdf").strip()
                        r_path = Path(r_ref) if Path(r_ref).is_absolute() else (config.workspace_dir / r_ref)
                        if not r_path.exists():
                            r_path = config.base_dir / r_ref
                        r_style = autopilot.inspect_resume_style(r_path) if r_path.exists() else autopilot.ResumeStyle()
                        res = autopilot.discover_mobile_app_jobs(prof, applied_d, r_path, r_style, config)
                    self._send_json(HTTPStatus.OK, {"ok": True, **res})
                    return

                if parsed.path == "/api/mobile/open-app":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    res = autopilot.open_mobile_queue_item(
                        config,
                        item_id=str(payload.get("id") or ""),
                        launch_device_intent=autopilot._is_termux_env(),
                    )
                    self._send_json(HTTPStatus.OK if res.get("ok") else HTTPStatus.NOT_FOUND, res)
                    return

                if parsed.path == "/api/mobile/mark-applied":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    with save_lock:
                        res = autopilot.mark_mobile_queue_item(
                            config,
                            item_id=str(payload.get("id") or ""),
                            action=str(payload.get("action") or "APPLIED"),
                        )
                    self._send_json(HTTPStatus.OK, res)
                    return

                if parsed.path == "/api/human-gate":
                    payload = json.loads(body.decode("utf-8")) if body else {}
                    decision = str(payload.get("decision") or "").strip().upper()
                    if decision not in {"CONTINUE", "SKIP", "STOP"}:
                        self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid gate decision"})
                        return
                    with save_lock:
                        config.workspace_dir.mkdir(parents=True, exist_ok=True)
                        config.human_gate_path.write_text(f"{decision}\n", encoding="utf-8")
                        autopilot._write_human_gate_state(config, active=False)
                    self._send_json(HTTPStatus.OK, {"ok": True, "message": f"Sent {decision} to autopilot."})
                    return

                if parsed.path == "/api/daemon/start":
                    rc = autopilot.cmd_start(config, verify_logins=False)
                    self._send_json(
                        HTTPStatus.OK if rc == 0 else HTTPStatus.BAD_REQUEST,
                        {
                            "ok": rc == 0,
                            "message": "Autopilot daemon STARTED." if rc == 0 else "Failed to start daemon (check profile/logs).",
                            "state": load_dashboard_state(config),
                        },
                    )
                    return

                if parsed.path == "/api/daemon/stop":
                    autopilot.cmd_stop(config)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "ok": True,
                            "message": "Autopilot daemon STOPPED (Chrome kept open).",
                            "state": load_dashboard_state(config),
                        },
                    )
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except Exception as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            _ = format, args

    srv = ThreadingHTTPServer((host, port), DashboardHandler)
    srv.pin_code = effective_pin  # type: ignore[attr-defined]
    return srv


def parse_dashboard_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI options for the local & mobile web dashboard and CRM server."""
    parser = argparse.ArgumentParser(description="Job Application Autopilot Web Dashboard & Mobile CRM")
    parser.add_argument("--user", default="", help="Isolated workspace user name under profiles/<user>/.")
    parser.add_argument("--workspace-dir", default="", help="Optional base workspace directory override.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (use 0.0.0.0 for LAN / Mobile access).")
    parser.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765).")
    parser.add_argument("--pin", default="", help="Optional PIN for LAN/mobile auth ('auto' generates 6-digit PIN on 0.0.0.0).")
    parser.add_argument("--open", action="store_true", help="Open the dashboard URL in your browser on start.")
    return parser.parse_args(argv)


def main() -> None:
    """Dashboard HTTP server entry point."""
    args = parse_dashboard_args()
    effective_base = Path(args.workspace_dir).expanduser().resolve() if args.workspace_dir else BASE_DIR
    cfg = autopilot.AutopilotConfig(base_dir=effective_base, user_name=args.user)
    server = create_dashboard_server(cfg, host=args.host, port=args.port, pin=args.pin)
    active_pin = str(getattr(server, "pin_code", "") or "")

    local_url = f"http://127.0.0.1:{args.port}"
    print(f"Job Pilot CRM Dashboard listening on {local_url} (workspace={cfg.workspace_dir})", flush=True)
    if args.host in {"0.0.0.0", "::"} or active_pin:
        lan_ip = detect_lan_ip()
        print(f"Mobile / LAN URL : http://{lan_ip}:{args.port}", flush=True)
        if active_pin:
            print(f"Mobile Login PIN : {active_pin}", flush=True)
    if args.open:
        try:
            webbrowser.open(local_url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
