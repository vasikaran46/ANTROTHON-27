"""
ANTROTHON'27 — Google Sheets Sync Service
Automatically appends and updates complete team registration details in Google Sheets
upon registration, payment verification, admin edits, status changes, rollbacks, and deletion.

Supported Modes:
1. Google Apps Script Web App Webhook (Recommended / matches Google Drive setup):
   - GOOGLE_SHEETS_WEBHOOK_URL=https://script.google.com/macros/s/.../exec
     (or reuses GOOGLE_DRIVE_WEBHOOK_URL when google_apps_script.js is updated + GOOGLE_SHEET_ID is set)
   - GOOGLE_SHEET_ID=<spreadsheet_id_or_full_google_sheet_url>
   - GOOGLE_SHEET_TAB_NAME=Registrations (optional, default: Registrations)

2. Google Service Account (Sheets API v4 fallback if no webhook is used):
   - GOOGLE_SERVICE_ACCOUNT_JSON or service_account.json + GOOGLE_SHEET_ID
"""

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

from app.config import (
    utc_now_naive,
    format_ist_datetime,
    format_ist_date,
    format_ist_time,
)

logger = logging.getLogger("antrothon.gsheets")

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_SHEETS_SCOPE = "https://www.googleapis.com/auth/spreadsheets"
GOOGLE_SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"

SHEET_HEADERS: List[str] = [
    "Team Code",
    "Team Name",
    "College / Institution",
    "Track",
    "Application Status",
    "Payment Status",
    "Payment Mode",
    "Amount Paid (INR)",
    "Transaction ID / UTR",
    "Order ID",
    "Payment Screenshot URL",
    "Team Size",
    # Team Leader (Member 1)
    "Leader Name",
    "Leader Email",
    "Leader Phone",
    "Leader College",
    "Leader Gender",
    "Leader Degree",
    "Leader Department",
    "Leader Year",
    # Member 2
    "Member 2 Name",
    "Member 2 Email",
    "Member 2 Phone",
    "Member 2 Gender",
    "Member 2 Degree",
    "Member 2 Department",
    "Member 2 Year",
    # Member 3
    "Member 3 Name",
    "Member 3 Email",
    "Member 3 Phone",
    "Member 3 Gender",
    "Member 3 Degree",
    "Member 3 Department",
    "Member 3 Year",
    # Member 4 (Optional)
    "Member 4 Name",
    "Member 4 Email",
    "Member 4 Phone",
    "Member 4 Gender",
    "Member 4 Degree",
    "Member 4 Department",
    "Member 4 Year",
    # Idea & Presentation
    "Idea Title",
    "Abstract / Summary",
    "Idea Description",
    "PPT Filename",
    "PPT File Link",
    # Admin & Timestamps
    "Admin Notes",
    "Registered Date (IST)",
    "Registered Time (IST)",
    "Registered At (IST)",
    "Last Updated (IST)",
]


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


def build_registration_row(reg: Any) -> List[Any]:
    """Serializes all fields of a Registration ORM object into the canonical sheet row."""
    members = reg.get_members() if hasattr(reg, "get_members") else []
    m2 = members[0] if len(members) > 0 and isinstance(members[0], dict) else {}
    m3 = members[1] if len(members) > 1 and isinstance(members[1], dict) else {}
    m4 = members[2] if len(members) > 2 and isinstance(members[2], dict) else {}

    def member_cols(m: Dict[str, Any]) -> List[Any]:
        return [
            _safe_sheet_cell(m.get("name", "")),
            _safe_sheet_cell(m.get("email", "")),
            _safe_sheet_cell(m.get("phone", "")),
            _safe_sheet_cell(m.get("gender", "")),
            _safe_sheet_cell(m.get("degree", "")),
            _safe_sheet_cell(m.get("department", m.get("dept", ""))),
            _safe_sheet_cell(m.get("year", "")),
        ]

    status_label = (getattr(reg, "status", "") or "submitted").replace("_", " ").title()
    payment_status_label = (getattr(reg, "payment_status", "") or "pending").upper()
    ppt_path = getattr(reg, "idea_ppt_path", "") or ""
    screenshot_url = getattr(reg, "payment_screenshot_url", "") or ""

    created_dt = getattr(reg, "created_at", None)
    updated_dt = getattr(reg, "updated_at", None) or utc_now_naive()
    reg_ist_full = _format_ist(created_dt) or (getattr(reg, "registered_at_ist", "") or "")
    reg_ist_date = format_ist_date(created_dt, fallback="") if created_dt else ""
    reg_ist_time = format_ist_time(created_dt, include_seconds=True, fallback="") if created_dt else ""

    row: List[Any] = [
        _safe_sheet_cell(getattr(reg, "team_code", "")),
        _safe_sheet_cell(getattr(reg, "team_name", "")),
        _safe_sheet_cell(getattr(reg, "college_name", "") or getattr(reg, "leader_college", "")),
        _safe_sheet_cell(getattr(reg, "track", "")),
        _safe_sheet_cell(status_label),
        _safe_sheet_cell(payment_status_label),
        _safe_sheet_cell(getattr(reg, "payment_mode", "") or ""),
        int(getattr(reg, "amount_paid", 0) or 0),
        _safe_sheet_cell(getattr(reg, "razorpay_payment_id", "") or ""),
        _safe_sheet_cell(getattr(reg, "razorpay_order_id", "") or ""),
        _safe_sheet_cell(screenshot_url),
        int(getattr(reg, "member_count", 0) or 0),
        # Leader
        _safe_sheet_cell(getattr(reg, "leader_name", "") or ""),
        _safe_sheet_cell(getattr(reg, "leader_email", "") or ""),
        _safe_sheet_cell(getattr(reg, "leader_phone", "") or ""),
        _safe_sheet_cell(getattr(reg, "leader_college", "") or getattr(reg, "college_name", "") or ""),
        _safe_sheet_cell(getattr(reg, "leader_gender", "") or ""),
        _safe_sheet_cell(getattr(reg, "leader_degree", "") or ""),
        _safe_sheet_cell(getattr(reg, "leader_department", "") or ""),
        _safe_sheet_cell(getattr(reg, "leader_year", "") or ""),
        # Crew members 2..4
        *member_cols(m2),
        *member_cols(m3),
        *member_cols(m4),
        # Idea & PPT
        _safe_sheet_cell(getattr(reg, "idea_title", "") or getattr(reg, "project_title", "") or ""),
        _safe_sheet_cell(getattr(reg, "idea_summary", "") or getattr(reg, "project_synopsis", "") or ""),
        _safe_sheet_cell(getattr(reg, "idea_description", "") or ""),
        _safe_sheet_cell(getattr(reg, "idea_ppt_filename", "") or ""),
        _safe_sheet_cell(ppt_path),
        # Admin & Timestamps
        _safe_sheet_cell(getattr(reg, "admin_notes", "") or ""),
        reg_ist_date,
        reg_ist_time,
        reg_ist_full,
        _format_ist(updated_dt),
    ]
    return row


class GoogleSheetsService:
    def __init__(self):
        self.project_root = Path(__file__).resolve().parent.parent.parent

    def _get_config(self) -> Tuple[str, str, str, str]:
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
        return sheets_webhook, drive_webhook, sheet_id, tab_name

    def _resolve_webhook(self) -> Tuple[str, str, str]:
        """Returns (webhook_url, sheet_id, tab_name) if webhook sync should run."""
        sheets_webhook, drive_webhook, sheet_id, tab_name = self._get_config()
        if sheets_webhook:
            return sheets_webhook, sheet_id, tab_name
        if drive_webhook and sheet_id:
            return drive_webhook, sheet_id, tab_name
        return "", sheet_id, tab_name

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
        webhook_url, sheet_id, _ = self._resolve_webhook()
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
                return False, f"Apps Script returned HTML ('{page_title}', HTTP {res.status_code}). Check Web App permissions/version ('Execute as: Me', 'Who has access: Anyone')."

            data = res.json()
            if data.get("success"):
                return True, str(data.get("message") or data.get("sheetUrl") or "Synced to Google Sheets.")
            err_msg = str(data.get("error") or f"Apps Script returned failure: {raw_text[:200]}")
            if "No base64 file data provided" in err_msg:
                return False, (
                    "The webhook URL is still running the old Drive-only Apps Script (v2.1). "
                    "In Google Apps Script, click Deploy -> Manage deployments -> Edit -> Version: 'New version' -> Deploy "
                    "(or set GOOGLE_SHEETS_WEBHOOK_URL to your new v3.0 Web App /exec URL)."
                )
            return False, err_msg
        except requests.exceptions.Timeout:
            return False, f"Google Sheets webhook timed out after {timeout} seconds."
        except Exception as err:
            return False, f"Google Sheets webhook error: {err}"

    def diagnose(self) -> Dict[str, Any]:
        """Checks current env config and probes the live Apps Script deployment version."""
        sheets_webhook, drive_webhook, sheet_id, tab_name = self._get_config()
        webhook_url, resolved_sheet_id, resolved_tab = self._resolve_webhook()
        sa_token = self._get_service_account_token() if resolved_sheet_id else None

        result: Dict[str, Any] = {
            "sheet_id_configured": bool(sheet_id),
            "sheet_id": sheet_id,
            "tab_name": tab_name,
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
                        "error": f"Returned HTML ('{match_title.group(1).strip() if match_title else 'HTML'}', HTTP {probe.status_code}). Check Web App access = 'Anyone'.",
                    }
                else:
                    info = probe.json()
                    result["live_script_status"] = {
                        "reachable": True,
                        "version": info.get("version"),
                        "service": info.get("service"),
                        "supports_sheets": str(info.get("version", "")) >= "3.0" or "Sheets" in str(info.get("service", "")),
                    }
            except Exception as err:
                result["live_script_status"] = {"reachable": False, "error": str(err)}

        return result

    def _sheets_api_upsert(self, sheet_id: str, tab_name: str, team_code: str, row: List[Any], token: str) -> Tuple[bool, str]:
        """Upserts a single registration row directly via Google Sheets REST API v4."""
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        encoded_tab = quote(f"'{tab_name}'!A:A", safe="")
        try:
            # Ensure header row exists
            read_res = requests.get(f"{GOOGLE_SHEETS_API_BASE}/{sheet_id}/values/{encoded_tab}", headers=headers, timeout=12)
            if read_res.status_code == 400 and "Unable to parse range" in read_res.text:
                # Create tab if missing
                requests.post(
                    f"{GOOGLE_SHEETS_API_BASE}/{sheet_id}:batchUpdate",
                    headers=headers,
                    json={"requests": [{"addSheet": {"properties": {"title": tab_name}}}]},
                    timeout=12,
                )
                col_a = []
            elif read_res.status_code == 200:
                col_a = read_res.json().get("values", [])
            else:
                return False, f"Google Sheets API read failed ({read_res.status_code}): {read_res.text[:200]}"

            if not col_a:
                header_range = quote(f"'{tab_name}'!A1", safe="")
                requests.put(
                    f"{GOOGLE_SHEETS_API_BASE}/{sheet_id}/values/{header_range}?valueInputOption=RAW",
                    headers=headers,
                    json={"values": [SHEET_HEADERS]},
                    timeout=12,
                )
                col_a = [[SHEET_HEADERS[0]]]

            target_row_num = None
            for idx, r in enumerate(col_a, start=1):
                if idx == 1:
                    continue
                if r and str(r[0]).strip() == team_code:
                    target_row_num = idx
                    break

            if target_row_num:
                update_range = quote(f"'{tab_name}'!A{target_row_num}", safe="")
                resp = requests.put(
                    f"{GOOGLE_SHEETS_API_BASE}/{sheet_id}/values/{update_range}?valueInputOption=USER_ENTERED",
                    headers=headers,
                    json={"values": [row]},
                    timeout=12,
                )
            else:
                append_range = quote(f"'{tab_name}'!A1", safe="")
                resp = requests.post(
                    f"{GOOGLE_SHEETS_API_BASE}/{sheet_id}/values/{append_range}:append?valueInputOption=USER_ENTERED&insertDataOption=INSERT_ROWS",
                    headers=headers,
                    json={"values": [row]},
                    timeout=12,
                )

            if resp.status_code in (200, 201):
                return True, f"Team {team_code} synced via Google Sheets API."
            return False, f"Google Sheets API write failed ({resp.status_code}): {resp.text[:200]}"
        except Exception as err:
            return False, f"Google Sheets API exception: {err}"

    def sync_registration(self, reg: Any) -> Tuple[bool, str]:
        """Appends or updates a single team registration in Google Sheets. Never raises."""
        try:
            team_code = str(getattr(reg, "team_code", "") or "").strip()
            if not team_code:
                return False, "Missing team_code."

            webhook_url, sheet_id, tab_name = self._resolve_webhook()
            row = build_registration_row(reg)

            if webhook_url:
                payload = {
                    "action": "upsert_registration",
                    "sheetId": sheet_id,
                    "tabName": tab_name,
                    "headers": SHEET_HEADERS,
                    "teamCode": team_code,
                    "row": row,
                }
                ok, msg = self._post_to_webhook(webhook_url, payload)
                if ok:
                    logger.info("[+] Synced registration %s to Google Sheets.", team_code)
                else:
                    logger.warning("[!] Google Sheets sync note for %s: %s", team_code, msg)
                return ok, msg

            if sheet_id:
                token = self._get_service_account_token()
                if token:
                    ok, msg = self._sheets_api_upsert(sheet_id, tab_name, team_code, row, token)
                    if ok:
                        logger.info("[+] Synced registration %s to Google Sheets API.", team_code)
                    else:
                        logger.warning("[!] Google Sheets API sync note for %s: %s", team_code, msg)
                    return ok, msg

            return False, "Google Sheets sync is not configured (set GOOGLE_SHEET_ID or GOOGLE_SHEETS_WEBHOOK_URL)."
        except Exception as err:
            logger.warning("Google Sheets sync exception: %s", err)
            return False, str(err)

    def delete_registration(self, team_code: str) -> Tuple[bool, str]:
        """Deletes a registration row matching team_code from Google Sheets. Never raises."""
        try:
            clean_code = (team_code or "").strip()
            if not clean_code:
                return False, "Missing team_code."

            webhook_url, sheet_id, tab_name = self._resolve_webhook()
            if webhook_url:
                payload = {
                    "action": "delete_registration",
                    "sheetId": sheet_id,
                    "tabName": tab_name,
                    "teamCode": clean_code,
                }
                ok, msg = self._post_to_webhook(webhook_url, payload)
                if ok:
                    logger.info("[+] Removed %s from Google Sheets.", clean_code)
                else:
                    logger.warning("[!] Google Sheets delete sync note for %s: %s", clean_code, msg)
                return ok, msg

            return False, "Google Sheets webhook not configured for deletion sync."
        except Exception as err:
            logger.warning("Google Sheets delete sync exception: %s", err)
            return False, str(err)

    def sync_all(self, registrations: List[Any]) -> Tuple[bool, str]:
        """Bulk-syncs all provided registrations to Google Sheets. Never raises."""
        try:
            webhook_url, sheet_id, tab_name = self._resolve_webhook()
            rows = [build_registration_row(r) for r in registrations]

            if webhook_url:
                payload = {
                    "action": "sync_all_registrations",
                    "sheetId": sheet_id,
                    "tabName": tab_name,
                    "headers": SHEET_HEADERS,
                    "rows": rows,
                }
                ok, msg = self._post_to_webhook(webhook_url, payload)
                if ok:
                    logger.info("[+] Bulk synced %d registrations to Google Sheets.", len(rows))
                return ok, msg

            if sheet_id:
                token = self._get_service_account_token()
                if token:
                    ok_count = 0
                    for r in registrations:
                        ok, _ = self._sheets_api_upsert(
                            sheet_id, tab_name, r.team_code, build_registration_row(r), token
                        )
                        if ok:
                            ok_count += 1
                    return ok_count == len(registrations), f"Synced {ok_count}/{len(registrations)} teams via Sheets API."

            return False, "Google Sheets sync is not configured. Add GOOGLE_SHEET_ID (or GOOGLE_SHEETS_WEBHOOK_URL) to .env / Vercel env vars."
        except Exception as err:
            logger.warning("Google Sheets bulk sync exception: %s", err)
            return False, str(err)


gsheets_service = GoogleSheetsService()
