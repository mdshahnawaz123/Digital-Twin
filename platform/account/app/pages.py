"""The account service's pages: public landing, sign-in, home after sign-in, messages.

Plain HTML and CSS, no scripts, no outside fonts or images (the site's CSP allows none). Forms post to this site only.
Look: a drafting-table palette (plan paper, slate ink, survey teal) with one saffron plot boundary as the signature line.
"""
from __future__ import annotations

import os
import json
from html import escape

STYLE = """
:root{--paper:#f2f4f3;--sheet:#ffffff;--ink:#15232c;--muted:#52616a;--line:#d6dedc;--survey:#3c6a78;--survey-soft:#dfe9ea;--plot:#e3a21a;--plot-ink:#8a5d00;--danger:#a4262c;
--display:"Avenir Next","Segoe UI Variable Display","Segoe UI","Helvetica Neue",system-ui,sans-serif;--text:"Segoe UI Variable Text","Segoe UI",-apple-system,"Helvetica Neue",system-ui,sans-serif}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:400 17px/1.55 var(--text)}
a{color:inherit}a:focus-visible,button:focus-visible{outline:3px solid var(--plot);outline-offset:3px;border-radius:6px}
.wrap{width:min(1160px,100% - 32px);margin:0 auto}
header.top{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:22px 0;flex-wrap:wrap}
.nav-right{display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.nav-link{text-decoration:none;font:600 15px/1 var(--text);color:var(--muted);padding:8px 4px}
.nav-link:hover{color:var(--ink)}
.foot-links{display:flex;flex-wrap:wrap;gap:18px;align-items:center}
.foot-links a{text-decoration:none}.foot-links a:hover{color:var(--ink);text-decoration:underline}
/* legal, pricing, contact */
.doc{padding:24px 0 64px;max-width:820px}
.doc h1{font:600 clamp(32px,4.5vw,48px)/1.08 var(--display);letter-spacing:-.03em;margin:0 0 12px}
.doc h2{font:600 22px/1.2 var(--display);letter-spacing:-.015em;margin:32px 0 10px;padding-top:18px;border-top:1px solid var(--line)}
.doc p,.doc li{color:var(--muted);max-width:68ch}
.doc ul{padding-left:20px;margin:8px 0 16px}.doc li{margin:6px 0}
.doc strong,.doc b{color:var(--ink)}
.draft-banner{background:#fff8e6;border:1.5px solid var(--plot);color:var(--plot-ink);padding:12px 16px;border-radius:6px;margin:0 0 24px;font-size:14px;font-weight:600}
.tbc{display:inline-block;background:#fff8e6;border:1px dashed var(--plot);color:var(--plot-ink);padding:1px 7px;border-radius:4px;font-size:14px;font-weight:600}
.plan-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:20px;margin:24px 0 32px}
.plan-card{background:var(--sheet);border:1.5px solid var(--line);border-radius:8px;padding:28px;display:flex;flex-direction:column;gap:12px}
.plan-card.featured{border-color:var(--ink)}
.plan-card h2{margin:0;padding:0;border:0;font-size:24px}
.price-tag{font:600 clamp(28px,3.6vw,40px)/1.1 var(--display);color:var(--ink);letter-spacing:-.02em}
.price-sub{font-size:14px;color:var(--muted)}
.credit-grid{display:grid;grid-template-columns:1fr 1fr;gap:24px;margin:16px 0}
.credit-box{background:var(--sheet);border:1px solid var(--line);border-radius:6px;padding:20px}
.credit-box h3{margin:0 0 8px;font:600 18px/1.2 var(--display);color:var(--ink)}
.contact-card{background:var(--sheet);border:1.5px solid var(--line);border-radius:8px;padding:28px;margin:20px 0}
@media (max-width:720px){.plan-grid,.credit-grid{grid-template-columns:1fr}}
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

/* ---------- home after sign-in: drafting-table hero, isometric animations (CSS/SVG only, no scripts) ---------- */
.hhero{position:relative;overflow:hidden;background:var(--ink);color:var(--paper);border-radius:10px;margin:8px 0 28px;
background-image:linear-gradient(rgba(242,244,243,.06) 1px,transparent 1px),linear-gradient(90deg,rgba(242,244,243,.06) 1px,transparent 1px),
linear-gradient(rgba(242,244,243,.03) 1px,transparent 1px),linear-gradient(90deg,rgba(242,244,243,.03) 1px,transparent 1px);
background-size:96px 96px,96px 96px,24px 24px,24px 24px}
.hhero-in{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.15fr);gap:24px;align-items:center;padding:40px 40px 32px}
.hhero h1{font:600 clamp(34px,4.6vw,54px)/1.02 var(--display);letter-spacing:-.035em;margin:0 0 12px}
.hhero p{color:#b8c4c9;margin:0 0 22px;max-width:34em}
.meter{background:rgba(242,244,243,.08);border:1px solid rgba(242,244,243,.16);border-radius:8px;padding:16px 18px;max-width:420px}
.meter-top{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:10px}
.meter-top b{font:600 28px/1 var(--display);letter-spacing:-.02em}.meter-top span{color:#b8c4c9;font-size:14px}
.bar{height:10px;border-radius:5px;background:rgba(242,244,243,.14);overflow:hidden}
.bar i{display:block;height:100%;background:linear-gradient(90deg,var(--plot),#f2c35b);border-radius:5px;transform-origin:left;animation:grow 1.4s .3s cubic-bezier(.2,.7,.2,1) both}
.meter small{display:block;color:#93a3aa;margin-top:8px;font-size:13px}
.skyline{width:100%;height:auto;display:block}
.iso .rise{transform-box:fill-box;transform-origin:50% 100%;animation:rise 1s var(--d,0s) cubic-bezier(.2,.8,.2,1) both}
.iso .draw{stroke-dasharray:1200;stroke-dashoffset:1200;animation:draw 1.8s var(--d,0s) cubic-bezier(.6,.1,.2,1) forwards}
.iso .fade{animation:fadein .8s var(--d,0s) ease-out both}
.iso .floor{animation:floorin .45s var(--d,0s) cubic-bezier(.2,.8,.2,1) both}
.iso .sweep{animation:sweep 7s 4.6s ease-in-out infinite alternate;transform-box:view-box}
.iso .sun{animation:sunarc 14s 1s linear infinite;transform-box:view-box;transform-origin:50% 100%}
@keyframes rise{from{transform:scaleY(0);opacity:.2}to{transform:scaleY(1);opacity:1}}
@keyframes draw{to{stroke-dashoffset:0}}
@keyframes fadein{from{opacity:0}to{opacity:1}}
@keyframes floorin{from{opacity:0;transform:translateY(-14px)}to{opacity:1;transform:none}}
@keyframes sweep{from{transform:translateY(0)}to{transform:translateY(-92px)}}
@keyframes sunarc{0%{transform:rotate(-58deg)}100%{transform:rotate(58deg)}}
@keyframes grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}
.launch2{display:grid;grid-template-columns:1fr 1fr;gap:20px}
.launch2 a.door{display:grid;grid-template-rows:auto auto 1fr auto;gap:8px;padding:0 0 26px;background:var(--sheet);border:1.5px solid var(--line);border-radius:10px;text-decoration:none;overflow:hidden}
.launch2 a.door:hover{border-color:var(--ink)}.launch2 a.door:hover .go{background:var(--ink);color:var(--paper)}
.launch2 a.door .art{background:#f7f9f8;border-bottom:1px solid var(--line);
background-image:linear-gradient(var(--line) 1px,transparent 1px),linear-gradient(90deg,var(--line) 1px,transparent 1px);background-size:32px 32px;background-position:-1px -1px}
.launch2 a.door .art svg{display:block;width:100%;height:auto}
.launch2 a.door h2,.launch2 a.door p,.launch2 a.door .tags,.launch2 a.door .go{margin-left:28px;margin-right:28px}
.launch2 a.door h2{font:600 28px/1.1 var(--display);letter-spacing:-.02em;margin-top:18px;margin-bottom:0}
.launch2 a.door p{color:var(--muted);margin-top:0;margin-bottom:0;font-size:16px}
.tags{display:flex;flex-wrap:wrap;gap:6px;align-content:start}.tags span{font-size:12.5px;color:var(--survey);border:1px solid var(--survey-soft);background:#f4f8f8;border-radius:999px;padding:3px 10px}
.quick{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin:22px 0 0}
a.qa{display:flex;gap:14px;align-items:flex-start;padding:16px 18px;border:1px solid var(--line);border-radius:8px;background:var(--sheet);text-decoration:none}
a.qa:hover{border-color:var(--ink)}a.qa svg{flex:none;margin-top:2px}a.qa b{display:block;font-size:15.5px}a.qa span{color:var(--muted);font-size:14px}
@media (max-width:900px){.hhero-in{grid-template-columns:1fr;padding:28px 22px}.launch2,.quick{grid-template-columns:1fr}}
@media (prefers-reduced-motion:reduce){.iso .rise,.iso .draw,.iso .fade,.iso .floor,.bar i{animation:none;stroke-dashoffset:0;opacity:1;transform:none}.iso .sweep,.iso .sun{animation:none}}
"""

from . import feature_art as fa

STYLE += fa.CSS + """
/* public front page and sign-in: dark drafting-table hero */
.lhero{background:var(--ink);color:var(--paper);background-image:linear-gradient(rgba(242,244,243,.06) 1px,transparent 1px),linear-gradient(90deg,rgba(242,244,243,.06) 1px,transparent 1px),linear-gradient(rgba(242,244,243,.03) 1px,transparent 1px),linear-gradient(90deg,rgba(242,244,243,.03) 1px,transparent 1px);background-size:96px 96px,96px 96px,24px 24px,24px 24px}
.lhero header.top .mark,.lhero .nav-link{color:var(--paper)}.lhero .nav-link:hover{color:#fff}
.lhero .hero{padding:24px 0 64px}.lhero h1.big{color:var(--paper)}.lhero .lede{color:#b8c4c9}.lhero .note{color:#93a3aa}
.lhero .btn.solid{background:var(--plot);border-color:var(--plot);color:var(--ink)}.lhero .btn.solid:hover{background:#f2c35b;border-color:#f2c35b}
.lhero .btn.quiet{background:transparent;border-color:rgba(242,244,243,.35);color:var(--paper)}.lhero .btn.quiet:hover{border-color:var(--paper);color:var(--paper)}
.pair{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 26px}.pair span{font-size:13.5px;border:1px solid rgba(242,244,243,.22);border-radius:999px;padding:4px 12px;color:#d7dfe2}
.toolkit{padding:72px 0 24px}.toolkit>h2{font:600 clamp(28px,3.6vw,44px)/1.08 var(--display);letter-spacing:-.03em;margin:0 0 10px;max-width:22ch}
.toolkit>p{color:var(--muted);margin:0 0 36px;max-width:40em}
.stage{display:grid;grid-template-columns:minmax(0,1fr);gap:16px;margin:0 0 44px}
.stage-head{display:flex;align-items:baseline;justify-content:space-between;gap:16px;flex-wrap:wrap;border-top:1.5px solid var(--ink);padding-top:16px}
.stage-head h3{font:600 26px/1.1 var(--display);letter-spacing:-.02em;margin:0}.stage-head p{color:var(--muted);margin:0;font-size:15.5px}
.stage-head b{color:var(--plot-ink)}
.shell .side .skyline{max-width:520px;margin:12px 0}.side-list{list-style:none;padding:0;margin:0 0 18px;display:grid;gap:8px}
.side-list li{color:#d7dfe2;font-size:15px;padding-left:22px;position:relative}.side-list li::before{content:"";position:absolute;left:2px;top:8px;width:8px;height:8px;border:1.5px solid var(--plot);transform:rotate(45deg)}
.home-kit{margin:48px 0 0}
.lhero+.steps{margin-top:0;border-top:1px solid rgba(242,244,243,.12)}
.doc.wide{max-width:1040px}
@media (max-width:860px){.shell .side .skyline{display:none}}
"""

ICONS = {"google": "G", "microsoft": "⊞", "facebook": "f", "github": "⌥"}

APP_TEXT = {"REA Spacio": "Test a plot: massing, floor plans, landscape and the numbers, then export to IFC, DXF and Excel.",
            "Masterplan Twin": "Review the built model: 3D BIM, schedules, quantities, cost, 4D progress and handover."}

# Name shown next to the logo (the product name stays in page titles and text).
BRAND = os.environ.get("BRAND_NAME", "BIM Digital Design")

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
    return f'<header class="top wrap"><a class="mark" href="/">{MARK}<span>{escape(BRAND)}</span></a>{right}</header>'


def _footer(product: str, extra: str = "") -> str:
    links = (
        '<nav class="foot-links" aria-label="Site links">'
        '<a href="/pricing">Pricing</a>'
        '<a href="/terms">Terms</a>'
        '<a href="/refund-policy">Refund policy</a>'
        '<a href="/privacy">Privacy</a>'
        '<a href="/contact">Contact</a>'
        + (extra if extra else "")
        + "</nav>"
    )
    return f'<footer class="foot wrap"><span>{escape(product)}: REA Spacio and Masterplan Twin</span>{links}</footer>'


def _val(value: str | int | None, label: str) -> str:
    if value is None or str(value).strip() == "":
        return f'<span class="tbc">To be completed by the owner ({escape(label)})</span>'
    return escape(str(value).strip())


def _draft_note(reviewed: bool) -> str:
    if reviewed:
        return ""
    return '<div class="draft-banner" role="note">Draft: to be reviewed before taking payments.</div>'


def _public_header(product: str) -> str:
    return _top(product, '<div class="nav-right"><a class="nav-link" href="/pricing">Pricing</a><a class="btn quiet" href="/login?next=%2F">Sign in</a></div>')


def _mailto(email: str | None, subject: str) -> str:
    from urllib.parse import quote
    return f"mailto:{escape(email)}?subject={quote(subject)}" if email else "/contact"


def _money(price: str | None, cur: str | None) -> str:
    return f"{escape(str(price))} {escape(cur or '')}".strip() if price else ""


def landing(product: str, free: int, s=None) -> str:
    """Public front page: one clear job (test a plot, get a feasibility report and a Revit model), then the rest."""
    email = getattr(s, "contact_email", None)
    cur = getattr(s, "plan_currency", None)
    pro = _money(getattr(s, "plan_price", None), cur)
    firm = _money(getattr(s, "plan_price_firm", None), cur)
    start = f'<a class="btn solid" href="/login?next=%2F">Start free with {free} credits</a>'
    study = f'<a class="btn quiet" href="{_mailto(email, "Feasibility study request")}">Get a study done for you</a>'
    plans_line = " · ".join(x for x in (f"Free: {free} credits" if free else "", f"Pro: {pro} a month" if pro else "",
                                        f"Firm: {firm} per user a month" if firm else "") if x)
    return page(f"{product}: know what a plot can hold before anyone opens Revit", f"""
<main><div class="lhero">
{_public_header(product)}
<section class="hero wrap">
<div><h1 class="big">Know what a plot can hold before anyone opens Revit.</h1>
<p class="lede">REA Spacio tests massing options against Dubai and international rules, counts homes, parking and areas, and gives you a feasibility report and a native Revit model. In your browser, in minutes.</p>
<div class="pair"><span>Dubai and UAE fire rules</span><span>Unit mix and parking</span><span>Feasibility in AED</span><span>IFC, DXF, Excel</span><span>Live link to Revit</span></div>
<div class="actions">{start}{study}</div>
<p class="note">Sign in with an account you already have. No password to create, no card needed to start.</p></div>
<div>{_skyline()}</div>
</section></div>
<section class="steps"><div class="wrap"><h2>From plot to decision in three steps</h2>
<ol><li><b>Bring the plot</b><span>Import it from GIS, KML or CAD, or draw it on the map. Setbacks and buildable area follow straight away.</span></li>
<li><b>Compare options</b><span>Massing, floor plans, parking and landscape, with code checks and areas updating as you change the design.</span></li>
<li><b>Hand it over</b><span>A feasibility report and drawing sheets for the client, IFC, DXF and Excel for the team, and the design built in Revit with REA for Revit.</span></li></ol></div></section>
<section class="local wrap"><h2>Made for the people who decide early</h2>
<div><p><strong>Developers and landowners:</strong> see the likely yield of a plot, homes, areas and parking, before you buy or brief a consultant.</p>
<p><strong>Architects and consultants:</strong> test several options in a day and start the Revit model from the chosen one, not from a blank file.</p>
<p><strong>Brokers:</strong> show a buyer what a plot can hold, with a clear report instead of a guess.</p></div></section>
<section class="local wrap" id="study"><h2>Short on time? We'll run the study for you.</h2>
<div><p>Send the plot and what you want to build. A structural and BIM engineer runs REA Spacio on it and sends you the options, the feasibility report and the Revit model.</p>
<p>You'll get a quote and a delivery date by reply.</p>
<div class="actions"><a class="btn solid" href="{_mailto(email, "Feasibility study request")}">Ask for a quote</a></div></div></section>
<section class="film wrap"><h2>See it in 30 seconds</h2><p>A plot outline becomes massing, floor plans and exports, then the model is reviewed in Masterplan Twin.</p>
<video src="/media/intro.mp4" poster="/media/intro-poster.jpg" autoplay muted loop playsinline controls preload="metadata"
aria-label="Animation: a plot is drawn, blocks rise into 3D massing, floor plans and daylight are checked, the model is exported, then reviewed in Masterplan Twin with schedules, 4D progress and an asset record."></video></section>
<section class="toolkit wrap" id="toolkit"><h2>Then carry the same project into delivery</h2>
<p>Your account also opens Masterplan Twin: review the BIM model in 3D, run schedules, quantities and cost, track 4D progress and prepare the handover pack.</p>
<div class="stage"><div class="stage-head"><h3>Concept in REA Spacio</h3><p><b>Plot</b>: test what it can hold, before anyone draws in Revit.</p></div>
{fa.cards(fa.SPACIO)}</div>
<div class="stage"><div class="stage-head"><h3>Delivery in Masterplan Twin</h3><p><b>Model</b>: review, build, cost and hand over the BIM model.</p></div>
{fa.cards(fa.TWIN)}</div>
</section>
<section class="local wrap"><h2>Plans</h2>
<div><p>{plans_line or "Start free, subscribe when you need more."}</p>
<p>One subscription covers REA Spacio and Masterplan Twin. Cancel any time from your account.</p>
<div class="actions"><a class="btn quiet" href="/pricing">See plans and what uses a credit</a></div></div></section>
<section class="local wrap"><h2>Your projects stay where you choose.</h2>
<div><p>Save a project in your account to open it anywhere, or keep it only in this browser or in a folder on your computer. Projects kept locally never reach our servers.</p>
<p>Figures are concept-stage estimates to guide early decisions. Confirm them with the authority and your consultants before submission.</p>
<p>Payments are handled by Paddle. We never see your card details or your password.</p></div></section>
</main>
{_footer(product, '<a href="/login?next=%2F">Sign in</a>')}""")


def choose(product: str, req_id: str, providers: list[tuple[str, str]], free: int) -> str:
    buttons = "".join(f'<a class="provider" href="/auth/login/{escape(p)}?req={escape(req_id)}"><i>{ICONS.get(p, "•")}</i>Continue with {escape(label)}</a>'
                      for p, label in providers) or "<p>No sign-in providers are set up yet.</p>"
    return page(f"Sign in to {product}", f"""<div class="shell">
<aside class="side"><a class="mark" href="/">{MARK}<span>{escape(BRAND)}</span></a>{_skyline()}
<div><ul class="side-list"><li>REA Spacio: plot, massing, floor plans, daylight, cost and IFC export</li>
<li>Masterplan Twin: 3D BIM, schedules, BOQ, 4D and 5D, clashes, COBie handover</li>
<li>Work moves from one app to the other on the same project</li></ul>
<p>One account for REA Spacio and Masterplan Twin.</p></div></aside>
<main><div class="panel"><h1>Sign in to REA Spacio and Masterplan Twin</h1>
<p>One sign-in opens both apps. We never see or store your password. New accounts get {free} free credits to use in either app.</p>
{buttons}<p class="fine">By continuing you agree to the <a href="/terms">Terms</a> and <a href="/privacy">Privacy Policy</a>.</p></div></main></div>
{_footer(product)}""")



# ---------- isometric drawing helpers for the home page (plain SVG, animated by CSS) ----------
_C, _S = 0.866, 0.5


def _iso(x: float, y: float, z: float = 0.0, ox: float = 0, oy: float = 0, k: float = 1.0) -> str:
    return f"{ox + (x - y) * _C * k:.1f},{oy + (x + y) * _S * k - z * k:.1f}"


def _block(x, y, w, d, h, ox, oy, k, top, left, right, stroke, cls="rise", delay=0.0) -> str:
    """One extruded box: right face (x=x+w), left face (y=y+d), top. Animated with a CSS class and delay."""
    P = lambda a, b, c: _iso(a, b, c, ox, oy, k)
    x1, y1 = x + w, y + d
    fr = f'{P(x1,y,0)} {P(x1,y1,0)} {P(x1,y1,h)} {P(x1,y,h)}'
    fl = f'{P(x,y1,0)} {P(x1,y1,0)} {P(x1,y1,h)} {P(x,y1,h)}'
    tp = f'{P(x,y,h)} {P(x1,y,h)} {P(x1,y1,h)} {P(x,y1,h)}'
    return (f'<g class="{cls}" style="--d:{delay:.2f}s"><polygon points="{fr}" fill="{right}" stroke="{stroke}" stroke-width="1"/>'
            f'<polygon points="{fl}" fill="{left}" stroke="{stroke}" stroke-width="1"/>'
            f'<polygon points="{tp}" fill="{top}" stroke="{stroke}" stroke-width="1"/></g>')


def _skyline() -> str:
    """Dark hero: a plot drawn in saffron, then a small district rising block by block, with a sun moving along its arc."""
    ox, oy, k = 330, 120, 3.1
    plot = " ".join(_iso(a, b, 0, ox, oy, k) for a, b in ((0, 0), (78, -4), (84, 60), (6, 66)))
    blocks = [(6, 4, 14, 12, 40), (24, 2, 12, 12, 26), (42, 0, 18, 12, 58), (64, 2, 12, 14, 22),
              (8, 22, 12, 16, 18), (26, 20, 20, 14, 34), (52, 20, 12, 12, 46), (68, 22, 10, 16, 16),
              (10, 44, 16, 14, 24), (32, 42, 14, 16, 70), (54, 40, 18, 14, 30)]
    blocks.sort(key=lambda b: b[0] + b[1])
    g = "".join(_block(x, y, w, d, h, ox, oy, k, "#26404c", "#1b2f39", "#2f5463", "#6f9aa6", delay=0.9 + i * 0.12)
                for i, (x, y, w, d, h) in enumerate(blocks))
    road = " ".join(_iso(a, b, 0, ox, oy, k) for a, b in ((-8, 70), (92, 64), (92, 72), (-8, 78)))
    return f"""<svg class="skyline iso" viewBox="0 0 660 470" role="img" aria-label="A plot outline is drawn, then a district of buildings rises on it">
<g class="sun"><circle cx="560" cy="90" r="14" fill="#e3a21a"/></g>
<path d="M120 360 Q330 -40 600 300" fill="none" stroke="#e3a21a" stroke-opacity=".35" stroke-width="1.4" stroke-dasharray="4 8" class="fade" style="--d:.5s"/>
<polygon points="{road}" fill="rgba(242,244,243,.05)"/>
<polygon class="draw" points="{plot}" fill="rgba(227,162,26,.06)" stroke="#e3a21a" stroke-width="2.6" stroke-linejoin="round"/>
{g}</svg>"""


def _art_spacio() -> str:
    """REA Spacio card: plot outline draws, setback appears, massing rises with a tower."""
    ox, oy, k = 262, 78, 2.2
    plot = " ".join(_iso(a, b, 0, ox, oy, k) for a, b in ((0, 0), (64, -2), (70, 46), (4, 50)))
    setback = " ".join(_iso(a, b, 0, ox, oy, k) for a, b in ((5, 4), (60, 3), (65, 42), (9, 45)))
    g = (_block(8, 6, 50, 14, 8, ox, oy, k, "#eef3f3", "#c9d6d7", "#dbe5e5", "#15232c", delay=1.5)
         + _block(10, 26, 20, 14, 10, ox, oy, k, "#eef3f3", "#c9d6d7", "#dbe5e5", "#15232c", delay=1.75)
         + _block(36, 24, 22, 16, 8, ox, oy, k, "#eef3f3", "#c9d6d7", "#dbe5e5", "#15232c", delay=1.9)
         + _block(40, 6, 14, 12, 30, ox, oy, k, "#f7e7c1", "#e3a21a", "#efc566", "#15232c", delay=2.2))
    return f"""<svg class="iso" viewBox="0 0 500 230" role="img" aria-label="Plot outline, setback line, then massing and a tower rising">
<polygon class="draw" points="{plot}" fill="rgba(227,162,26,.07)" stroke="#e3a21a" stroke-width="2.4" stroke-linejoin="round"/>
<polygon class="fade" style="--d:1.1s" points="{setback}" fill="none" stroke="#e3a21a" stroke-width="1.2" stroke-dasharray="6 6"/>
{g}
<g class="fade" style="--d:2.8s" font-family="Segoe UI,sans-serif" font-size="12" fill="#15232c"><text x="22" y="34">GFA</text><text x="22" y="52" font-size="17" font-weight="700">live</text>
<text x="22" y="82">Coverage</text><text x="22" y="100" font-size="17" font-weight="700">checked</text></g></svg>"""


def _art_twin() -> str:
    """Masterplan Twin card: a BIM tower builds floor by floor (4D), then a section plane sweeps through it."""
    ox, oy, k = 262, 102, 2.2
    floors = []
    for i in range(9):
        z = i * 4.6
        col = ("#9fb4bc", "#3c6a78", "#7fa0aa") if i % 3 else ("#c9d4d1", "#9fb4bc", "#b5c5c2")
        floors.append(_block(22, 10, 26, 22, 3.8, ox, oy - z * k, k, col[0], col[1], col[2], "#15232c", cls="floor", delay=1.0 + i * 0.22))
    podium = _block(10, 0, 50, 44, 6, ox, oy + 6 * k, k, "#eef3f3", "#c9d6d7", "#dbe5e5", "#15232c", delay=0.6)
    plane = " ".join(_iso(a, b, 6, ox, oy + 6 * k, k) for a, b in ((4, -6), (66, -6), (66, 50), (4, 50)))
    return f"""<svg class="iso" viewBox="0 0 500 230" role="img" aria-label="A building model is built floor by floor, then a section plane moves through it">
{podium}{''.join(floors)}
<polygon class="sweep" points="{plane}" fill="rgba(227,162,26,.18)" stroke="#e3a21a" stroke-width="1.6"/>
<g class="fade" style="--d:4s" font-family="Segoe UI,sans-serif" font-size="12" fill="#15232c"><text x="22" y="34">4D progress</text>
<text x="22" y="52" font-size="17" font-weight="700">floor by floor</text><text x="22" y="82">Schedules</text><text x="22" y="100" font-size="17" font-weight="700">quantities, cost</text></g></svg>"""


_Q_ICON = {
    "plot": '<svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><path d="M3 22 L10 5 L27 9 L24 26 Z" fill="none" stroke="#e3a21a" stroke-width="2.2" stroke-linejoin="round"/><rect x="11" y="11" width="7" height="9" fill="#15232c"/></svg>',
    "model": '<svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><path d="M15 3 L27 9 L27 21 L15 27 L3 21 L3 9 Z M3 9 L15 15 L27 9 M15 15 L15 27" fill="none" stroke="#3c6a78" stroke-width="2" stroke-linejoin="round"/></svg>',
    "play": '<svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true"><circle cx="15" cy="15" r="12" fill="none" stroke="#15232c" stroke-width="2"/><path d="M12 10 L21 15 L12 20 Z" fill="#e3a21a"/></svg>',
}

_APP_TAGS = {"REA Spacio": ["Plot from GIS", "Massing + KPIs", "Floor plans", "Daylight", "Parking", "IFC · DXF · Excel"],
             "Masterplan Twin": ["IFC in 3D", "Schedules", "BOQ + cost", "4D progress", "Issues + clashes", "COBie handover"]}


def account(product: str, st: dict, csrf: str, billing_ready: bool, apps: list[tuple[str, str]],
            plans: dict | None = None) -> str:
    """plans: {"monthly": "10 USD", "yearly": "100 USD"} (labels for the subscribe buttons; yearly only when sold)."""
    """Home after sign-in: animated hero with the credit meter, both apps with their own animated drawings,
    quick starts, then plan, billing and account controls."""
    u, sub = st["user"], st["subscription"]
    plan = ("Subscription active" + (f" until {escape(sub['period_end'][:10])}" if sub["period_end"] and sub["status"] != "active" else "")) if sub["active"] \
        else f"{st['credits']} of {st['free_credits']} free credits left"
    who = escape(u["name"] or u["email"] or "Signed in")
    credits, free = int(st.get("credits") or 0), max(int(st.get("free_credits") or 1), 1)
    if sub["active"]:
        meter = '<div class="meter"><div class="meter-top"><b>Unlimited</b><span>subscription active</span></div><div class="bar"><i style="width:100%"></i></div><small>Both apps are covered by your subscription.</small></div>'
    else:
        pct = max(0, min(100, round(100 * credits / free)))
        meter = (f'<div class="meter"><div class="meter-top"><b>{credits}</b><span>of {free} free credits left</span></div>'
                 f'<div class="bar"><i style="width:{pct}%"></i></div><small>Credits are used only for heavy work such as analyses, exports and model uploads.</small></div>')
    art = {"REA Spacio": _art_spacio(), "Masterplan Twin": _art_twin()}
    url = dict(apps)
    doors = "".join(
        f'<a class="door" href="{escape(u_)}"><div class="art">{art.get(name, "")}</div><h2>{escape(name)}</h2>'
        f'<p>{escape(APP_TEXT.get(name, ""))}</p><div class="tags">{"".join(f"<span>{escape(t)}</span>" for t in _APP_TAGS.get(name, []))}</div>'
        f'<span class="go">Open {escape(name)}</span></a>'
        for name, u_ in apps) or "<p>No apps are set up yet.</p>"
    quick = []
    if "REA Spacio" in url:
        quick.append(f'<a class="qa" href="{escape(url["REA Spacio"])}">{_Q_ICON["plot"]}<div><b>Test a plot</b><span>Draw or import a plot and see what it can hold.</span></div></a>')
    if "Masterplan Twin" in url:
        quick.append(f'<a class="qa" href="{escape(url["Masterplan Twin"])}">{_Q_ICON["model"]}<div><b>Review a BIM model</b><span>Upload an IFC model and open it in 3D.</span></div></a>')
    quick.append(f'<a class="qa" href="/media/intro.mp4">{_Q_ICON["play"]}<div><b>Watch the 30-second tour</b><span>From plot to built model, both apps.</span></div></a>')
    quick.append(f'<a class="qa" href="/revit">{_Q_ICON["model"]}<div><b>Link REA Spacio to Revit</b><span>Install REA for Revit; your design follows live in Revit.</span></div></a>')
    billing = ""
    if billing_ready:
        billing = ('<a class="btn quiet block" href="/billing/portal">Manage subscription (card, invoices, cancel)</a>' if sub["status"] != "none" else "") + \
                  ("" if sub["active"] else _subscribe_buttons(plans or {}))
    signout = f'<form method="post" action="/logout"><input type="hidden" name="csrf" value="{escape(csrf)}"><button class="btn quiet" type="submit">Sign out of both apps</button></form>'
    return page(f"{product} home", f"""{_top(product, signout)}
<main class="wrap">
<section class="hhero"><div class="hhero-in"><div><h1>Welcome, {who}</h1>
<p>From plot to built model. Pick up a concept in REA Spacio or review the BIM model in Masterplan Twin: you stay signed in to both.</p>{meter}</div>
<div>{_skyline()}</div></div></section>
<div class="launch2">{doors}</div>
<div class="quick">{''.join(quick)}</div>
<section class="home-kit"><div class="stage"><div class="stage-head"><h3>What you can do in REA Spacio</h3><p>Open a card to start in the app.</p></div>
{fa.cards(fa.SPACIO, url.get("REA Spacio"))}</div>
<div class="stage"><div class="stage-head"><h3>What you can do in Masterplan Twin</h3><p>Open a card to start in the app.</p></div>
{fa.cards(fa.TWIN, url.get("Masterplan Twin"))}</div></section>
<section class="acct"><div><h2>Your account</h2><p class="who">{who}{(', ' + escape(u['email'])) if u['email'] and u['name'] else ''}</p>
<dl class="facts"><div><dt>Plan</dt><dd>{plan}</dd></div><div><dt>Covers</dt><dd>REA Spacio and Masterplan Twin</dd></div></dl></div>
<div class="stack">{billing}
<form method="post" action="/account/delete"><input type="hidden" name="csrf" value="{escape(csrf)}"><button class="btn danger block" type="submit">Delete my account</button></form></div></section>
<p class="note">Cloud projects are stored in your account. Projects saved in your browser or a folder on your computer never reach our servers.</p></main>
{_footer(product, f'<span>Signed in as {who}</span>')}""")


def _subscribe_buttons(plans: dict) -> str:
    monthly = f" ({escape(plans['monthly'])} a month)" if plans.get("monthly") else ""
    out = f'<a class="btn solid block" href="/billing/subscribe">Subscribe monthly{monthly}</a>'
    if plans.get("yearly"):
        out += f'<a class="btn quiet block" href="/billing/subscribe?plan=yearly">Subscribe yearly ({escape(plans["yearly"])} a year)</a>'
    return out


def _plan_lines(s) -> tuple[str, str]:
    """(monthly line, yearly line or "") with the currency, for the pricing and legal pages."""
    monthly = f"{escape(s.plan_price)} {escape(s.plan_currency)} per month" if (s.plan_price and s.plan_currency) else _val(None, "monthly price and currency")
    yearly = f"{escape(s.plan_price_yearly)} {escape(s.plan_currency)} per year" if (s.plan_price_yearly and s.plan_currency) else ""
    return monthly, yearly


def checkout_page(product: str, client_token: str, env: str, success_url: str, nonce: str) -> str:
    """Opens Paddle's payment form for the transaction named in ?_ptxn= (Paddle.js reads it itself)."""
    cfg = json.dumps({"token": client_token, "sandbox": env != "live", "successUrl": success_url})
    return page(f"Checkout — {product}", f"""<div class="solo"><div class="panel"><h1>Secure checkout</h1>
<p id="co-msg">Opening the payment form from Paddle, our payment provider...</p>
<a class="btn quiet" href="/">Back to your account</a></div></div>
<script nonce="{nonce}" src="https://cdn.paddle.com/paddle/v2/paddle.js"></script>
<script nonce="{nonce}">
(function () {{
  var cfg = {cfg};
  var msg = document.getElementById("co-msg");
  if (!window.Paddle) {{ msg.textContent = "The payment form could not load. Check your connection or ad blocker, then reload this page."; return; }}
  if (cfg.sandbox) Paddle.Environment.set("sandbox");
  Paddle.Initialize({{ token: cfg.token, checkout: {{ settings: {{ displayMode: "overlay", successUrl: cfg.successUrl }} }},
    eventCallback: function (e) {{ if (e && e.name === "checkout.closed") msg.textContent = "The payment form was closed. You can go back to your account and subscribe again."; }} }});
  if (!/[?&]_ptxn=/.test(location.search)) msg.textContent = "Start from Subscribe on your account page.";
}})();
</script>{_footer(product)}""")


def message(title: str, text: str, link: tuple[str, str] | None = None, product: str = "REA") -> str:
    extra = f'<a class="btn solid" href="{escape(link[1])}">{escape(link[0])}</a>' if link else ""
    return page(title, f'<div class="solo"><div class="panel"><h1>{escape(title)}</h1><p>{escape(text)}</p>{extra}</div></div>{_footer(product)}')


def pricing_page(s) -> str:
    """Public pricing page: Free, Pro (monthly or yearly) and Firm (by contact), then what uses a credit."""
    cur = s.plan_currency
    if s.plan_price and cur:
        price_html = f'<div class="price-tag">{escape(s.plan_price)} {escape(cur)}</div><div class="price-sub">per month · covers both apps · cancel any time</div>'
    else:
        price_html = f'<div class="price-tag">{_val(None, "monthly price and currency")}</div><div class="price-sub">One plan covers both apps · cancel any time</div>'
    yearly = ""
    if s.plan_price_yearly and cur:
        saving = ""
        try:
            m, y = float(s.plan_price), float(s.plan_price_yearly)
            if m > 0 and y < 12 * m:
                saving = f" · {round(12 - y / m, 1):g} months free compared with monthly"
        except (TypeError, ValueError):
            pass
        yearly = (f'<p class="price-sub"><strong>Pro yearly:</strong> {escape(s.plan_price_yearly)} {escape(cur)} per year{saving}</p>'
                  '<a class="btn quiet" href="/login?next=%2Fbilling%2Fsubscribe%3Fplan%3Dyearly">Sign in to subscribe yearly</a>')
    firm_card = ""
    if s.plan_price_firm and cur:
        firm_card = f"""
  <div class="plan-card">
    <h2>Firm</h2>
    <div class="price-tag">{escape(s.plan_price_firm)} {escape(cur)}</div><div class="price-sub">per user per month · {s.firm_min_users} users or more</div>
    <ul>
      <li>Everything in Pro for each person in your team</li>
      <li>One invoice for the firm, users added or removed as the team changes</li>
      <li>Help setting up your first projects and REA for Revit</li>
    </ul>
    <a class="btn quiet" href="{_mailto(s.contact_email, "Firm plan")}">Talk to us</a>
  </div>"""
    return page(f"Pricing — {s.product_name}", f"""
{_public_header(s.product_name)}
<main class="wrap doc wide">
<h1>Pricing</h1>
<p class="lede">Start free. One plan covers both <strong>REA Spacio</strong> (plot feasibility, massing, floor plans and the Revit link) and <strong>Masterplan Twin</strong> (3D BIM review, quantities, 4D progress and handover).</p>

<div class="plan-grid">
  <div class="plan-card">
    <h2>Free</h2>
    <div class="price-tag">{s.free_credits} free credits</div>
    <div class="price-sub">Included on every new account · no card required</div>
    <ul>
      <li>Full access to REA Spacio and Masterplan Twin in the browser</li>
      <li>Viewing, editing, saving and in-browser renders are always free</li>
      <li>1 credit only for heavy analyses, exports and IFC uploads</li>
    </ul>
    <a class="btn quiet" href="/login?next=%2F">Start with {s.free_credits} free credits</a>
  </div>
  <div class="plan-card featured">
    <h2>Pro</h2>
    {price_html}
    <ul>
      <li>Unlimited heavy actions in REA Spacio and Masterplan Twin</li>
      <li>Feasibility reports, drawing sheets, IFC, DXF and Excel exports</li>
      <li>Live link to Revit with REA for Revit</li>
      <li>Cancel any time from your account; keep access until the period ends</li>
    </ul>
    <a class="btn solid" href="/login?next=%2Fbilling%2Fsubscribe">Sign in to subscribe monthly</a>
    {yearly}
  </div>{firm_card}
</div>

<div class="contact-card"><h2 style="margin:0 0 8px;padding:0;border:0">Feasibility study, done for you</h2>
<p>Send the plot and what you want to build. A structural and BIM engineer runs the study and sends you the options, the feasibility report and the Revit model. You'll get a quote and a delivery date by reply.</p>
<a class="btn quiet" href="{_mailto(s.contact_email, "Feasibility study request")}">Ask for a quote</a></div>

<h2>What uses a credit (heavy actions only)</h2>
<p>Opening projects, navigating 3D models, editing layouts, reviewing issues, saving projects and running in-browser renders do <strong>not</strong> use credits. Only the server-side heavy actions below spend 1 credit each (or 0 credits on an active subscription):</p>

<div class="credit-grid">
  <div class="credit-box">
    <h3>Masterplan Twin</h3>
    <ul>
      <li><strong>IFC model upload</strong> (converting and indexing an IFC building model)</li>
      <li><strong>BOQ export</strong> (bill of quantities spreadsheet)</li>
      <li><strong>Materials export</strong> (material take-off spreadsheet)</li>
      <li><strong>Schedule export</strong> (door, window, room or element schedule)</li>
      <li><strong>COBie export</strong> (handover workbook)</li>
      <li><strong>Weekly management report export</strong> (PDF / Excel)</li>
      <li><strong>GIS export</strong> (IFC + GeoPackage for ArcGIS / QGIS)</li>
    </ul>
  </div>
  <div class="credit-box">
    <h3>REA Spacio</h3>
    <ul>
      <li><strong>Analysis runs</strong> (daylight, sun, wind, circulation or compliance analysis)</li>
      <li><strong>Exports</strong> (IFC, Excel, DXF, Rhino, image, concept package, drawing DXF/SVG)</li>
      <li><strong>Layout generation</strong> (generating towers, floor plans or fixed-size homes)</li>
    </ul>
  </div>
</div>

<h2>Billing, cancellation and refunds</h2>
<p>Payments, tax invoicing and subscription renewals are handled by <strong>Paddle</strong> as our merchant of record. You can cancel your subscription at any time from your account home page without contacting support. See our <a href="/refund-policy">Refund Policy</a> and <a href="/terms">Terms and Conditions</a> for details.</p>
</main>
{_footer(s.product_name)}""")


def terms_page(s) -> str:
    """Terms and Conditions page (required by Paddle domain approval and OAuth consent screens)."""
    business = _val(s.business_name, "business name")
    country = _val(s.business_country, "country of registration")
    contact = f'<a href="mailto:{escape(s.contact_email)}">{escape(s.contact_email)}</a>' if s.contact_email else _val(None, "contact email")
    monthly, yearly = _plan_lines(s)

    return page(f"Terms and Conditions — {s.product_name}", f"""
{_public_header(s.product_name)}
<main class="wrap doc">
{_draft_note(s.legal_reviewed)}
<h1>Terms and Conditions</h1>
<p>These Terms and Conditions govern your use of <strong>{escape(s.product_name)}</strong>, consisting of the web applications <strong>REA Spacio</strong> and <strong>Masterplan Twin</strong>, operated by <strong>{business}</strong> (registered in {country}).</p>

<h2>1. The service</h2>
<p>{escape(s.product_name)} provides browser-based tools for early-stage architectural plot feasibility (REA Spacio) and 3D BIM model review, quantity take-off, 4D coordination and handover (Masterplan Twin). Outputs and analyses are engineering and design aids; you remain responsible for verifying all drawings, quantities, compliance checks and decisions before construction or regulatory submission.</p>

<h2>2. Accounts and access</h2>
<ul>
  <li>You sign in using a third-party identity provider (Google, Microsoft, Facebook or GitHub). We do not create or store passwords.</li>
  <li>New accounts receive {s.free_credits} free credits (subject to anti-abuse device limits) to test heavy actions across both applications.</li>
  <li>You must keep your identity-provider account secure and must not attempt to bypass credit limits, access other users' projects or disrupt the service.</li>
</ul>

<h2>3. Subscriptions, billing and Paddle as Merchant of Record</h2>
<p>Paid subscriptions cover both REA Spacio and Masterplan Twin: a monthly plan at {monthly}{f", or a yearly plan at {yearly}" if yearly else ""}. A subscription renews at the end of each billing period (month{" or year" if yearly else ""}) unless cancelled before the renewal date via your account's Manage Subscription portal.</p>
<p>Our order process is conducted by our online reseller <strong>Paddle.com</strong>. <strong>Paddle is the Merchant of Record</strong> for all our orders. Paddle provides customer service inquiries and handles returns and taxes. By purchasing a subscription, you also agree to Paddle's Buyer Terms: <a href="https://www.paddle.com/legal/invoiced-consumer-terms">https://www.paddle.com/legal/invoiced-consumer-terms</a>.</p>

<h2>4. Refunds and cancellation</h2>
<p>You may cancel your subscription at any time from your account page. Refunds are governed by our <a href="/refund-policy">Refund Policy</a> and Paddle's Buyer Terms.</p>

<h2>5. Your projects and intellectual property</h2>
<p>You retain full ownership of all plots, IFC models, project data and exported files you upload or generate. We process your cloud-saved projects solely to provide the service to you. Projects saved locally in your browser or a local folder never leave your device.</p>

<h2>6. Availability and liability</h2>
<p>We aim to keep the service reliable but provide it "as is" without warranties of uninterrupted availability. To the maximum extent permitted by applicable law in {country}, {business} is not liable for indirect or consequential losses arising from use of the service.</p>

<h2>7. Contact</h2>
<p>Questions about these terms can be sent to {contact}.</p>
</main>
{_footer(s.product_name)}""")


def refund_page(s) -> str:
    """Refund Policy page (required by Paddle domain approval)."""
    business = _val(s.business_name, "business name")
    window = f"{s.refund_days} days" if s.refund_days else _val(None, "refund window in days")
    contact = f'<a href="mailto:{escape(s.contact_email)}">{escape(s.contact_email)}</a>' if s.contact_email else _val(None, "contact email")

    return page(f"Refund Policy — {s.product_name}", f"""
{_public_header(s.product_name)}
<main class="wrap doc">
{_draft_note(s.legal_reviewed)}
<h1>Refund Policy</h1>
<p>This Refund Policy applies to paid subscriptions for <strong>{escape(s.product_name)}</strong> (REA Spacio and Masterplan Twin), offered by <strong>{business}</strong>.</p>

<h2>1. Free credits before you pay</h2>
<p>Every new account includes {s.free_credits} free credits with no payment card required, so you can evaluate both REA Spacio and Masterplan Twin before subscribing.</p>

<h2>2. Merchant of Record (Paddle)</h2>
<p>All payments and refunds are processed by <strong>Paddle.com</strong>, which acts as the <strong>Merchant of Record</strong> for all orders. Purchases are also covered by Paddle's Buyer Terms: <a href="https://www.paddle.com/legal/invoiced-consumer-terms">https://www.paddle.com/legal/invoiced-consumer-terms</a>.</p>

<h2>3. Refund window</h2>
<p>You may request a full refund within <strong>{window}</strong> of your initial subscription purchase or renewal charge (monthly or yearly) if the service did not meet your needs or you were charged in error.</p>

<h2>4. How to cancel</h2>
<p>You can cancel your subscription (monthly or yearly) at any time from your account home page by clicking <strong>Manage subscription</strong>. Cancellation stops future renewals immediately, and your access continues until the end of the current paid billing period.</p>

<h2>5. How to request a refund</h2>
<p>To request a refund, use the support link in your Paddle payment receipt email or contact us at {contact} with your account email and Paddle transaction ID.</p>
</main>
{_footer(s.product_name)}""")


def privacy_page(s) -> str:
    """Privacy Policy page — describes strictly what platform/account/app/db.py and the apps actually store."""
    business = _val(s.business_name, "business name")
    country = _val(s.business_country, "country of registration")
    contact = f'<a href="mailto:{escape(s.contact_email)}">{escape(s.contact_email)}</a>' if s.contact_email else _val(None, "contact email")

    return page(f"Privacy Policy — {s.product_name}", f"""
{_public_header(s.product_name)}
<main class="wrap doc">
{_draft_note(s.legal_reviewed)}
<h1>Privacy Policy</h1>
<p>This Privacy Policy explains what personal data <strong>{business}</strong> (registered in {country}) collects and stores when you use <strong>{escape(s.product_name)}</strong> (REA Spacio and Masterplan Twin), and how you can delete it.</p>

<h2>1. What data we store</h2>
<p>We keep only the data required to sign you in, track your credits and subscription, and store cloud projects you choose to save:</p>
<ul>
  <li><strong>Account profile and sign-in identity:</strong> your display name, verified email address and sign-in provider identifier (Google, Microsoft, Facebook or GitHub). We never see or store your password.</li>
  <li><strong>Sessions and cookies:</strong> an HttpOnly session cookie (<code>rea_session</code>), stored on the server <strong>only as a SHA-256 hash</strong>, together with a device cookie (<code>rea_device</code>, used to enforce the free-credit limit per device), your browser user-agent string, and audit log timestamps / IP addresses for sign-in and account actions.</li>
  <li><strong>Credit ledger:</strong> records of credit grants and counted heavy actions (app name, action name, timestamp and remaining balance).</li>
  <li><strong>Billing identifiers:</strong> your Paddle customer ID, subscription ID, subscription status and current period end date. <strong>Your payment card details never reach our servers</strong> — payment processing is handled solely by Paddle.</li>
  <li><strong>Project data:</strong> if you choose to save a project in your cloud account, it is stored in an isolated space for your account only. <strong>Projects saved locally in your browser (IndexedDB) or in a folder on your computer never reach our servers.</strong></li>
</ul>

<h2>2. How we use your data</h2>
<ul>
  <li>To authenticate you across REA Spacio and Masterplan Twin with a single sign-in.</li>
  <li>To enforce free credit allowances, process subscriptions through Paddle, and prevent abuse.</li>
  <li>To operate, secure and troubleshoot the service. We do not sell your personal data or share your projects with advertisers or third-party AI providers.</li>
</ul>

<h2>3. Third-party processors</h2>
<ul>
  <li><strong>Sign-in providers</strong> (Google, Microsoft, Facebook, GitHub): used only when you choose to sign in with them.</li>
  <li><strong>Paddle.com</strong>: Merchant of Record for billing, invoicing and tax compliance.</li>
</ul>

<h2>4. How to delete your account and data</h2>
<p>You can delete your account at any time from your <a href="/">account home page</a> by clicking <strong>Delete my account</strong> (if you have an active subscription, cancel it first in <strong>Manage subscription</strong> so you are not billed again).</p>
<p>Deleting your account immediately removes your sign-in provider links, revokes all active sessions, erases your name and email address from our account database, and triggers our deletion hook (<code>/internal/delete-user</code>) on connected apps (REA Spacio and Masterplan Twin) to delete your cloud-saved projects. Projects saved only in your browser or on your computer can be removed directly from your browser or local folder.</p>

<h2>5. Contact</h2>
<p>For privacy questions or data deletion assistance, contact {contact}.</p>
</main>
{_footer(s.product_name)}""")


def revit_page(product: str, version: str | None) -> str:
    """Public page: what REA for Revit does, the download, and the three install steps."""
    ver = f" {escape(version)}" if version else ""
    download = ('<a class="btn solid" href="/downloads/rea-revit/REA-for-Revit-Setup.exe">Download REA for Revit' + ver + '</a>'
                if version else '<p class="note">The installer is being prepared. Check back soon.</p>')
    return page(f"REA for Revit — {product}", f"""
{_public_header(product)}
<main class="wrap doc">
<h1>REA for Revit</h1>
<p class="lede">Link REA Spacio to Revit. Your design is built in Revit as native levels, grids, floors, walls, rooms, windows and doors, and every change you make in REA Spacio follows in Revit within seconds. Each update is one undo step, and anything you change in Revit yourself is kept.</p>
<p>{download}</p>
<p class="note">Windows 10 or 11 · Revit 2022 to 2027 · installs for your Windows user only, no administrator rights · updates install automatically.</p>

<h2>Install in three steps</h2>
<ol>
<li><b>Download and run the installer.</b> Windows may say it protected your PC because the publisher is new; choose <b>More info › Run anyway</b>.</li>
<li><b>Tick your Revit versions and press Install.</b> If Revit is open, restart it.</li>
<li><b>In REA Spacio, choose Live link to Revit.</b> Revit asks you to allow the link and shows a code; check it matches the code in your browser and press <b>Allow</b>.</li>
</ol>

<h2>What stays private</h2>
<p>The link runs only on your own computer: REA Spacio in your browser talks to Revit on the same PC. Your design is not sent to our servers to reach Revit.</p>

<h2>Remove it</h2>
<p>Windows Settings › Apps › Installed apps › REA for Revit › Uninstall.</p>
</main>
{_footer(product)}""")


def contact_page(s) -> str:
    """Public contact page."""
    business = _val(s.business_name, "business name")
    country = _val(s.business_country, "country of registration")
    email_html = f'<a href="mailto:{escape(s.contact_email)}">{escape(s.contact_email)}</a>' if s.contact_email else _val(None, "contact email")

    return page(f"Contact — {s.product_name}", f"""
{_public_header(s.product_name)}
<main class="wrap doc">
<h1>Contact</h1>
<p class="lede">Get in touch regarding <strong>{escape(s.product_name)}</strong> (REA Spacio and Masterplan Twin), account access, privacy requests or billing support.</p>

<div class="contact-card">
  <dl class="facts">
    <div><dt>Business name</dt><dd>{business}</dd></div>
    <div><dt>Country of registration</dt><dd>{country}</dd></div>
    <div><dt>Support email</dt><dd>{email_html}</dd></div>
  </dl>
</div>

<h2>Billing and refunds</h2>
<p>Subscription payments and invoices are processed by <strong>Paddle</strong> as Merchant of Record. To update your card, download invoices or cancel your subscription, sign in and open <strong>Manage subscription</strong> from your <a href="/">account home page</a>. For refund requests, see our <a href="/refund-policy">Refund Policy</a>.</p>
</main>
{_footer(s.product_name)}""")
