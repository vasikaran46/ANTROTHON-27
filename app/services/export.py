import io
import csv
import json
from datetime import datetime
from typing import List
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from app.config import utc_now_naive, format_ist_datetime, format_ist_date, format_ist_time
from app.database import Registration


def _safe_cell_text(val):
    """Prevents Excel/CSV formula injection on user-supplied text fields."""
    if not isinstance(val, str) or not val:
        return val
    if val[0] in ("=", "+", "@", "\t", "\r") or (val[0] == "-" and len(val) > 1):
        return "'" + val
    return val

def generate_excel_spreadsheet(registrations: List[Registration]) -> bytes:
    """
    Builds a styled Excel spreadsheet containing all registered teams
    with full leader and member breakdowns.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "ANTROTHON'27 Registrations"

    # Define Styles
    header_fill = PatternFill(start_color="1F1113", end_color="1F1113", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FF3B30")
    
    sub_fill = PatternFill(start_color="2D181A", end_color="2D181A", fill_type="solid")
    sub_font = Font(name="Calibri", size=10, bold=True, color="F2F2F7")
    
    paid_fill = PatternFill(start_color="1C3829", end_color="1C3829", fill_type="solid")
    paid_font = Font(name="Calibri", size=10, bold=True, color="34C759")
    
    pending_fill = PatternFill(start_color="3D2A12", end_color="3D2A12", fill_type="solid")
    pending_font = Font(name="Calibri", size=10, bold=True, color="FF9F0A")

    thin_border = Border(
        left=Side(style='thin', color='D1D5DB'),
        right=Side(style='thin', color='D1D5DB'),
        top=Side(style='thin', color='D1D5DB'),
        bottom=Side(style='thin', color='D1D5DB')
    )

    # Headers definition
    headers = [
        "S.No", "Team Code", "Team Name", "Track", "Status", 
        "Payment Status", "Amount (INR)", "Payment ID", "Order ID", "Payment Screenshot (Drive URL)",
        "Leader Name", "Leader Email", "Leader Phone", "Leader College", 
        "Leader Degree", "Leader Department", "Leader Year", "Leader Gender", "Leader Student ID",
        "Team Size",
        # Member 2
        "M2 Name", "M2 Email", "M2 Phone", "M2 Gender", "M2 Degree", "M2 Dept", "M2 Year",
        # Member 3
        "M3 Name", "M3 Email", "M3 Phone", "M3 Gender", "M3 Degree", "M3 Dept", "M3 Year",
        # Member 4
        "M4 Name", "M4 Email", "M4 Phone", "M4 Gender", "M4 Degree", "M4 Dept", "M4 Year",
        # Member 5 (Optional)
        "M5 Name", "M5 Email", "M5 Phone", "M5 Gender", "M5 Degree", "M5 Dept", "M5 Year",
        # Member 6 (Optional)
        "M6 Name", "M6 Email", "M6 Phone", "M6 Gender", "M6 Degree", "M6 Dept", "M6 Year",
        "Idea Title", "Abstract / Summary", "Idea Description", "PPT Presentation File",
        "Registered Date (IST)", "Registered Time (IST)", "Registered At (IST)", "Last Updated (IST)"
    ]

    last_col_letter = get_column_letter(len(headers))

    # Title row
    ws.merge_cells(f'A1:{last_col_letter}1')
    title_cell = ws['A1']
    title_cell.value = "ANTROTHON'27 — INTER-COLLEGE HACKATHON REGISTRATIONS"
    title_cell.font = Font(name="Calibri", size=16, bold=True, color="FFFFFF")
    title_cell.fill = PatternFill(start_color="0B0C10", end_color="0B0C10", fill_type="solid")
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 40

    ws.merge_cells(f'A2:{last_col_letter}2')
    sub_cell = ws['A2']
    sub_cell.value = f"Patrician Institute Innovation Cell (PIIC) | Generated: {format_ist_datetime(utc_now_naive(), include_seconds=False)} | Total Teams: {len(registrations)}"
    sub_cell.font = Font(name="Calibri", size=10, italic=True, color="E5E5EA")
    sub_cell.fill = PatternFill(start_color="161B22", end_color="161B22", fill_type="solid")
    sub_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 24

    ws.append([])  # Row 3 is blank spacer
    ws.append(headers)  # Row 4 is Headers
    ws.row_dimensions[4].height = 28

    for col_idx, _ in enumerate(headers, 1):
        cell = ws.cell(row=4, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = thin_border

    # Populate Data
    for idx, reg in enumerate(registrations, 1):
        members = reg.get_members()
        m2 = members[0] if len(members) > 0 else {}
        m3 = members[1] if len(members) > 1 else {}
        m4 = members[2] if len(members) > 2 else {}
        m5 = members[3] if len(members) > 3 else {}
        m6 = members[4] if len(members) > 4 else {}

        row_data = [
            idx,
            _safe_cell_text(reg.team_code),
            _safe_cell_text(reg.team_name),
            _safe_cell_text(reg.track),
            (reg.status or "submitted").replace("_", " ").title(),
            (reg.payment_status or "pending").upper(),
            reg.amount_paid,
            _safe_cell_text(reg.razorpay_payment_id or "-"),
            _safe_cell_text(reg.razorpay_order_id or "-"),
            _safe_cell_text(reg.payment_screenshot_url or "-"),
            _safe_cell_text(reg.leader_name),
            _safe_cell_text(reg.leader_email),
            _safe_cell_text(reg.leader_phone),
            _safe_cell_text(reg.college_name or reg.leader_college),
            _safe_cell_text(reg.leader_degree or "-"),
            _safe_cell_text(reg.leader_department),
            _safe_cell_text(reg.leader_year),
            _safe_cell_text(reg.leader_gender or "-"),
            _safe_cell_text(reg.leader_id_number or "-"),
            reg.member_count,
            # M2
            _safe_cell_text(m2.get("name", "-")), _safe_cell_text(m2.get("email", "-")), _safe_cell_text(m2.get("phone", "-")), _safe_cell_text(m2.get("gender", "-")), _safe_cell_text(m2.get("degree", "-")), _safe_cell_text(m2.get("department", "-")), _safe_cell_text(m2.get("year", "-")),
            # M3
            _safe_cell_text(m3.get("name", "-")), _safe_cell_text(m3.get("email", "-")), _safe_cell_text(m3.get("phone", "-")), _safe_cell_text(m3.get("gender", "-")), _safe_cell_text(m3.get("degree", "-")), _safe_cell_text(m3.get("department", "-")), _safe_cell_text(m3.get("year", "-")),
            # M4
            _safe_cell_text(m4.get("name", "-")), _safe_cell_text(m4.get("email", "-")), _safe_cell_text(m4.get("phone", "-")), _safe_cell_text(m4.get("gender", "-")), _safe_cell_text(m4.get("degree", "-")), _safe_cell_text(m4.get("department", "-")), _safe_cell_text(m4.get("year", "-")),
            # M5
            _safe_cell_text(m5.get("name", "-")), _safe_cell_text(m5.get("email", "-")), _safe_cell_text(m5.get("phone", "-")), _safe_cell_text(m5.get("gender", "-")), _safe_cell_text(m5.get("degree", "-")), _safe_cell_text(m5.get("department", "-")), _safe_cell_text(m5.get("year", "-")),
            # M6
            _safe_cell_text(m6.get("name", "-")), _safe_cell_text(m6.get("email", "-")), _safe_cell_text(m6.get("phone", "-")), _safe_cell_text(m6.get("gender", "-")), _safe_cell_text(m6.get("degree", "-")), _safe_cell_text(m6.get("department", "-")), _safe_cell_text(m6.get("year", "-")),
            _safe_cell_text(reg.idea_title or reg.project_title or "-"),
            _safe_cell_text(reg.idea_summary or reg.project_synopsis or "-"),
            _safe_cell_text(reg.idea_description or "-"),
            _safe_cell_text(reg.idea_ppt_filename or "-"),
            format_ist_date(reg.created_at) if reg.created_at else "-",
            format_ist_time(reg.created_at) if reg.created_at else "-",
            reg.get_registered_at_ist() if hasattr(reg, "get_registered_at_ist") else format_ist_datetime(reg.created_at),
            reg.get_updated_at_ist() if hasattr(reg, "get_updated_at_ist") else format_ist_datetime(reg.updated_at or reg.created_at),
        ]

        ws.append(row_data)
        current_row = ws.max_row
        ws.row_dimensions[current_row].height = 22

        # Format row cells
        for col_idx in range(1, len(row_data) + 1):
            c = ws.cell(row=current_row, column=col_idx)
            c.border = thin_border
            c.alignment = Alignment(vertical="center")

            # Status highlights
            if col_idx == 6: # Payment status
                if str(c.value).upper() == "PAID":
                    c.fill = paid_fill
                    c.font = paid_font
                else:
                    c.fill = pending_fill
                    c.font = pending_font
                c.alignment = Alignment(horizontal="center", vertical="center")
            elif col_idx in (1, 2, 5, 7, 20):
                c.alignment = Alignment(horizontal="center", vertical="center")

    # Auto-adjust column widths (capped at 60 to stay well under Excel's 255-char limit)
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            if cell.row in (1, 2):
                continue
            if cell.value:
                val_str = str(cell.value)
                max_len = max(max_len, len(val_str))
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 60)

    output = io.BytesIO()
    wb.save(output)
    return output.getvalue()


def generate_csv_spreadsheet(registrations: List[Registration]) -> str:
    """
    Builds a CSV string for export.
    """
    output = io.StringIO()
    writer = csv.writer(output)

    writer.writerow([
        "Team Code", "Team Name", "Track", "Status", "Payment Status", "Amount INR",
        "Payment ID", "Payment Screenshot URL", "Leader Name", "Leader Email", "Leader Phone", "College",
        "Leader Degree", "Leader Department", "Leader Year", "Leader Gender", "Member Count", "Members Details",
        "Idea Title", "Abstract / Summary", "Idea Description", "PPT Presentation File",
        "Registered Date (IST)", "Registered Time (IST)", "Registered At (IST)", "Last Updated (IST)"
    ])

    for reg in registrations:
        members_summary = "; ".join([
            f"{m.get('name')} ({m.get('degree', '')} {m.get('department', m.get('dept', ''))}, {m.get('year', '')}, {m.get('gender', '')}, {m.get('phone', '')}, {m.get('email', '')})"
            for m in reg.get_members()
        ])
        writer.writerow([
            _safe_cell_text(reg.team_code),
            _safe_cell_text(reg.team_name),
            _safe_cell_text(reg.track),
            reg.status,
            reg.payment_status,
            reg.amount_paid,
            _safe_cell_text(reg.razorpay_payment_id or ""),
            _safe_cell_text(reg.payment_screenshot_url or ""),
            _safe_cell_text(reg.leader_name),
            _safe_cell_text(reg.leader_email),
            _safe_cell_text(reg.leader_phone),
            _safe_cell_text(reg.college_name or reg.leader_college),
            _safe_cell_text(reg.leader_degree or ""),
            _safe_cell_text(reg.leader_department),
            _safe_cell_text(reg.leader_year),
            _safe_cell_text(reg.leader_gender or ""),
            reg.member_count,
            _safe_cell_text(members_summary),
            _safe_cell_text(reg.idea_title or reg.project_title or ""),
            _safe_cell_text(reg.idea_summary or reg.project_synopsis or ""),
            _safe_cell_text(reg.idea_description or ""),
            _safe_cell_text(reg.idea_ppt_filename or ""),
            format_ist_date(reg.created_at, fallback="") if reg.created_at else "",
            format_ist_time(reg.created_at, fallback="") if reg.created_at else "",
            format_ist_datetime(reg.created_at, fallback="") if reg.created_at else (getattr(reg, "registered_at_ist", "") or ""),
            format_ist_datetime(reg.updated_at or reg.created_at, fallback=""),
        ])

    return output.getvalue()
