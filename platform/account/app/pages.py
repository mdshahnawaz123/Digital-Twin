"""The account service's pages: public landing, sign-in, home after sign-in, messages.

Plain HTML and CSS, no scripts, no outside fonts or images (the site's CSP allows none). Forms post to this site only.
Look: a drafting-table palette (plan paper, slate ink, survey teal) with one saffron plot boundary as the signature line.
"""
from __future__ import annotations

from html import escape

STYLE = """
:root{--paper:#f2f4f3;--sheet:#ffffff;--ink:#15232c;--muted:#52616a;--line:#d6dedc;--survey:#3c6a78;--survey-soft:#dfe9ea;--plot:#e3a21a;--plot-ink:#8a5d00;--danger:#a4262c;
--display:"Avenir Next","Segoe UI Variable Display","Segoe UI","Helvetica Neue",system-ui,sans-serif;--text:"Segoe UI Variable Text","Segoe UI",-apple-system,"Helvetica Neue",system-ui,sans-serif}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:400 17px/1.55 var(--text)}
a{color:inherit}a:focus-visible,button:focus-visible{outline:3px solid var(--plot);outline-offset:3px;border-radius:6px}
.wrap{width:min(1160px,100% - 32px);margin:0 auto}
header.top{display:flex;align-items:center;justify-content:space-between;padding:22px 0}
.mark{display:flex;align-items:center;gap:10px;text-decoration:none;font:600 20px/1 var(--display);letter-spacing:-.01em}
.mark svg{display:block}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:10px;min-height:46px;padding:0 20px;border-radius:8px;border:1.5px solid var(--ink);background:transparent;color:var(--ink);
text-decoration:none;font:600 15px/1 var(--text);cursor:pointer}
.btn:hover{background:var(--ink);color:var(--paper)}
.btn.solid{background:var(--ink);color:var(--paper)}.btn.solid:hover{background:var(--survey);border-color:var(--survey)}
.btn.quiet{border-color:var(--line);background:var(--sheet)}.btn.quiet:hover{border-color:var(--ink);background:var(--sheet);color:var(--ink)}
.btn.block{display:flex;width:100%}.btn.danger{color:var(--danger);border-color:var(--line);background:var(--sheet)}.btn.danger:hover{border-color:var(--danger);background:var(--sheet);color:var(--danger)}
form{margin:0}
/* landing */
.hero{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.05fr);gap:56px;align-items:center;padding:40px 0 72px}
h1.big{font:600 clamp(40px,6vw,70px)/1.02 var(--display);letter-spacing:-.035em;margin:0 0 22px;max-width:12ch}
.lede{font-size:19px;color:var(--muted);max-width:34em;margin:0 0 30px}
.actions{display:flex;flex-wrap:wrap;gap:12px;align-items:center}
.note{font-size:14px;color:var(--muted);margin-top:16px}
.plan{width:100%;height:auto;display:block;background:var(--sheet);border:1px solid var(--line);border-radius:4px}
.plan .boundary{stroke-dasharray:1400;stroke-dashoffset:1400;animation:draw 1.6s .2s cubic-bezier(.6,.1,.2,1) forwards}
.plan .build{opacity:0;animation:rise .7s 1.5s ease-out forwards}
@keyframes draw{to{stroke-dashoffset:0}}@keyframes rise{to{opacity:1}}
@media (prefers-reduced-motion:reduce){.plan .boundary{animation:none;stroke-dashoffset:0}.plan .build{animation:none;opacity:1}}
.film{padding:0 0 72px}.film video{display:block;width:100%;height:auto;aspect-ratio:16/9;background:var(--ink);border:1px solid var(--line);border-radius:6px}
.film h2{font:600 clamp(26px,3vw,36px)/1.12 var(--display);letter-spacing:-.02em;margin:0 0 8px}.film p{color:var(--muted);margin:0 0 22px}
.apps{display:grid;grid-template-columns:1fr 1fr;border-top:1.5px solid var(--ink)}
.app{padding:40px 40px 48px 0}.app+.app{padding:40px 0 48px 40px;border-left:1px solid var(--line)}
.app h2{font:600 30px/1.1 var(--display);letter-spacing:-.02em;margin:14px 0 10px}
.app p{color:var(--muted);margin:0 0 18px;max-width:32em}
.app ul{list-style:none;padding:0;margin:0}.app li{padding:9px 0 9px 26px;border-top:1px solid var(--line);position:relative;font-size:16px}
.app li::before{content:"";position:absolute;left:2px;top:17px;width:10px;height:10px;border:1.5px solid var(--survey);transform:rotate(45deg)}
.steps{background:var(--ink);color:var(--paper);padding:72px 0;margin-top:24px}
.steps h2{font:600 clamp(28px,3.4vw,40px)/1.1 var(--display);letter-spacing:-.025em;margin:0 0 36px;max-width:20ch}
.steps ol{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(3,1fr);gap:40px;counter-reset:s}
.steps li{counter-increment:s;border-top:1px solid rgba(242,244,243,.25);padding-top:18px}
.steps li::before{content:counter(s);display:block;font:600 44px/1 var(--display);color:var(--plot);margin-bottom:14px}
.steps b{display:block;font-size:18px;margin-bottom:6px}.steps span{color:#b8c4c9;font-size:16px}
.local{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:56px;padding:72px 0;align-items:start}
.local h2{font:600 clamp(26px,3vw,36px)/1.12 var(--display);letter-spacing:-.02em;margin:0}
.local p{color:var(--muted);margin:0 0 14px}
footer.foot{border-top:1px solid var(--line);padding:26px 0 40px;font-size:14px;color:var(--muted);display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap}
/* sign-in and messages */
.shell{min-height:100vh;display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr)}
.shell .side{background:var(--ink);color:var(--paper);padding:48px;display:flex;flex-direction:column;justify-content:space-between}
.shell .side .mark{color:var(--paper)}.shell .side p{color:#b8c4c9;max-width:26em;margin:0}
.shell .side .plan{background:transparent;border:0;max-width:440px}
.shell main{display:flex;align-items:center;justify-content:center;padding:48px 24px}
.panel{width:min(400px,100%)}
.panel h1{font:600 32px/1.1 var(--display);letter-spacing:-.025em;margin:0 0 10px}
.panel p{color:var(--muted);margin:0 0 24px;font-size:16px}
.provider{display:flex;align-items:center;gap:14px;width:100%;min-height:52px;padding:0 18px;margin:0 0 10px;border:1.5px solid var(--line);border-radius:8px;background:var(--sheet);
text-decoration:none;font-weight:600;font-size:16px}
.provider:hover{border-color:var(--ink)}.provider i{font-style:normal;width:24px;text-align:center;font-weight:700;color:var(--survey)}
.fine{font-size:13px;color:var(--muted);margin-top:20px}
.solo{min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px}
.solo .panel{background:var(--sheet);border:1px solid var(--line);border-radius:8px;padding:36px}
/* home after sign-in */
.welcome{padding:28px 0 32px}.welcome h1{font:600 clamp(32px,4.4vw,48px)/1.05 var(--display);letter-spacing:-.03em;margin:0 0 8px}
.welcome p{color:var(--muted);margin:0}
.launch{display:grid;grid-template-columns:1fr 1fr;gap:20px}
a.door{display:grid;grid-template-rows:auto 1fr auto;gap:10px;min-height:250px;padding:28px;background:var(--sheet);border:1.5px solid var(--line);border-radius:6px;text-decoration:none}
a.door:hover{border-color:var(--ink)}a.door:hover .go{background:var(--ink);color:var(--paper)}
a.door h2{font:600 28px/1.1 var(--display);letter-spacing:-.02em;margin:6px 0 0}a.door p{color:var(--muted);margin:0;font-size:16px}
.go{justify-self:start;display:inline-flex;align-items:center;min-height:42px;padding:0 16px;border:1.5px solid var(--ink);border-radius:8px;font-weight:600;font-size:15px}
.acct{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);gap:40px;margin:44px 0 24px;padding-top:28px;border-top:1.5px solid var(--ink)}
.acct h2{font:600 22px/1.2 var(--display);margin:0 0 4px}.acct .who{color:var(--muted);margin:0 0 18px}
.facts{margin:0;border-top:1px solid var(--line)}.facts div{display:flex;justify-content:space-between;gap:16px;padding:12px 0;border-bottom:1px solid var(--line)}
.facts dt{color:var(--muted)}.facts dd{margin:0;font-weight:600;text-align:right}
.stack{display:grid;gap:10px;align-content:start}
@media (max-width:860px){.hero,.local,.acct{grid-template-columns:1fr;gap:32px}.apps,.launch{grid-template-columns:1fr}
.app,.app+.app{padding:32px 0;border-left:0}.app+.app{border-top:1px solid var(--line)}
.steps ol{grid-template-columns:1fr;gap:28px}.shell{grid-template-columns:1fr}.shell .side{padding:28px 24px;gap:20px}.shell .side .plan{display:none}}
"""

ICONS = {"google": "G", "microsoft": "⊞", "facebook": "f", "github": "⌥"}

APP_TEXT = {"REA Spacio": "Test a plot: massing, floor plans, landscape and the numbers, then export to IFC, DXF and Excel.",
            "Masterplan Twin": "Review the built model: 3D BIM, schedules, quantities, cost, 4D progress and handover."}

MARK = """<svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true"><path d="M3 22 L9 4 L25 8 L22 24 Z" fill="none" stroke="#e3a21a" stroke-width="2.4" stroke-linejoin="round"/>
<rect x="10" y="10" width="7" height="9" fill="currentColor"/></svg>"""


def site_plan(dark: bool = False) -> str:
    """An invented site plan: roads, a plot boundary that draws itself once, then the blocks. Decoration only."""
    ink = "#f2f4f3" if dark else "#15232c"
    fill = "rgba(242,244,243,.08)" if dark else "#eef3f3"
    road = "rgba(242,244,243,.07)" if dark else "#e7ecea"
    tree = "#6f9aa6" if dark else "#3c6a78"
    trees = "".join(f'<circle cx="{x}" cy="{y}" r="{r}" fill="none" stroke="{tree}" stroke-width="1.2"/>'
                    for x, y, r in ((150, 330, 9), (172, 344, 7), (196, 333, 8), (318, 352, 9), (342, 340, 7), (402, 300, 8), (410, 324, 6), (128, 190, 7)))
    return f"""<svg class="plan" viewBox="0 0 560 440" role="img" aria-label="Drawing of a plot boundary with building blocks, roads and trees">
<rect x="0" y="388" width="560" height="52" fill="{road}"/><rect x="500" y="0" width="60" height="440" fill="{road}"/>
<line x1="0" y1="414" x2="500" y2="414" stroke="{ink}" stroke-opacity=".25" stroke-dasharray="10 10"/>
<line x1="530" y1="0" x2="530" y2="388" stroke="{ink}" stroke-opacity=".25" stroke-dasharray="10 10"/>
<path class="boundary" d="M70 368 L96 70 L330 40 L470 120 L462 368 Z" fill="none" stroke="#e3a21a" stroke-width="3" stroke-dasharray="1400" stroke-linejoin="round"/>
<g class="build" stroke="{ink}" stroke-width="1.6" fill="{fill}">
<path d="M126 104 L300 82 L306 132 L180 148 L188 214 L134 220 Z"/>
<rect x="330" y="128" width="92" height="64"/><rect x="330" y="214" width="92" height="64"/>
<path d="M210 182 L300 172 L304 262 L214 270 Z"/><rect x="120" y="244" width="70" height="56"/>
<rect x="236" y="296" width="60" height="44" fill="none" stroke-dasharray="4 4"/>
{trees}
<line x1="70" y1="384" x2="462" y2="384" stroke-width="1"/><line x1="70" y1="378" x2="70" y2="390" stroke-width="1"/><line x1="462" y1="378" x2="462" y2="390" stroke-width="1"/>
<text x="266" y="379" text-anchor="middle" font-family="Segoe UI, sans-serif" font-size="12" fill="{ink}" stroke="none">Plot frontage</text>
<path d="M44 34 L52 14 L60 34 L52 29 Z" fill="{ink}" stroke="none"/><text x="52" y="50" text-anchor="middle" font-family="Segoe UI, sans-serif" font-size="11" fill="{ink}" stroke="none">N</text>
</g></svg>"""


def page(title: str, body: str) -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="REA Spacio and Masterplan Twin: plot feasibility and BIM model review in the browser, with one sign-in.">
<title>{escape(title)}</title><style>{STYLE}</style></head><body>{body}</body></html>"""


def _top(product: str, right: str) -> str:
    return f'<header class="top wrap"><a class="mark" href="/">{MARK}<span>{escape(product)}</span></a>{right}</header>'


def landing(product: str, free: int) -> str:
    """Public front page for visitors who are not signed in."""
    start = f'<a class="btn solid" href="/login?next=%2F">Start with {free} free credits</a>'
    return page(f"{product}: plot feasibility and BIM review in one place", f"""
{_top(product, '<a class="btn quiet" href="/login?next=%2F">Sign in</a>')}
<main>
<section class="hero wrap">
<div><h1 class="big">From plot to built model, in one place.</h1>
<p class="lede">REA Spacio tests what a plot can hold. Masterplan Twin reviews the BIM model once it is designed. One sign-in opens both, in your browser.</p>
<div class="actions">{start}</div>
<p class="note">Sign in with Google, Microsoft, Facebook or GitHub. No password to create, no card needed to start.</p></div>
<div>{site_plan()}</div>
</section>
<section class="film wrap"><h2>Both apps in 30 seconds</h2><p>From a plot outline to massing, floor plans and exports, then BIM review, 4D progress and asset handover.</p>
<video src="/media/intro.mp4" poster="/media/intro-poster.jpg" autoplay muted loop playsinline controls preload="metadata"
aria-label="Animation: a plot is drawn, blocks rise into 3D massing, floor plans and daylight are checked, the model is exported, then reviewed in Masterplan Twin with schedules, 4D progress and an asset record."></video></section>
<section class="apps wrap" aria-label="The two apps">
<div class="app"><h2>REA Spacio</h2><p>Early-stage feasibility for a plot, from outline to exportable massing.</p>
<ul><li>Import a plot from GIS or draw it</li><li>Massing with live area, GFA and coverage</li><li>Floor plans fitted with your home sizes</li><li>Daylight, sun and landscape checks</li><li>Export to IFC, DXF, SVG and Excel</li></ul></div>
<div class="app"><h2>Masterplan Twin</h2><p>Review and coordinate the design model with your team and clients.</p>
<ul><li>Open IFC models in 3D in the browser</li><li>Schedules, quantities and BOQ exports</li><li>Cost and cash flow, 4D construction progress</li><li>Walk and fly-through reviews</li><li>Handover packs and COBie</li></ul></div>
</section>
<section class="steps"><div class="wrap"><h2>Start free, pay only when you need more</h2>
<ol><li><b>Sign in once</b><span>Use an account you already have. The same sign-in works in both apps.</span></li>
<li><b>Use {free} free credits</b><span>Credits are spent only on heavy work such as analyses, exports and model uploads. Viewing and editing are free.</span></li>
<li><b>Subscribe when they run out</b><span>One monthly plan covers both apps. Cancel any time from your account.</span></li></ol></div></section>
<section class="local wrap"><h2>Your projects stay where you choose.</h2>
<div><p>Save a project in your account to open it anywhere, or keep it only in this browser or in a folder on your computer. Projects kept locally never reach our servers.</p>
<p>Payments are handled by Paddle. We never see your card details or your password.</p></div></section>
</main>
<footer class="foot wrap"><span>{escape(product)}: REA Spacio and Masterplan Twin</span><a href="/login?next=%2F">Sign in</a></footer>""")


def choose(product: str, req_id: str, providers: list[tuple[str, str]], free: int) -> str:
    buttons = "".join(f'<a class="provider" href="/auth/login/{escape(p)}?req={escape(req_id)}"><i>{ICONS.get(p, "•")}</i>Continue with {escape(label)}</a>'
                      for p, label in providers) or "<p>No sign-in providers are set up yet.</p>"
    return page(f"Sign in to {product}", f"""<div class="shell">
<aside class="side"><a class="mark" href="/">{MARK}<span>{escape(product)}</span></a>{site_plan(dark=True)}
<p>One account for REA Spacio and Masterplan Twin.</p></aside>
<main><div class="panel"><h1>Sign in to REA Spacio and Masterplan Twin</h1>
<p>One sign-in opens both apps. We never see or store your password. New accounts get {free} free credits to use in either app.</p>
{buttons}<p class="fine">By continuing you agree to the terms and privacy policy.</p></div></main></div>""")


def account(product: str, st: dict, csrf: str, billing_ready: bool, apps: list[tuple[str, str]]) -> str:
    """Home after sign-in: both apps side by side, then plan, billing and account controls."""
    u, sub = st["user"], st["subscription"]
    plan = ("Subscription active" + (f" until {escape(sub['period_end'][:10])}" if sub["period_end"] and sub["status"] != "active" else "")) if sub["active"] \
        else f"{st['credits']} of {st['free_credits']} free credits left"
    who = escape(u["name"] or u["email"] or "Signed in")
    doors = "".join(f'<a class="door" href="{escape(url)}"><h2>{escape(name)}</h2><p>{escape(APP_TEXT.get(name, ""))}</p><span class="go">Open {escape(name)}</span></a>'
                    for name, url in apps) or "<p>No apps are set up yet.</p>"
    billing = ""
    if billing_ready:
        billing = ('<a class="btn quiet block" href="/billing/portal">Manage subscription (card, invoices, cancel)</a>' if sub["status"] != "none" else "") + \
                  ("" if sub["active"] else '<a class="btn solid block" href="/billing/subscribe">Subscribe monthly</a>')
    signout = f'<form method="post" action="/logout"><input type="hidden" name="csrf" value="{escape(csrf)}"><button class="btn quiet" type="submit">Sign out of both apps</button></form>'
    return page(f"{product} home", f"""{_top(product, signout)}
<main class="wrap"><section class="welcome"><h1>Welcome, {who}</h1><p>Choose an app. You stay signed in to both, and they share one credit balance.</p></section>
<div class="launch">{doors}</div>
<section class="acct"><div><h2>Your account</h2><p class="who">{who}{(', ' + escape(u['email'])) if u['email'] and u['name'] else ''}</p>
<dl class="facts"><div><dt>Plan</dt><dd>{plan}</dd></div><div><dt>Covers</dt><dd>REA Spacio and Masterplan Twin</dd></div></dl></div>
<div class="stack">{billing}
<form method="post" action="/account/delete"><input type="hidden" name="csrf" value="{escape(csrf)}"><button class="btn danger block" type="submit">Delete my account</button></form></div></section>
<p class="note">Cloud projects are stored in your account. Projects saved in your browser or a folder on your computer never reach our servers.</p></main>
<footer class="foot wrap"><span>{escape(product)}</span><span>Signed in as {who}</span></footer>""")


def message(title: str, text: str, link: tuple[str, str] | None = None) -> str:
    extra = f'<a class="btn solid" href="{escape(link[1])}">{escape(link[0])}</a>' if link else ""
    return page(title, f'<div class="solo"><div class="panel"><h1>{escape(title)}</h1><p>{escape(text)}</p>{extra}</div></div>')
