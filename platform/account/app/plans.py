"""The one place that says what costs a credit and what the plans cost. The apps and the pricing page read it from here.

A row: (app, action, credits, English, Arabic). An action ending in * covers every action that begins like it. The first
row that fits wins. An action without a row costs DEFAULT_CREDITS, as before, so a forgotten row never blocks anybody;
the tests of the apps make sure that every paid button has its row.
"""
from __future__ import annotations

import logging
from decimal import Decimal, InvalidOperation

from .config import Settings

log = logging.getLogger("account.plans")
DEFAULT_CREDITS = 1

ACTIONS = (
    ("spacio", "analysis compare", 1, "Climate figures for all designs", "أرقام المناخ لجميع التصاميم"),
    ("spacio", "analysis *", 1, "Study (sun, daylight, wind, noise, heat, energy and others)", "دراسة (الشمس والإضاءة الطبيعية والرياح والضوضاء والحرارة والطاقة وغيرها)"),
    ("spacio", "generate towers", 1, "Tower proposals", "مقترحات الأبراج"),
    ("spacio", "generate floor plans", 1, "Best-fit floor plans", "أنسب المخططات"),
    ("spacio", "generate fixed-size homes", 1, "Homes of fixed sizes", "وحدات بمقاسات ثابتة"),
    ("spacio", "export feasibility_report", 1, "Client report (PDF)", "تقرير العميل (PDF)"),
    ("spacio", "export report_link", 1, "Client report link, new or updated", "رابط تقرير العميل، جديد أو محدّث"),
    ("spacio", "export client_board_html", 1, "Options page for the client", "صفحة الخيارات للعميل"),
    ("spacio", "export option_board_png", 1, "Options board (PNG)", "لوحة الخيارات (PNG)"),
    ("spacio", "export option_board_pdf", 1, "Options board (PDF)", "لوحة الخيارات (PDF)"),
    ("spacio", "export flythrough", 1, "Fly-through film", "فيلم التحليق"),
    ("spacio", "export drawings svg", 1, "Drawing sheet (SVG)", "لوحة رسم (SVG)"),
    ("spacio", "export drawings dxf", 1, "Drawing sheets (DXF)", "لوحات الرسم (DXF)"),
    ("spacio", "export drawings pdf", 1, "Drawing sheets (PDF)", "لوحات الرسم (PDF)"),
    ("spacio", "export drawings-dxf", 1, "DXF 2D plans", "مخططات DXF ثنائية الأبعاد"),
    ("spacio", "export scorecard", 1, "Views and value table (Excel)", "جدول الإطلالات والقيمة (Excel)"),
    ("spacio", "export investment_compare", 1, "Investment comparison (Excel)", "مقارنة الاستثمار (Excel)"),
    ("spacio", "export ifc", 1, "IFC model", "نموذج IFC"),
    ("spacio", "export revit", 1, "Connecting to Revit, or the file for the Revit add-in", "الاتصال ببرنامج Revit أو ملف إضافة Revit"),
    ("spacio", "export xlsx", 1, "Excel tables", "جداول Excel"),
    ("spacio", "export datasheet", 1, "Planning data sheet (CSV)", "ورقة بيانات التخطيط (CSV)"),
    ("spacio", "export costplan", 1, "Cost plan (CSV)", "خطة التكلفة (CSV)"),
    ("spacio", "export dxf", 1, "DXF 3D model", "نموذج DXF ثلاثي الأبعاد"),
    ("spacio", "export 3dm", 1, "Rhino model", "نموذج Rhino"),
    ("spacio", "export obj", 1, "OBJ model", "نموذج OBJ"),
    ("spacio", "export bim", 1, "dotBIM model", "نموذج dotBIM"),
    ("spacio", "export png", 1, "Large picture (PNG)", "صورة كبيرة (PNG)"),
    ("spacio", "export concept", 1, "Concept package for ArchiTwin Hub", "حزمة المفهوم لتطبيق ArchiTwin Hub"),
    ("twin", "ifc upload", 1, "IFC model upload", "رفع نموذج IFC"),
    ("twin", "export boq", 1, "BOQ export (bill of quantities)", "جدول الكميات"),
    ("twin", "export materials", 1, "Materials export (take-off)", "حصر المواد"),
    ("twin", "export schedule", 1, "Schedule export (doors, windows, rooms or elements)", "جدول الأبواب أو النوافذ أو الغرف أو العناصر"),
    ("twin", "export cobie", 1, "COBie export (handover workbook)", "ملف تسليم COBie"),
    ("twin", "export weekly report", 1, "Weekly management report export", "التقرير الإداري الأسبوعي"),
    ("twin", "export gis", 1, "GIS export (IFC and GeoPackage)", "حزمة نظم المعلومات الجغرافية (IFC وGeoPackage)"),
)


def _fits(pattern: str, action: str) -> bool:
    return action.startswith(pattern[:-1]) if pattern.endswith("*") else action == pattern


def credits_for(app: str, action: str) -> int:
    return next((c for a, k, c, _en, _ar in ACTIONS if a == app and _fits(k, action)), DEFAULT_CREDITS)


def offer(s: Settings) -> dict:
    """What the apps show: the plans with their prices, what every paid action costs, and where to go. No secrets."""
    plans = []
    if s.plan_price and s.plan_currency:
        plans.append({"id": "monthly", "price": s.plan_price, "currency": s.plan_currency, "per": "month"})
        if s.yearly_offered:
            plans.append({"id": "yearly", "price": s.plan_price_yearly, "currency": s.plan_currency, "per": "year"})
    return {
        "free_credits": s.free_credits,
        "plans": plans,
        "can_subscribe": bool(plans and s.paddle_api_key and s.paddle_price_id),
        "default_credits": DEFAULT_CREDITS,
        "actions": [{"app": a, "action": k, "credits": c, "en": en, "ar": ar} for a, k, c, en, ar in ACTIONS],
        "links": {"account": f"{s.base_url}/", "plans": f"{s.base_url}/pricing", "manage": f"{s.base_url}/billing/portal", "contact": f"{s.base_url}/contact"},
    }


# Paddle gives amounts in the smallest unit; these currencies have no smaller unit
_WHOLE = {"JPY", "KRW", "VND", "CLP"}


async def price_warnings(http, s: Settings) -> list[str]:
    """Does Paddle take what our pages say? Asked once at start-up, only read, and never a reason not to start."""
    out = []
    if not s.paddle_api_key:
        return out
    for name, price_id, shown in (("monthly", s.paddle_price_id, s.plan_price), ("yearly", s.paddle_price_id_yearly, s.plan_price_yearly)):
        if not price_id:
            continue
        if not shown:
            out.append(f"The {name} plan has a price in Paddle but no price on our pages.")
            continue
        try:
            r = await http.get(f"{s.paddle_api_base}/prices/{price_id}", headers={"Authorization": f"Bearer {s.paddle_api_key}"}, timeout=10)
            unit = r.json()["data"]["unit_price"]
            cur = unit["currency_code"]
            real = Decimal(unit["amount"]) / (1 if cur in _WHOLE else 100)
        except Exception as e:  # noqa: BLE001 - no answer is said, not raised
            out.append(f"The {name} price could not be compared with Paddle ({type(e).__name__}).")
            continue
        try:
            same = Decimal(str(shown)) == real and (s.plan_currency or "").upper() == cur
        except InvalidOperation:
            same = False
        if not same:
            out.append(f"PRICE DIFFERS: our pages say {shown} {s.plan_currency} for the {name} plan, Paddle takes {real:.2f} {cur}. Correct PLAN_PRICE or the price in Paddle.")
    return out
