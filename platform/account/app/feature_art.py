"""Animated isometric drawings of what each app does, for the public front page, the sign-in page and the home page.

Plain SVG animated by CSS (the site's security policy allows no scripts). Every drawing loops on the same
9-second cycle: it builds, holds, then clears, so it is alive whenever someone scrolls to it.
Motion is switched off under prefers-reduced-motion and the finished drawing is shown instead.
"""
from __future__ import annotations

from html import escape

_C, _S = 0.866, 0.5
INK, SAFFRON, TEAL = "#15232c", "#e3a21a", "#3c6a78"
LIGHT = ("#eef3f3", "#c9d6d7", "#dbe5e5")
ACCENT = ("#f7e7c1", "#e3a21a", "#efc566")
STEEL = ("#b9cad0", "#3c6a78", "#7fa0aa")
GLASS = ("#d6e3e6", "#8fb0b9", "#b3cad0")
RED = "#c8442c"


def iso(x: float, y: float, z: float = 0.0, ox: float = 0, oy: float = 0, k: float = 1.0) -> str:
    return f"{ox + (x - y) * _C * k:.1f},{oy + (x + y) * _S * k - z * k:.1f}"


def poly(pts, ox, oy, k, z=0.0) -> str:
    return " ".join(iso(a, b, z, ox, oy, k) for a, b in pts)


def box(x, y, w, d, h, ox, oy, k, pal=LIGHT, stroke=INK, cls="lp lrise", delay=0.0, z=0.0, extra="") -> str:
    """One extruded box (right face, left face, top) wrapped in a group carrying the CSS class and delay."""
    top, left, right = pal
    P = lambda a, b, c: iso(a, b, c + z, ox, oy, k)
    x1, y1 = x + w, y + d
    fr = f"{P(x1,y,0)} {P(x1,y1,0)} {P(x1,y1,h)} {P(x1,y,h)}"
    fl = f"{P(x,y1,0)} {P(x1,y1,0)} {P(x1,y1,h)} {P(x,y1,h)}"
    tp = f"{P(x,y,h)} {P(x1,y,h)} {P(x1,y1,h)} {P(x,y1,h)}"
    return (f'<g class="{cls}" style="--d:{delay:.2f}s"{extra}><polygon points="{fr}" fill="{right}" stroke="{stroke}" stroke-width="1"/>'
            f'<polygon points="{fl}" fill="{left}" stroke="{stroke}" stroke-width="1"/>'
            f'<polygon points="{tp}" fill="{top}" stroke="{stroke}" stroke-width="1"/></g>')


def _svg(label: str, inner: str, vb: str = "0 0 320 200") -> str:
    return f'<svg class="fx" viewBox="{vb}" role="img" aria-label="{escape(label)}">{inner}</svg>'


def _tree(x, y, d, r=7) -> str:
    return (f'<g class="lp lpop" style="--d:{d:.2f}s"><line x1="{x}" y1="{y}" x2="{x}" y2="{y - 6}" stroke="{INK}" stroke-width="1.2"/>'
            f'<circle cx="{x}" cy="{y - 6 - r}" r="{r}" fill="#cfe0d6" stroke="#4f7d63" stroke-width="1.2"/></g>')


def _label(x, y, text, d, size=11, weight=600, fill=INK) -> str:
    return (f'<text class="lp lfade" style="--d:{d:.2f}s" x="{x}" y="{y}" font-family="Segoe UI,sans-serif" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}">{escape(text)}</text>')


# ---------------- REA Spacio: concept ----------------

def plot_from_gis() -> str:
    ox, oy, k = 160, 18, 1.65
    parcels = [((-6, -6), (26, -8), (28, 22), (-4, 24)), ((60, -10), (92, -12), (94, 20), (62, 22)),
               ((-2, 60), (24, 58), (26, 92), (0, 94)), ((64, 62), (94, 60), (96, 92), (66, 94))]
    faint = "".join(f'<polygon points="{poly(p, ox, oy, k)}" fill="#e7eeee" stroke="#b9c7c8" stroke-width="1"/>' for p in parcels)
    road = f'<polygon points="{poly(((-12, 40), (104, 34), (104, 46), (-12, 52)), ox, oy, k)}" fill="#e2e8e6"/>'
    plot = poly(((30, 0), (58, -2), (62, 30), (34, 34)), ox, oy, k)
    cx, cy = (float(v) for v in iso(46, 16, 0, ox, oy, k).split(","))
    pin = (f'<g class="lp ldrop" style="--d:1.6s"><path d="M{cx:.0f} {cy - 2:.0f} c-9 -12 -9 -26 0 -26 c9 0 9 14 0 26z" fill="{SAFFRON}" stroke="{INK}" stroke-width="1.2"/>'
           f'<circle cx="{cx:.0f}" cy="{cy - 18:.0f}" r="3.4" fill="#fff"/></g>')
    north = f'<g class="lp lfade" style="--d:.4s"><path d="M290 40 L296 24 L302 40 L296 36 Z" fill="{INK}"/><text x="296" y="52" text-anchor="middle" font-family="Segoe UI,sans-serif" font-size="10" fill="{INK}">N</text></g>'
    return _svg("A parcel map; the chosen plot outline draws itself and a pin drops on it",
                road + faint + f'<polygon class="lp ldraw" style="--d:.5s" points="{plot}" fill="rgba(227,162,26,.12)" stroke="{SAFFRON}" stroke-width="2.4" stroke-linejoin="round"/>'
                + pin + north + _label(18, 186, "Parcel boundary, area and frontage", 2.2, 10.5, 500, TEAL))


def massing_kpis() -> str:
    ox, oy, k = 190, 54, 1.7
    plot = poly(((0, 0), (64, -2), (68, 48), (4, 52)), ox, oy, k)
    setback = poly(((5, 4), (59, 3), (63, 43), (9, 47)), ox, oy, k)
    blocks = (box(8, 6, 48, 12, 8, ox, oy, k, delay=0.9) + box(10, 26, 20, 16, 12, ox, oy, k, delay=1.15)
              + box(36, 24, 22, 16, 9, ox, oy, k, delay=1.3) + box(40, 6, 14, 12, 40, ox, oy, k, ACCENT, delay=1.6))
    bars = ""
    for i, (name, w) in enumerate((("GFA", 62), ("Coverage", 44), ("FAR", 54), ("Homes", 70))):
        y = 44 + i * 34
        bars += (_label(16, y, name, 1.0 + i * .15, 10.5, 600)
                 + f'<rect x="16" y="{y + 6}" width="80" height="7" rx="3.5" fill="#e2e8e6"/>'
                 + f'<rect class="lp lgrow" style="--d:{1.2 + i * .15:.2f}s" x="16" y="{y + 6}" width="{w}" height="7" rx="3.5" fill="{TEAL if i % 2 else SAFFRON}"/>')
    return _svg("Massing rises inside the setback while area, coverage, FAR and home counts update",
                f'<polygon class="lp ldraw" style="--d:.2s" points="{plot}" fill="rgba(227,162,26,.07)" stroke="{SAFFRON}" stroke-width="2" stroke-linejoin="round"/>'
                f'<polygon class="lp lfade" style="--d:.6s" points="{setback}" fill="none" stroke="{SAFFRON}" stroke-width="1" stroke-dasharray="5 5"/>'
                + blocks + bars)


def floor_plans() -> str:
    ox, oy, k = 168, 34, 2.35
    plate = poly(((0, 0), (64, 0), (64, 40), (0, 40)), ox, oy, k)
    cells = []
    units = [(0, 0, 16, 16), (16, 0, 16, 16), (32, 0, 14, 16), (46, 0, 18, 16),
             (0, 24, 18, 16), (18, 24, 14, 16), (40, 24, 12, 16), (52, 24, 12, 16)]
    for i, (x, y, w, d) in enumerate(units):
        pal = ("#e8f0ef", "#c9d6d7", "#dbe5e5") if i % 2 else ("#f4f7f6", "#c9d6d7", "#dbe5e5")
        cells.append(box(x + .6, y + .6, w - 1.2, d - 1.2, 2.2, ox, oy, k, pal, cls="lp lfade", delay=0.8 + i * 0.16))
    core = box(32, 24, 8, 16, 2.6, ox, oy, k, ACCENT, cls="lp lfade", delay=0.6)
    corridor = f'<polygon class="lp lfade" style="--d:.5s" points="{poly(((0, 16.6), (64, 16.6), (64, 23.4), (0, 23.4)), ox, oy, k)}" fill="#fff" stroke="{TEAL}" stroke-width="1" stroke-dasharray="3 3"/>'
    return _svg("A floor plate is split into homes of set sizes around a stair core and corridor",
                f'<polygon points="{plate}" fill="#f7f9f8" stroke="{INK}" stroke-width="1.6"/>' + corridor + core + "".join(cells)
                + _label(18, 186, "Studio · 1 bed · 2 bed · 3 bed, fitted to the plate", 2.4, 10.5, 500, TEAL))


def daylight_landscape() -> str:
    ox, oy, k = 150, 70, 1.8
    shadows = ""
    for i, (dx, dy) in enumerate(((34, 0), (24, 24), (0, 34))):
        pts = ((40, 14), (40 + dx, 14 + dy), (40 + dx, 34 + dy), (20 + dx, 34 + dy), (20, 34), (20, 14))
        shadows += f'<polygon class="lshade" style="--d:{i * 3}s" points="{poly(pts, ox, oy, k)}" fill="rgba(21,35,44,.16)"/>'
    b = box(20, 14, 20, 20, 34, ox, oy, k, LIGHT, cls="lp lfade", delay=0.1)
    trees = "".join(_tree(*(round(float(v)) for v in iso(a, c, 0, ox, oy, k).split(",")), d=1.0 + i * .2)
                    for i, (a, c) in enumerate(((58, 10), (62, 22), (6, 50), (14, 58), (66, 40))))
    pave = f'<path class="lp ldraw" style="--d:.8s" d="M{iso(-6, 40, 0, ox, oy, k).replace(",", " ")} Q{iso(20, 46, 0, ox, oy, k).replace(",", " ")} {iso(30, 72, 0, ox, oy, k).replace(",", " ")}" fill="none" stroke="#c9b48a" stroke-width="6" stroke-linecap="round"/>'
    return _svg("The sun moves across the sky, the building shadow swings and native trees and a path appear",
                f'<path d="M30 150 Q160 -30 300 140" fill="none" stroke="{SAFFRON}" stroke-opacity=".4" stroke-dasharray="3 6"/>'
                f'<g class="lsun"><circle cx="268" cy="52" r="11" fill="{SAFFRON}"/></g>'
                + shadows + pave + b + trees)


def rules_routes() -> str:
    ox, oy, k = 168, 52, 1.8
    site = poly(((0, 0), (70, 0), (70, 52), (0, 52)), ox, oy, k)
    b = box(14, 8, 34, 22, 18, ox, oy, k, LIGHT, cls="lp lfade", delay=0.1)
    route = "M" + " L".join(iso(a, c, 0, ox, oy, k).replace(",", " ") for a, c in ((70, 46), (40, 46), (40, 36), (30, 36), (30, 30)))
    gate = iso(70, 46, 0, ox, oy, k).split(",")
    checks = ""
    for i, (txt, col) in enumerate((("Setbacks", TEAL), ("Height", TEAL), ("Fire exits", TEAL), ("Step-free route", SAFFRON))):
        y = 40 + i * 30
        checks += (f'<g class="lp lpop" style="--d:{1.2 + i * .3:.2f}s"><circle cx="24" cy="{y}" r="8" fill="{col}"/>'
                   f'<path d="M20 {y} l3 3 l5 -6" fill="none" stroke="#fff" stroke-width="2"/></g>' + _label(38, y + 4, txt, 1.2 + i * .3, 10.5, 600))
    return _svg("Rule checks tick off one by one and a step-free route draws from the gate to the entrance",
                f'<polygon points="{site}" fill="#f4f7f6" stroke="#b9c7c8" stroke-width="1"/>' + b
                + f'<path class="lp ldraw" style="--d:.8s" d="{route}" fill="none" stroke="{SAFFRON}" stroke-width="3" stroke-dasharray="1000" stroke-linejoin="round"/>'
                + f'<circle cx="{gate[0]}" cy="{gate[1]}" r="4" fill="{INK}"/>' + checks
                + _label(170, 190, "DBC · IBC rule sets", 2.4, 10, 500, TEAL))


def cost_exports() -> str:
    ox, oy, k = 84, 96, 1.6
    b = box(0, 0, 22, 18, 30, ox, oy, k, LIGHT, cls="lp lfade", delay=0.1) + box(4, 4, 10, 8, 46, ox, oy, k, ACCENT, cls="lp lrise", delay=0.3)
    sheets = ""
    for i, (name, col) in enumerate((("IFC", TEAL), ("DXF", INK), ("XLSX", "#2f7a4f"), ("PDF", RED))):
        tx, rot = 70 + i * 40, -8 + i * 6
        sheets += (f'<g class="lp lfan" style="--d:{0.9 + i * .22:.2f}s;--tx:{tx}px;--rot:{rot}deg">'
                   f'<rect x="120" y="54" width="44" height="58" rx="3" fill="#fff" stroke="{INK}" stroke-width="1.2"/>'
                   f'<rect x="120" y="54" width="44" height="14" rx="3" fill="{col}"/>'
                   f'<text x="142" y="65" text-anchor="middle" font-family="Segoe UI,sans-serif" font-size="9.5" font-weight="700" fill="#fff">{name}</text>'
                   f'<path d="M127 78 h30 M127 86 h24 M127 94 h28 M127 102 h18" stroke="#b9c7c8" stroke-width="2"/></g>')
    return _svg("The concept is exported as IFC, DXF, Excel and PDF sheets that fan out from the model",
                b + sheets + _label(18, 186, "Cost plan, data sheet and BIM-ready files", 2.4, 10.5, 500, TEAL))


# ---------------- Masterplan Twin: delivery ----------------

def bim_3d() -> str:
    ox, oy, k = 168, 112, 1.75
    floors = "".join(box(16, 8, 30, 24, 4.4, ox, oy, k, STEEL if i % 3 else GLASS, cls="lp lfade", delay=0.1 + i * .05, z=i * 5.2) for i in range(10))
    hi = box(16, 8, 30, 24, 4.4, ox, oy, k, ACCENT, cls="lblink", z=5 * 5.2)
    plane = poly(((6, -2), (56, -2), (56, 42), (6, 42)), ox, oy, k, z=10)
    card = (f'<g class="lp lpop" style="--d:1.6s"><rect x="14" y="30" width="96" height="58" rx="5" fill="#fff" stroke="{INK}" stroke-width="1.2"/>'
            f'<text x="24" y="48" font-family="Segoe UI,sans-serif" font-size="10" font-weight="700" fill="{INK}">IfcSlab · L06</text>'
            f'<path d="M24 58 h70 M24 67 h56 M24 76 h64" stroke="#b9c7c8" stroke-width="2.2"/></g>')
    return _svg("An IFC building opens in 3D, one floor is selected with its properties, and a section plane moves through it",
                floors + hi + f'<polygon class="lsweep" points="{plane}" fill="rgba(227,162,26,.16)" stroke="{SAFFRON}" stroke-width="1.4"/>' + card)


def schedules_boq() -> str:
    rows = ""
    for i in range(6):
        y = 46 + i * 20
        rows += (f'<rect x="20" y="{y}" width="150" height="16" fill="{"#f4f7f6" if i % 2 else "#fff"}"/>'
                 f'<rect class="lp lgrow" style="--d:{0.4 + i * .14:.2f}s" x="26" y="{y + 5}" width="{40 + (i * 23) % 50}" height="6" rx="3" fill="#9fb4bc"/>'
                 f'<rect class="lp lgrow" style="--d:{0.5 + i * .14:.2f}s" x="128" y="{y + 5}" width="{18 + (i * 11) % 20}" height="6" rx="3" fill="{INK}"/>')
    head = f'<rect x="20" y="28" width="150" height="18" fill="{INK}"/><text x="28" y="41" font-family="Segoe UI,sans-serif" font-size="10" font-weight="700" fill="#fff">Element · Type · Qty</text>'
    bars = "".join(f'<rect class="lp lrise" style="--d:{1.0 + i * .12:.2f}s" x="{196 + i * 18}" y="{150 - h}" width="12" height="{h}" fill="{SAFFRON if i == 3 else TEAL}"/>'
                   for i, h in enumerate((40, 64, 52, 96, 72, 58)))
    return _svg("A schedule fills row by row while a quantities chart builds beside it",
                f'<rect x="20" y="28" width="150" height="138" fill="#fff" stroke="{INK}" stroke-width="1.2"/>' + head + rows
                + f'<line x1="190" y1="150" x2="306" y2="150" stroke="{INK}" stroke-width="1.2"/>' + bars
                + _label(190, 172, "BOQ · materials · boards", 2.0, 10, 500, TEAL))


def build_4d5d() -> str:
    ox, oy, k = 104, 122, 1.7
    floors = "".join(box(0, 0, 26, 22, 4.6, ox, oy, k, STEEL if i % 2 else LIGHT, cls="lp lfloor", delay=0.3 + i * .32, z=i * 5.4) for i in range(8))
    timeline = (f'<rect x="20" y="176" width="280" height="6" rx="3" fill="#e2e8e6"/>'
                f'<rect class="lp lgrow" style="--d:.3s;--t:9s" x="20" y="176" width="280" height="6" rx="3" fill="{SAFFRON}"/>')
    curve = (f'<path d="M190 150 C230 150 236 70 300 52" fill="none" stroke="#e2e8e6" stroke-width="2"/>'
             f'<path class="lp ldraw" style="--d:.6s" d="M190 150 C230 150 236 70 300 52" fill="none" stroke="{TEAL}" stroke-width="2.6" stroke-dasharray="1000"/>')
    return _svg("The building rises floor by floor against a timeline while the cash-flow curve draws",
                floors + timeline + curve + _label(196, 40, "Cost and cash flow", 0.6, 10.5, 600)
                + _label(196, 172, "Planned vs actual", 0.4, 10, 500, TEAL))


def walk_tours() -> str:
    ox, oy, k = 160, 84, 1.7
    bs = box(10, 6, 16, 14, 34, ox, oy, k, LIGHT, cls="lp lfade", delay=0.1) + box(30, 10, 18, 18, 22, ox, oy, k, GLASS, cls="lp lfade", delay=0.2) \
        + box(12, 26, 14, 16, 16, ox, oy, k, LIGHT, cls="lp lfade", delay=0.3)
    path = "M40 120 C40 60 280 40 290 110 C298 170 60 190 40 120 Z"
    cam = (f'<g class="lcam" style="offset-path:path(\'{path}\')"><circle r="7" fill="{SAFFRON}" stroke="{INK}" stroke-width="1.2"/>'
           f'<path d="M7 0 L18 -6 L18 6 Z" fill="rgba(227,162,26,.45)"/></g>')
    return _svg("A camera flies a guided path around the buildings for a walk-through review",
                f'<path class="lp ldraw" style="--d:.2s" d="{path}" fill="none" stroke="{TEAL}" stroke-width="1.6" stroke-dasharray="1000"/>' + bs + cam
                + _label(18, 30, "Walk, fly and guided tours", 0.6, 10.5, 600))


def issues_clashes() -> str:
    ox, oy, k = 150, 70, 2.0
    beam = box(0, 20, 60, 8, 8, ox, oy, k, LIGHT, cls="lp lfade", delay=0.1, z=26)
    duct = box(26, -6, 8, 60, 6, ox, oy, k, STEEL, cls="lp lfade", delay=0.3, z=27)
    cx, cy = (float(v) for v in iso(30, 24, 30, ox, oy, k).split(","))
    pulse = (f'<circle class="lpulse" cx="{cx:.0f}" cy="{cy:.0f}" r="10" fill="none" stroke="{RED}" stroke-width="2"/>'
             f'<circle cx="{cx:.0f}" cy="{cy:.0f}" r="4" fill="{RED}"/>')
    card = (f'<g class="lp lpop" style="--d:1.4s"><rect x="196" y="120" width="108" height="56" rx="5" fill="#fff" stroke="{INK}" stroke-width="1.2"/>'
            f'<circle cx="210" cy="136" r="5" fill="{RED}"/><text x="221" y="140" font-family="Segoe UI,sans-serif" font-size="10" font-weight="700" fill="{INK}">Clash · open</text>'
            f'<path d="M206 152 h84 M206 162 h60" stroke="#b9c7c8" stroke-width="2.2"/></g>')
    return _svg("A duct runs through a beam; the clash pulses and becomes an issue with an owner",
                beam + duct + pulse + f'<line class="lp lfade" style="--d:1.3s" x1="{cx:.0f}" y1="{cy:.0f}" x2="200" y2="124" stroke="{INK}" stroke-dasharray="3 3"/>' + card)


def handover() -> str:
    ox, oy, k = 120, 120, 1.8
    b = box(0, 0, 30, 24, 30, ox, oy, k, LIGHT, cls="lp lfade", delay=0.1)
    tags = ""
    for i, (a, c, z) in enumerate(((30, 6, 26), (30, 18, 10), (8, 24, 20), (22, 24, 4))):
        x, y = (float(v) for v in iso(a, c, z, ox, oy, k).split(","))
        tags += (f'<g class="lp lpop" style="--d:{0.6 + i * .25:.2f}s"><circle cx="{x:.0f}" cy="{y:.0f}" r="4.5" fill="{SAFFRON}" stroke="{INK}"/>'
                 f'<rect x="{x + 8:.0f}" y="{y - 8:.0f}" width="30" height="14" rx="3" fill="#fff" stroke="{INK}" stroke-width="1"/>'
                 f'<path d="M{x + 12:.0f} {y - 1:.0f} h20" stroke="#9fb4bc" stroke-width="2"/></g>')
    book = "".join(f'<g class="lp lfade" style="--d:{1.6 + i * .2:.2f}s"><rect x="{222 + i * 8}" y="{70 - i * 8}" width="66" height="84" rx="3" fill="#fff" stroke="{INK}" stroke-width="1.2"/>'
                   f'<rect x="{222 + i * 8}" y="{70 - i * 8}" width="66" height="12" rx="3" fill="{"#2f7a4f" if i == 2 else TEAL}"/></g>' for i in range(3))
    return _svg("Assets in the model are tagged and collected into a COBie handover workbook",
                b + tags + book + _label(238, 120, "COBie", 2.3, 11, 700) + _label(18, 30, "Asset tags, handover pack, GIS", 0.4, 10.5, 600))


SPACIO = [
    ("Plot from GIS or a drawing", "Bring in a parcel from GIS, CAD or a sketch, with its area, frontage and north.", plot_from_gis,
     ["GIS parcels", "DXF import", "Grid"]),
    ("Massing with live numbers", "Push and pull blocks and towers; GFA, coverage, FAR and home counts update as you work.", massing_kpis,
     ["Towers", "Push-pull faces", "Benchmarks"]),
    ("Floor plans with your home sizes", "Fit studios to 3-beds of fixed sizes around stair cores, with no dead-end corridors.", floor_plans,
     ["Stair cores", "Unit mix", "Rooms"]),
    ("Daylight, sun and landscape", "Check sun and shadow, then lay out native planting, paving and open space.", daylight_landscape,
     ["Sun path", "UAE planting", "Pavements"]),
    ("Rules and accessible routes", "Check the design against DBC and IBC rule sets and trace step-free routes.", rules_routes,
     ["DBC · IBC", "What-if ledger", "Parking"]),
    ("Cost plan and exports", "Get an NRM1 cost plan and data sheet, then export BIM-ready IFC, DXF, Excel and renders.", cost_exports,
     ["NRM1 cost", "IFC · DXF · Excel", "Renders"]),
]

TWIN = [
    ("Open the BIM model in 3D", "Load IFC or link Autodesk Construction Cloud; select any element to see its properties.", bim_3d,
     ["IFC viewer", "ACC link", "Sections"]),
    ("Schedules, BOQ and boards", "Revit-style schedules, bills of quantities, material take-offs and chart boards.", schedules_boq,
     ["Schedules", "BOQ", "Rule checks"]),
    ("4D progress and 5D cost", "Play construction floor by floor and track cost and cash flow against plan.", build_4d5d,
     ["4D", "Cash flow", "Revision report"]),
    ("Walk, fly and guided tours", "Walk the site at eye level, fly to a unit, or record a tour for a client review.", walk_tours,
     ["Walk mode", "Cinematic flight", "Guests"]),
    ("Issues and clashes", "Find clashes, raise issues with owners and settle them in the decision room.", issues_clashes,
     ["Clashes", "Issues", "Decision room"]),
    ("Handover, COBie and GIS", "Tag assets, build the handover pack and COBie workbook, and export to ArcGIS.", handover,
     ["Handover pack", "COBie", "GIS export"]),
]


def cards(items, link: str | None = None) -> str:
    """A grid of feature cards; each card links into the app when a link is given."""
    out = []
    for title, text, art, tags in items:
        tag = "a" if link else "div"
        href = f' href="{escape(link)}"' if link else ""
        out.append(f'<{tag} class="feat"{href}><div class="feat-art">{art()}</div><h3>{escape(title)}</h3><p>{escape(text)}</p>'
                   f'<div class="tags">{"".join(f"<span>{escape(t)}</span>" for t in tags)}</div></{tag}>')
    return f'<div class="feats">{"".join(out)}</div>'


CSS = """
/* ---------- feature drawings: one 9 s loop (build, hold, clear); CSS and SVG only ---------- */
.feats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px}
.feat{display:flex;flex-direction:column;background:var(--sheet);border:1.5px solid var(--line);border-radius:10px;overflow:hidden;text-decoration:none;color:inherit}
a.feat:hover{border-color:var(--ink)}
.feat-art{background:#f7f9f8;border-bottom:1px solid var(--line);
background-image:linear-gradient(var(--line) 1px,transparent 1px),linear-gradient(90deg,var(--line) 1px,transparent 1px);background-size:24px 24px;background-position:-1px -1px}
.feat-art svg{display:block;width:100%;height:auto}
.feat h3{font:600 19px/1.2 var(--display);letter-spacing:-.01em;margin:16px 20px 6px}
.feat p{color:var(--muted);font-size:15px;margin:0 20px 12px}
.feat .tags{margin:auto 20px 18px}
.fx .lp{--t:9s;animation-duration:var(--t);animation-delay:var(--d,0s);animation-iteration-count:infinite;animation-fill-mode:both;animation-timing-function:cubic-bezier(.3,.7,.2,1)}
.fx .lrise,.fx .lfloor{transform-box:fill-box;transform-origin:50% 100%}
.fx .lrise{animation-name:lrise}.fx .lfloor{animation-name:lfloor}
.fx .lfade{animation-name:lfade}
.fx .lpop{transform-box:fill-box;transform-origin:50% 100%;animation-name:lpop}
.fx .ldrop{transform-box:fill-box;transform-origin:50% 100%;animation-name:ldrop}
.fx .lgrow{transform-box:fill-box;transform-origin:0 50%;animation-name:lgrow}
.fx .ldraw{stroke-dasharray:1000;animation-name:ldraw}
.fx .lfan{transform-box:view-box;animation-name:lfan}
.fx .lsun{transform-box:view-box;transform-origin:52% 100%;animation:lsun 9s linear infinite}
.fx .lshade{opacity:0;animation:lshade 9s linear infinite;animation-delay:var(--d,0s)}
.fx .lsweep{transform-box:view-box;animation:lsweep 6s ease-in-out infinite alternate}
.fx .lblink{animation:lblink 2.4s ease-in-out infinite}
.fx .lpulse{transform-box:fill-box;transform-origin:50% 50%;animation:lpulse 1.8s ease-out infinite}
.fx .lcam{offset-rotate:auto;animation:lcam 9s linear infinite}
@keyframes lrise{0%,3%{transform:scaleY(0);opacity:0}16%,86%{transform:scaleY(1);opacity:1}96%,100%{transform:scaleY(0);opacity:0}}
@keyframes lfloor{0%,3%{transform:translateY(-16px);opacity:0}10%,86%{transform:none;opacity:1}96%,100%{opacity:0}}
@keyframes lfade{0%,3%{opacity:0}14%,86%{opacity:1}96%,100%{opacity:0}}
@keyframes lpop{0%,3%{transform:scale(0);opacity:0}12%,86%{transform:scale(1);opacity:1}96%,100%{transform:scale(0);opacity:0}}
@keyframes ldrop{0%,3%{transform:translateY(-40px);opacity:0}12%{transform:translateY(3px);opacity:1}15%,86%{transform:none;opacity:1}96%,100%{opacity:0}}
@keyframes lgrow{0%,3%{transform:scaleX(0)}22%,86%{transform:scaleX(1)}96%,100%{transform:scaleX(0)}}
@keyframes ldraw{0%,2%{stroke-dashoffset:1000}24%,86%{stroke-dashoffset:0}98%,100%{stroke-dashoffset:1000}}
@keyframes lfan{0%,3%{transform:translateX(0) rotate(0);opacity:0}16%,86%{transform:translateX(calc(var(--tx) - 120px)) rotate(var(--rot));opacity:1}96%,100%{opacity:0}}
@keyframes lsun{from{transform:rotate(-62deg)}to{transform:rotate(30deg)}}
@keyframes lshade{0%{opacity:0}4%,30%{opacity:1}36%,100%{opacity:0}}
@keyframes lsweep{from{transform:translateY(0)}to{transform:translateY(-70px)}}
@keyframes lblink{0%,100%{opacity:.25}50%{opacity:1}}
@keyframes lpulse{from{transform:scale(.5);opacity:1}to{transform:scale(2.2);opacity:0}}
@keyframes lcam{from{offset-distance:0%}to{offset-distance:100%}}
@media (max-width:980px){.feats{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media (max-width:620px){.feats{grid-template-columns:1fr}}
@media (prefers-reduced-motion:reduce){.fx .lp,.fx .lsun,.fx .lsweep,.fx .lblink,.fx .lpulse,.fx .lcam{animation:none!important;opacity:1;transform:none;stroke-dashoffset:0}
.fx .lfan{transform:translateX(calc(var(--tx) - 120px)) rotate(var(--rot))}.fx .lcam{offset-distance:20%}.fx .lshade:nth-of-type(1){opacity:1}}
"""
