import os
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path
from dotenv import load_dotenv

# Load .env file (override=True ensures uvicorn reload workers pick up .env edits instead of inheriting stale parent env vars)
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=True)

try:
    IST = ZoneInfo("Asia/Kolkata")
except Exception:
    from datetime import timezone, timedelta
    IST = timezone(timedelta(hours=5, minutes=30), name="IST")

class Settings:
    APP_ENV: str = os.getenv("APP_ENV", "development")
    SECRET_KEY: str = os.getenv("SECRET_KEY", "cyberdyne_t800_antrothon_secret_key_2027")
    HOST: str = os.getenv("HOST", "127.0.0.1")
    PORT: int = int(os.getenv("PORT", 8000))
    
    # Admin Credentials
    ADMIN_USERNAME: str = os.getenv("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD: str = os.getenv("ADMIN_PASSWORD", "terminator27")
    
    # Supabase
    SUPABASE_DB_URL: str = os.getenv("SUPABASE_DB_URL", "").strip()
    _raw_supabase_url: str = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    SUPABASE_URL: str = _raw_supabase_url[:-8] if _raw_supabase_url.endswith("/rest/v1") else _raw_supabase_url
    SUPABASE_ANON_KEY: str = os.getenv("SUPABASE_ANON_KEY", "").strip()
    SUPABASE_SERVICE_ROLE_KEY: str = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()

    # Razorpay
    RAZORPAY_KEY_ID: str = os.getenv("RAZORPAY_KEY_ID", "").strip()
    RAZORPAY_KEY_SECRET: str = os.getenv("RAZORPAY_KEY_SECRET", "").strip()

    # SMTP Email (Gmail)
    SMTP_EMAIL: str = os.getenv("SMTP_EMAIL", "").strip()
    SMTP_APP_PASSWORD: str = os.getenv("SMTP_APP_PASSWORD", "").strip()
    SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com").strip()
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", 587))
    
    # Fees & Members
    REGISTRATION_FEE_INR: int = int(os.getenv("REGISTRATION_FEE_INR", 200))
    FINALIST_FEE_PER_HEAD_INR: int = int(os.getenv("FINALIST_FEE_PER_HEAD_INR", 350))
    MIN_TEAM_MEMBERS: int = int(os.getenv("MIN_TEAM_MEMBERS", 3))
    MAX_TEAM_MEMBERS: int = int(os.getenv("MAX_TEAM_MEMBERS", 4))
    TOTAL_FINALISTS: int = 45

    # Google Drive Folders
    GOOGLE_DRIVE_FOLDER_ID: str = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "11SqDrgMl6Am3v5ObghmzkUo_UCotAnYb").strip()
    GOOGLE_DRIVE_PAYMENT_FOLDER_ID: str = os.getenv("GOOGLE_DRIVE_PAYMENT_FOLDER_ID", "").strip()

    # Payment Mode, Bank Account & Direct UPI Configuration
    PAYMENT_MODE: str = os.getenv("PAYMENT_MODE", "upi_qr").strip().lower()  # "upi_qr", "bank_transfer", or "razorpay"
    BANK_ACCOUNT_NAME: str = os.getenv("BANK_ACCOUNT_NAME", "PATRICIAN COLLEGE EMPOWERMENT CELL").strip()
    BANK_ACCOUNT_NUMBER: str = os.getenv("BANK_ACCOUNT_NUMBER", "570202010009445").strip()
    BANK_NAME: str = os.getenv("BANK_NAME", "UNION BANK OF INDIA").strip()
    BANK_BRANCH: str = os.getenv("BANK_BRANCH", "ST. MICHAEL'S ACADEMY").strip()
    BANK_IFSC: str = os.getenv("BANK_IFSC", "UBIN0557021").strip()
    UPI_ID: str = os.getenv("UPI_ID", "91246701@ubin").strip()
    UPI_PAYEE_NAME: str = os.getenv("UPI_PAYEE_NAME", "PATRICIAN COLLEGE EMPOWERMENT CELL").strip()
    UPI_QR_IMAGE: str = os.getenv("UPI_QR_IMAGE", "/static/img/payment_qr.jpg").strip()

    # WhatsApp Community & Official Social Links
    WHATSAPP_TRACK_1_URL: str = os.getenv("WHATSAPP_TRACK_1_URL", "https://chat.whatsapp.com/EPgo06iFowmIFyoEk3Elww").strip()
    WHATSAPP_TRACK_2_URL: str = os.getenv("WHATSAPP_TRACK_2_URL", "https://chat.whatsapp.com/ENQSiLZWCot39pyrxsCRuD").strip()
    WHATSAPP_TRACK_3_URL: str = os.getenv("WHATSAPP_TRACK_3_URL", "https://chat.whatsapp.com/LF8FKwMueeTDhLRyou2O7X").strip()
    INSTAGRAM_URL: str = os.getenv("INSTAGRAM_URL", "https://www.instagram.com/antrothon.pcas/").strip()

    def get_whatsapp_url_for_track(self, track: str) -> str:
        t = (track or "").lower()
        if "track 1" in t or "safety" in t or "track-1" in t or "1" in t:
            return self.WHATSAPP_TRACK_1_URL
        elif "track 2" in t or "health" in t or "education" in t or "track-2" in t or "2" in t:
            return self.WHATSAPP_TRACK_2_URL
        elif "track 3" in t or "sustainability" in t or "communities" in t or "track-3" in t or "3" in t:
            return self.WHATSAPP_TRACK_3_URL
        return self.WHATSAPP_TRACK_1_URL
    
    # Milestones (stored in ISO format)
    REGISTRATION_OPEN_DATE_STR: str = os.getenv("REGISTRATION_OPEN_DATE", "2026-10-30T00:00:00")
    REGISTRATION_DEADLINE_STR: str = os.getenv("REGISTRATION_DEADLINE", "2026-12-27T23:59:59")
    FINALIST_ANNOUNCEMENT_DATE_STR: str = os.getenv("FINALIST_ANNOUNCEMENT_DATE", "2026-12-30T18:00:00")
    HACKATHON_START_DATE_STR: str = os.getenv("HACKATHON_START_DATE", "2027-01-08T09:00:00")
    HACKATHON_END_DATE_STR: str = os.getenv("HACKATHON_END_DATE", "2027-01-09T09:00:00")
    
    FORCE_UNLOCK_REGISTRATION: bool = os.getenv("FORCE_UNLOCK_REGISTRATION", "true").lower() in ("true", "1", "yes")

    @property
    def registration_open_date(self) -> datetime:
        return datetime.fromisoformat(self.REGISTRATION_OPEN_DATE_STR)

    @property
    def registration_deadline(self) -> datetime:
        return datetime.fromisoformat(self.REGISTRATION_DEADLINE_STR)

    @property
    def is_registration_open(self) -> bool:
        if self.FORCE_UNLOCK_REGISTRATION:
            return True
        now = datetime.now()
        return self.registration_open_date <= now <= self.registration_deadline

    @property
    def is_supabase_configured(self) -> bool:
        return bool(self.SUPABASE_DB_URL or (self.SUPABASE_URL and (self.SUPABASE_ANON_KEY or self.SUPABASE_SERVICE_ROLE_KEY)))

    @property
    def is_razorpay_configured(self) -> bool:
        return bool(self.RAZORPAY_KEY_ID and self.RAZORPAY_KEY_SECRET)

    @property
    def is_smtp_configured(self) -> bool:
        return bool(self.SMTP_EMAIL and self.SMTP_APP_PASSWORD)

settings = Settings()
