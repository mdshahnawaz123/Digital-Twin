"""Discipline of a model, from its file name (2026-11-13).

ISO 19650 style names carry a role / discipline code as one of the dash-separated fields, e.g.
'P1001-MDL-ABC0001-AR-0000101.ifc' -> AR -> Architecture. Used to group the model list and as the built-in
"Discipline" field in Schedules, Boards and the BOQ. No stored data: derived on read, so it is always in step with
the file name. Unknown names give "Other"."""
import re
from typing import Optional

# code -> (discipline, sort order). Two-letter project codes first, then ISO 19650 / BS 1192 single-letter roles.
CODES = {
    "AR": "Architecture", "ARC": "Architecture", "ARCH": "Architecture", "A": "Architecture",
    "ID": "Interiors", "INT": "Interiors", "FF": "Interiors", "I": "Interiors",
    "FC": "Facade", "FA": "Facade", "FAC": "Facade", "CW": "Facade",
    "ST": "Structure", "STR": "Structure", "S": "Structure",
    "ME": "Mechanical", "MEC": "Mechanical", "HV": "Mechanical", "HVAC": "Mechanical", "M": "Mechanical",
    "EL": "Electrical", "ELE": "Electrical", "ELEC": "Electrical", "E": "Electrical",
    "PL": "Plumbing & drainage", "PH": "Plumbing & drainage", "PD": "Plumbing & drainage", "DR": "Plumbing & drainage",
    "P": "Plumbing & drainage",
    "FP": "Fire protection", "FS": "Fire protection", "FF&E": "Interiors", "F": "Fire protection",
    "IT": "ICT & security", "ICT": "ICT & security", "ELV": "ICT & security", "SE": "ICT & security", "SC": "ICT & security",
    "LI": "Lighting", "LT": "Lighting",
    "VT": "Vertical transport", "LF": "Vertical transport",
    "LA": "Landscape", "LS": "Landscape", "L": "Landscape",
    "CI": "Civil & infrastructure", "CV": "Civil & infrastructure", "IN": "Civil & infrastructure", "C": "Civil & infrastructure",
    "RD": "Civil & infrastructure", "UT": "Civil & infrastructure",
    "SF": "Specialist", "SP": "Specialist", "AV": "Specialist", "KT": "Specialist", "SG": "Specialist", "WF": "Specialist",
    "MEP": "MEP (combined)", "BM": "Federated", "FED": "Federated",  # not ZZ: in ISO 19650 names that is "all volumes / levels"
}
ORDER = ["Architecture", "Interiors", "Facade", "Structure", "MEP (combined)", "Mechanical", "Electrical", "Plumbing & drainage",
         "Fire protection", "ICT & security", "Lighting", "Vertical transport", "Landscape", "Civil & infrastructure",
         "Specialist", "Federated", "Other"]
_WORDS = (("struct", "Structure"), ("archit", "Architecture"), ("interior", "Interiors"), ("facade", "Facade"),
          ("façade", "Facade"), ("mechanical", "Mechanical"), ("hvac", "Mechanical"), ("electrical", "Electrical"),
          ("plumbing", "Plumbing & drainage"), ("drainage", "Plumbing & drainage"), ("fire", "Fire protection"),
          ("landscape", "Landscape"), ("civil", "Civil & infrastructure"), ("mep", "MEP (combined)"))


def discipline_code(filename: Optional[str]) -> Optional[str]:
    """The role code in a dash/underscore separated name; two-letter codes before single letters, later fields first
    (the role sits near the end in ISO 19650 names, the project code at the start)."""
    stem = re.sub(r"\.ifc$", "", filename or "", flags=re.IGNORECASE)
    parts = [p.upper() for p in re.split(r"[-_ .]+", stem) if p]
    iso_style = "-" in stem and len(parts) >= 4   # single letters only count in a structured, dash-separated name
    for want_len in ((2, 3, 4), (1,) if iso_style else ()):
        for p in reversed(parts[1:] if len(parts) > 1 else parts):
            if len(p) in want_len and p in CODES:
                return p
    return None


def discipline_of(filename: Optional[str]) -> str:
    code = discipline_code(filename)
    if code:
        return CODES[code]
    low = (filename or "").lower()
    for word, disc in _WORDS:
        if word in low:
            return disc
    return "Other"
