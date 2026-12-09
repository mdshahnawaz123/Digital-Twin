"""The account service's pages: sign-in choice, account, messages. Plain HTML; forms post to this site only."""
from __future__ import annotations

from html import escape

STYLE = """body{font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:#f4f6fa;color:#1f2733;margin:0;display:flex;min-height:100vh;align-items:center;justify-content:center}
.card{background:#fff;border-radius:14px;box-shadow:0 8px 30px rgba(20,30,60,.12);padding:32px 30px;width:min(420px,92vw)}
h1{font-size:20px;margin:0 0 6px}p{color:#5b6576;font-size:14px;line-height:1.5;margin:0 0 16px}
a.btn,button.btn{display:flex;align-items:center;justify-content:center;gap:10px;width:100%;box-sizing:border-box;border:1px solid #d5dbe5;border-radius:9px;padding:11px 14px;margin:8px 0;color:#1f2733;background:#fff;text-decoration:none;font-weight:600;font-size:15px;cursor:pointer;font-family:inherit}
a.btn:hover,button.btn:hover{background:#f0f4fb}.primary{background:#2563eb!important;color:#fff!important;border-color:#2563eb!important}
.small{font-size:12px;color:#8a93a3;margin-top:16px}.row{display:flex;justify-content:space-between;font-size:14px;padding:6px 0;border-bottom:1px solid #eef1f6}
.danger{color:#b91c1c!important}form{margin:0}
.card.wide{width:min(760px,94vw)}.brand{font-size:13px;font-weight:700;letter-spacing:.08em;color:#2563eb;text-transform:uppercase;margin-bottom:6px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;margin:18px 0 20px}
a.tile{display:block;border:1px solid #d5dbe5;border-radius:12px;padding:18px;text-decoration:none;color:#1f2733;background:#fbfcfe}
a.tile:hover{border-color:#2563eb;background:#f0f4fb}a.tile b{display:block;font-size:17px;margin-bottom:6px}a.tile span{font-size:13px;color:#5b6576;line-height:1.45}
a.tile em{display:inline-block;margin-top:12px;font-style:normal;font-weight:600;font-size:14px;color:#2563eb}
h2{font-size:15px;margin:22px 0 4px}"""

ICONS = {"google": "G", "microsoft": "⊞", "facebook": "f", "github": "⌥"}


APP_TEXT = {"REA Spacio": "Plot feasibility, massing, floor plans, landscape and exports.",
            "Masterplan Twin": "BIM models in 3D, schedules, quantities, cost, 4D and reviews."}


def page(title: str, body: str, wide: bool = False) -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><style>{STYLE}</style></head><body><div class="card{' wide' if wide else ''}">{body}</div></body></html>"""


def choose(product: str, req_id: str, providers: list[tuple[str, str]], free: int) -> str:
    buttons = "".join(f'<a class="btn" href="/auth/login/{escape(p)}?req={escape(req_id)}"><span>{ICONS.get(p, "•")}</span>Continue with {escape(label)}</a>'
                      for p, label in providers) or "<p>No sign-in providers are set up yet.</p>"
    return page(f"Sign in to {product}", f"""<div class="brand">{escape(product)}</div><h1>Sign in to REA Spacio and Masterplan Twin</h1><p>One sign-in opens both apps.
We never see or store your password. New accounts get {free} free credits to use in either app.</p>{buttons}
<div class="small">By continuing you agree to the terms and privacy policy.</div>""")


def account(product: str, st: dict, csrf: str, billing_ready: bool, apps: list[tuple[str, str]]) -> str:
    """Home after sign-in: both apps side by side, then plan, billing and account controls."""
    u, sub = st["user"], st["subscription"]
    plan = ("Subscription active" + (f" until {escape(sub['period_end'][:10])}" if sub["period_end"] and sub["status"] != "active" else "")) if sub["active"] \
        else f"{st['credits']} of {st['free_credits']} free credits left"
    who = escape(u["name"] or u["email"] or "Signed in")
    tiles = "".join(f'<a class="tile" href="{escape(url)}"><b>{escape(name)}</b><span>{escape(APP_TEXT.get(name, ""))}</span><br><em>Open {escape(name)} &rarr;</em></a>'
                    for name, url in apps) or "<p>No apps are set up yet.</p>"
    billing = ""
    if billing_ready:
        billing = ('<a class="btn" href="/billing/portal">Manage subscription (card, invoices, cancel)</a>' if sub["status"] != "none" else "") + \
                  ("" if sub["active"] else '<a class="btn primary" href="/billing/subscribe">Subscribe monthly</a>')
    return page(f"{product} home", f"""<div class="brand">{escape(product)}</div><h1>Welcome, {who}</h1>
<p>Choose an app. You stay signed in to both, and they share one credit balance.</p>
<div class="tiles">{tiles}</div>
<h2>Your account</h2><p>{who}{(' · ' + escape(u['email'])) if u['email'] else ''}</p>
<div class="row"><span>Plan</span><b>{plan}</b></div><div class="row"><span>Covers</span><span>REA Spacio and Masterplan Twin</span></div>
{billing}
<form method="post" action="/logout"><input type="hidden" name="csrf" value="{escape(csrf)}"><button class="btn" type="submit">Sign out of both apps</button></form>
<form method="post" action="/account/delete"><input type="hidden" name="csrf" value="{escape(csrf)}"><button class="btn danger" type="submit">Delete my account</button></form>
<div class="small">Cloud projects are stored in your account. Projects saved in your browser or a folder on your computer never reach our servers.</div>""", wide=True)


def message(title: str, text: str, link: tuple[str, str] | None = None) -> str:
    extra = f'<a class="btn primary" href="{escape(link[1])}">{escape(link[0])}</a>' if link else ""
    return page(title, f"<h1>{escape(title)}</h1><p>{escape(text)}</p>{extra}")
