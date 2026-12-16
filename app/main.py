import os
import json
import logging
import uuid
import re
import secrets
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional, List
from dotenv import load_dotenv

from fastapi import FastAPI, Request, Form, Depends, HTTPException, status, Query, UploadFile, File, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse, Response, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from sqlalchemy.orm import Session
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.config import settings, IST, utc_now_naive, to_ist, format_ist_datetime
from app.database import init_db, get_db, SessionLocal, Registration, PreRegistrationAlert, RegistrationAuditLog, get_supabase_client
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


def _sync_all_to_sheets_background() -> None:
    """Runs automatic Google Sheets reconciliation using an isolated DB session."""
    db_bg = SessionLocal()
    try:
        _sync_all_to_sheets(db_bg)
    finally:
        db_bg.close()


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

# ----------------- PUBLIC ROUTES ----------------- #

@app.get("/", response_class=HTMLResponse)
async def home_page(request: Request, db: Session = Depends(get_db)):
    context = get_base_context(request)
    total_reg = db.query(Registration).filter(Registration.payment_status == "paid").count()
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
    context = get_base_context(request)
    context["allow_registration"] = True
    return templates.TemplateResponse(request=request, name="register.html", context=context)

@app.get("/confirmation/{team_code}", response_class=HTMLResponse)
async def confirmation_page(request: Request, team_code: str, db: Session = Depends(get_db)):
    context = get_base_context(request)
    reg = db.query(Registration).filter(Registration.team_code == team_code).first()
    if not reg:
        raise HTTPException(status_code=404, detail="Registration record not found.")
    context["registration"] = reg
    context["members"] = reg.get_members()
    return templates.TemplateResponse(request=request, name="confirmation.html", context=context)

@app.get("/invoice/{team_code}")
async def invoice_page(team_code: str):
    return RedirectResponse(f"/confirmation/{team_code}", status_code=status.HTTP_302_FOUND)

# ----------------- CONVENIENCE NAV ROUTES ----------------- #

@app.get("/tracks")
async def nav_tracks():
    return RedirectResponse("/#tracks", status_code=status.HTTP_302_FOUND)

@app.get("/schedule")
@app.get("/timeline")
async def nav_schedule():
    return RedirectResponse("/#timeline", status_code=status.HTTP_302_FOUND)

@app.get("/about")
async def nav_about():
    return RedirectResponse("/#about", status_code=status.HTTP_302_FOUND)

@app.get("/fees")
@app.get("/rules")
async def nav_fees():
    return RedirectResponse("/#fees", status_code=status.HTTP_302_FOUND)

@app.get("/team")
@app.get("/contact")
async def nav_team():
    return RedirectResponse("/#team", status_code=status.HTTP_302_FOUND)

@app.get("/faq")
async def nav_faq():
    return RedirectResponse("/#faq", status_code=status.HTTP_302_FOUND)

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

    # Clean and validate each crew member (all fields compulsory)
    cleaned_members = []
    for idx, m in enumerate(members_list, start=2):
        if not isinstance(m, dict):
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": f"Invalid data submitted for Crew Member #{idx}."}
            )
        m_name = str(m.get("name", "")).strip()
        m_email = str(m.get("email", "")).strip().lower()
        m_phone = str(m.get("phone", "")).strip()
        m_gender = str(m.get("gender", "")).strip()
        m_degree = str(m.get("degree", "")).strip()
        m_dept = str(m.get("department", "")).strip()
        m_year = str(m.get("year", "")).strip()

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

    # Validate compulsory Idea Presentation upload before touching Google Drive or DB
    idea_drive_link = str(data.get("idea_drive_link", "")).strip()
    if idea_drive_link and not idea_drive_link.lower().startswith(("https://", "http://")):
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Presentation link must start with https:// or http://."}
        )
    has_ppt_file = bool(idea_ppt_file and hasattr(idea_ppt_file, "filename") and idea_ppt_file.filename)
    ppt_bytes = None
    ppt_ext = None
    ppt_raw_filename = None

    if has_ppt_file:
        ppt_raw_filename = idea_ppt_file.filename
        ppt_ext = Path(ppt_raw_filename).suffix.lower()
        if ppt_ext not in [".ppt", ".pptx", ".pdf"]:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Idea Presentation must be in .pptx, .ppt, or .pdf format."}
            )
        ppt_bytes = await idea_ppt_file.read()
        if not ppt_bytes or len(ppt_bytes) == 0:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Uploaded Idea Presentation file is empty. Please upload a valid file."}
            )
        if len(ppt_bytes) > 10 * 1024 * 1024:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Idea Presentation file size exceeds maximum limit of 10MB."}
            )
    elif not idea_drive_link:
        return JSONResponse(
            status_code=422,
            content={"success": False, "message": "Idea Presentation file (.pptx, .ppt, or .pdf) upload is compulsory."}
        )

    # Validate compulsory Payment UTR & Payment Screenshot for direct payment modes
    upi_transaction_id = str(data.get("upi_transaction_id", "")).strip()
    has_screenshot_file = bool(payment_screenshot_file and hasattr(payment_screenshot_file, "filename") and payment_screenshot_file.filename)
    screenshot_bytes = None
    s_ext = None
    raw_s_filename = None

    if settings.PAYMENT_MODE in ("upi_qr", "bank_transfer"):
        if not upi_transaction_id or len(upi_transaction_id) < 6 or not re.search(r"[A-Za-z0-9]", upi_transaction_id):
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Transaction Reference ID / UTR Number is compulsory (minimum 6 characters)."}
            )
        if not has_screenshot_file:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Payment Screenshot (Receipt) upload is compulsory."}
            )

    if has_screenshot_file:
        raw_s_filename = payment_screenshot_file.filename
        s_ext = Path(raw_s_filename).suffix.lower()
        if s_ext not in [".png", ".jpg", ".jpeg", ".webp", ".pdf"]:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Payment Screenshot must be in .png, .jpg, .jpeg, .webp, or .pdf format."}
            )
        screenshot_bytes = await payment_screenshot_file.read()
        if not screenshot_bytes or len(screenshot_bytes) == 0:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Uploaded Payment Screenshot file is empty. Please upload a valid receipt."}
            )
        if len(screenshot_bytes) > 10 * 1024 * 1024:
            return JSONResponse(
                status_code=422,
                content={"success": False, "message": "Payment Screenshot file size exceeds maximum limit of 10MB."}
            )

    # Generate unique team code: ANTRO-27-XXXX (guaranteed unique)
    count_today = db.query(Registration).count() + 101
    team_code = f"ANTRO-27-{count_today:03d}-{secrets.token_hex(2).upper()}"
    while db.query(Registration).filter(Registration.team_code == team_code).first():
        team_code = f"ANTRO-27-{count_today:03d}-{secrets.token_hex(3).upper()}"

    # Handle Idea PPT upload & Cloud / Drive storage
    ppt_filename = None
    ppt_disk_path = None

    if idea_drive_link:
        ppt_filename = "Google Drive Presentation"
        ppt_disk_path = idea_drive_link

    if has_ppt_file and ppt_bytes is not None:
        safe_name = re.sub(r"[^a-zA-Z0-9_\.-]", "_", ppt_raw_filename)
        saved_filename = f"{team_code}_{safe_name}"
        ppt_filename = ppt_raw_filename
        ppt_disk_path = f"/static/uploads/ppt/{saved_filename}"

        save_path = None
        try:
            UPLOAD_PPT_DIR.mkdir(parents=True, exist_ok=True)
            save_path = UPLOAD_PPT_DIR / saved_filename
            with open(save_path, "wb") as f:
                f.write(ppt_bytes)
        except Exception as write_err:
            logger.warning("Local disk write skipped (serverless environment): %s", write_err)
            try:
                import tempfile
                tmp_dir = Path(tempfile.gettempdir()) / "antrothon_uploads"
                tmp_dir.mkdir(parents=True, exist_ok=True)
                save_path = tmp_dir / saved_filename
                with open(save_path, "wb") as f:
                    f.write(ppt_bytes)
            except Exception:
                save_path = None

        # Upload directly to user's Google Drive (NO Supabase bucket used)
        try:
            from app.services.gdrive import gdrive_service
            mime_type = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
            if ppt_ext == ".pdf":
                mime_type = "application/pdf"
            elif ppt_ext == ".ppt":
                mime_type = "application/vnd.ms-powerpoint"
            
            upload_success, drive_res, file_id = gdrive_service.upload_file(
                file_bytes=ppt_bytes,
                filename=saved_filename,
                mime_type=mime_type
            )
            if upload_success:
                ppt_disk_path = drive_res
                logger.info("[+] PPT successfully uploaded directly to Google Drive: %s", drive_res)
                # Remove local file now that it is stored directly in Google Drive
                if save_path and save_path.exists():
                    try:
                        save_path.unlink()
                    except Exception:
                        pass
            else:
                logger.warning("[!] Google Drive direct upload could not proceed: %s", drive_res)
        except Exception as drive_err:
            logger.warning("Google Drive upload error: %s", drive_err)

    # If Google Drive link was explicitly entered by participant, store it directly into Supabase
    if idea_drive_link:
        ppt_disk_path = idea_drive_link
        if not ppt_filename:
            ppt_filename = "Google Drive Presentation"

    # Process Payment Screenshot Upload (Saved to separate Google Drive folder)
    payment_screenshot_url = None
    payment_screenshot_filename = None

    if has_screenshot_file and screenshot_bytes is not None:
        try:
            clean_s_filename = re.sub(r'[^a-zA-Z0-9_\.-]', '_', raw_s_filename)
            saved_s_filename = f"{team_code}_Payment_Receipt_{clean_s_filename}"

            s_mime = "image/jpeg"
            if s_ext == ".png":
                s_mime = "image/png"
            elif s_ext == ".webp":
                s_mime = "image/webp"
            elif s_ext == ".pdf":
                s_mime = "application/pdf"

            # Check destination folder for payment screenshots (dynamically reload local .env if present)
            env_file = BASE_DIR.parent / ".env"
            if env_file.exists():
                load_dotenv(env_file, override=True)
            target_payment_folder = (
                os.getenv("GOOGLE_DRIVE_PAYMENT_FOLDER_ID", "").strip()
                or getattr(settings, "GOOGLE_DRIVE_PAYMENT_FOLDER_ID", "").strip()
                or settings.GOOGLE_DRIVE_FOLDER_ID
            )

            # Upload directly to user's Google Drive
            from app.services.gdrive import gdrive_service
            s_upload_ok, s_drive_res, s_file_id = gdrive_service.upload_file(
                file_bytes=screenshot_bytes,
                filename=saved_s_filename,
                mime_type=s_mime,
                folder_id=target_payment_folder
            )
            if s_upload_ok:
                payment_screenshot_url = s_drive_res
                payment_screenshot_filename = saved_s_filename
                logger.info("[+] Payment screenshot uploaded to Google Drive (%s): %s", target_payment_folder, s_drive_res)
            else:
                logger.warning("[!] Google Drive screenshot upload note (%s), storing local fallback", s_drive_res)
                try:
                    receipt_dir = BASE_DIR / "static" / "uploads" / "receipts"
                    receipt_dir.mkdir(parents=True, exist_ok=True)
                    with open(receipt_dir / saved_s_filename, "wb") as rf:
                        rf.write(screenshot_bytes)
                    payment_screenshot_url = f"/static/uploads/receipts/{saved_s_filename}"
                    payment_screenshot_filename = saved_s_filename
                except Exception as s_save_err:
                    logger.error("Failed to save receipt locally: %s", s_save_err)
        except Exception as s_err:
            logger.error("Error processing payment screenshot upload: %s", s_err)

    # Capture authoritative registration timestamp once for DB, ticket, email, and sheet
    reg_utc_now = utc_now_naive()
    reg_ist_str = format_ist_datetime(reg_utc_now)

    if settings.PAYMENT_MODE in ("upi_qr", "bank_transfer"):
        # Direct Bank Transfer / UPI QR Code Payment Mode (College Authorized)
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
            payment_status="paid",
            payment_mode=settings.PAYMENT_MODE,
            razorpay_payment_id=upi_transaction_id,
            payment_timestamp=reg_utc_now,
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

        # Sync Registrations & Shortlisted Teams to Google Sheets automatically
        _sync_all_to_sheets(db)

        return {
            "success": True,
            "team_code": team_code,
            "payment_mode": settings.PAYMENT_MODE,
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

    _sync_all_to_sheets(db)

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

def get_current_admin(request: Request) -> bool:
    return bool(request.session.get("admin_logged_in"))

@app.get("/admin/login", response_class=HTMLResponse)
async def admin_login_page(request: Request):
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
    request.session.clear()
    response = RedirectResponse("/admin/login", status_code=status.HTTP_302_FOUND)
    response.delete_cookie("session")
    return response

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
    if not get_current_admin(request):
        return RedirectResponse("/admin/login", status_code=status.HTTP_302_FOUND)

    context = get_base_context(request)

    now_ist = to_ist(utc_now_naive())
    today_ist_date = now_ist.date()
    yesterday_ist_date = today_ist_date - timedelta(days=1)
    week_start_ist_date = today_ist_date - timedelta(days=6)

    clean_reg_date = (reg_date or "").strip()
    clean_date_range = (date_range or "").strip()
    clean_sort_order = "oldest" if (sort_order or "").strip().lower() == "oldest" else "newest"

    # Backfill missing IST display timestamps on existing records once so DB & UI match
    all_regs = db.query(Registration).order_by(Registration.created_at.desc(), Registration.id.desc()).all()
    backfilled = False
    for r in all_regs:
        if r.created_at and not r.registered_at_ist:
            r.registered_at_ist = format_ist_datetime(r.created_at)
            backfilled = True
    if backfilled:
        db.commit()

    # Base query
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

    # IST Calendar Date / Range Filter (converted to naive UTC bounds for DB index filtering)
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

    # Calculate metrics
    total_teams = len(all_regs)
    paid_teams = sum(1 for r in all_regs if r.payment_status == "paid")
    finalist_teams = sum(1 for r in all_regs if r.status == "shortlisted_finalist")
    submitted_teams = sum(1 for r in all_regs if (r.status or "submitted") == "submitted")
    under_review_teams = sum(1 for r in all_regs if r.status == "under_review")
    pending_reviews_teams = submitted_teams + under_review_teams
    total_participants = sum(r.member_count for r in all_regs if r.payment_status == "paid")
    total_revenue_inr = sum(r.amount_paid for r in all_regs if r.payment_status == "paid")

    # Registration date/time activity monitor stats (IST)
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

    # Track distribution
    track1_count = sum(1 for r in all_regs if "Safety" in r.track)
    track2_count = sum(1 for r in all_regs if "Health" in r.track or "Education" in r.track)
    track3_count = sum(1 for r in all_regs if "Sustainability" in r.track)

    recent_audit_logs = db.query(RegistrationAuditLog).order_by(RegistrationAuditLog.created_at.desc()).limit(100).all()
    total_audits = db.query(RegistrationAuditLog).count()

    context.update({
        "registrations": registrations,
        "registrations_dict": {r.id: r.to_dict() for r in registrations},
        "total_teams": total_teams,
        "paid_teams": paid_teams,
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
    })

    # Auto-sync existing DB records to Google Sheets cleanly in background on first load / periodic check
    global _last_sheets_auto_sync_mono
    now_mono = time.monotonic()
    if _last_sheets_auto_sync_mono == 0.0 or (now_mono - _last_sheets_auto_sync_mono) > 300:
        _last_sheets_auto_sync_mono = now_mono
        background_tasks.add_task(_sync_all_to_sheets_background)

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
