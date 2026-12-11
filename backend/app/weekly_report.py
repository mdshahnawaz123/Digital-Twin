"""L3: Weekly management report (PDF + Excel).

Reuses existing modules (calls their functions, does not copy logic):
1. Header: project metadata, report date, latest models, programme data date
2. Progress (C2 programme.py): % complete planned vs actual, delayed activities (top 10), S-curve
3. Cost (C3 cost.py, editor/admin only): total cost, by building, cash flow planned vs earned to date
4. Data quality (R1 fix_pack.py): open issues by category, fixed/new since last snapshot
5. Changes (V2 revision_report.py): headline since baseline
6. Sales (units register): counts by status per building (never prices)
7. Each missing source (no programme, no rates, no baseline, no units) -> one line "not set up yet", never an error.
"""
from __future__ import annotations

import io
from collections import Counter, defaultdict
from datetime import date, datetime
from typing import Any, Dict, List, Optional
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from sqlalchemy.orm import Session

from app.models import ModelFile, Project, Unit, UnitCommercial


class WeeklyReportError(ValueError):
    pass


# -----------------------------------------------------------------------------
# 1. Data Collection
# -----------------------------------------------------------------------------

def build_weekly_report_data(
    db: Session,
    project_id: int,
    role: Optional[str] = "viewer",
) -> Dict[str, Any]:
    """Collects and aggregates weekly report data across modules for the given project and role."""
    project = db.get(Project, project_id)
    if not project:
        raise WeeklyReportError(f"Project {project_id} not found")

    report_date = datetime.now()
    models = (
        db.query(ModelFile)
        .filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
        .order_by(ModelFile.id)
        .all()
    )
    models_info = [
        {"id": m.id, "filename": m.filename, "version": m.version}
        for m in models
    ]

    # --- 1. Progress (C2 programme.py) ---
    progress_info: Dict[str, Any] = {"status": "not_set_up"}
    try:
        from app.programme import load_programme, status_at, s_curve

        acts, imp = load_programme(db, project_id)
        if imp and acts:
            today = report_date.date()
            effective_d = min(today, imp.data_date)
            st = status_at(db, project_id, effective_d, mode="actual")
            sc = s_curve(db, project_id)

            delayed = []
            for a in acts:
                aid = a["activity_id"]
                if st["activities"].get(aid) == "delayed":
                    delayed.append({
                        "activity_id": aid,
                        "name": a.get("name") or aid,
                        "building": a.get("building") or "-",
                        "planned_finish": a["planned_finish"].isoformat() if a.get("planned_finish") else "-",
                        "linked_count": a.get("linked_count", 0),
                    })
            delayed.sort(key=lambda x: -x["linked_count"])

            progress_info = {
                "status": "ok",
                "data_date": imp.data_date.isoformat(),
                "overall_planned_pct": st["overall"]["planned_pct"],
                "overall_actual_pct": st["overall"]["actual_pct"],
                "buildings": st.get("buildings", []),
                "delayed_top10": delayed[:10],
                "delayed_count": len(delayed),
                "s_curve_points": sc.get("points", []),
            }
    except Exception:
        progress_info = {"status": "not_set_up"}

    # --- 2. Cost (C3 cost.py) - EDITOR / ADMIN, or all when sign-in is off ---
    cost_info: Optional[Dict[str, Any]] = None
    from app.auth import is_auth_enabled
    if not is_auth_enabled() or role in ("editor", "admin"):
        try:
            from app.cost import cost_summary, cash_flow

            cs = cost_summary(db, project_id)
            cf = None
            try:
                cf = cash_flow(db, project_id)
            except Exception:
                cf = None

            cost_info = {
                "status": "ok",
                "currency": cs.get("currency", "AED"),
                "total_cost": cs.get("total_cost", 0.0),
                "by_building": cs.get("by_building", []),
                "cash_flow": {
                    "earned_to_date": cf.get("earned_to_date") if cf else None,
                    "planned_to_data_date": cf.get("planned_to_data_date") if cf else None,
                    "data_date": cf.get("data_date") if cf else None,
                    "months": cf.get("months", []) if cf else [],
                } if cf else None,
            }
        except Exception:
            cost_info = {"status": "not_set_up"}

    # --- 3. Data Quality (R1 fix_pack.py) ---
    quality_info: Dict[str, Any] = {"status": "not_set_up"}
    try:
        from app.fix_pack import current_issues, summarise, compare, load_history

        issues = current_issues(db, project_id)
        summary = summarise(issues)
        history = load_history(project_id)
        cmp = compare(issues, history)
        quality_info = {
            "status": "ok",
            "total_open": summary.get("total", 0),
            "by_category": summary.get("by_category", {}),
            "by_severity": summary.get("by_severity", {}),
            "fixed_since_last": cmp.get("fixed_since_last", 0),
            "new_since_last": cmp.get("new_since_last", 0),
            "has_baseline": cmp.get("baseline") is not None,
        }
    except Exception:
        quality_info = {"status": "not_set_up"}

    # --- 4. Changes (V2 revision_report.py) ---
    revisions_info: Dict[str, Any] = {"status": "not_set_up"}
    try:
        from app.revision_report import report, headline

        rep = report(db, project_id)
        hl = headline(rep)
        revisions_info = {
            "status": "ok",
            "headline": hl,
            "sold_affected_count": len(rep.get("sold_affected", [])),
            "models_revised": len([m for m in rep.get("models", []) if m.get("change") in ("revised", "new model")]),
        }
    except Exception:
        revisions_info = {"status": "not_set_up"}

    # --- 5. Sales Register: counts by status per building (NEVER prices) ---
    sales_info: Dict[str, Any] = {"status": "not_set_up"}
    try:
        units = db.query(Unit).filter(Unit.project_id == project_id).all()
        if units:
            status_map = {
                k: (s or "no_status").lower()
                for k, s in db.query(UnitCommercial.unit_key, UnitCommercial.status)
                .filter(UnitCommercial.project_id == project_id)
            }
            by_building: Dict[str, Counter] = defaultdict(Counter)
            for u in units:
                bldg = u.building or "(unassigned)"
                st = status_map.get(u.unit_key, "no_status")
                by_building[bldg][st] += 1
                by_building[bldg]["total"] += 1

            bldg_rows = []
            for bldg in sorted(by_building.keys()):
                c = by_building[bldg]
                bldg_rows.append({
                    "building": bldg,
                    "available": c.get("available", 0),
                    "reserved": c.get("reserved", 0),
                    "sold": c.get("sold", 0),
                    "blocked": c.get("blocked", 0),
                    "no_status": c.get("no_status", 0),
                    "total": c.get("total", 0),
                })

            sales_info = {
                "status": "ok",
                "total_units": len(units),
                "by_building": bldg_rows,
            }
    except Exception:
        sales_info = {"status": "not_set_up"}

    return {
        "project_id": project.id,
        "project_name": project.name,
        "report_date": report_date.strftime("%Y-%m-%d %H:%M"),
        "models": models_info,
        "progress": progress_info,
        "cost": cost_info,
        "quality": quality_info,
        "revisions": revisions_info,
        "sales": sales_info,
        "role": role,
    }


# -----------------------------------------------------------------------------
# 2. PDF Export (ReportLab)
# -----------------------------------------------------------------------------

def _draw_s_curve(points: List[Dict[str, Any]], width: float = 523, height: float = 85) -> Drawing:
    """Renders a clean vector S-curve chart (planned vs actual) as a ReportLab Flowable."""
    d = Drawing(width, height)
    d.add(Rect(0, 0, width, height, fillColor=colors.HexColor("#f8fafc"), strokeColor=colors.HexColor("#e2e8f0"), strokeWidth=0.5))

    px = 35.0
    py = 16.0
    pw = width - px - 20.0
    ph = height - py - 16.0

    # Grid lines and percentages
    for pct in (0, 25, 50, 75, 100):
        y = py + (pct / 100.0) * ph
        d.add(Line(px, y, px + pw, y, strokeColor=colors.HexColor("#e2e8f0"), strokeWidth=0.5))
        d.add(String(6, y - 2.5, f"{pct}%", fontName="Helvetica", fontSize=6, fillColor=colors.HexColor("#64748b")))

    if not points or len(points) < 2:
        d.add(String(px + 10, py + ph / 2, "No S-curve points available", fontName="Helvetica", fontSize=7, fillColor=colors.HexColor("#94a3b8")))
        return d

    n = len(points)
    planned_coords = []
    actual_coords = []
    for i, pt in enumerate(points):
        x = px + (i / float(n - 1)) * pw
        p_val = max(0.0, min(100.0, pt.get("planned_pct") or 0.0))
        planned_coords.extend([x, py + (p_val / 100.0) * ph])

        act_val = pt.get("actual_pct")
        if act_val is not None:
            a_val = max(0.0, min(100.0, act_val))
            actual_coords.extend([x, py + (a_val / 100.0) * ph])

    if len(planned_coords) >= 4:
        d.add(PolyLine(planned_coords, strokeColor=colors.HexColor("#2563eb"), strokeWidth=1.5))
    if len(actual_coords) >= 4:
        d.add(PolyLine(actual_coords, strokeColor=colors.HexColor("#16a34a"), strokeWidth=1.5))

    # Dates
    d.add(String(px, 4, str(points[0]["date"])[:10], fontName="Helvetica", fontSize=6, fillColor=colors.HexColor("#64748b")))
    d.add(String(px + pw - 45, 4, str(points[-1]["date"])[:10], fontName="Helvetica", fontSize=6, fillColor=colors.HexColor("#64748b")))

    # Legend at top right
    d.add(Line(px + pw - 125, height - 9, px + pw - 110, height - 9, strokeColor=colors.HexColor("#2563eb"), strokeWidth=1.5))
    d.add(String(px + pw - 105, height - 11, "Planned", fontName="Helvetica-Bold", fontSize=6.5, fillColor=colors.HexColor("#1e293b")))
    d.add(Line(px + pw - 65, height - 9, px + pw - 50, height - 9, strokeColor=colors.HexColor("#16a34a"), strokeWidth=1.5))
    d.add(String(px + pw - 45, height - 11, "Actual", fontName="Helvetica-Bold", fontSize=6.5, fillColor=colors.HexColor("#1e293b")))

    return d


def export_pdf(data: Dict[str, Any]) -> bytes:
    """Generates the Weekly Management Report PDF (at most 4 pages, no emoji glyphs)."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=36,
        rightMargin=36,
        topMargin=32,
        bottomMargin=32,
        title=f"Weekly Management Report - {data['project_name']}",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading1"],
        fontName="Helvetica-Bold",
        fontSize=15,
        leading=18,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=2,
    )
    meta_style = ParagraphStyle(
        "DocMeta",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#475569"),
        spaceAfter=8,
    )
    section_style = ParagraphStyle(
        "SectionHeading",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=10,
        leading=13,
        textColor=colors.HexColor("#1e293b"),
        spaceBefore=8,
        spaceAfter=4,
    )
    body_style = ParagraphStyle(
        "Body",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#334155"),
    )
    small_style = ParagraphStyle(
        "Small",
        parent=styles["Normal"],
        fontName="Helvetica",
        fontSize=7,
        leading=9.5,
        textColor=colors.HexColor("#334155"),
    )
    small_bold = ParagraphStyle(
        "SmallBold",
        parent=styles["Normal"],
        fontName="Helvetica-Bold",
        fontSize=7,
        leading=9.5,
        textColor=colors.HexColor("#ffffff"),
    )
    missing_style = ParagraphStyle(
        "Missing",
        parent=styles["Italic"],
        fontName="Helvetica-Oblique",
        fontSize=8,
        leading=10,
        textColor=colors.HexColor("#94a3b8"),
        spaceAfter=4,
    )

    tbl_header_bg = colors.HexColor("#1e293b")
    tbl_grid_color = colors.HexColor("#e2e8f0")
    tbl_alt_bg = colors.HexColor("#f8fafc")

    elements: List[Any] = []

    # --- Header ---
    elements.append(Paragraph(f"Weekly Management Report &mdash; {escape(data['project_name'])}", title_style))
    dd_str = data["progress"].get("data_date", "not set up yet") if data["progress"]["status"] == "ok" else "not set up yet"
    elements.append(Paragraph(
        f"<b>Generated:</b> {data['report_date']} &nbsp;|&nbsp; "
        f"<b>Active Models:</b> {len(data['models'])} &nbsp;|&nbsp; "
        f"<b>Programme Data Date:</b> {dd_str}",
        meta_style,
    ))

    # --- Section 1: Progress (C2 programme.py) ---
    elements.append(Paragraph("1. Construction Progress (4D)", section_style))
    prog = data["progress"]
    if prog["status"] != "ok":
        elements.append(Paragraph("Progress (4D Programme): not set up yet", missing_style))
    else:
        # KPI Bar
        kpi_p = prog.get("overall_planned_pct", 0.0)
        kpi_a = prog.get("overall_actual_pct", 0.0)
        del_cnt = prog.get("delayed_count", 0)
        elements.append(Paragraph(
            f"<b>Overall Planned:</b> {kpi_p:.1f}% &nbsp;|&nbsp; "
            f"<b>Overall Actual:</b> {kpi_a:.1f}% &nbsp;|&nbsp; "
            f"<b>Delayed Activities:</b> {del_cnt}",
            body_style,
        ))
        elements.append(Spacer(1, 4))

        # Buildings progress table
        if prog.get("buildings"):
            b_rows = [[
                Paragraph("<b>Building</b>", small_bold),
                Paragraph("<b>Activities</b>", small_bold),
                Paragraph("<b>Elements</b>", small_bold),
                Paragraph("<b>Planned %</b>", small_bold),
                Paragraph("<b>Actual %</b>", small_bold),
                Paragraph("<b>Delayed</b>", small_bold),
            ]]
            for b in prog["buildings"][:12]:
                b_rows.append([
                    Paragraph(escape(b["building"]), small_style),
                    Paragraph(str(b["activities"]), small_style),
                    Paragraph(str(b["elements"]), small_style),
                    Paragraph(f"{b['planned_pct']:.1f}%", small_style),
                    Paragraph(f"{b['actual_pct']:.1f}%", small_style),
                    Paragraph(str(b["delayed"]), small_style),
                ])
            tb = Table(b_rows, colWidths=[130, 60, 60, 70, 70, 60])
            tb.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), tbl_header_bg),
                ("GRID", (0, 0), (-1, -1), 0.5, tbl_grid_color),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, tbl_alt_bg]),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]))
            elements.append(tb)
            elements.append(Spacer(1, 4))

        # Delayed activities top 10
        if prog.get("delayed_top10"):
            elements.append(Paragraph("<b>Top Delayed Activities</b>", body_style))
            d_rows = [[
                Paragraph("<b>Activity ID</b>", small_bold),
                Paragraph("<b>Name</b>", small_bold),
                Paragraph("<b>Building</b>", small_bold),
                Paragraph("<b>Planned Finish</b>", small_bold),
                Paragraph("<b>Elements</b>", small_bold),
            ]]
            for a in prog["delayed_top10"]:
                d_rows.append([
                    Paragraph(escape(a["activity_id"]), small_style),
                    Paragraph(escape(a["name"][:38]), small_style),
                    Paragraph(escape(a["building"]), small_style),
                    Paragraph(escape(a["planned_finish"]), small_style),
                    Paragraph(str(a["linked_count"]), small_style),
                ])
            td = Table(d_rows, colWidths=[80, 200, 90, 80, 50])
            td.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), tbl_header_bg),
                ("GRID", (0, 0), (-1, -1), 0.5, tbl_grid_color),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, tbl_alt_bg]),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]))
            elements.append(td)
            elements.append(Spacer(1, 4))

        # S-Curve Chart
        if prog.get("s_curve_points"):
            elements.append(Paragraph("<b>Progress S-Curve (Planned vs Actual)</b>", body_style))
            elements.append(Spacer(1, 2))
            elements.append(_draw_s_curve(prog["s_curve_points"], width=523, height=80))

    elements.append(Spacer(1, 6))

    # --- Section 2: Revisions & Baseline (V2 revision_report.py) ---
    elements.append(Paragraph("2. Design Revisions &amp; Baseline Changes", section_style))
    rev = data["revisions"]
    if rev["status"] != "ok":
        elements.append(Paragraph("Revision baseline: not set up yet", missing_style))
    else:
        for line in rev.get("headline", []):
            elements.append(Paragraph(f"&bull; {escape(line)}", body_style))
        if rev.get("sold_affected_count", 0) > 0:
            elements.append(Paragraph(
                f"<b>[!] Attention:</b> {rev['sold_affected_count']} sold/reserved units affected by revision changes.",
                ParagraphStyle("Alert", parent=body_style, textColor=colors.HexColor("#b91c1c"), fontName="Helvetica-Bold"),
            ))

    elements.append(Spacer(1, 6))

    # --- Section 3: Data Quality (R1 fix_pack.py) ---
    elements.append(Paragraph("3. BIM Data Quality &amp; Fix-Pack Status", section_style))
    q = data["quality"]
    if q["status"] != "ok":
        elements.append(Paragraph("Data quality: not set up yet", missing_style))
    else:
        elements.append(Paragraph(
            f"<b>Open Issues:</b> {q['total_open']} &nbsp;|&nbsp; "
            f"<b>Fixed Since Snapshot:</b> {q['fixed_since_last']} &nbsp;|&nbsp; "
            f"<b>New Since Snapshot:</b> {q['new_since_last']}",
            body_style,
        ))
        elements.append(Spacer(1, 3))
        by_cat = q.get("by_category", {})
        if by_cat:
            q_rows = [[Paragraph("<b>Category</b>", small_bold), Paragraph("<b>Open Issues</b>", small_bold)]]
            for cat, cnt in sorted(by_cat.items(), key=lambda x: -x[1]):
                q_rows.append([Paragraph(escape(cat), small_style), Paragraph(str(cnt), small_style)])
            tq = Table(q_rows, colWidths=[200, 80])
            tq.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), tbl_header_bg),
                ("GRID", (0, 0), (-1, -1), 0.5, tbl_grid_color),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, tbl_alt_bg]),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]))
            elements.append(tq)

    elements.append(Spacer(1, 6))

    # --- Section 4: Sales Register (Counts by status per building. NEVER prices.) ---
    elements.append(Paragraph("4. Sales Register &amp; Inventory Status", section_style))
    sales = data["sales"]
    if sales["status"] != "ok":
        elements.append(Paragraph("Units register: not set up yet", missing_style))
    else:
        elements.append(Paragraph(f"<b>Total Masterplan Units:</b> {sales['total_units']}", body_style))
        elements.append(Spacer(1, 3))
        s_rows = [[
            Paragraph("<b>Building</b>", small_bold),
            Paragraph("<b>Available</b>", small_bold),
            Paragraph("<b>Reserved</b>", small_bold),
            Paragraph("<b>Sold</b>", small_bold),
            Paragraph("<b>Blocked</b>", small_bold),
            Paragraph("<b>No Status</b>", small_bold),
            Paragraph("<b>Total Units</b>", small_bold),
        ]]
        for row in sales.get("by_building", []):
            s_rows.append([
                Paragraph(escape(row["building"]), small_style),
                Paragraph(str(row["available"]), small_style),
                Paragraph(str(row["reserved"]), small_style),
                Paragraph(str(row["sold"]), small_style),
                Paragraph(str(row["blocked"]), small_style),
                Paragraph(str(row["no_status"]), small_style),
                Paragraph(str(row["total"]), small_style),
            ])
        ts = Table(s_rows, colWidths=[140, 60, 60, 60, 60, 60, 60])
        ts.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), tbl_header_bg),
            ("GRID", (0, 0), (-1, -1), 0.5, tbl_grid_color),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, tbl_alt_bg]),
            ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        elements.append(ts)

    # --- Section 5: Cost & Cash Flow (C3 cost.py) - STRICTLY EDITOR / ADMIN ONLY ---
    cost = data.get("cost")
    if cost is not None:
        elements.append(Spacer(1, 6))
        elements.append(Paragraph("5. Commercial Cost &amp; Cash Flow", section_style))
        if cost["status"] != "ok":
            elements.append(Paragraph("Cost: not set up yet", missing_style))
        else:
            curr = cost.get("currency", "AED")
            tot = cost.get("total_cost", 0.0)
            cf = cost.get("cash_flow") or {}
            earned = cf.get("earned_to_date")
            planned = cf.get("planned_to_data_date")

            cf_str = ""
            if earned is not None and planned is not None:
                cf_str = f" &nbsp;|&nbsp; <b>Earned Value:</b> {curr} {earned:,.2f} &nbsp;|&nbsp; <b>Planned:</b> {curr} {planned:,.2f}"

            elements.append(Paragraph(
                f"<b>Total Budget / Cost:</b> {curr} {tot:,.2f}{cf_str}",
                body_style,
            ))
            elements.append(Spacer(1, 3))

            if cost.get("by_building"):
                c_rows = [[
                    Paragraph("<b>Building / Model</b>", small_bold),
                    Paragraph(f"<b>Cost ({curr})</b>", small_bold),
                ]]
                for b in cost["by_building"][:15]:
                    c_rows.append([
                        Paragraph(escape(b["building"]), small_style),
                        Paragraph(f"{b['cost']:,.2f}", small_style),
                    ])
                tc = Table(c_rows, colWidths=[260, 140])
                tc.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), tbl_header_bg),
                    ("GRID", (0, 0), (-1, -1), 0.5, tbl_grid_color),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, tbl_alt_bg]),
                    ("TOPPADDING", (0, 0), (-1, -1), 2),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ]))
                elements.append(tc)

    doc.build(elements)
    return buf.getvalue()


# -----------------------------------------------------------------------------
# 3. Excel Export (openpyxl)
# -----------------------------------------------------------------------------

def export_excel(data: Dict[str, Any]) -> bytes:
    """Generates the Weekly Management Report Excel workbook (one sheet per section)."""
    wb = Workbook()
    # Remove default sheet
    wb.remove(wb.active)

    head_fill = PatternFill("solid", fgColor="1E293B")
    head_font = Font(color="FFFFFF", bold=True, size=10)
    title_font = Font(bold=True, size=13, color="0F172A")
    subtitle_font = Font(color="475569", size=9)
    bold_font = Font(bold=True, size=10)
    italic_font = Font(italic=True, color="94A3B8", size=9)
    border_side = Side(border_style="thin", color="E2E8F0")
    thin_border = Border(left=border_side, right=border_side, top=border_side, bottom=border_side)

    def _style_header(ws, row_idx: int, num_cols: int):
        for col_idx in range(1, num_cols + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.fill = head_fill
            cell.font = head_font
            cell.border = thin_border
            cell.alignment = Alignment(horizontal="center", vertical="center")

    def _style_data(ws, start_row: int, end_row: int, num_cols: int):
        for r in range(start_row, end_row + 1):
            for c in range(1, num_cols + 1):
                cell = ws.cell(row=r, column=c)
                cell.border = thin_border

    # Sheet 1: Summary
    ws_sum = wb.create_sheet("Summary")
    ws_sum.append([f"Weekly Management Report — {data['project_name']}"])
    ws_sum["A1"].font = title_font
    dd_str = data["progress"].get("data_date", "not set up yet") if data["progress"]["status"] == "ok" else "not set up yet"
    ws_sum.append([f"Report Date: {data['report_date']} | Programme Data Date: {dd_str}"])
    ws_sum["A2"].font = subtitle_font
    ws_sum.append([])
    ws_sum.append(["Latest Active Models"])
    ws_sum.cell(row=4, column=1).font = bold_font
    ws_sum.append(["Model ID", "Filename", "Version"])
    _style_header(ws_sum, 5, 3)
    r_idx = 6
    for m in data["models"]:
        ws_sum.append([m["id"], m["filename"], m["version"]])
        r_idx += 1
    _style_data(ws_sum, 6, max(6, r_idx - 1), 3)

    # Sheet 2: Progress (C2)
    ws_prog = wb.create_sheet("Progress")
    ws_prog.append(["Construction Progress (4D)"])
    ws_prog["A1"].font = title_font
    prog = data["progress"]
    if prog["status"] != "ok":
        ws_prog.append(["Progress (4D Programme): not set up yet"])
        ws_prog["A2"].font = italic_font
    else:
        ws_prog.append([f"Data Date: {prog['data_date']} | Planned: {prog['overall_planned_pct']:.1f}% | Actual: {prog['overall_actual_pct']:.1f}% | Delayed: {prog['delayed_count']}"])
        ws_prog["A2"].font = subtitle_font
        ws_prog.append([])
        ws_prog.append(["Building Breakdown"])
        ws_prog.cell(row=4, column=1).font = bold_font
        ws_prog.append(["Building", "Activities", "Elements", "Planned %", "Actual %", "Delayed Activities"])
        _style_header(ws_prog, 5, 6)
        r = 6
        for b in prog.get("buildings", []):
            ws_prog.append([b["building"], b["activities"], b["elements"], b["planned_pct"], b["actual_pct"], b["delayed"]])
            r += 1
        _style_data(ws_prog, 6, max(6, r - 1), 6)

        ws_prog.append([])
        ws_prog.append(["Top Delayed Activities"])
        ws_prog.cell(row=r + 1, column=1).font = bold_font
        ws_prog.append(["Activity ID", "Name", "Building", "Planned Finish", "Linked Elements"])
        _style_header(ws_prog, r + 2, 5)
        dr = r + 3
        for a in prog.get("delayed_top10", []):
            ws_prog.append([a["activity_id"], a["name"], a["building"], a["planned_finish"], a["linked_count"]])
            dr += 1
        _style_data(ws_prog, r + 3, max(r + 3, dr - 1), 5)

        # S-Curve points
        pts = prog.get("s_curve_points", [])
        if pts:
            ws_prog.append([])
            ws_prog.append(["S-Curve Points"])
            ws_prog.cell(row=dr + 1, column=1).font = bold_font
            ws_prog.append(["Date", "Planned %", "Actual %"])
            _style_header(ws_prog, dr + 2, 3)
            sr = dr + 3
            for pt in pts:
                ws_prog.append([pt["date"], pt["planned_pct"], pt["actual_pct"]])
                sr += 1
            _style_data(ws_prog, dr + 3, max(dr + 3, sr - 1), 3)

    # Sheet 3: Revisions (V2)
    ws_rev = wb.create_sheet("Revisions")
    ws_rev.append(["Design Revisions & Baseline Changes"])
    ws_rev["A1"].font = title_font
    rev = data["revisions"]
    if rev["status"] != "ok":
        ws_rev.append(["Revision baseline: not set up yet"])
        ws_rev["A2"].font = italic_font
    else:
        ws_rev.append([])
        ws_rev.append(["Baseline Headline Changes"])
        ws_rev.cell(row=3, column=1).font = bold_font
        for h in rev.get("headline", []):
            ws_rev.append([h])
        if rev.get("sold_affected_count", 0) > 0:
            ws_rev.append([])
            ws_rev.append([f"ATTENTION: {rev['sold_affected_count']} sold/reserved units affected by revisions."])
            ws_rev.cell(row=ws_rev.max_row, column=1).font = Font(color="B91C1C", bold=True)

    # Sheet 4: Data Quality (R1)
    ws_q = wb.create_sheet("Data Quality")
    ws_q.append(["BIM Data Quality & Fix-Pack Status"])
    ws_q["A1"].font = title_font
    q = data["quality"]
    if q["status"] != "ok":
        ws_q.append(["Data quality: not set up yet"])
        ws_q["A2"].font = italic_font
    else:
        ws_q.append([f"Open Issues: {q['total_open']} | Fixed Since Last Snapshot: {q['fixed_since_last']} | New Since Last Snapshot: {q['new_since_last']}"])
        ws_q["A2"].font = subtitle_font
        ws_q.append([])
        ws_q.append(["Open Issues by Category"])
        ws_q.cell(row=4, column=1).font = bold_font
        ws_q.append(["Category", "Open Count"])
        _style_header(ws_q, 5, 2)
        r = 6
        for cat, cnt in sorted(q.get("by_category", {}).items(), key=lambda x: -x[1]):
            ws_q.append([cat, cnt])
            r += 1
        _style_data(ws_q, 6, max(6, r - 1), 2)

    # Sheet 5: Sales (Units register: counts by status per building. NEVER prices.)
    ws_sales = wb.create_sheet("Sales")
    ws_sales.append(["Sales Register & Inventory Status"])
    ws_sales["A1"].font = title_font
    sales = data["sales"]
    if sales["status"] != "ok":
        ws_sales.append(["Units register: not set up yet"])
        ws_sales["A2"].font = italic_font
    else:
        ws_sales.append([f"Total Masterplan Units: {sales['total_units']}"])
        ws_sales["A2"].font = subtitle_font
        ws_sales.append([])
        ws_sales.append(["Unit Counts by Status per Building"])
        ws_sales.cell(row=4, column=1).font = bold_font
        ws_sales.append(["Building", "Available", "Reserved", "Sold", "Blocked", "No Status", "Total Units"])
        _style_header(ws_sales, 5, 7)
        r = 6
        for row in sales.get("by_building", []):
            ws_sales.append([
                row["building"],
                row["available"],
                row["reserved"],
                row["sold"],
                row["blocked"],
                row["no_status"],
                row["total"],
            ])
            r += 1
        _style_data(ws_sales, 6, max(6, r - 1), 7)

    # Sheet 6: Cost (C3 cost.py) - STRICTLY EDITOR / ADMIN ONLY
    cost = data.get("cost")
    if cost is not None:
        ws_cost = wb.create_sheet("Cost")
        ws_cost.append(["Commercial Cost & Cash Flow"])
        ws_cost["A1"].font = title_font
        if cost["status"] != "ok":
            ws_cost.append(["Cost: not set up yet"])
            ws_cost["A2"].font = italic_font
        else:
            curr = cost.get("currency", "AED")
            ws_cost.append([f"Currency: {curr} | Total Budget: {cost.get('total_cost', 0.0):,.2f}"])
            ws_cost["A2"].font = subtitle_font
            ws_cost.append([])
            ws_cost.append(["Cost by Building"])
            ws_cost.cell(row=4, column=1).font = bold_font
            ws_cost.append(["Building", f"Cost ({curr})"])
            _style_header(ws_cost, 5, 2)
            r = 6
            for b in cost.get("by_building", []):
                ws_cost.append([b["building"], b["cost"]])
                r += 1
            _style_data(ws_cost, 6, max(6, r - 1), 2)

            cf = cost.get("cash_flow") or {}
            months = cf.get("months", [])
            if months:
                ws_cost.append([])
                ws_cost.append(["Monthly Cash Flow"])
                ws_cost.cell(row=r + 1, column=1).font = bold_font
                ws_cost.append(["Month", "Planned", "Planned Cumulative", "Earned", "Earned Cumulative"])
                _style_header(ws_cost, r + 2, 5)
                mr = r + 3
                for m in months:
                    ws_cost.append([m.get("month"), m.get("planned"), m.get("planned_cum"), m.get("earned"), m.get("earned_cum")])
                    mr += 1
                _style_data(ws_cost, r + 3, max(r + 3, mr - 1), 5)

    # Auto-adjust column widths on all sheets
    for ws in wb.worksheets:
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val_str = str(cell.value or "")
                if len(val_str) > max_len:
                    max_len = len(val_str)
            ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 65)

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
