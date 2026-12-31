import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from dotenv import load_dotenv

from fastapi import FastAPI, Request, Form, Depends, HTTPException, status, Query, UploadFile, File, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, RedirectResponse, Response, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.config import settings, IST, utc_now_naive, to_ist, format_ist_datetime
from app.database import init_db, get_db, SessionLocal, Registration, PreRegistrationAlert, RegistrationAuditLog, TempUploadChunk, get_supabase_client
from app.services.payment import payment_service
from app.services.export import generate_excel_spreadsheet, generate_csv_spreadsheet

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("antrothon.main")

# Initialize database schema
init_db()

app = FastAPI(
    title="ANTROTHON'27 Hackathon Platform",
    description="Think Human. Innovate for Society. Inter-College Hackathon by PIIC",
    version="1.0.0"
)

# Cross-origin support for Cloudflare Pages frontend -> Render backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

# Add session middleware for admin authentication
app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY, max_age=86400, same_site="lax")

BASE_DIR = Path(__file__).resolve().parent
import tempfile
if os.getenv("VERCEL"):
    UPLOAD_PPT_DIR = Path(tempfile.gettempdir()) / "antrothon_uploads"
    UPLOAD_PPT_DIR.mkdir(parents=True, exist_ok=True)
else:
    try:
        UPLOAD_PPT_DIR = BASE_DIR / "static" / "uploads" / "ppt"
        UPLOAD_PPT_DIR.mkdir(parents=True, exist_ok=True)
        # Probe write permission
        _test_file = UPLOAD_PPT_DIR / ".write_probe"
        _test_file.touch()
        _test_file.unlink()
    except Exception:
        UPLOAD_PPT_DIR = Path(tempfile.gettempdir()) / "antrothon_uploads"
        UPLOAD_PPT_DIR.mkdir(parents=True, exist_ok=True)

static_dir = BASE_DIR / "static"
if not static_dir.exists():
    static_dir = Path(__file__).resolve().parent.parent / "app" / "static"
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

templates_dir = BASE_DIR / "templates"
if not templates_dir.exists():
    templates_dir = Path(__file__).resolve().parent.parent / "app" / "templates"
templates = Jinja2Templates(directory=str(templates_dir))

def _refresh_local_env() -> None:
    """Reloads local .env file if present (skipped cleanly in serverless Vercel)."""
    env_file = BASE_DIR.parent / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=True)


_last_sheets_auto_sync_mono: float = 0.0


def _sync_all_to_sheets(db: Session) -> None:
    """Auto-syncs all teams (Registrations + Shortlisted Teams) without blocking caller flow."""
    try:
        _refresh_local_env()
        from app.services.gsheets import gsheets_service
        if not gsheets_service.is_configured():
            return
        all_regs = db.query(Registration).order_by(Registration.created_at.asc(), Registration.id.asc()).all()
        gsheets_service.sync_all(all_regs)
    except Exception as sheet_err:
        logger.warning("Google Sheets auto-sync skipped: %s", sheet_err)


def _sync_registration_to_sheets(db: Session, reg: Registration) -> None:
    """Fast single-row upsert to Google Sheets, falling back to full sync when needed."""
    try:
        _refresh_local_env()
        from app.services.gsheets import gsheets_service
        if not gsheets_service.is_configured():
            return
        ok, _ = gsheets_service.sync_registration(reg)
        if not ok:
            all_regs = db.query(Registration).order_by(Registration.created_at.asc(), Registration.id.asc()).all()
            gsheets_service.sync_all(all_regs)
    except Exception as sheet_err:
        logger.warning("Google Sheets single-row auto-sync skipped: %s", sheet_err)


def _sync_all_to_sheets_background() -> None:
    """Runs automatic Google Sheets reconciliation using an isolated DB session."""
    db_bg = SessionLocal()
    try:
        _sync_all_to_sheets(db_bg)
    finally:
        db_bg.close()


def _get_public_config_payload(db: Optional[Session] = None) -> Dict[str, Any]:
    """Returns non-sensitive runtime settings and live registration counts for static frontends."""
    total_registered = 0
    if db is not None:
        try:
            total_registered = db.query(Registration).filter(Registration.payment_status.in_(("paid", "free"))).count()
        except Exception as err:
            logger.warning("Failed counting registered teams for /api/config: %s", err)
    return {
        "min_team_members": settings.MIN_TEAM_MEMBERS,
        "max_team_members": settings.MAX_TEAM_MEMBERS,
        "total_finalists": settings.TOTAL_FINALISTS,
        "registration_fee_inr": settings.REGISTRATION_FEE_INR,
        "finalist_fee_per_head_inr": settings.FINALIST_FEE_PER_HEAD_INR,
        "payment_mode": settings.PAYMENT_MODE,
        "is_free_registration": settings.is_free_registration,
        "is_registration_open": settings.is_registration_open,
        "razorpay_configured": settings.is_razorpay_configured,
        "razorpay_key_id": settings.RAZORPAY_KEY_ID or "rzp_test_simulated",
        "bank_account_name": settings.BANK_ACCOUNT_NAME,
        "bank_account_number": settings.BANK_ACCOUNT_NUMBER,
        "bank_name": settings.BANK_NAME,
        "bank_branch": settings.BANK_BRANCH,
        "bank_ifsc": settings.BANK_IFSC,
        "upi_id": settings.UPI_ID,
        "upi_payee_name": settings.UPI_PAYEE_NAME,
        "upi_qr_image": settings.UPI_QR_IMAGE,
        "whatsapp_track_1_url": settings.WHATSAPP_TRACK_1_URL,
        "whatsapp_track_2_url": settings.WHATSAPP_TRACK_2_URL,
        "whatsapp_track_3_url": settings.WHATSAPP_TRACK_3_URL,
        "instagram_url": settings.INSTAGRAM_URL,
        "registration_open_date": settings.REGISTRATION_OPEN_DATE_STR,
        "registration_deadline": settings.REGISTRATION_DEADLINE_STR,
        "finalist_announcement_date": settings.FINALIST_ANNOUNCEMENT_DATE_STR,
        "hackathon_start_date": settings.HACKATHON_START_DATE_STR,
        "hackathon_end_date": settings.HACKATHON_END_DATE_STR,
        "registered_teams_count": total_registered,
    }


@app.get("/api/health")
async def api_health():
    return {"status": "ok", "service": "antrothon-backend", "version": "1.0.0"}


@app.get("/api/config")
def api_public_config(db: Session = Depends(get_db)):
    return _get_public_config_payload(db)


@app.get("/api/confirmation/{team_code}")
def api_confirmation_details(team_code: str, db: Session = Depends(get_db)):
    reg = db.query(Registration).filter(Registration.team_code == team_code).first()
    if not reg:
        return JSONResponse(status_code=404, content={"success": False, "message": "Registration record not found."})

    track_lower = (reg.track or "").lower()
    if "track 1" in track_lower or "safety" in track_lower or "1" in track_lower:
        wa_url = settings.WHATSAPP_TRACK_1_URL
        track_num = "1"
        track_name = "Track 1: Human Safety, Rights & Empowerment"
    elif "track 2" in track_lower or "health" in track_lower or "education" in track_lower or "2" in track_lower:
        wa_url = settings.WHATSAPP_TRACK_2_URL
        track_num = "2"
        track_name = "Track 2: Health, Education & Digital Innovation"
    elif "track 3" in track_lower or "sustainability" in track_lower or "communities" in track_lower or "3" in track_lower:
        wa_url = settings.WHATSAPP_TRACK_3_URL
        track_num = "3"
        track_name = "Track 3: Sustainability & Smart Communities"
    else:
        wa_url = settings.WHATSAPP_TRACK_1_URL
        track_num = "1"
        track_name = reg.track

    return {
        "success": True,
        "registration": reg.to_dict(),
        "members": reg.get_members(),
        "whatsapp_url": wa_url,
        "track_num": track_num,
        "track_name": track_name,
        "payment_details": {
            "finalist_fee_per_head_inr": settings.FINALIST_FEE_PER_HEAD_INR,
            "bank_account_name": settings.BANK_ACCOUNT_NAME,
            "bank_account_number": settings.BANK_ACCOUNT_NUMBER,
            "bank_ifsc": settings.BANK_IFSC,
            "upi_id": settings.UPI_ID,
            "upi_payee_name": settings.UPI_PAYEE_NAME,
            "instagram_url": settings.INSTAGRAM_URL,
        },
    }


# Inject common context to all templates
def get_base_context(request: Request) -> dict:
    return {
        "request": request,
        "settings": settings,
        "now": datetime.now(),
        "is_reg_open": settings.is_registration_open,
        "reg_open_date_iso": settings.REGISTRATION_OPEN_DATE_STR,
        "reg_deadline_iso": settings.REGISTRATION_DEADLINE_STR,
        "hackathon_date_iso": settings.HACKATHON_START_DATE_STR,
        "razorpay_configured": settings.is_razorpay_configured,
        "razorpay_key_id": settings.RAZORPAY_KEY_ID or "rzp_test_simulated"
    }

def _api_only_page_response(request: Request, target_path: Optional[str] = None) -> Response:
    """Returns API info on / or redirects/blocks HTML routes when Render runs backend-only."""
    if target_path is not None and settings.FRONTEND_URL:
        qs = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(f"{settings.public_frontend_url}{target_path}{qs}", status_code=status.HTTP_302_FOUND)
    if target_path is not None:
        return JSONResponse(
            status_code=404,
            content={
                "success": False,
                "detail": "Frontend pages are hosted separately on Cloudflare Pages. Set FRONTEND_URL on Render to redirect browser routes.",
                "backend_health": "/api/health",
            },
        )
    return JSONResponse(
        content={
            "status": "online",
            "service": "ANTROTHON'27 Backend API",
            "frontend_url": settings.public_frontend_url,
            "endpoints": {
                "health": "/api/health",
                "config": "/api/config",
            },
        }
    )


# ----------------- PUBLIC ROUTES ----------------- #

@app.get("/", response_class=HTMLResponse)
async def home_page(request: Request, db: Session = Depends(get_db)):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request)
    context = get_base_context(request)
    total_reg = db.query(Registration).filter(Registration.payment_status.in_(("paid", "free"))).count()
    context["total_registered_teams"] = total_reg
    return templates.TemplateResponse(request=request, name="index.html", context=context)

@app.get("/download/idea-template")
async def download_idea_template():
    """
    Serves the official ANTROTHON'27 Idea Presentation PPT Template (SIH Standard).
    """
    ppt_path = BASE_DIR / "static" / "downloads" / "ANTROTHON27_Idea_Presentation_Template.pptx"
    if not ppt_path.exists():
        from scripts.generate_ppt_template import create_template
        create_template()
    return FileResponse(
        path=str(ppt_path),
        filename="ANTROTHON27_Idea_Presentation_Template.pptx",
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation"
    )

@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/register")
    context = get_base_context(request)
    context["allow_registration"] = True
    return templates.TemplateResponse(request=request, name="register.html", context=context)

@app.get("/confirmation/{team_code}", response_class=HTMLResponse)
async def confirmation_page(request: Request, team_code: str, db: Session = Depends(get_db)):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, f"/confirmation?code={team_code}")
    context = get_base_context(request)
    reg = db.query(Registration).filter(Registration.team_code == team_code).first()
    if not reg:
        raise HTTPException(status_code=404, detail="Registration record not found.")
    context["registration"] = reg
    context["members"] = reg.get_members()
    return templates.TemplateResponse(request=request, name="confirmation.html", context=context)

@app.get("/invoice/{team_code}")
async def invoice_page(request: Request, team_code: str):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, f"/confirmation?code={team_code}")
    return RedirectResponse(f"/confirmation/{team_code}", status_code=status.HTTP_302_FOUND)

# ----------------- CONVENIENCE NAV ROUTES ----------------- #

@app.get("/tracks")
async def nav_tracks(request: Request):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/#tracks")
    return RedirectResponse("/#tracks", status_code=status.HTTP_302_FOUND)

@app.get("/schedule")
@app.get("/timeline")
async def nav_schedule(request: Request):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/#timeline")
    return RedirectResponse("/#timeline", status_code=status.HTTP_302_FOUND)

@app.get("/about")
async def nav_about(request: Request):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/#about")
    return RedirectResponse("/#about", status_code=status.HTTP_302_FOUND)

@app.get("/fees")
@app.get("/rules")
async def nav_fees(request: Request):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/#fees")
    return RedirectResponse("/#fees", status_code=status.HTTP_302_FOUND)

@app.get("/team")
@app.get("/contact")
async def nav_team(request: Request):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/#team")
    return RedirectResponse("/#team", status_code=status.HTTP_302_FOUND)

@app.get("/faq")
async def nav_faq(request: Request):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/#faq")
    return RedirectResponse("/#faq", status_code=status.HTTP_302_FOUND)

# ----------------- FILE UPLOAD & SIGNED TOKEN HELPERS ----------------- #

MAX_UPLOAD_FILE_BYTES = 10 * 1024 * 1024
MAX_CHUNK_BYTES = 4 * 1024 * 1024
PPT_ALLOWED_EXTS = {".ppt", ".pptx", ".pdf"}
SCREENSHOT_ALLOWED_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".pdf"}


def _sign_uploaded_file_token(file_kind: str, raw_filename: str, saved_filename: str, file_url: str) -> str:
    payload_dict = {
        "kind": file_kind,
        "filename": raw_filename[:256],
        "saved_filename": saved_filename[:256],
        "url": file_url[:512],
        "exp": int(time.time()) + 7200,
    }
    payload_bytes = json.dumps(payload_dict, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii")
    sig = hmac.new(settings.SECRET_KEY.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def _verify_uploaded_file_token(token: str, expected_kind: str) -> Optional[Dict[str, Any]]:
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig = token.rsplit(".", 1)
        expected_sig = hmac.new(
            settings.SECRET_KEY.encode("utf-8"),
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not secrets.compare_digest(sig, expected_sig):
            return None
        payload_bytes = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
        data = json.loads(payload_bytes.decode("utf-8"))
        if not isinstance(data, dict) or data.get("kind") != expected_kind:
            return None
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        url = str(data.get("url") or "").strip()
        if not url or not (url.startswith("/") or url.lower().startswith(("https://", "http://"))):
            return None
        return data
    except Exception:
        return None


def _validate_upload_spec(file_kind: str, filename: str, size_bytes: Optional[int] = None) -> Optional[str]:
    if file_kind not in ("ppt", "screenshot"):
        return "Invalid upload file type."
    clean_name = (filename or "").strip()
    if not clean_name:
        return "Uploaded file name is missing."
    ext = Path(clean_name).suffix.lower()
    if file_kind == "ppt":
        if ext not in PPT_ALLOWED_EXTS:
            return "Idea Presentation must be in .pptx, .ppt, or .pdf format."
        if size_bytes is not None:
            if size_bytes <= 0:
                return "Uploaded Idea Presentation file is empty. Please upload a valid file."
            if size_bytes > MAX_UPLOAD_FILE_BYTES:
                return "Idea Presentation file size exceeds maximum limit of 10MB."
    else:
        if ext not in SCREENSHOT_ALLOWED_EXTS:
            return "Payment Screenshot must be in .png, .jpg, .jpeg, .webp, or .pdf format."
        if size_bytes is not None:
            if size_bytes <= 0:
                return "Uploaded Payment Screenshot file is empty. Please upload a valid receipt."
            if size_bytes > MAX_UPLOAD_FILE_BYTES:
                return "Payment Screenshot file size exceeds maximum limit of 10MB."
    return None


def _resolve_upload_mime_and_folder(file_kind: str, ext: str) -> Tuple[str, str]:
    if file_kind == "ppt":
        mime_type = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        if ext == ".pdf":
            mime_type = "application/pdf"
        elif ext == ".ppt":
            mime_type = "application/vnd.ms-powerpoint"
        folder_id = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "").strip() or settings.GOOGLE_DRIVE_FOLDER_ID
        return mime_type, folder_id

    mime_type = "image/jpeg"
    if ext == ".png":
        mime_type = "image/png"
    elif ext == ".webp":
        mime_type = "image/webp"
    elif ext == ".pdf":
        mime_type = "application/pdf"
    folder_id = (
        os.getenv("GOOGLE_DRIVE_PAYMENT_FOLDER_ID", "").strip()
        or getattr(settings, "GOOGLE_DRIVE_PAYMENT_FOLDER_ID", "").strip()
        or settings.GOOGLE_DRIVE_FOLDER_ID
    )
    return mime_type, folder_id


def _build_upload_prefix(team_name: str = "", team_code: str = "") -> str:
    if team_code:
        return team_code
    clean_team = re.sub(r"[^a-zA-Z0-9_-]", "_", (team_name or "").strip())[:24].strip("_")
    suffix = secrets.token_hex(3).upper()
    return f"ANTRO27_{clean_team}_{suffix}" if clean_team else f"ANTRO27_{suffix}"


def _store_upload_bytes(
    file_bytes: bytes,
    raw_filename: str,
    file_kind: str,
    prefix_code: str,
) -> Tuple[bool, str, str, Optional[str]]:
    """Uploads PPT or Payment Screenshot to Google Drive, with local disk fallback outside serverless."""
    _refresh_local_env()
    safe_name = re.sub(r"[^a-zA-Z0-9_\.-]", "_", raw_filename)[:140]
    ext = Path(raw_filename).suffix.lower()
    saved_filename = (
        f"{prefix_code}_Payment_Receipt_{safe_name}"
        if file_kind == "screenshot"
        else f"{prefix_code}_{safe_name}"
    )[:256]

    mime_type, target_folder = _resolve_upload_mime_and_folder(file_kind, ext)
    from app.services.gdrive import gdrive_service

    try:
        upload_ok, drive_res, _file_id = gdrive_service.upload_file(
            file_bytes=file_bytes,
            filename=saved_filename,
            mime_type=mime_type,
            folder_id=target_folder,
        )
        if upload_ok and drive_res:
            logger.info("[+] Uploaded %s to Google Drive (%s): %s", file_kind, target_folder, drive_res)
            return True, drive_res, saved_filename, None
        logger.warning("[!] Google Drive %s upload note: %s", file_kind, drive_res)
    except Exception as drive_err:
        drive_res = str(drive_err)
        logger.warning("Google Drive %s upload error: %s", file_kind, drive_err)

    if (os.getenv("VERCEL") or os.getenv("RENDER")) and gdrive_service.is_configured():
        return False, "", saved_filename, f"Could not save {file_kind} to Google Drive ({drive_res}). Please try again."

    # Local / non-serverless fallback
    subdir = "receipts" if file_kind == "screenshot" else "ppt"
    fallback_url = f"/static/uploads/{subdir}/{saved_filename}"
    try:
        target_dir = (
            UPLOAD_PPT_DIR
            if file_kind == "ppt"
            else (BASE_DIR / "static" / "uploads" / "receipts")
        )
        target_dir.mkdir(parents=True, exist_ok=True)
        with open(target_dir / saved_filename, "wb") as fh:
            fh.write(file_bytes)
    except Exception as write_err:
        logger.warning("Local %s fallback write skipped: %s", file_kind, write_err)

    return True, fallback_url, saved_filename, None


@app.post("/api/upload-file")
async def api_upload_file_direct(
    file: UploadFile = File(...),
    file_kind: str = Form("ppt"),
    team_name: str = Form(""),
):
    """Single-request file upload endpoint for files safely under serverless request size limits."""
    raw_filename = (file.filename or "").strip()
    file_bytes = await file.read()
    validation_err = _validate_upload_spec(file_kind, raw_filename, len(file_bytes))
    if validation_err:
        return JSONResponse(status_code=422, content={"success": False, "message": validation_err})

    ok, file_url, saved_filename, err_msg = _store_upload_bytes(
        file_bytes=file_bytes,
        raw_filename=raw_filename,
        file_kind=file_kind,
        prefix_code=_build_upload_prefix(team_name=team_name),
    )
    if not ok:
        return JSONResponse(status_code=502, content={"success": False, "message": err_msg or "File upload failed."})

    token = _sign_uploaded_file_token(file_kind, raw_filename, saved_filename, file_url)
    return {
        "success": True,
        "upload_token": token,
        "url": file_url,
        "filename": raw_filename,
        "saved_filename": saved_filename,
    }


@app.post("/api/upload-file/chunk")
async def api_upload_file_chunk(
    upload_id: str = Form(...),
    chunk_index: int = Form(...),
    total_chunks: int = Form(...),
    file_kind: str = Form("ppt"),
    filename: str = Form(...),
    chunk: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Stores a single <=2.5MB upload chunk so files up to 10MB bypass serverless 4.5MB caps."""
    clean_upload_id = re.sub(r"[^a-zA-Z0-9_-]", "", (upload_id or "").strip())[:64]
    if not clean_upload_id:
        return JSONResponse(status_code=422, content={"success": False, "message": "Invalid upload session ID."})

    if total_chunks < 1 or total_chunks > 20 or chunk_index < 0 or chunk_index >= total_chunks:
        return JSONResponse(status_code=422, content={"success": False, "message": "Invalid upload chunk index."})

    spec_err = _validate_upload_spec(file_kind, filename, None)
    if spec_err:
        return JSONResponse(status_code=422, content={"success": False, "message": spec_err})

    chunk_bytes = await chunk.read()
    if not chunk_bytes:
        return JSONResponse(status_code=422, content={"success": False, "message": "Received an empty upload chunk."})
    if len(chunk_bytes) > MAX_CHUNK_BYTES:
        return JSONResponse(status_code=413, content={"success": False, "message": "Chunk exceeds maximum allowed chunk size."})

    try:
        if chunk_index == 0:
            cutoff = utc_now_naive() - timedelta(hours=2)
            db.query(TempUploadChunk).filter(TempUploadChunk.created_at < cutoff).delete(synchronize_session=False)

        # Idempotent retry for a chunk index
        db.query(TempUploadChunk).filter(
            TempUploadChunk.upload_id == clean_upload_id,
            TempUploadChunk.chunk_index == chunk_index,
        ).delete(synchronize_session=False)

        db.add(TempUploadChunk(
            upload_id=clean_upload_id,
            chunk_index=chunk_index,
            total_chunks=total_chunks,
            file_kind=file_kind,
            filename=filename[:256],
            chunk_b64=base64.b64encode(chunk_bytes).decode("ascii"),
            created_at=utc_now_naive(),
        ))
        db.commit()
    except Exception as chunk_err:
        db.rollback()
        logger.error("Chunk storage error (%s #%d): %s", clean_upload_id, chunk_index, chunk_err)
        return JSONResponse(status_code=500, content={"success": False, "message": f"Failed to stage upload chunk: {chunk_err}"})

    return {"success": True, "upload_id": clean_upload_id, "chunk_index": chunk_index}


@app.post("/api/upload-file/complete")
async def api_upload_file_complete(request: Request, db: Session = Depends(get_db)):
    """Reassembles staged chunks, uploads to Google Drive, cleans up DB rows, and returns a signed token."""
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"success": False, "message": "Invalid JSON payload."})

    if not isinstance(body, dict):
        return JSONResponse(status_code=400, content={"success": False, "message": "Invalid JSON object."})

    clean_upload_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(body.get("upload_id", "")).strip())[:64]
    try:
        total_chunks = int(body.get("total_chunks") or 0)
    except (ValueError, TypeError):
        total_chunks = 0
    file_kind = str(body.get("file_kind", "ppt")).strip()
    filename = str(body.get("filename", "")).strip()
    team_name = str(body.get("team_name", "")).strip()

    if not clean_upload_id or total_chunks < 1 or total_chunks > 20:
        return JSONResponse(status_code=422, content={"success": False, "message": "Invalid upload completion request."})

    rows = (
        db.query(TempUploadChunk)
        .filter(TempUploadChunk.upload_id == clean_upload_id)
        .order_by(TempUploadChunk.chunk_index.asc())
        .all()
    )

    if len(rows) != total_chunks or [r.chunk_index for r in rows] != list(range(total_chunks)):
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Incomplete file chunks received. Please try submitting again."},
        )

    try:
        file_bytes = b"".join(base64.b64decode(r.chunk_b64.encode("ascii")) for r in rows)
    except Exception:
        return JSONResponse(status_code=422, content={"success": False, "message": "Corrupted file chunk encoding."})
    finally:
        try:
            db.query(TempUploadChunk).filter(TempUploadChunk.upload_id == clean_upload_id).delete(synchronize_session=False)
            db.commit()
        except Exception:
            db.rollback()

    validation_err = _validate_upload_spec(file_kind, filename, len(file_bytes))
    if validation_err:
        return JSONResponse(status_code=422, content={"success": False, "message": validation_err})

    ok, file_url, saved_filename, err_msg = _store_upload_bytes(
        file_bytes=file_bytes,
        raw_filename=filename,
        file_kind=file_kind,
        prefix_code=_build_upload_prefix(team_name=team_name),
    )
    if not ok:
        return JSONResponse(status_code=502, content={"success": False, "message": err_msg or "Cloud upload failed."})

    token = _sign_uploaded_file_token(file_kind, filename, saved_filename, file_url)
    return {
        "success": True,
        "upload_token": token,
        "url": file_url,
        "filename": filename,
        "saved_filename": saved_filename,
    }


# ----------------- REGISTRATION & PAYMENT API ----------------- #

@app.get("/api/check-team-name")
def api_check_team_name(name: str = Query("", description="Team name to verify"), db: Session = Depends(get_db)):
    clean_name = name.strip()
    if not clean_name:
        return {"available": False, "message": "Team name cannot be empty."}
    
    # Check if team name already exists case-insensitively
    existing = db.query(Registration).filter(
        func.lower(Registration.team_name) == clean_name.lower()
    ).first()

    if existing:
        return {
            "available": False,
            "message": f"Team name '{clean_name}' is already reserved by another team (team names are unique & case-insensitive).",
            "existing_name": existing.team_name
        }
    
    return {
        "available": True,
        "message": f"Team name '{clean_name}' is available for registration."
    }

@app.post("/api/register")
async def api_submit_registration(request: Request, db: Session = Depends(get_db)):
    """
    Validates team data, idea dossier, PPT presentation upload,
    and generates a registration payment order.
    Enforces team size 3 to 4 members.
    """
    content_type = request.headers.get("content-type", "")
    data = {}
    idea_ppt_file = None
    payment_screenshot_file = None

    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        for k, v in form.items():
            if k == "idea_ppt":
                idea_ppt_file = v
            elif k in ("payment_screenshot", "payment_proof"):
                payment_screenshot_file = v
            else:
                data[k] = v
        
        # Parse members JSON if sent as string
        if isinstance(data.get("members"), str):
            try:
                data["members"] = json.loads(data["members"])
            except Exception:
                data["members"] = []
    else:
        try:
            data = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid request payload.")

    team_name = str(data.get("team_name", "")).strip()
    college_name = str(data.get("college_name", "")).strip()
    track = str(data.get("track", "")).strip()

    leader_name = str(data.get("leader_name", "")).strip()
    leader_email = str(data.get("leader_email", "")).strip().lower()
    leader_phone = str(data.get("leader_phone", "")).strip()
    leader_college = str(data.get("leader_college", "")).strip() or college_name
    leader_degree = str(data.get("leader_degree", "")).strip()
    leader_department = str(data.get("leader_department", "")).strip()
    leader_year = str(data.get("leader_year", "")).strip()
    leader_gender = str(data.get("leader_gender", "")).strip()
    leader_id_number = str(data.get("leader_id_number", "")).strip()

    idea_title = str(data.get("idea_title", "")).strip()
    idea_description = str(data.get("idea_description", "")).strip()
    idea_summary = str(data.get("idea_summary", "")).strip()

    members_list = data.get("members", [])
    if isinstance(members_list, str):
        try:
            members_list = json.loads(members_list)
        except Exception:
            members_list = []
    if not isinstance(members_list, list):
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Invalid crew members payload."}
        )

    # Validate essential team & leader fields
    if not (team_name and college_name and track and leader_name and leader_email and leader_phone and leader_degree and leader_gender and leader_year and leader_department):
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "All Team Specification and Team Leader fields (including Gender, Degree, Year of Study, and Department) are compulsory."}
        )

    ALLOWED_TRACKS = {
        "Track 1: Human Safety, Rights & Empowerment",
        "Track 2: Health, Education & Digital Innovation",
        "Track 3: Sustainability & Smart Communities",
    }
    if track not in ALLOWED_TRACKS:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Please select a valid Hackathon Track."}
        )

    leader_phone_digits = re.sub(r"\D", "", leader_phone)
    if len(leader_phone_digits) < 10 or len(leader_phone_digits) > 15:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Please provide a valid 10-digit Mobile Number for the Team Leader."}
        )
    if not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", leader_email):
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Please provide a valid Email ID for the Team Leader."}
        )

    # Enforce case-insensitive unique team name
    existing_team = db.query(Registration).filter(
        func.lower(Registration.team_name) == team_name.lower()
    ).first()
    if existing_team:
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "message": f"Team name '{team_name}' is already reserved by another team (team names are unique & case-insensitive). Please choose a different team name."
            }
        )

    # Normalize CRLF line endings sent by browser FormData so limits match frontend textarea length
    idea_summary = idea_summary.replace("\r\n", "\n")
    idea_description = idea_description.replace("\r\n", "\n")

    # Validate Idea Submission fields
    if not idea_title:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Idea Title is required."}
        )
    if len(idea_title) > 100:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": f"Idea Title exceeds maximum limit of 100 characters (Current length: {len(idea_title)})."}
        )

    if not idea_summary:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Abstract / Summary is required."}
        )
    if len(idea_summary) > 10000:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": f"Abstract / Summary exceeds maximum limit of 10,000 characters (Current length: {len(idea_summary)})."}
        )

    if not idea_description:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Idea Description is required."}
        )
    if len(idea_description) > 50000:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": f"Idea Description exceeds maximum limit of 50,000 characters (Current length: {len(idea_description)})."}
        )

    # Validate team size: leader + members must be within MIN/MAX (3 to 4 members)
    total_team_size = 1 + len(members_list)
    if total_team_size < settings.MIN_TEAM_MEMBERS or total_team_size > settings.MAX_TEAM_MEMBERS:
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "message": f"Team size must be between {settings.MIN_TEAM_MEMBERS} and {settings.MAX_TEAM_MEMBERS} members (Leader + {settings.MIN_TEAM_MEMBERS - 1} to {settings.MAX_TEAM_MEMBERS - 1} members)."
            }
        )

    # Normalize whitespace and enforce DB column limits safely
    team_name = team_name[:128]
    college_name = college_name[:256]
    leader_name = leader_name[:128]
    leader_email = leader_email[:128]
    leader_phone = re.sub(r"\s+", " ", leader_phone)[:20]
    leader_college = leader_college[:256]
    leader_degree = leader_degree[:128]
    leader_department = leader_department[:128]
    leader_year = leader_year[:32]
    leader_gender = leader_gender[:32]
    leader_id_number = leader_id_number[:64]

    # Clean and validate each crew member (all fields compulsory)
    cleaned_members = []
    for idx, m in enumerate(members_list, start=2):
        if not isinstance(m, dict):
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Invalid data submitted for Crew Member #{idx}."}
            )
        m_name = str(m.get("name", "")).strip()[:128]
        m_email = str(m.get("email", "")).strip().lower()[:128]
        m_phone = re.sub(r"\s+", " ", str(m.get("phone", "")).strip())[:20]
        m_gender = str(m.get("gender", "")).strip()[:32]
        m_degree = str(m.get("degree", "")).strip()[:128]
        m_dept = str(m.get("department", "")).strip()[:128]
        m_year = str(m.get("year", "")).strip()[:32]

        if not (m_name and m_email and m_phone):
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Please provide Name, Email, and Mobile Number for Crew Member #{idx}."}
            )
        m_phone_digits = re.sub(r"\D", "", m_phone)
        if len(m_phone_digits) < 10 or len(m_phone_digits) > 15:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Please provide a valid 10-digit Mobile Number for Crew Member #{idx}."}
            )
        if not re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", m_email):
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Please provide a valid Email ID for Crew Member #{idx}."}
            )
        if not m_gender:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Please select Gender for Crew Member #{idx}."}
            )
        if not m_degree:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Please select Degree for Crew Member #{idx}."}
            )
        if not m_year:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Please select Year of Study for Crew Member #{idx}."}
            )
        if not m_dept:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Please provide Department / Branch for Crew Member #{idx}."}
            )

        cleaned_members.append({
            "id": idx,
            "name": m_name,
            "email": m_email,
            "phone": m_phone,
            "college": college_name,
            "degree": m_degree,
            "department": m_dept,
            "year": m_year,
            "gender": m_gender,
        })
    members_list = cleaned_members

    # Check pre-uploaded signed tokens (used to bypass 4.5MB serverless limits cleanly)
    ppt_upload_token = str(data.get("ppt_upload_token", "")).strip()
    verified_ppt = _verify_uploaded_file_token(ppt_upload_token, "ppt") if ppt_upload_token else None
    if ppt_upload_token and not verified_ppt:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Presentation upload session expired or invalid. Please submit again."}
        )

    screenshot_upload_token = str(data.get("screenshot_upload_token", "")).strip()
    verified_screenshot = _verify_uploaded_file_token(screenshot_upload_token, "screenshot") if screenshot_upload_token else None
    if screenshot_upload_token and not verified_screenshot:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Payment screenshot upload session expired or invalid. Please submit again."}
        )

    # Validate compulsory Idea Presentation upload before touching Google Drive or DB
    idea_drive_link = str(data.get("idea_drive_link", "")).strip()
    if idea_drive_link and not idea_drive_link.lower().startswith(("https://", "http://")):
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Presentation link must start with https:// or http://."}
        )
    has_ppt_file = bool(idea_ppt_file and hasattr(idea_ppt_file, "filename") and idea_ppt_file.filename)
    ppt_bytes = None
    ppt_raw_filename = None

    if not verified_ppt:
        if has_ppt_file:
            ppt_raw_filename = idea_ppt_file.filename
            ppt_bytes = await idea_ppt_file.read()
            ppt_err = _validate_upload_spec("ppt", ppt_raw_filename, len(ppt_bytes))
            if ppt_err:
                return JSONResponse(status_code=422, content={"success": False, "message": ppt_err})
        elif not idea_drive_link:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Idea Presentation file (.pptx, .ppt, or .pdf) upload is compulsory."}
            )

    # Validate compulsory Payment UTR & Payment Screenshot only when a registration fee applies
    is_free_reg = settings.is_free_registration
    upi_transaction_id = str(data.get("upi_transaction_id", "")).strip()
    has_screenshot_file = bool(payment_screenshot_file and hasattr(payment_screenshot_file, "filename") and payment_screenshot_file.filename)
    screenshot_bytes = None
    raw_s_filename = None

    if not is_free_reg and settings.PAYMENT_MODE in ("upi_qr", "bank_transfer"):
        if not upi_transaction_id or len(upi_transaction_id) < 6 or not re.search(r"[A-Za-z0-9]", upi_transaction_id):
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Transaction Reference ID / UTR Number is compulsory (minimum 6 characters)."}
            )
        if not has_screenshot_file and not verified_screenshot:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Payment Screenshot (Receipt) upload is compulsory."}
            )

    if not verified_screenshot and has_screenshot_file:
        raw_s_filename = payment_screenshot_file.filename
        screenshot_bytes = await payment_screenshot_file.read()
        screen_err = _validate_upload_spec("screenshot", raw_s_filename, len(screenshot_bytes))
        if screen_err:
            return JSONResponse(status_code=422, content={"success": False, "message": screen_err})

    # Generate unique team code: ANTRO-27-XXXX (guaranteed unique)
    count_today = db.query(Registration).count() + 101
    team_code = f"ANTRO-27-{count_today:03d}-{secrets.token_hex(2).upper()}"
    while db.query(Registration).filter(Registration.team_code == team_code).first():
        team_code = f"ANTRO-27-{count_today:03d}-{secrets.token_hex(3).upper()}"

    # Resolve Idea PPT URL (from pre-uploaded token, direct multipart upload, or explicit Drive link)
    ppt_filename = None
    ppt_disk_path = None

    if verified_ppt:
        ppt_filename = str(verified_ppt.get("filename") or "")[:256]
        ppt_disk_path = str(verified_ppt.get("url") or "")[:256]
    elif has_ppt_file and ppt_bytes is not None:
        ok_ppt, ppt_url, _saved_ppt, ppt_store_err = _store_upload_bytes(
            file_bytes=ppt_bytes,
            raw_filename=ppt_raw_filename,
            file_kind="ppt",
            prefix_code=team_code,
        )
        if not ok_ppt:
            return JSONResponse(status_code=502, content={"success": False, "message": ppt_store_err or "PPT upload failed."})
        ppt_filename = ppt_raw_filename[:256]
        ppt_disk_path = ppt_url[:256]

    if idea_drive_link:
        ppt_disk_path = idea_drive_link[:256]
        if not ppt_filename:
            ppt_filename = "Google Drive Presentation"

    # Resolve Payment Screenshot URL
    payment_screenshot_url = None
    payment_screenshot_filename = None

    if not is_free_reg:
        if verified_screenshot:
            payment_screenshot_filename = str(verified_screenshot.get("saved_filename") or "")[:256]
            payment_screenshot_url = str(verified_screenshot.get("url") or "")[:512]
        elif has_screenshot_file and screenshot_bytes is not None:
            ok_scr, scr_url, saved_scr, scr_store_err = _store_upload_bytes(
                file_bytes=screenshot_bytes,
                raw_filename=raw_s_filename,
                file_kind="screenshot",
                prefix_code=team_code,
            )
            if not ok_scr:
                return JSONResponse(status_code=502, content={"success": False, "message": scr_store_err or "Payment screenshot upload failed."})
            payment_screenshot_url = scr_url[:512]
            payment_screenshot_filename = saved_scr[:256]

    # Capture authoritative registration timestamp once for DB, ticket, email, and sheet
    reg_utc_now = utc_now_naive()
    reg_ist_str = format_ist_datetime(reg_utc_now)

    if is_free_reg or settings.PAYMENT_MODE in ("upi_qr", "bank_transfer"):
        # Free Round-1 Mode OR Direct Bank Transfer / UPI QR Code Payment Mode
        reg = Registration(
            team_code=team_code,
            team_name=team_name,
            college_name=college_name,
            track=track,
            project_title=idea_title,
            project_synopsis=idea_summary,
            idea_title=idea_title,
            idea_description=idea_description,
            idea_summary=idea_summary,
            idea_ppt_filename=ppt_filename,
            idea_ppt_path=ppt_disk_path,
            leader_name=leader_name,
            leader_email=leader_email,
            leader_phone=leader_phone,
            leader_college=leader_college,
            leader_degree=leader_degree,
            leader_department=leader_department,
            leader_year=leader_year,
            leader_gender=leader_gender,
            leader_id_number=leader_id_number,
            member_count=total_team_size,
            amount_paid=0 if is_free_reg else settings.REGISTRATION_FEE_INR,
            payment_status="free" if is_free_reg else "paid",
            payment_mode="free" if is_free_reg else settings.PAYMENT_MODE,
            razorpay_payment_id=None if is_free_reg else upi_transaction_id,
            payment_timestamp=reg_utc_now,
            payment_screenshot_filename=None if is_free_reg else payment_screenshot_filename,
            payment_screenshot_url=None if is_free_reg else payment_screenshot_url,
            status="submitted",
            created_at=reg_utc_now,
            updated_at=reg_utc_now,
            registered_at_ist=reg_ist_str,
        )
        reg.set_members(members_list)

        try:
            db.add(reg)
            db.commit()
            db.refresh(reg)
        except IntegrityError:
            db.rollback()
            return JSONResponse(
                status_code=422,
                content={
                    "success": False,
                    "message": f"Team name '{team_name}' is already reserved by another team (team names are unique & case-insensitive). Please choose a different team name."
                }
            )
        except Exception as dberr:
            db.rollback()
            logger.error("Database commit error during registration: %s", dberr)
            return JSONResponse(
                status_code=500,
                content={
                    "success": False,
                    "message": f"Database error during registration: {str(dberr)}"
                }
            )

        # Send confirmation email with WhatsApp community link
        try:
            from app.services.email import send_registration_confirmation
            send_registration_confirmation(
                to_email=reg.leader_email,
                team_code=reg.team_code,
                team_name=reg.team_name,
                track=reg.track,
                leader_name=reg.leader_name,
                registered_at_ist=reg.get_registered_at_ist(),
            )
        except Exception as email_err:
            logger.warning("Confirmation email failed for %s: %s", team_code, email_err)

        # Sync single team row to Google Sheets automatically
        _sync_registration_to_sheets(db, reg)

        return {
            "success": True,
            "team_code": team_code,
            "payment_mode": "free" if is_free_reg else settings.PAYMENT_MODE,
            "redirect_url": f"/confirmation/{team_code}"
        }

    # Fallback to Razorpay Payment Gateway if configured
    order_data = payment_service.create_order(
        amount_in_inr=settings.REGISTRATION_FEE_INR,
        receipt_id=team_code,
        notes={
            "team_code": team_code,
            "team_name": team_name,
            "leader_email": leader_email,
            "leader_phone": leader_phone
        }
    )

    # Create DB Record
    reg = Registration(
        team_code=team_code,
        team_name=team_name,
        college_name=college_name,
        track=track,
        project_title=idea_title,
        project_synopsis=idea_summary,
        idea_title=idea_title,
        idea_description=idea_description,
        idea_summary=idea_summary,
        idea_ppt_filename=ppt_filename,
        idea_ppt_path=ppt_disk_path,
        leader_name=leader_name,
        leader_email=leader_email,
        leader_phone=leader_phone,
        leader_college=leader_college,
        leader_degree=leader_degree,
        leader_department=leader_department,
        leader_year=leader_year,
        leader_gender=leader_gender,
        leader_id_number=leader_id_number,
        member_count=total_team_size,
        amount_paid=settings.REGISTRATION_FEE_INR,
        payment_status="pending",
        payment_mode=order_data.get("mode", "razorpay"),
        razorpay_order_id=order_data.get("order_id"),
        payment_screenshot_filename=payment_screenshot_filename,
        payment_screenshot_url=payment_screenshot_url,
        status="submitted",
        created_at=reg_utc_now,
        updated_at=reg_utc_now,
        registered_at_ist=reg_ist_str,
    )
    reg.set_members(members_list)

    try:
        db.add(reg)
        db.commit()
        db.refresh(reg)
    except IntegrityError:
        db.rollback()
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "message": f"Team name '{team_name}' is already reserved by another team (team names are unique & case-insensitive). Please choose a different team name."
            }
        )
    except Exception as dberr:
        db.rollback()
        logger.error("Database commit error during registration: %s", dberr)
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": f"Database error during registration: {str(dberr)}"
            }
        )

    _sync_registration_to_sheets(db, reg)

    return {
        "success": True,
        "team_code": team_code,
        "order": order_data
    }

@app.post("/api/payment/verify")
async def api_verify_payment(request: Request, db: Session = Depends(get_db)):
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    team_code = data.get("team_code")
    order_id = data.get("razorpay_order_id")
    payment_id = data.get("razorpay_payment_id")
    signature = data.get("razorpay_signature")

    reg = db.query(Registration).filter(Registration.team_code == team_code).first()
    if not reg:
        return JSONResponse(status_code=404, content={"success": False, "message": "Team registration not found."})

    if reg.payment_status == "paid":
        return {
            "success": True,
            "message": "Payment already verified!",
            "team_code": team_code,
            "redirect_url": f"/confirmation/{team_code}"
        }

    if reg.razorpay_order_id and order_id != reg.razorpay_order_id:
        return JSONResponse(status_code=400, content={"success": False, "message": "Order ID does not match this registration."})

    is_valid = payment_service.verify_payment(order_id or "", payment_id or "", signature or "")
    if not is_valid:
        reg.payment_status = "failed"
        db.commit()
        return JSONResponse(status_code=400, content={"success": False, "message": "Payment verification failed."})

    verify_utc = utc_now_naive()
    reg.payment_status = "paid"
    reg.razorpay_payment_id = payment_id
    reg.razorpay_signature = signature
    reg.payment_timestamp = verify_utc
    reg.updated_at = verify_utc
    if not reg.registered_at_ist:
        reg.registered_at_ist = format_ist_datetime(reg.created_at or verify_utc)
    db.commit()

    # Send confirmation email (non-blocking, failure doesn't affect response)
    try:
        from app.services.email import send_registration_confirmation
        send_registration_confirmation(
            to_email=reg.leader_email,
            team_code=reg.team_code,
            team_name=reg.team_name,
            track=reg.track,
            leader_name=reg.leader_name,
            registered_at_ist=reg.get_registered_at_ist(),
        )
    except Exception as email_err:
        logger.warning("Confirmation email failed for %s: %s", team_code, email_err)

    _sync_all_to_sheets(db)

    return {
        "success": True,
        "message": "Payment verified successfully!",
        "team_code": team_code,
        "redirect_url": f"/confirmation/{team_code}"
    }

@app.post("/api/notify-me")
async def api_notify_me(
    full_name: str = Form(...),
    email: str = Form(...),
    college: Optional[str] = Form(None),
    track_interest: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    clean_email = email.strip().lower()
    existing = db.query(PreRegistrationAlert).filter(PreRegistrationAlert.email == clean_email).first()
    if not existing:
        alert = PreRegistrationAlert(
            full_name=full_name.strip(),
            email=clean_email,
            college=(college or "").strip(),
            track_interest=track_interest
        )
        db.add(alert)
        db.commit()
    return JSONResponse(content={"success": True, "message": "Target locked. You will be notified on October 30, 2026."})

# ----------------- ADMIN PORTAL ----------------- #

def _sign_admin_token(username: str) -> str:
    payload_dict = {
        "sub": username,
        "role": "admin",
        "exp": int(time.time()) + 86400,
    }
    payload_bytes = json.dumps(payload_dict, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode("ascii")
    sig = hmac.new(settings.SECRET_KEY.encode("utf-8"), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload_b64}.{sig}"


def _verify_admin_token(token: str) -> bool:
    if not token or "." not in token:
        return False
    try:
        payload_b64, sig = token.rsplit(".", 1)
        expected_sig = hmac.new(
            settings.SECRET_KEY.encode("utf-8"),
            payload_b64.encode("ascii"),
            hashlib.sha256,
        ).hexdigest()
        if not secrets.compare_digest(sig, expected_sig):
            return False
        payload_bytes = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
        data = json.loads(payload_bytes.decode("utf-8"))
        if not isinstance(data, dict) or data.get("role") != "admin":
            return False
        return int(data.get("exp", 0)) >= int(time.time())
    except Exception:
        return False


def get_current_admin(request: Request) -> bool:
    if request.session.get("admin_logged_in"):
        return True
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return _verify_admin_token(auth_header[7:].strip())
    return False


@app.post("/api/admin/login")
async def api_admin_login(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(status_code=400, content={"success": False, "message": "Invalid JSON payload."})

    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))
    valid_user = secrets.compare_digest(username.encode("utf-8"), settings.ADMIN_USERNAME.encode("utf-8"))
    valid_pass = secrets.compare_digest(password.encode("utf-8"), settings.ADMIN_PASSWORD.encode("utf-8"))
    if valid_user and valid_pass:
        request.session["admin_logged_in"] = True
        token = _sign_admin_token(username)
        return {"success": True, "token": token, "expires_in": 86400}

    return JSONResponse(status_code=401, content={"success": False, "message": "Invalid username or password. Please try again."})


@app.post("/api/admin/logout")
async def api_admin_logout(request: Request):
    request.session.clear()
    response = JSONResponse({"success": True})
    response.delete_cookie("session")
    return response


@app.get("/admin/login", response_class=HTMLResponse)
async def admin_login_page(request: Request):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/admin/login")
    if get_current_admin(request):
        return RedirectResponse("/admin", status_code=status.HTTP_302_FOUND)
    context = get_base_context(request)
    context["error"] = None
    return templates.TemplateResponse(request=request, name="admin/login.html", context=context)

@app.post("/admin/login")
async def admin_login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...)
):
    if not settings.SERVE_FRONTEND:
        return JSONResponse(status_code=404, content={"success": False, "detail": "Use /api/admin/login on backend API."})
    valid_user = secrets.compare_digest(username.encode("utf-8"), settings.ADMIN_USERNAME.encode("utf-8"))
    valid_pass = secrets.compare_digest(password.encode("utf-8"), settings.ADMIN_PASSWORD.encode("utf-8"))
    if valid_user and valid_pass:
        request.session["admin_logged_in"] = True
        return RedirectResponse("/admin", status_code=status.HTTP_302_FOUND)
    
    context = get_base_context(request)
    context["error"] = "Invalid username or password. Please try again."
    return templates.TemplateResponse(request=request, name="admin/login.html", context=context, status_code=401)

@app.get("/admin/logout")
async def admin_logout(request: Request):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/admin/login")
    request.session.clear()
    response = RedirectResponse("/admin/login", status_code=status.HTTP_302_FOUND)
    response.delete_cookie("session")
    return response


def _compute_admin_dashboard_data(
    db: Session,
    background_tasks: BackgroundTasks,
    track: Optional[str] = None,
    status_filter: Optional[str] = None,
    search: Optional[str] = None,
    reg_date: Optional[str] = None,
    date_range: Optional[str] = None,
    sort_order: Optional[str] = "newest",
) -> Dict[str, Any]:
    now_ist = to_ist(utc_now_naive())
    today_ist_date = now_ist.date()
    yesterday_ist_date = today_ist_date - timedelta(days=1)
    week_start_ist_date = today_ist_date - timedelta(days=6)

    clean_reg_date = (reg_date or "").strip()
    clean_date_range = (date_range or "").strip()
    clean_sort_order = "oldest" if (sort_order or "").strip().lower() == "oldest" else "newest"

    all_regs = db.query(Registration).order_by(Registration.created_at.desc(), Registration.id.desc()).all()
    backfilled = False
    for r in all_regs:
        if r.created_at and not r.registered_at_ist:
            r.registered_at_ist = format_ist_datetime(r.created_at)
            backfilled = True
    if backfilled:
        db.commit()

    query = db.query(Registration)
    if track:
        query = query.filter(Registration.track == track)
    if status_filter:
        query = query.filter(Registration.status == status_filter)
    if search:
        search_fmt = f"%{search.strip()}%"
        query = query.filter(
            (Registration.team_name.ilike(search_fmt)) |
            (Registration.team_code.ilike(search_fmt)) |
            (Registration.leader_name.ilike(search_fmt)) |
            (Registration.college_name.ilike(search_fmt)) |
            (Registration.leader_college.ilike(search_fmt)) |
            (Registration.leader_email.ilike(search_fmt))
        )

    filter_start_date = None
    filter_end_date = None
    if clean_reg_date:
        try:
            picked_date = datetime.strptime(clean_reg_date, "%Y-%m-%d").date()
            filter_start_date = picked_date
            filter_end_date = picked_date
        except ValueError:
            clean_reg_date = ""
    elif clean_date_range == "today":
        filter_start_date = today_ist_date
        filter_end_date = today_ist_date
    elif clean_date_range == "yesterday":
        filter_start_date = yesterday_ist_date
        filter_end_date = yesterday_ist_date
    elif clean_date_range == "last7days":
        filter_start_date = week_start_ist_date
        filter_end_date = today_ist_date

    if filter_start_date and filter_end_date:
        ist_start = datetime(filter_start_date.year, filter_start_date.month, filter_start_date.day, 0, 0, 0, tzinfo=IST)
        ist_end = datetime(filter_end_date.year, filter_end_date.month, filter_end_date.day, 0, 0, 0, tzinfo=IST) + timedelta(days=1)
        utc_start = ist_start.astimezone(timezone.utc).replace(tzinfo=None)
        utc_end = ist_end.astimezone(timezone.utc).replace(tzinfo=None)
        query = query.filter(Registration.created_at >= utc_start, Registration.created_at < utc_end)

    if clean_sort_order == "oldest":
        registrations = query.order_by(Registration.created_at.asc(), Registration.id.asc()).all()
    else:
        registrations = query.order_by(Registration.created_at.desc(), Registration.id.desc()).all()

    total_teams = len(all_regs)
    paid_teams = sum(1 for r in all_regs if r.payment_status == "paid")
    free_teams = sum(1 for r in all_regs if r.payment_status == "free" or (r.amount_paid or 0) == 0)
    completed_teams = sum(1 for r in all_regs if r.payment_status in ("paid", "free"))
    finalist_teams = sum(1 for r in all_regs if r.status == "shortlisted_finalist")
    submitted_teams = sum(1 for r in all_regs if (r.status or "submitted") == "submitted")
    under_review_teams = sum(1 for r in all_regs if r.status == "under_review")
    pending_reviews_teams = submitted_teams + under_review_teams
    total_participants = sum(r.member_count for r in all_regs if r.payment_status in ("paid", "free"))
    total_revenue_inr = sum((r.amount_paid or 0) for r in all_regs if r.payment_status == "paid")

    today_registrations_count = 0
    yesterday_registrations_count = 0
    week_registrations_count = 0
    daily_buckets = {}
    for r in all_regs:
        r_ist = to_ist(r.created_at)
        if not r_ist:
            continue
        r_date = r_ist.date()
        if r_date == today_ist_date:
            today_registrations_count += 1
        elif r_date == yesterday_ist_date:
            yesterday_registrations_count += 1
        if week_start_ist_date <= r_date <= today_ist_date:
            week_registrations_count += 1

        iso_key = r_date.strftime("%Y-%m-%d")
        if iso_key not in daily_buckets:
            daily_buckets[iso_key] = {
                "iso": iso_key,
                "label": r_ist.strftime("%d %b %Y"),
                "short_label": r_ist.strftime("%d %b"),
                "count": 0,
            }
        daily_buckets[iso_key]["count"] += 1

    daily_timeline = sorted(daily_buckets.values(), key=lambda x: x["iso"], reverse=True)[:7]
    latest_registration = next((r for r in all_regs if r.created_at), all_regs[0] if all_regs else None)

    track1_count = sum(1 for r in all_regs if "Safety" in r.track)
    track2_count = sum(1 for r in all_regs if "Health" in r.track or "Education" in r.track)
    track3_count = sum(1 for r in all_regs if "Sustainability" in r.track)

    recent_audit_logs = db.query(RegistrationAuditLog).order_by(RegistrationAuditLog.created_at.desc()).limit(100).all()
    total_audits = db.query(RegistrationAuditLog).count()

    global _last_sheets_auto_sync_mono
    now_mono = time.monotonic()
    if _last_sheets_auto_sync_mono == 0.0 or (now_mono - _last_sheets_auto_sync_mono) > 300:
        _last_sheets_auto_sync_mono = now_mono
        background_tasks.add_task(_sync_all_to_sheets_background)

    return {
        "registrations": registrations,
        "registrations_dict": {r.id: r.to_dict() for r in registrations},
        "total_teams": total_teams,
        "paid_teams": paid_teams,
        "free_teams": free_teams,
        "completed_teams": completed_teams,
        "finalist_teams": finalist_teams,
        "total_finalists_quota": settings.TOTAL_FINALISTS,
        "total_participants": total_participants,
        "total_revenue_inr": total_revenue_inr,
        "pending_reviews_teams": pending_reviews_teams,
        "submitted_teams": submitted_teams,
        "under_review_teams": under_review_teams,
        "track1_count": track1_count,
        "track2_count": track2_count,
        "track3_count": track3_count,
        "recent_audit_logs": recent_audit_logs,
        "total_audits": total_audits,
        "selected_track": track or "",
        "selected_status": status_filter or "",
        "search_term": search or "",
        "selected_reg_date": clean_reg_date,
        "selected_date_range": clean_date_range,
        "selected_sort_order": clean_sort_order,
        "today_registrations_count": today_registrations_count,
        "yesterday_registrations_count": yesterday_registrations_count,
        "week_registrations_count": week_registrations_count,
        "today_date_label": today_ist_date.strftime("%d %b %Y"),
        "today_date_iso": today_ist_date.strftime("%Y-%m-%d"),
        "daily_timeline": daily_timeline,
        "latest_registration": latest_registration,
    }


@app.get("/api/admin/dashboard")
async def api_admin_dashboard(
    request: Request,
    background_tasks: BackgroundTasks,
    track: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    reg_date: Optional[str] = Query(None),
    date_range: Optional[str] = Query(None),
    sort_order: Optional[str] = Query("newest"),
    db: Session = Depends(get_db),
):
    if not get_current_admin(request):
        raise HTTPException(status_code=401, detail="Unauthorized")

    data = _compute_admin_dashboard_data(
        db=db,
        background_tasks=background_tasks,
        track=track,
        status_filter=status_filter,
        search=search,
        reg_date=reg_date,
        date_range=date_range,
        sort_order=sort_order,
    )
    regs_serialized = [r.to_dict() for r in data["registrations"]]
    latest_obj = data["latest_registration"]
    return {
        "success": True,
        "registrations": regs_serialized,
        "registrations_dict": data["registrations_dict"],
        "total_teams": data["total_teams"],
        "paid_teams": data["paid_teams"],
        "free_teams": data["free_teams"],
        "completed_teams": data["completed_teams"],
        "finalist_teams": data["finalist_teams"],
        "total_finalists_quota": data["total_finalists_quota"],
        "total_participants": data["total_participants"],
        "total_revenue_inr": data["total_revenue_inr"],
        "pending_reviews_teams": data["pending_reviews_teams"],
        "submitted_teams": data["submitted_teams"],
        "under_review_teams": data["under_review_teams"],
        "track1_count": data["track1_count"],
        "track2_count": data["track2_count"],
        "track3_count": data["track3_count"],
        "total_audits": data["total_audits"],
        "selected_track": data["selected_track"],
        "selected_status": data["selected_status"],
        "search_term": data["search_term"],
        "selected_reg_date": data["selected_reg_date"],
        "selected_date_range": data["selected_date_range"],
        "selected_sort_order": data["selected_sort_order"],
        "today_registrations_count": data["today_registrations_count"],
        "yesterday_registrations_count": data["yesterday_registrations_count"],
        "week_registrations_count": data["week_registrations_count"],
        "today_date_label": data["today_date_label"],
        "today_date_iso": data["today_date_iso"],
        "daily_timeline": data["daily_timeline"],
        "latest_registration": latest_obj.to_dict() if latest_obj else None,
        "config": {
            "min_team_members": settings.MIN_TEAM_MEMBERS,
            "max_team_members": settings.MAX_TEAM_MEMBERS,
            "registration_fee_inr": settings.REGISTRATION_FEE_INR,
            "is_free_registration": settings.is_free_registration,
        },
    }


@app.get("/admin", response_class=HTMLResponse)
async def admin_dashboard(
    request: Request,
    background_tasks: BackgroundTasks,
    track: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    reg_date: Optional[str] = Query(None),
    date_range: Optional[str] = Query(None),
    sort_order: Optional[str] = Query("newest"),
    db: Session = Depends(get_db)
):
    if not settings.SERVE_FRONTEND:
        return _api_only_page_response(request, "/admin")
    if not get_current_admin(request):
        return RedirectResponse("/admin/login", status_code=status.HTTP_302_FOUND)

    context = get_base_context(request)
    context.update(_compute_admin_dashboard_data(
        db=db,
        background_tasks=background_tasks,
        track=track,
        status_filter=status_filter,
        search=search,
        reg_date=reg_date,
        date_range=date_range,
        sort_order=sort_order,
    ))
    return templates.TemplateResponse(request=request, name="admin/dashboard.html", context=context)

@app.post("/api/admin/registration/{reg_id}/status")
async def update_registration_status(
    reg_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    if not get_current_admin(request):
        raise HTTPException(status_code=401, detail="Unauthorized")

    data = await request.json()
    new_status = data.get("status")
    admin_notes = data.get("notes")

    reg = db.query(Registration).filter(Registration.id == reg_id).first()
    if not reg:
        raise HTTPException(status_code=404, detail="Registration not found")

    snapshot_before = reg.to_dict()
    old_status = reg.status
    allowed_statuses = {"submitted", "under_review", "shortlisted_finalist", "waitlist", "rejected"}
    if new_status:
        if new_status not in allowed_statuses:
            raise HTTPException(status_code=422, detail="Invalid registration status.")
        reg.status = new_status
    if admin_notes is not None:
        reg.admin_notes = admin_notes
    reg.updated_at = utc_now_naive()

    if old_status != reg.status:
        audit_log = RegistrationAuditLog(
            registration_id=reg.id,
            team_code=reg.team_code,
            team_name=reg.team_name,
            changed_by="admin",
            action="edit",
            changes_summary="Updated: Status",
            changes_json=json.dumps({"status": {"old": old_status, "new": reg.status}}),
            snapshot_before=json.dumps(snapshot_before),
            snapshot_after=json.dumps(reg.to_dict()),
            is_undone=False,
            created_at=utc_now_naive(),
        )
        db.add(audit_log)

    db.commit()
    db.refresh(reg)
    _sync_all_to_sheets(db)
    return {"success": True, "new_status": reg.status}

@app.get("/api/admin/registration/{reg_id}")
async def get_registration_api(
    reg_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    if not get_current_admin(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    reg = db.query(Registration).filter(Registration.id == reg_id).first()
    if not reg:
        raise HTTPException(status_code=404, detail="Registration not found")
    return {"success": True, "registration": reg.to_dict()}

@app.post("/api/admin/registration/{reg_id}/edit")
async def edit_registration_api(
    reg_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    admin_user = get_current_admin(request)
    if not admin_user:
        raise HTTPException(status_code=401, detail="Unauthorized")

    reg = db.query(Registration).filter(Registration.id == reg_id).first()
    if not reg:
        raise HTTPException(status_code=404, detail="Registration not found")

    data = await request.json()

    # Capture snapshot before edit
    snapshot_before = reg.to_dict()

    # Check team name uniqueness if changed
    new_team_name = data.get("team_name", "").strip()
    if new_team_name and new_team_name.lower() != reg.team_name.lower():
        existing = db.query(Registration).filter(
            func.lower(Registration.team_name) == func.lower(new_team_name),
            Registration.id != reg_id
        ).first()
        if existing:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Team name '{new_team_name}' is already taken by another team."}
            )
        reg.team_name = new_team_name

    # Updatable fields
    editable_fields = [
        "college_name", "track", "project_title", "project_synopsis",
        "idea_title", "idea_summary", "idea_description",
        "idea_ppt_filename", "idea_ppt_path",
        "leader_name", "leader_email", "leader_phone",
        "leader_college", "leader_degree", "leader_department", "leader_year",
        "leader_gender", "leader_id_number",
        "status", "admin_notes", "payment_status"
    ]

    if "idea_ppt_path" in data:
        ppt_path_val = str(data.get("idea_ppt_path") or "").strip()
        if ppt_path_val and not (ppt_path_val.startswith("/") or ppt_path_val.lower().startswith(("https://", "http://"))):
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "PPT link must be a valid http(s):// URL or local /static path."}
            )

    for field in editable_fields:
        if field in data:
            val = data[field]
            if isinstance(val, str):
                val = val.strip()
            setattr(reg, field, val)

    if "college_name" in data and "leader_college" not in data and reg.college_name:
        reg.leader_college = reg.college_name

    if "amount_paid" in data and data["amount_paid"] is not None:
        try:
            reg.amount_paid = int(data["amount_paid"])
        except (ValueError, TypeError):
            pass

    # Members list update
    if "members" in data and isinstance(data["members"], list):
        cleaned_members = []
        for idx, m in enumerate(data["members"], start=2):
            if not isinstance(m, dict):
                continue
            cleaned_members.append({
                "id": idx,
                "name": (m.get("name") or "").strip(),
                "phone": (m.get("phone") or "").strip(),
                "email": (m.get("email") or "").strip(),
                "college": (m.get("college") or data.get("college_name") or reg.college_name or "").strip(),
                "degree": (m.get("degree") or "").strip(),
                "department": (m.get("department") or "").strip(),
                "year": (m.get("year") or "").strip(),
                "gender": (m.get("gender") or "").strip(),
            })
        reg.set_members(cleaned_members)

    # Capture snapshot after edit
    snapshot_after = reg.to_dict()

    # Compute changes diff (skip read-only timestamp & derived display keys)
    changes = {}
    ignored_diff_keys = {
        "id", "created_at", "updated_at", "members_data",
        "registered_at_ist", "registered_date_ist", "registered_time_ist",
        "updated_at_ist", "payment_timestamp_ist",
    }
    for key, old_val in snapshot_before.items():
        if key in ignored_diff_keys:
            continue
        new_val = snapshot_after.get(key)
        if old_val != new_val:
            changes[key] = {"old": old_val, "new": new_val}

    if not changes:
        return {"success": True, "message": "No changes detected.", "log_id": None}

    reg.updated_at = utc_now_naive()

    # Format human-readable summary
    summary_parts = []
    for k in changes.keys():
        friendly = k.replace("_", " ").title()
        summary_parts.append(friendly)
    summary_text = "Updated: " + ", ".join(summary_parts)

    audit_log = RegistrationAuditLog(
        registration_id=reg.id,
        team_code=reg.team_code,
        team_name=reg.team_name,
        changed_by=admin_user if isinstance(admin_user, str) else "admin",
        action="edit",
        changes_summary=summary_text,
        changes_json=json.dumps(changes),
        snapshot_before=json.dumps(snapshot_before),
        snapshot_after=json.dumps(snapshot_after),
        is_undone=False,
        created_at=utc_now_naive()
    )
    db.add(audit_log)
    db.commit()
    db.refresh(audit_log)
    db.refresh(reg)
    _sync_all_to_sheets(db)

    return {
        "success": True,
        "message": f"Successfully updated details for Team {reg.team_name}.",
        "changes": changes,
        "log_id": audit_log.id
    }


@app.get("/api/sheets/webhook")
async def sheets_two_way_webhook_probe():
    """Health check endpoint so Apps Script UrlFetchApp verification succeeds."""
    return {
        "status": "online",
        "version": "4.0",
        "service": "ANTROTHON'27 Two-Way Google Sheets Sync Bridge"
    }


@app.post("/api/sheets/webhook")
async def sheets_two_way_webhook(request: Request, db: Session = Depends(get_db)):
    """
    Receives live row edits from Google Sheets (Registrations or Shortlisted Teams),
    validates & updates the database, records an audit log entry, and returns
    canonical synchronized rows for both Google Sheet tabs.
    """
    _refresh_local_env()
    from app.services.gsheets import (
        SHEET_HEADERS,
        get_sheets_sync_secret,
        build_all_tabs_rows,
        apply_sheet_row_to_registration,
    )

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    provided_secret = str(payload.get("secret") or "").strip()
    expected_secret = get_sheets_sync_secret()
    if not provided_secret or not secrets.compare_digest(provided_secret.encode("utf-8"), expected_secret.encode("utf-8")):
        raise HTTPException(status_code=403, detail="Unauthorized sync webhook secret")

    team_code = str(payload.get("teamCode") or "").strip()
    row = payload.get("row") or []
    source_sheet = str(payload.get("sourceSheet") or "Google Sheets").strip()

    if not team_code:
        return JSONResponse(status_code=400, content={"success": False, "message": "Missing teamCode"})

    reg = db.query(Registration).filter(Registration.team_code == team_code).first()
    if not reg:
        return JSONResponse(status_code=404, content={"success": False, "message": f"Team '{team_code}' not found in database."})

    snapshot_before = reg.to_dict()
    ok, msg, changes = apply_sheet_row_to_registration(reg, row, db, Registration)

    if not ok:
        db.rollback()
        all_regs = db.query(Registration).order_by(Registration.created_at.asc(), Registration.id.asc()).all()
        all_rows, shortlisted_rows = build_all_tabs_rows(all_regs)
        return {
            "success": False,
            "message": msg,
            "headers": SHEET_HEADERS,
            "registrationsRows": all_rows,
            "shortlistedRows": shortlisted_rows,
        }

    if changes:
        summary_parts = [k.replace("_", " ").title() for k in changes.keys()]
        audit_log = RegistrationAuditLog(
            registration_id=reg.id,
            team_code=reg.team_code,
            team_name=reg.team_name,
            changed_by=f"Google Sheets ({source_sheet})",
            action="edit",
            changes_summary="Google Sheets Update: " + ", ".join(summary_parts),
            changes_json=json.dumps(changes),
            snapshot_before=json.dumps(snapshot_before),
            snapshot_after=json.dumps(reg.to_dict()),
            is_undone=False,
            created_at=utc_now_naive(),
        )
        db.add(audit_log)
        db.commit()

    all_regs = db.query(Registration).order_by(Registration.created_at.asc(), Registration.id.asc()).all()
    all_rows, shortlisted_rows = build_all_tabs_rows(all_regs)
    return {
        "success": True,
        "changed": bool(changes),
        "teamCode": reg.team_code,
        "headers": SHEET_HEADERS,
        "registrationsRows": all_rows,
        "shortlistedRows": shortlisted_rows,
    }


@app.get("/api/admin/test-gsheets")
async def test_gsheets_api(request: Request):
    """Diagnostic tool: Checks GOOGLE_SHEET_ID and live Apps Script Web App version (v3.0)."""
    if not get_current_admin(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    _refresh_local_env()
    from app.services.gsheets import gsheets_service
    return gsheets_service.diagnose()


@app.get("/api/admin/test-gdrive")
async def test_gdrive_upload_api(request: Request):
    """Diagnostic tool: Uploads a tiny test file to verify Google Drive Webhook."""
    if not get_current_admin(request):
        raise HTTPException(status_code=401, detail="Unauthorized")
    from app.services.gdrive import gdrive_service
    test_content = b"ANTROTHON'27 Google Drive Diagnostic Probe - OK!"
    success, res_msg, file_id = gdrive_service.upload_file(
        file_bytes=test_content,
        filename="ANTROTHON_Diagnostic_Probe.txt",
        mime_type="text/plain"
    )
    return {
        "success": success,
        "message": res_msg,
        "file_id": file_id,
        "configured_folder_id": os.getenv("GOOGLE_DRIVE_FOLDER_ID", "").strip(),
        "configured_webhook_url": (os.getenv("GOOGLE_DRIVE_WEBHOOK_URL", "").strip()[:60] + "...") if os.getenv("GOOGLE_DRIVE_WEBHOOK_URL") else None
    }

@app.get("/api/admin/audit-logs")
async def get_audit_logs_api(
    request: Request,
    team_code: Optional[str] = None,
    limit: int = 50,
    db: Session = Depends(get_db)
):
    if not get_current_admin(request):
        raise HTTPException(status_code=401, detail="Unauthorized")

    query = db.query(RegistrationAuditLog)
    if team_code:
        query = query.filter(RegistrationAuditLog.team_code == team_code)
    logs = query.order_by(RegistrationAuditLog.created_at.desc()).limit(limit).all()

    items = []
    for log in logs:
        items.append({
            "id": log.id,
            "registration_id": log.registration_id,
            "team_code": log.team_code,
            "team_name": log.team_name,
            "changed_by": log.changed_by,
            "action": log.action,
            "summary": log.changes_summary,
            "changes": log.get_changes(),
            "is_undone": log.is_undone,
            "created_at_ist": log.get_created_at_ist(),
            "undone_at": log.undone_at.isoformat() if log.undone_at else None
        })

    return {"success": True, "logs": items}

@app.post("/api/admin/audit-log/{log_id}/undo")
async def undo_audit_log_api(
    log_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    admin_user = get_current_admin(request)
    if not admin_user:
        raise HTTPException(status_code=401, detail="Unauthorized")

    target_log = db.query(RegistrationAuditLog).filter(RegistrationAuditLog.id == log_id).first()
    if not target_log:
        raise HTTPException(status_code=404, detail="Audit log entry not found")

    if target_log.is_undone:
        return JSONResponse(
            status_code=400,
            content={"success": False, "message": "This operation has already been undone."}
        )

    reg = db.query(Registration).filter(Registration.id == target_log.registration_id).first()
    if not reg:
        reg = db.query(Registration).filter(Registration.team_code == target_log.team_code).first()
        if not reg:
            return JSONResponse(
                status_code=404,
                content={"success": False, "message": f"Team registration ({target_log.team_code}) no longer exists."}
            )

    # Capture snapshot before undo
    snapshot_before_undo = reg.to_dict()

    # Apply the before-snapshot from target_log
    snapshot_to_restore = target_log.get_snapshot_before()
    reg.apply_dict(snapshot_to_restore)

    # Capture snapshot after undo
    snapshot_after_undo = reg.to_dict()

    # Mark the target log as undone
    now_utc = utc_now_naive()
    reg.updated_at = now_utc
    target_log.is_undone = True
    target_log.undone_at = now_utc

    # Compute undo diff
    undo_changes = {}
    ignored_diff_keys = {
        "id", "created_at", "updated_at", "members_data",
        "registered_at_ist", "registered_date_ist", "registered_time_ist",
        "updated_at_ist", "payment_timestamp_ist",
    }
    for key, old_val in snapshot_before_undo.items():
        if key in ignored_diff_keys:
            continue
        new_val = snapshot_after_undo.get(key)
        if old_val != new_val:
            undo_changes[key] = {"old": old_val, "new": new_val}

    undo_audit_log = RegistrationAuditLog(
        registration_id=reg.id,
        team_code=reg.team_code,
        team_name=reg.team_name,
        changed_by=admin_user if isinstance(admin_user, str) else "admin",
        action="undo",
        changes_summary=f"Undid Edit #{target_log.id} ({target_log.changes_summary or 'edit'})",
        changes_json=json.dumps(undo_changes),
        snapshot_before=json.dumps(snapshot_before_undo),
        snapshot_after=json.dumps(snapshot_after_undo),
        is_undone=False,
        created_at=now_utc
    )
    db.add(undo_audit_log)
    db.commit()
    db.refresh(reg)
    _sync_all_to_sheets(db)

    return {
        "success": True,
        "message": f"Successfully rolled back edit #{log_id} for Team {reg.team_name}.",
        "restored_fields": list(undo_changes.keys())
    }

@app.delete("/api/admin/registration/{reg_id}")
async def delete_registration_api(
    reg_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    if not get_current_admin(request):
        raise HTTPException(status_code=401, detail="Unauthorized")

    reg = db.query(Registration).filter(Registration.id == reg_id).first()
    if not reg:
        raise HTTPException(status_code=404, detail="Registration record not found")

    team_name = reg.team_name
    team_code = reg.team_code

    # Clean up uploaded PPT & receipt files if they exist locally on disk
    for file_url in (reg.idea_ppt_path, reg.payment_screenshot_url):
        if file_url and file_url.startswith("/static/uploads/"):
            try:
                clean_rel = file_url.lstrip("/").replace("static/", "", 1)
                full_path = BASE_DIR / "static" / clean_rel
                if full_path.exists() and full_path.is_file():
                    full_path.unlink()
            except Exception as e:
                logger.warning(f"Failed to delete local uploaded file for team {team_code}: {e}")

    db.delete(reg)
    db.commit()
    _sync_all_to_sheets(db)

    return {
        "success": True,
        "message": f"Registration for team '{team_name}' ({team_code}) has been permanently purged."
    }

@app.post("/api/admin/registration/{reg_id}/delete")
async def delete_registration_post_api(
    reg_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    return await delete_registration_api(reg_id, request, db)

@app.get("/api/admin/export/excel")
async def export_excel(request: Request, db: Session = Depends(get_db)):
    if not get_current_admin(request):
        raise HTTPException(status_code=401, detail="Unauthorized")

    regs = db.query(Registration).order_by(Registration.created_at.desc()).all()
    excel_bytes = generate_excel_spreadsheet(regs)

    filename = f"ANTROTHON_27_Registrations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )

@app.get("/api/admin/export/csv")
async def export_csv(request: Request, db: Session = Depends(get_db)):
    if not get_current_admin(request):
        raise HTTPException(status_code=401, detail="Unauthorized")

    regs = db.query(Registration).order_by(Registration.created_at.desc()).all()
    csv_content = generate_csv_spreadsheet(regs)

    filename = f"ANTROTHON_27_Registrations_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )
