# ANTROTHON’27 Hackathon Platform
> **"Think Human. Innovate for Society."**  
> Organized by **Patrician Institution Innovation Council (PIIC)**  
> **Patrician College of Arts and Science**, Chennai  
> Under the aegis of **Institution's Innovation Council (IIC - Ministry of Education Initiative)**  
> Event Dates: **January 27–28, 2027** (24-Hour Inter-College Hackathon)

---

## ⚡ Aesthetic & Theme
Built with a sleek, cinematic **Terminator Cyberdyne HUD** theme:
- **T-800 Optical Crimson & Laser Red Accents** (`#ff1e2e`, glowing reticles, targeting brackets)
- **Titanium & Brushed Steel High-Tech Grids**
- **HUD Telemetry Status Bar** with real-time coordinate tracking, defense grid status, and live Indian Standard Time clock
- **Synthesized Web Audio Engine** (tactical laser clicks and reticle lock-on audio feedback, toggleable in header)
- **Classification Lock & Countdown Engine** targeting **30 October 2026**

---

## 🚀 Key Features

### 1. Thematic Tracks & Open Innovation Format
- ANTROTHON'27 operates across **3 Designated Tracks** (Human Safety, Rights & Empowerment | Health, Education & Digital Innovation | Sustainability, Smart Communities & Social Entrepreneurship). Teams have complete freedom to innovate and build prototypes aligned with any of these 3 tracks.
- **Registration Open Ahead of Campaign Launch:** Registration is unlocked directly at `/register` with an informational notice that official campus circulation & public branding launches on **30 October 2026**.
- Real-time countdown timer tracking the official campaign circulation launch.

### 2. Streamlined 3-Step Registration Wizard (3–4 Members Enforced)
- **Step 1: Team & Crew Assembly**
  - **Team Identity:** Team Name, College / Institution Name, Operational Hackathon Track (Tracks 1, 2, or 3).
  - **Primary Notification Intimation:** Prominent tactical alert intimating that all official instructions, keys, track updates, and announcements will be communicated directly to the Team Leader's Mobile Number and Email ID.
  - **Team Leader Credentials:** Leader Full Name, Mobile Number (10 digits), Email ID, Department, Year of Study.
  - **Crew Unit Manifest:** Mandates 3 to 4 members total (Leader + 2 to 3 crew members). Dynamic **"+ Add Team Member"** controls to register Member #4, with dynamic removal.
- **Step 2: Idea Submission Dossier (SIH Standard)**
  - **Idea Title:** Maximum 100 characters with real-time character counter.
  - **Abstract / Summary:** Maximum 10,000 characters with real-time character counter for executive evaluation.
  - **Idea Description:** Maximum 50,000 characters with real-time character counter for in-depth system architecture, tech stack, and 24-hour prototype feasibility.
  - **Idea Presentation PPT:** File upload accepting `.pptx`, `.ppt`, or `.pdf` up to **10MB**, built using the official SIH-style 6-slide template.
  - **Direct Template Download:** Dedicated button on the homepage and within the registration form allowing teams to download the official template (`ANTROTHON27_Idea_Presentation_Template.pptx`).
- **Step 3: Review Manifest & Payment Authorization (₹300)**
  - Comprehensive review summary of team credentials, college, track, idea title, abstract, and uploaded presentation file.
  - Direct payment authorization of ₹300 per team via Razorpay or the Sandbox Simulator.

### 3. Fee Structure & Payment Modes
- **Round 1 Registration:** **FREE (`₹0`)** online registration + PPT upload (3–4 members per team).
- **Stage 2 (Shortlisted Finalists):** `₹350` per participant applies exclusively to the **30 Shortlisted Finalist Teams** announced on **20 January 2027**.
- **Flexible Payment Modes:** Supports **Free Round-1 (`free`)**, **Direct UPI QR (`upi_qr`)**, **Bank Transfer (`bank_transfer`)**, or **Razorpay (`razorpay`)** via `.env` / Render environment variables.
- Generates a **Cyberpunk Digital Boarding Ticket / Confirmation Receipt** upon success (`/confirmation?code={team_code}` or `/confirmation/{team_code}`) with Track WhatsApp Community links.

### 4. Cyberdyne Admin Command Portal (`/admin`)
- Secure authentication (Username: `admin` / Password: `terminator27`).
- **Real-Time Key Metrics Dashboard:**
  - Total Registered Teams
  - Paid vs Pending Registrations
  - **30 Finalists Quota Tracker** with animated progress meter
  - Total Confirmed Participants (Leader + Crew)
  - Total Initial Revenue Collected (₹)
- **Full Team Dossier Inspection:** View team leader contact details, project synopsis, complete table of team members, and Razorpay transaction IDs.
- **Protocol Status Selector:** Update team status directly between *Submitted*, *Under Review*, *Shortlisted Finalist (30 Quota)*, *Waitlist*, and *Rejected*.
- **Spreadsheet Data Extraction:**
  - **Download Styled Excel Spreadsheet (.xlsx):** Auto-formatted using `openpyxl` with custom headers, status highlight badges, and separated columns for team members.
  - **Download CSV (.csv):** Compatible with Google Sheets and Excel.

---

## 🛠️ Technology Stack
- **Frontend:** Vanilla HTML5, Vanilla CSS3 (Terminator Cyber HUD Design System), Vanilla JavaScript (Web Audio API, dynamic DOM wizard).
- **Backend:** Python 3.10+ (tested on Python 3.13) + FastAPI + Starlette Session Middleware.
- **Database:** Supabase PostgreSQL with SQLAlchemy ORM (with automatic fallback to local SQLite when offline or before keys are added).
- **Spreadsheet Engine:** `openpyxl` & Python `csv`.
- **Payment Gateway:** Razorpay Python SDK + Client-side Checkout JS.

---

## 🏃 Running the Application

### Step 1: Clone and Navigate to Directory
```powershell
cd Antrothon
```

### Step 2: Create and Activate Virtual Environment
**Windows PowerShell:**
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```
> *Note:* If PowerShell blocks script execution (`UnauthorizedAccess`), run:
> ```powershell
> Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
> .\venv\Scripts\Activate.ps1
> ```

**Windows Command Prompt (cmd.exe):**
```cmd
python -m venv venv
.\venv\Scripts\activate.bat
```

**macOS / Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
.\venv\Scripts\Activate.ps1
```

---

### Step 3: Install Required Dependencies
```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

> **Windows Note on Timezones:** `requirements.txt` includes `tzdata`, which is required on Windows for Python's standard library `zoneinfo` module to parse Indian Standard Time (`Asia/Kolkata`). Additionally, `itsdangerous` is included for secure admin session handling.

---

### Step 4: Configure Environment (`.env`)
Copy `.env.example` to `.env` (or verify `.env` is present in the root folder):
```powershell
Copy-Item .env.example .env
```
Key defaults in `.env`:
```ini
APP_ENV=development
SECRET_KEY=cyberdyne_t800_antrothon_secret_key_2027
PORT=8000
HOST=127.0.0.1

ADMIN_USERNAME=admin
ADMIN_PASSWORD=terminator27

# ─── Supabase Database ───────────────────────────────────────────────
# Supabase PostgreSQL Connection String (Transaction Pooler or Direct)
# Find in: Supabase Dashboard → Project Settings → Database → Connection string (URI)
SUPABASE_DB_URL=postgresql://postgres.[PROJECT-REF]:[PASSWORD]@aws-0-[REGION].pooler.supabase.com:6543/postgres

# Supabase API (Optional / For client SDK)
SUPABASE_URL=https://[PROJECT-REF].supabase.co
SUPABASE_ANON_KEY=
SUPABASE_SERVICE_ROLE_KEY=

# Razorpay Keys (Leave blank to use the high-fidelity test payment simulator)
RAZORPAY_KEY_ID=
RAZORPAY_KEY_SECRET=

REGISTRATION_FEE_INR=0
PAYMENT_MODE=free
TOTAL_FINALISTS=30
FINALIST_FEE_PER_HEAD_INR=350
MIN_TEAM_MEMBERS=3
MAX_TEAM_MEMBERS=4

FRONTEND_URL=https://antrothon.pages.dev
BACKEND_URL=https://antrothon.onrender.com

REGISTRATION_OPEN_DATE=2026-10-30T00:00:00
REGISTRATION_DEADLINE=2027-01-17T23:59:59
FINALIST_ANNOUNCEMENT_DATE=2027-01-20T18:00:00
HACKATHON_START_DATE=2027-01-27T09:00:00
HACKATHON_END_DATE=2027-01-28T09:00:00

FORCE_UNLOCK_REGISTRATION=false
```

---

### Step 5 (Optional): Seed Demo Registrations
To populate the database with realistic sample teams and test the admin dashboard and Excel export:
```powershell
python scripts/seed_demo_data.py
```

### Step 5b (Optional): Migrate Existing SQLite Data to Supabase
Once you have pasted your `SUPABASE_DB_URL` into `.env`, you can transfer existing local SQLite records into Supabase:
```powershell
python scripts/migrate_sqlite_to_supabase.py
```

---

### Step 6: Launch Server

**Option A (Recommended Server Runner):**
```powershell
python run_server.py
```

**Option B (Direct Uvicorn Command):**
```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Access the application in your browser:
- **Public Portal:** [http://127.0.0.1:8000/](http://127.0.0.1:8000/)
- **Registration Form:** [http://127.0.0.1:8000/register](http://127.0.0.1:8000/register) *(use `?preview=true` to test the wizard before 30 Oct)*
- **Admin Dashboard:** [http://127.0.0.1:8000/admin](http://127.0.0.1:8000/admin) *(Username: `admin` | Password: `terminator27`)*

---

### 🔧 Troubleshooting Common Errors

| Issue | Cause | Solution |
|---|---|---|
| `ZoneInfoNotFoundError: 'No time zone found with key Asia/Kolkata'` | Windows lacks native IANA tz database for Python `zoneinfo`. | Run `pip install tzdata` (now included in `requirements.txt`). An automatic UTC+05:30 fallback is also built into `app/config.py`. |
| `ModuleNotFoundError: No module named 'itsdangerous'` | Missing session serializer dependency. | Run `pip install itsdangerous` (included in `requirements.txt`). |
| `PSSecurityException: Execution of scripts is disabled on this system` | Windows PowerShell execution policy restriction. | Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`, then activate `venv`. |
| `ModuleNotFoundError: No module named 'app'` | Running scripts from a subfolder without root directory in Python path. | Both `run_server.py` and `scripts/seed_demo_data.py` now automatically resolve the project root into `sys.path`. |

---

## 🌐 Production Deployment (Backend on Render + Frontend on Cloudflare Pages)

The project is split cleanly so static assets live on Cloudflare's CDN (`frontend/` built via `scripts/build_frontend.py` into `dist/`) while the Python FastAPI API runs continuously on Render (`render.yaml`):

### 1. Deploy Backend on Render (`antrothon`)
- **Build Command:** `pip install -r requirements.txt`
- **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/api/health`
- Set secrets & URLs in Render Dashboard (`SUPABASE_DB_URL`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, `SECRET_KEY`, `GOOGLE_DRIVE_FOLDER_ID`, `GOOGLE_DRIVE_PAYMENT_FOLDER_ID`, `GOOGLE_DRIVE_WEBHOOK_URL`, `GOOGLE_SHEET_ID`, `SMTP_EMAIL`, `SMTP_APP_PASSWORD`, `FRONTEND_URL`, `BACKEND_URL`).

### 2. Deploy Frontend on Cloudflare Pages
- **Framework preset:** `None`
- **Build command:** `python3 scripts/build_frontend.py`
- **Build output directory:** `dist`
- **Environment Variables:**
  - `BACKEND_URL=https://antrothon.onrender.com` (injected automatically into `dist/static/js/runtime-config.js`)
  - `SKIP_DEPENDENCY_INSTALL=true` (skips auto-running `npm install` or `pip install -r requirements.txt`, since `scripts/build_frontend.py` uses Python's standard library only)

---

## 🧭 Routes & Endpoints
| URL | Description |
|---|---|
| `/` | Landing page (Hero, Countdown, 3 Thematic Tracks, Timeline, Team, FAQ) |
| `/tracks` | Redirects to `/#tracks` (3 Thematic Tracks) |
| `/register` | Team Registration Wizard (Open & Active with Launch Intimation) |
| `/confirmation/{team_code}` | Cyber Ticket & Payment Confirmation Receipt |
| `/admin/login` | Admin Authentication Terminal |
| `/admin` | Admin Dashboard (Metrics, Dossiers, Status Controls) |
| `/api/admin/export/excel` | **Export registrations to Excel (.xlsx)** |
| `/api/admin/export/csv` | **Export registrations to CSV (.csv)** |
| `/api/admin/registration/{id}` | **DELETE registration record & attached files** |

---

## 👥 Organizing Committee Contacts
- **Vasikaran A (Lead Organizer):** 9360531897 | karanvasi80@gmail.com | [@vxsi93](https://www.instagram.com/vxsi93/) | [LinkedIn](https://www.linkedin.com/in/vasikaran-a-813b5531b)
- **Abdul Fahaad A.K (Core Coordinator):** 9677037457 | abdulfahaad730@gmail.com | [@fahaad_.fyr](https://www.instagram.com/fahaad_.fyr/) | [LinkedIn](https://www.linkedin.com/in/abdulfahaad-1512r/)
- **Cleven J (Technical Operations):** 9962753510 | clevenmichaelrajj@gmail.com | [@cxrtheofxspixx](https://www.instagram.com/cxrtheofxspixx/) | [LinkedIn](https://www.linkedin.com/in/clevenmichaelraj/)
- **Alan K Rison (Event Logistics):** 9940293860 | alanrison2@gmail.com | [@alanspeakable](https://www.instagram.com/alanspeakable/) | [LinkedIn](https://www.linkedin.com/in/alan-k-rison-6b0a2b30a/)
