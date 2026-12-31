"""
ANTROTHON'27 — Google Sheets Two-Way Sync Service
Maintains two clean tabs automatically in the configured Google Spreadsheet:
1. Registrations     — All registered teams (14 clean columns, chronological S.No)
2. Shortlisted Teams — Shortlisted finalists only (auto-filtered from status)

Supports real-time two-way synchronization:
- Website Registration / Admin Edit / Status Change / Undo / Delete -> Updates Google Sheets automatically
- Google Sheets Cell Edit (via Apps Script installable onEdit trigger) -> Updates DB & Admin Panel automatically
"""

import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import jwt
import requests
from sqlalchemy import func

from app.config import (
    settings,
    utc_now_naive,
    format_ist_datetime,
)

logger = logging.getLogger("antrothon.gsheets")

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
GOOGLE_SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"

SHEET_HEADERS: List[str] = [
    "S.No",
    "Team Code",
    "Team Name",
    "College Name",
    "Team Leader Details",
    "Members Details",
    "Team Size",
    "Track",
    "Application Status",
    "Transaction ID",
    "Transaction Screenshot",
    "Idea Title",
    "Idea PPT",
    "Registration Date & Time",
]

VALID_TRACKS: List[str] = [
    "Track 1: Human Safety, Rights & Empowerment",
    "Track 2: Health, Education & Digital Innovation",
    "Track 3: Sustainability & Smart Communities",
]

STATUS_LABELS: Dict[str, str] = {
    "submitted": "Submitted",
    "under_review": "Under Review",
    "shortlisted_finalist": "Shortlisted Finalist",
    "waitlist": "Waitlist",
    "rejected": "Rejected",
}


def get_sheets_sync_secret() -> str:
    """Returns shared secret authenticating Apps Script -> Backend 2-way sync webhooks."""
    explicit = os.getenv("SHEETS_SYNC_SECRET", "").strip()
    if explicit:
        return explicit
    secret_base = os.getenv("SECRET_KEY", "").strip() or settings.SECRET_KEY
    return hashlib.sha256(f"antrothon27_gsheets_bridge::{secret_base}".encode("utf-8")).hexdigest()[:32]


def extract_sheet_id(raw_value: str) -> str:
    """Extracts a Google Spreadsheet ID from either a raw ID or full Sheets URL."""
    val = (raw_value or "").strip()
    if not val:
        return ""
    match = re.search(r"/spreadsheets/d/([a-zA-Z0-9-_]+)", val)
    if match:
        return match.group(1)
    return val


def _safe_sheet_cell(value: Any) -> Any:
    """Prevents spreadsheet formula injection and stays within Sheets 50k char limit."""
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return value
    text_val = str(value)
    if len(text_val) > 49000:
        text_val = text_val[:49000] + "..."
    if text_val and (text_val[0] in ("=", "+", "@", "\t", "\r") or (text_val[0] == "-" and len(text_val) > 1)):
        return "'" + text_val
    return text_val


def _format_ist(dt: Optional[datetime]) -> str:
    """Converts naive-UTC or timezone-aware datetime to an IST display string."""
    return format_ist_datetime(dt, include_seconds=True, fallback="")


def _format_person_block(
    name: str,
    degree: str,
    dept: str,
    year: str,
    mobile: str,
    email: str,
    gender: str,
) -> str:
    """Formats a single participant's 7 attributes into a readable multi-line block."""
    return "\n".join([
        f"Name: {(name or '').strip() or '-'}",
        f"Degree: {(degree or '').strip() or '-'}",
        f"Dept: {(dept or '').strip() or '-'}",
        f"Year: {(year or '').strip() or '-'}",
        f"Mobile: {(mobile or '').strip() or '-'}",
        f"Email: {(email or '').strip() or '-'}",
        f"Gender: {(gender or '').strip() or '-'}",
    ])


def format_leader_details(reg: Any) -> str:
    """Builds the compact Team Leader Details cell content."""
    return _format_person_block(
        name=getattr(reg, "leader_name", "") or "",
        degree=getattr(reg, "leader_degree", "") or "",
        dept=getattr(reg, "leader_department", "") or "",
        year=getattr(reg, "leader_year", "") or "",
        mobile=getattr(reg, "leader_phone", "") or "",
        email=getattr(reg, "leader_email", "") or "",
        gender=getattr(reg, "leader_gender", "") or "",
    )


def format_members_details(reg: Any) -> str:
    """Builds the compact Members Details cell content for crew members 2..4."""
    members = reg.get_members() if hasattr(reg, "get_members") else []
    if not members:
        return "-"
    blocks: List[str] = []
    for idx, m in enumerate(members, start=2):
        if not isinstance(m, dict):
            continue
        person_lines = _format_person_block(
            name=str(m.get("name", "") or ""),
            degree=str(m.get("degree", "") or ""),
            dept=str(m.get("department", m.get("dept", "")) or ""),
            year=str(m.get("year", "") or ""),
            mobile=str(m.get("phone", "") or ""),
            email=str(m.get("email", "") or ""),
            gender=str(m.get("gender", "") or ""),
        )
        blocks.append(f"Member {idx}:\n{person_lines}")
    return "\n\n".join(blocks) if blocks else "-"


def build_registration_row(reg: Any, serial_no: int = 1) -> List[Any]:
    """Serializes a Registration ORM object into the clean 14-column sheet row."""
    raw_status = (getattr(reg, "status", "") or "submitted").strip().lower()
    status_label = STATUS_LABELS.get(raw_status, raw_status.replace("_", " ").title())
    created_dt = getattr(reg, "created_at", None)
    reg_ist_full = _format_ist(created_dt) or (getattr(reg, "registered_at_ist", "") or "")
    tx_id = getattr(reg, "razorpay_payment_id", "") or ""
    if not tx_id and ((getattr(reg, "payment_status", "") or "").lower() == "free" or int(getattr(reg, "amount_paid", 0) or 0) == 0):
        tx_id = "FREE (Round 1)"

    return [
        int(serial_no),
        _safe_sheet_cell(getattr(reg, "team_code", "") or ""),
        _safe_sheet_cell(getattr(reg, "team_name", "") or ""),
        _safe_sheet_cell(getattr(reg, "college_name", "") or getattr(reg, "leader_college", "") or ""),
        _safe_sheet_cell(format_leader_details(reg)),
        _safe_sheet_cell(format_members_details(reg)),
        int(getattr(reg, "member_count", 0) or 0),
        _safe_sheet_cell(getattr(reg, "track", "") or ""),
        _safe_sheet_cell(status_label),
        _safe_sheet_cell(tx_id),
        _safe_sheet_cell(getattr(reg, "payment_screenshot_url", "") or ""),
        _safe_sheet_cell(getattr(reg, "idea_title", "") or getattr(reg, "project_title", "") or ""),
        _safe_sheet_cell(getattr(reg, "idea_ppt_path", "") or ""),
        _safe_sheet_cell(reg_ist_full),
    ]


def build_all_tabs_rows(registrations: List[Any]) -> Tuple[List[List[Any]], List[List[Any]]]:
    """Builds sequential rows for both (Registrations, Shortlisted Teams) tabs."""
    all_rows: List[List[Any]] = []
    shortlisted_rows: List[List[Any]] = []

    for idx, reg in enumerate(registrations, start=1):
        all_rows.append(build_registration_row(reg, serial_no=idx))
        if (getattr(reg, "status", "") or "").strip().lower() == "shortlisted_finalist":
            shortlisted_rows.append(build_registration_row(reg, serial_no=len(shortlisted_rows) + 1))

    return all_rows, shortlisted_rows


# ---------------------------------------------------------------------------
# Bidirectional Parsing Helpers (Google Sheets -> Database)
# ---------------------------------------------------------------------------

def normalize_status_from_sheet(raw_val: str) -> Optional[str]:
    """Maps human-readable status from Google Sheets back to canonical DB status."""
    cleaned = re.sub(r"[\s_-]+", " ", (raw_val or "").strip().lower())
    if not cleaned:
        return None
    mapping = {
        "submitted": "submitted",
        "submit": "submitted",
        "under review": "under_review",
        "review": "under_review",
        "reviewing": "under_review",
        "shortlisted finalist": "shortlisted_finalist",
        "shortlisted finalist top 30": "shortlisted_finalist",
        "shortlisted finalist top 45": "shortlisted_finalist",
        "shortlisted": "shortlisted_finalist",
        "shortlist": "shortlisted_finalist",
        "finalist": "shortlisted_finalist",
        "selected": "shortlisted_finalist",
        "waitlist": "waitlist",
        "waitlisted": "waitlist",
        "wait list": "waitlist",
        "rejected": "rejected",
        "reject": "rejected",
        "declined": "rejected",
    }
    return mapping.get(cleaned)


def normalize_track_from_sheet(raw_val: str) -> Optional[str]:
    """Maps track names or shorthand from Google Sheets back to canonical track strings."""
    cleaned = (raw_val or "").strip()
    if not cleaned:
        return None
    low = cleaned.lower()
    if cleaned in VALID_TRACKS:
        return cleaned
    if "track 1" in low or "safety" in low or "rights" in low or low == "1":
        return VALID_TRACKS[0]
    if "track 2" in low or "health" in low or "education" in low or low == "2":
        return VALID_TRACKS[1]
    if "track 3" in low or "sustain" in low or "communit" in low or low == "3":
        return VALID_TRACKS[2]
    return None


def _parse_person_block(block_text: str) -> Dict[str, str]:
    """Extracts labeled participant fields from a formatted multi-line cell block."""
    parsed: Dict[str, str] = {}
    for raw_line in (block_text or "").replace("\r\n", "\n").split("\n"):
        line = raw_line.strip()
        if not line or ":" not in line:
            continue
        label, val = line.split(":", 1)
        key = re.sub(r"[^a-z]", "", label.strip().lower())
        clean_val = val.strip()
        if clean_val == "-":
            clean_val = ""
        if key in ("name", "fullname", "leadername"):
            parsed["name"] = clean_val
        elif key in ("degree", "deg"):
            parsed["degree"] = clean_val
        elif key in ("dept", "department", "branch"):
            parsed["department"] = clean_val
        elif key in ("year", "yearofstudy"):
            parsed["year"] = clean_val
        elif key in ("mobile", "mobilenumber", "phone", "phonenumber", "contact"):
            parsed["phone"] = clean_val
        elif key in ("email", "mail", "mailid", "emailid"):
            parsed["email"] = clean_val.lower()
        elif key == "gender":
            parsed["gender"] = clean_val
    return parsed


def parse_members_cell(
    cell_text: str,
    existing_members: List[Dict[str, Any]],
    college_name: str,
) -> Optional[List[Dict[str, Any]]]:
    """Parses the Members Details multi-block cell back into structured member dicts."""
    normalized = (cell_text or "").replace("\r\n", "\n").strip()
    if not normalized or normalized == "-":
        return None

    # Split cleanly at "Member 2:", "[Member 2]", "Member #3:", etc.
    raw_sections = re.split(r"(?im)^\s*(?:\[?\s*Member\s*#?\s*\d*\s*\]?\s*:?)\s*$", normalized)
    blocks = [s.strip() for s in raw_sections if s and s.strip() and "name:" in s.lower()]

    if not blocks:
        # Fallback: split by blank lines if organizer omitted "Member X:" header
        blocks = [s.strip() for s in re.split(r"\n\s*\n", normalized) if s and "name:" in s.lower()]

    if not blocks:
        return None

    parsed_members: List[Dict[str, Any]] = []
    for idx, block in enumerate(blocks, start=2):
        fields = _parse_person_block(block)
        if not fields:
            continue
        prev = existing_members[idx - 2] if (idx - 2) < len(existing_members) and isinstance(existing_members[idx - 2], dict) else {}
        parsed_members.append({
            "id": idx,
            "name": fields.get("name", prev.get("name", "")),
            "degree": fields.get("degree", prev.get("degree", "")),
            "department": fields.get("department", prev.get("department", "")),
            "year": fields.get("year", prev.get("year", "")),
            "phone": fields.get("phone", prev.get("phone", "")),
            "email": fields.get("email", prev.get("email", "")),
            "gender": fields.get("gender", prev.get("gender", "")),
            "college": college_name or prev.get("college", ""),
        })

    return parsed_members if parsed_members else None


def _is_valid_editable_url(val: str) -> bool:
    if not val:
        return True
    low = val.lower()
    return val.startswith("/") or low.startswith("https://") or low.startswith("http://")


def apply_sheet_row_to_registration(reg: Any, row: List[Any], db: Any, RegistrationModel: Any) -> Tuple[bool, str, Dict[str, Any]]:
    """
    Applies edits from a 14-column Google Sheets row onto `reg`.
    Returns (changed_or_ok, error_message, changes_dict).
    Caller sets RegistrationAuditLog & commits if changes_dict is non-empty.
    """
    if not isinstance(row, list) or len(row) < 9:
        return False, "Incomplete row payload from Google Sheets.", {}

    def cell_str(idx: int) -> str:
        if idx >= len(row) or row[idx] is None:
            return ""
        val = str(row[idx]).strip()
        if val.startswith("'") and len(val) > 1 and val[1] in ("=", "+", "@", "-"):
            val = val[1:]
        return val

    snapshot_before = reg.to_dict()

    # Col 3 (idx 2): Team Name
    new_team_name = cell_str(2)
    if new_team_name and new_team_name.lower() != (reg.team_name or "").lower():
        conflict = db.query(RegistrationModel).filter(
            RegistrationModel.id != reg.id,
            func.lower(RegistrationModel.team_name) == new_team_name.lower(),
        ).first()
        if conflict:
            return False, f"Team name '{new_team_name}' already exists in database.", {}
        reg.team_name = new_team_name[:128]

    # Col 4 (idx 3): College Name
    new_college = cell_str(3)
    if new_college:
        reg.college_name = new_college[:256]
        reg.leader_college = new_college[:256]

    # Col 5 (idx 4): Team Leader Details
    leader_cell = cell_str(4)
    if leader_cell:
        leader_fields = _parse_person_block(leader_cell)
        if "name" in leader_fields and leader_fields["name"]:
            reg.leader_name = leader_fields["name"][:128]
        if "degree" in leader_fields:
            reg.leader_degree = leader_fields["degree"][:128]
        if "department" in leader_fields and leader_fields["department"]:
            reg.leader_department = leader_fields["department"][:128]
        if "year" in leader_fields and leader_fields["year"]:
            reg.leader_year = leader_fields["year"][:32]
        if "phone" in leader_fields and leader_fields["phone"]:
            reg.leader_phone = leader_fields["phone"][:20]
        if "email" in leader_fields and leader_fields["email"]:
            reg.leader_email = leader_fields["email"][:128]
        if "gender" in leader_fields:
            reg.leader_gender = leader_fields["gender"][:32]

    # Col 6 (idx 5): Members Details
    members_cell = cell_str(5)
    if members_cell and members_cell != "-":
        parsed_members = parse_members_cell(members_cell, reg.get_members(), reg.college_name or reg.leader_college or "")
        if parsed_members:
            reg.set_members(parsed_members)

    # Col 8 (idx 7): Track
    raw_track = cell_str(7)
    if raw_track:
        norm_track = normalize_track_from_sheet(raw_track)
        if norm_track:
            reg.track = norm_track

    # Col 9 (idx 8): Application Status
    raw_status = cell_str(8)
    if raw_status:
        norm_status = normalize_status_from_sheet(raw_status)
        if norm_status:
            reg.status = norm_status

    # Col 10 (idx 9): Transaction ID
    if len(row) > 9:
        new_utr = cell_str(9)
        if new_utr.upper() in ("FREE (ROUND 1)", "FREE", "-"):
            new_utr = ""
        if new_utr != (reg.razorpay_payment_id or ""):
            reg.razorpay_payment_id = new_utr[:128] or None

    # Col 11 (idx 10): Transaction Screenshot URL
    if len(row) > 10:
        new_screenshot = cell_str(10)
        if _is_valid_editable_url(new_screenshot) and new_screenshot != (reg.payment_screenshot_url or ""):
            reg.payment_screenshot_url = new_screenshot[:512] or None

    # Col 12 (idx 11): Idea Title
    if len(row) > 11:
        new_idea_title = cell_str(11)
        if new_idea_title:
            reg.idea_title = new_idea_title[:100]
            reg.project_title = new_idea_title[:256]

    # Col 13 (idx 12): Idea PPT Link
    if len(row) > 12:
        new_ppt_link = cell_str(12)
        if _is_valid_editable_url(new_ppt_link) and new_ppt_link != (reg.idea_ppt_path or ""):
            reg.idea_ppt_path = new_ppt_link[:256] or None

    snapshot_after = reg.to_dict()
    ignored_diff_keys = {
        "id", "created_at", "updated_at", "members_data",
        "registered_at_ist", "registered_date_ist", "registered_time_ist",
        "updated_at_ist", "payment_timestamp_ist",
    }
    changes: Dict[str, Any] = {}
    for key, old_val in snapshot_before.items():
        if key in ignored_diff_keys:
            continue
        new_val = snapshot_after.get(key)
        if old_val != new_val:
            changes[key] = {"old": old_val, "new": new_val}

    if changes:
        reg.updated_at = utc_now_naive()

    return True, "OK", changes


# ---------------------------------------------------------------------------
# Google Sheets Service Client
# ---------------------------------------------------------------------------

class GoogleSheetsService:
    def __init__(self):
        self.project_root = Path(__file__).resolve().parent.parent.parent

    def _get_config(self) -> Tuple[str, str, str, str, str]:
        """Reads current Sheets config from environment variables."""
        sheets_webhook = (
            os.getenv("GOOGLE_SHEETS_WEBHOOK_URL", "").strip()
            or os.getenv("GOOGLE_SHEET_WEBHOOK_URL", "").strip()
        )
        drive_webhook = (
            os.getenv("GOOGLE_DRIVE_WEBHOOK_URL", "").strip()
            or os.getenv("GOOGLE_DRIVE_SCRIPT_URL", "").strip()
        )
        sheet_id = extract_sheet_id(os.getenv("GOOGLE_SHEET_ID", "").strip())
        tab_name = os.getenv("GOOGLE_SHEET_TAB_NAME", "Registrations").strip() or "Registrations"
        shortlisted_tab = os.getenv("GOOGLE_SHORTLISTED_TAB_NAME", "Shortlisted Teams").strip() or "Shortlisted Teams"
        return sheets_webhook, drive_webhook, sheet_id, tab_name, shortlisted_tab

    def _resolve_webhook(self) -> Tuple[str, str, str, str]:
        """Returns (webhook_url, sheet_id, tab_name, shortlisted_tab) if webhook sync should run."""
        sheets_webhook, drive_webhook, sheet_id, tab_name, shortlisted_tab = self._get_config()
        if sheets_webhook:
            return sheets_webhook, sheet_id, tab_name, shortlisted_tab
        if drive_webhook and sheet_id:
            return drive_webhook, sheet_id, tab_name, shortlisted_tab
        return "", sheet_id, tab_name, shortlisted_tab

    def _get_bridge_meta(self) -> Dict[str, str]:
        backend_url = (
            os.getenv("BACKEND_URL", "").strip()
            or os.getenv("RENDER_EXTERNAL_URL", "").strip()
            or settings.BACKEND_URL
            or os.getenv("SITE_URL", "").strip()
            or settings.SITE_URL
        ).rstrip("/")
        meta = {"syncSecret": get_sheets_sync_secret()}
        if backend_url.startswith("https://") or (
            backend_url.startswith("http://") and "localhost" not in backend_url and "127.0.0.1" not in backend_url
        ):
            meta["syncWebhookUrl"] = f"{backend_url}/api/sheets/webhook"
        return meta

    def _get_service_account_token(self) -> Optional[str]:
        """Obtains an OAuth Bearer token for Sheets REST API if Service Account credentials exist."""
        sa_raw = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
        sa_file = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
        auto_sa = self.project_root / "service_account.json"
        if not sa_file and auto_sa.exists():
            sa_file = str(auto_sa)

        sa_data = None
        if sa_raw:
            try:
                if sa_raw.startswith("{"):
                    sa_data = json.loads(sa_raw)
                elif Path(sa_raw).exists():
                    with open(sa_raw, "r", encoding="utf-8") as f:
                        sa_data = json.load(f)
            except Exception as err:
                logger.warning("Failed parsing GOOGLE_SERVICE_ACCOUNT_JSON for Sheets: %s", err)
        elif sa_file and Path(sa_file).exists():
            try:
                with open(sa_file, "r", encoding="utf-8") as f:
                    sa_data = json.load(f)
            except Exception as err:
                logger.warning("Failed reading service_account file for Sheets: %s", err)

        if not sa_data:
            return None

        client_email = sa_data.get("client_email")
        private_key = sa_data.get("private_key")
        if not (client_email and private_key):
            return None

        try:
            now = int(time.time())
            payload = {
                "iss": client_email,
                "scope": GOOGLE_SHEETS_SCOPE,
                "aud": GOOGLE_TOKEN_URL,
                "exp": now + 3600,
                "iat": now,
            }
            signed_jwt = jwt.encode(payload, private_key, algorithm="RS256")
            res = requests.post(
                GOOGLE_TOKEN_URL,
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": signed_jwt,
                },
                timeout=12,
            )
            if res.status_code == 200:
                return res.json().get("access_token")
        except Exception as err:
            logger.warning("Service Account Sheets auth failed: %s", err)
        return None

    def is_configured(self) -> bool:
        """Returns True if webhook sync or Service Account Sheets API is configured."""
        webhook_url, sheet_id, _, _ = self._resolve_webhook()
        if webhook_url:
            return True
        if sheet_id and self._get_service_account_token():
            return True
        return False

    def _post_to_webhook(self, webhook_url: str, payload: Dict[str, Any], timeout: int = 60) -> Tuple[bool, str]:
        """Posts a JSON action payload to the deployed Google Apps Script webhook."""
        try:
            res = requests.post(webhook_url, json=payload, timeout=timeout, allow_redirects=True)
            raw_text = res.text.strip()
            content_type = res.headers.get("content-type", "")
            if "text/html" in content_type or raw_text.startswith("<!DOCTYPE html>") or "<html" in raw_text.lower():
                match_title = re.search(r"<title[^>]*>(.*?)</title>", raw_text, re.IGNORECASE)
                page_title = match_title.group(1).strip() if match_title else "HTML Response"
                return False, f"Apps Script returned HTML ('{page_title}', HTTP {res.status_code}). Check Web App permissions/version."

            data = res.json()
            if data.get("success"):
                return True, str(data.get("message") or data.get("sheetUrl") or "Synced to Google Sheets.")
            err_msg = str(data.get("error") or f"Apps Script returned failure: {raw_text[:200]}")
            if "No base64 file data provided" in err_msg:
                return False, (
                    "The webhook URL is still running an older Apps Script deployment. "
                    "In Google Apps Script, click Deploy -> Manage deployments -> Edit -> Version: 'New version' -> Deploy."
                )
            return False, err_msg
        except requests.exceptions.Timeout:
            return False, f"Google Sheets webhook timed out after {timeout} seconds."
        except Exception as err:
            return False, f"Google Sheets webhook error: {err}"

    def diagnose(self) -> Dict[str, Any]:
        """Checks current env config and probes the live Apps Script deployment version."""
        sheets_webhook, drive_webhook, sheet_id, tab_name, shortlisted_tab = self._get_config()
        webhook_url, resolved_sheet_id, _, _ = self._resolve_webhook()
        sa_token = self._get_service_account_token() if resolved_sheet_id else None

        result: Dict[str, Any] = {
            "sheet_id_configured": bool(sheet_id),
            "sheet_id": sheet_id,
            "tab_name": tab_name,
            "shortlisted_tab_name": shortlisted_tab,
            "sheets_webhook_configured": bool(sheets_webhook),
            "drive_webhook_configured": bool(drive_webhook),
            "resolved_webhook_source": "GOOGLE_SHEETS_WEBHOOK_URL" if sheets_webhook else ("GOOGLE_DRIVE_WEBHOOK_URL" if webhook_url else None),
            "resolved_webhook_preview": (webhook_url[:65] + "...") if webhook_url else None,
            "service_account_ready": bool(sa_token),
            "live_script_status": None,
        }

        if webhook_url:
            try:
                probe = requests.get(webhook_url, timeout=15, allow_redirects=True)
                raw = probe.text.strip()
                if "text/html" in probe.headers.get("content-type", "") or raw.startswith("<!DOCTYPE html>"):
                    match_title = re.search(r"<title[^>]*>(.*?)</title>", raw, re.IGNORECASE)
                    result["live_script_status"] = {
                        "reachable": False,
                        "error": f"Returned HTML ('{match_title.group(1).strip() if match_title else 'HTML'}', HTTP {probe.status_code}).",
                    }
                else:
                    info = probe.json()
                    result["live_script_status"] = {
                        "reachable": True,
                        "version": info.get("version"),
                        "service": info.get("service"),
                        "supports_sheets": str(info.get("version", "")) >= "3.0" or "Sheets" in str(info.get("service", "")),
                        "supports_two_way": str(info.get("version", "")) >= "4.0" or "Two-Way" in str(info.get("service", "")),
                    }
            except Exception as err:
                result["live_script_status"] = {"reachable": False, "error": str(err)}

        return result

    def _sheets_api_replace_tab(self, sheet_id: str, tab_name: str, rows: List[List[Any]], token: str) -> Tuple[bool, str]:
        """Replaces an entire Google Sheet tab cleanly via REST API v4."""
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        try:
            check_range = quote(f"'{tab_name}'!A1", safe="")
            read_res = requests.get(f"{GOOGLE_SHEETS_API_BASE}/{sheet_id}/values/{check_range}", headers=headers, timeout=12)
            if read_res.status_code == 400 and "Unable to parse range" in read_res.text:
                requests.post(
                    f"{GOOGLE_SHEETS_API_BASE}/{sheet_id}:batchUpdate",
                    headers=headers,
                    json={"requests": [{"addSheet": {"properties": {"title": tab_name}}}]},
                    timeout=12,
                )

            clear_range = quote(f"'{tab_name}'!A:Z", safe="")
            requests.post(f"{GOOGLE_SHEETS_API_BASE}/{sheet_id}/values/{clear_range}:clear", headers=headers, json={}, timeout=12)

            all_values = [SHEET_HEADERS] + rows
            write_range = quote(f"'{tab_name}'!A1", safe="")
            resp = requests.put(
                f"{GOOGLE_SHEETS_API_BASE}/{sheet_id}/values/{write_range}?valueInputOption=USER_ENTERED",
                headers=headers,
                json={"values": all_values},
                timeout=15,
            )
            if resp.status_code in (200, 201):
                return True, f"Updated {tab_name} via Google Sheets API."
            return False, f"Sheets API write failed ({resp.status_code}): {resp.text[:200]}"
        except Exception as err:
            return False, f"Google Sheets API exception: {err}"

    def sync_all(self, registrations: List[Any]) -> Tuple[bool, str]:
        """Reconciles both Registrations and Shortlisted Teams tabs with sequential S.No."""
        try:
            webhook_url, sheet_id, tab_name, shortlisted_tab = self._resolve_webhook()
            all_rows, shortlisted_rows = build_all_tabs_rows(registrations)

            if webhook_url:
                payload = {
                    "action": "sync_all_registrations",
                    "sheetId": sheet_id,
                    "tabName": tab_name,
                    "shortlistedTabName": shortlisted_tab,
                    "headers": SHEET_HEADERS,
                    "rows": all_rows,
                    "shortlistedRows": shortlisted_rows,
                    **self._get_bridge_meta(),
                }
                ok, msg = self._post_to_webhook(webhook_url, payload)
                if ok:
                    logger.info("[+] Auto-synced %d registrations (%d shortlisted) to Google Sheets.", len(all_rows), len(shortlisted_rows))
                else:
                    logger.warning("[!] Google Sheets sync note: %s", msg)
                return ok, msg

            if sheet_id:
                token = self._get_service_account_token()
                if token:
                    ok1, msg1 = self._sheets_api_replace_tab(sheet_id, tab_name, all_rows, token)
                    ok2, msg2 = self._sheets_api_replace_tab(sheet_id, shortlisted_tab, shortlisted_rows, token)
                    return ok1 and ok2, f"{msg1} | {msg2}"

            return False, "Google Sheets sync is not configured (set GOOGLE_SHEET_ID)."
        except Exception as err:
            logger.warning("Google Sheets sync exception: %s", err)
            return False, str(err)

    def sync_registration(self, reg: Any) -> Tuple[bool, str]:
        """Upserts a single team row and keeps Shortlisted Teams updated."""
        try:
            team_code = str(getattr(reg, "team_code", "") or "").strip()
            if not team_code:
                return False, "Missing team_code."

            webhook_url, sheet_id, tab_name, shortlisted_tab = self._resolve_webhook()
            row = build_registration_row(reg, serial_no=1)
            is_shortlisted = (getattr(reg, "status", "") or "").strip().lower() == "shortlisted_finalist"

            if webhook_url:
                payload = {
                    "action": "upsert_registration",
                    "sheetId": sheet_id,
                    "tabName": tab_name,
                    "shortlistedTabName": shortlisted_tab,
                    "headers": SHEET_HEADERS,
                    "teamCode": team_code,
                    "isShortlisted": is_shortlisted,
                    "row": row,
                    **self._get_bridge_meta(),
                }
                return self._post_to_webhook(webhook_url, payload)

            return False, "Google Sheets sync webhook not configured."
        except Exception as err:
            logger.warning("Google Sheets single sync exception: %s", err)
            return False, str(err)

    def delete_registration(self, team_code: str) -> Tuple[bool, str]:
        """Removes a deleted registration from both Registrations and Shortlisted Teams tabs."""
        try:
            clean_code = (team_code or "").strip()
            if not clean_code:
                return False, "Missing team_code."

            webhook_url, sheet_id, tab_name, shortlisted_tab = self._resolve_webhook()
            if webhook_url:
                payload = {
                    "action": "delete_registration",
                    "sheetId": sheet_id,
                    "tabName": tab_name,
                    "shortlistedTabName": shortlisted_tab,
                    "teamCode": clean_code,
                    **self._get_bridge_meta(),
                }
                return self._post_to_webhook(webhook_url, payload)

            return False, "Google Sheets webhook not configured for deletion sync."
        except Exception as err:
            logger.warning("Google Sheets delete sync exception: %s", err)
            return False, str(err)


gsheets_service = GoogleSheetsService()
