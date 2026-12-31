"""The account service's pages: public landing, sign-in, home after sign-in, messages.

Plain HTML and CSS, no scripts, no outside fonts or images (the site's CSP allows none). Forms post to this site only.
Look: a drafting-table palette (plan paper, slate ink, survey teal) with one saffron plot boundary as the signature line.
"""
from __future__ import annotations

import os
import json
from datetime import datetime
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
.doc ul{padding-left:0;padding-inline-start:20px;margin:8px 0 16px}.doc h3{font:600 17px/1.3 var(--display);margin:20px 0 6px}.doc code{overflow-wrap:anywhere}.doc li{margin:6px 0}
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

from . import arabic, privacy
from .plans import ACTIONS, DEFAULT_CREDITS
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
.panel p.lang{margin:0 0 18px}
.home-kit{margin:48px 0 0}
.lhero+.steps{margin-top:0;border-top:1px solid rgba(242,244,243,.12)}
.doc.wide{max-width:1040px}
@media (max-width:860px){.shell .side .skyline{display:none}}
/* public front page: the app's own pictures. The plot line (saffron) marks one picture only, the hero. */
.sell{grid-template-columns:minmax(0,.82fr) minmax(0,1.18fr);gap:48px}.sell h1.big{font-size:clamp(38px,4.7vw,62px);max-width:13ch;text-wrap:balance}
.shot{margin:0}.shot img{display:block;width:100%;height:auto;background:var(--sheet);border:1px solid var(--line);border-radius:3px}
.shot figcaption,.phone figcaption{font-size:14px;color:var(--muted);margin-top:10px}
.plotline img{border:3px solid var(--plot)}.lhero .shot figcaption{color:#b8c4c9}
.proof{display:grid;grid-template-columns:minmax(0,.8fr) minmax(0,1.4fr);gap:56px;align-items:center;padding:88px 0 0}
.proof.flip{grid-template-columns:minmax(0,1.4fr) minmax(0,.8fr)}.proof.flip>div{order:2}
.proof h2,.client h2,.limits h2,.plans h2{font:600 clamp(26px,3vw,36px)/1.12 var(--display);letter-spacing:-.02em;margin:0 0 14px;text-wrap:balance}
.proof p,.limits p,.plans p{color:var(--muted);margin:0 0 14px;max-width:62ch}
.client{background:var(--survey-soft);margin-top:88px}.client>.wrap{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,.9fr);gap:56px;align-items:center;padding:0}
.client p{margin:0 0 14px;max-width:52ch}.client .actions{margin-top:24px}.client>.wrap>div{padding:64px 0}
.phone{margin:0;padding:48px 0 32px;justify-self:center;width:min(300px,78vw)}.phone img{display:block;width:100%;height:auto;border:9px solid var(--ink);border-radius:30px}.phone figcaption{text-align:center;color:var(--ink)}
.limits{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:56px;border-top:3px solid var(--plot);padding:32px 0 0}.limits h2{margin:0}.limits strong,.local strong{color:var(--ink)}
.plans{padding:88px 0 0}.plans ul{list-style:none;margin:0 0 20px;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));border-top:1.5px solid var(--ink)}
.plans li{padding:18px 24px 20px 0}.plans li+li{border-left:1px solid var(--line);padding-left:24px}.plans li b,.plans li strong,.plans li span{display:block}
.plans li strong{font:600 24px/1.2 var(--display);letter-spacing:-.02em;margin:4px 0 8px}.plans li span{color:var(--muted);font-size:16px}
.sample{padding:24px 0 72px}.sample h1{font:600 clamp(34px,4.6vw,54px)/1.05 var(--display);letter-spacing:-.03em;margin:0 0 14px}
.sheets{list-style:none;margin:48px 0 64px;padding:0;display:grid;gap:48px}.sheets li{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,3fr);gap:32px;border-top:1px solid var(--line);padding-top:20px}
.sheets h2{font:600 21px/1.2 var(--display);letter-spacing:-.01em;margin:0 0 6px}.sheets p{margin:0;color:var(--muted);font-size:16px}
.sheets img{display:block;width:100%;height:auto;border:1px solid var(--line);background:var(--sheet)}
.spent{background:#fff8e6;border:1.5px solid var(--plot);border-radius:6px;padding:12px 16px;margin:0 0 20px;color:var(--ink)}
.meter .btn{margin-top:14px;background:var(--plot);border-color:var(--plot);color:var(--ink)}
.notice{display:flex;flex-wrap:wrap;gap:16px;align-items:center;justify-content:space-between;background:var(--sheet);border:1.5px solid var(--ink);border-radius:8px;padding:18px 20px;margin:0 0 24px}.notice p{margin:4px 0 0;color:var(--muted);max-width:44em}.notice.bad{border-color:var(--danger)}.notice.bad b{color:var(--danger)}.notice ul{margin:8px 0 0;padding-inline-start:20px}
.erase-page{max-width:760px;padding-block:32px 64px}.erase-page h1{font:600 clamp(32px,5vw,46px)/1.05 var(--display);letter-spacing:-.03em;margin:0 0 14px}
.erase-box{background:var(--sheet);border:1px solid var(--line);border-radius:8px;padding:20px 24px;margin:0 0 16px}.erase-box h2{font:600 21px/1.2 var(--display);margin:0 0 8px}.erase-box ul{margin:0 0 12px;padding-inline-start:20px}.erase-box p{color:var(--muted);margin:0 0 12px}
.erase-go{margin:28px 0}.erase-go label{display:block;font-weight:600;margin:0 0 8px}.erase-go input[name=confirm]{width:min(280px,100%);min-height:46px;font:600 17px/1 var(--text);letter-spacing:.06em;padding:0 14px;border:1.5px solid var(--ink);border-radius:8px;margin:0 0 16px;background:#fff;color:var(--ink)}
@media (max-width:860px){.sell,.proof,.proof.flip,.client>.wrap,.limits,.sheets li{grid-template-columns:minmax(0,1fr);gap:24px}.proof.flip>div{order:0}
.proof,.plans{padding-top:56px}.client{margin-top:56px}.client>.wrap>div{padding:48px 0 0}.phone{padding:8px 0 40px}.sheets li{gap:14px}.lhero .hero.sell{padding:8px 0 40px}
.lhero header.top{padding:16px 0;gap:4px 16px}.local{padding:56px 0}}
@media (max-width:860px){.shell .side-list,.shell .side p{display:none}.shell main{padding:32px 24px}.shell{min-height:0}}
@media (max-width:480px){.wide-only{display:none}header.top{flex-wrap:nowrap}header.top .mark{font-size:18px;gap:8px}.nav-right{gap:10px;flex-wrap:nowrap}.nav-right .btn{padding:0 14px}}
@media (max-width:620px){.plans li,.plans li+li{border-left:0;border-top:1px solid var(--line);padding:18px 0}.plans li:first-child{border-top:0}}
"""

ICONS = {"google": "G", "microsoft": "⊞", "facebook": "f", "github": "⌥"}

APP_TEXT = {"ArchiTwin Concept": "Test a plot: massing, floor plans, landscape and the numbers, then export to IFC, DXF and Excel.",
            "ArchiTwin Hub": "Review the built model: 3D BIM, schedules, quantities, cost, 4D progress and handover."}

# Name shown next to the logo (the product name stays in page titles and text).
BRAND = os.environ.get("BRAND_NAME", "ArchiTwin")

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


DESCRIPTION = "ArchiTwin Concept and ArchiTwin Hub: plot feasibility and BIM model review in the browser, with one sign-in."


def page(title: str, body: str, desc: str = DESCRIPTION, base: str = "", path: str = "", index: bool = True) -> str:
    """base + path: the page's public address, for search engines and the preview shown when it is posted in a chat.
    index=False: sign-in, account and message pages, which search engines should leave out."""
    head = f'<meta name="description" content="{escape(desc)}">'
    if not index:
        head += '<meta name="robots" content="noindex">'
    elif base and path:
        url = escape(base + path)
        head += (f'<link rel="canonical" href="{url}"><meta property="og:type" content="website"><meta property="og:url" content="{url}">'
                 f'<meta property="og:site_name" content="{escape(BRAND)}"><meta property="og:title" content="{escape(title)}">'
                 f'<meta property="og:description" content="{escape(desc)}"><meta property="og:image" content="{escape(base)}/media/og.jpg">'
                 '<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
                 '<meta property="og:image:alt" content="The Money screen of ArchiTwin Concept with sample figures">'
                 '<meta name="twitter:card" content="summary_large_image">')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
{head}<link rel="icon" href="/media/icon.svg" type="image/svg+xml">
<title>{escape(title)}</title><style>{STYLE}</style></head><body>{body}</body></html>"""


def _top(product: str, right: str) -> str:
    return f'<header class="top wrap"><a class="mark" href="/">{MARK}<span>{escape(BRAND)}</span></a>{right}</header>'


def _footer(product: str, extra: str = "") -> str:
    links = (
        '<nav class="foot-links" aria-label="Site links">'
        '<a href="/pricing">Pricing</a>'
        '<a href="/sample-report">Sample report</a>'
        '<a href="/terms">Terms</a>'
        '<a href="/refund-policy">Refund policy</a>'
        '<a href="/privacy">Privacy</a>'
        '<a href="/privacy#delete">Delete your account</a>'
        '<a href="/contact">Contact</a>'
        + (extra if extra else "")
        + "</nav>"
    )
    return f'<footer class="foot wrap"><span>{escape(product)}: ArchiTwin Concept and ArchiTwin Hub</span>{links}</footer>'


def _val(value: str | int | None, label: str) -> str:
    if value is None or str(value).strip() == "":
        return f'<span class="tbc">To be completed by the owner ({escape(label)})</span>'
    return escape(str(value).strip())


def _draft_note(reviewed: bool) -> str:
    if reviewed:
        return ""
    return '<div class="draft-banner" role="note">Draft: to be reviewed before taking payments.</div>'


def _lang_link(href: str, lang: str = "ar") -> str:
    return f'<a class="nav-link" href="{escape(href)}" hreflang="{lang}" lang="{lang}">{"العربية" if lang == "ar" else "English"}</a>'


def _public_header(product: str, signed_in: bool = False, lang: str = "") -> str:
    door = '<a class="btn quiet" href="/">Your account</a>' if signed_in else '<a class="btn quiet" href="/login?next=%2F">Sign in</a>'
    return _top(product, '<nav class="nav-right" aria-label="Main"><a class="nav-link wide-only" href="/sample-report">Sample report</a>'
                         f'<a class="nav-link{" wide-only" if lang else ""}" href="/pricing">Pricing</a>{lang}{door}</nav>')


def _mailto(email: str | None, subject: str) -> str:
    from urllib.parse import quote
    return f"mailto:{escape(email)}?subject={quote(subject)}" if email else "/contact"


def _money(price: str | None, cur: str | None) -> str:
    return f"{escape(str(price))} {escape(cur or '')}".strip() if price else ""


def _start_url(s) -> str:
    """Where "Start free" leads after sign-in: straight into REA Spacio, where the sample project is waiting."""
    from urllib.parse import quote
    spacio = next((o for o in getattr(s, "app_origins", ()) or () if "://spacio" in o), None)
    return "/login?next=" + quote(f"{spacio}/" if spacio else "/", safe="")


def _pic(name: str, w: int, h: int, alt: str, extra: str = 'loading="lazy" decoding="async"') -> str:
    return f'<img src="/media/{name}" width="{w}" height="{h}" alt="{escape(alt)}" {extra}>'


def _study_card(s) -> str:
    return f"""<h2>Rather have the study done for you?</h2>
<div><p>Send the plot and what you want to build. A structural and BIM engineer runs ArchiTwin Concept on it and sends you the options, the feasibility report and the Revit model. You'll get a quote and a delivery date by reply.</p>
<div class="actions"><a class="btn quiet" href="{_mailto(getattr(s, "contact_email", None), "Feasibility study request")}">Get a study done for you</a></div></div>"""


def landing(product: str, free: int, s=None, lang: str = "en") -> str:
    """Public front page: what a Dubai plot is worth and what fits on it, shown with the app's own sample project."""
    cur = getattr(s, "plan_currency", None)
    pro, year, firm = (_money(getattr(s, k, None), cur) for k in ("plan_price", "plan_price_yearly", "plan_price_firm"))
    start = f'<a class="btn solid" href="{_start_url(s)}">Start free with {free} credits</a>'
    plans = f"<li><b>Free</b><strong>{free} credits</strong><span>Both apps in full. A credit is spent only on heavy work such as an analysis, an export or a client report.</span></li>"
    if pro:
        plans += f'<li><b>Pro</b><strong>{pro} a month</strong><span>{f"Or {year} a year. " if year else ""}No credit limit. Cancel any time from your account.</span></li>'
    if firm:
        plans += f'<li><b>Firm</b><strong>{firm} per user a month</strong><span>For {s.firm_min_users} users or more, with one invoice and help setting up.</span></li>'
    return page("What is a Dubai plot worth, and what fits on it? ArchiTwin Concept", f"""
<div class="lhero">
{_public_header(product, lang=_lang_link("/", "en") if lang == "ar" else _lang_link("/?lang=ar"))}
<main id="main"><section class="hero sell wrap">
<div><h1 class="big">Know what a Dubai plot is worth and what fits on it.</h1>
<p class="lede">For architects, developers and land buyers. Draw or import the plot, compare apartment buildings, offices or villas with their floor plans, and see the highest land price that still leaves your profit. Send your client the report the same day.</p>
<div class="actions">{start}<a class="btn quiet" href="/sample-report">See a sample report</a></div>
<p class="note">Sign in with Google, Microsoft or another account you already have. No card needed to start.</p></div>
<figure class="shot plotline"><picture><source media="(max-width:620px)" srcset="/media/money-phone.webp" width="780" height="1187">
{_pic("money.webp", 1400, 1350, "Money screen of the sample project: for 20 percent profit, pay no more than AED 65.7 million for the land. Below it, three designs compared, a cost breakdown, cash by month and what happens if prices or costs move.", 'fetchpriority="high"')}</picture>
<figcaption>The Money screen in ArchiTwin Concept. Sample project, sample figures.</figcaption></figure>
</section></div>

<section class="proof wrap"><div><h2>What fits on the plot</h2>
<p>Set the limits from the plot's affection plan: floor area ratio, coverage, height and setbacks. Draw the buildings yourself or let ArchiTwin Concept propose them. It counts homes, areas and parking as you change the design.</p>
<p>Every report lists which limits a design meets and which it misses.</p></div>
<figure class="shot">{_pic("floor-plan.webp", 1400, 427, "Typical floor of the sample project: studios and one, two and three bedroom homes with their rooms along one corridor, a stair and lift core and a second stair")}
<figcaption>A typical floor from the sample report, with 18 homes.</figcaption></figure></section>

<section class="proof flip wrap"><div><h2>What the land is worth to you</h2>
<p>Enter your own sale price, building cost and target profit. You get the most you can pay for the land, the cash needed month by month, and the same answer if prices fall, costs rise or construction runs late.</p>
<p>The app starts with placeholder prices and says so until you replace them. It doesn't supply market data.</p></div>
<figure class="shot">{_pic("report-5.webp", 1400, 990, "The report page Does it pay: income and costs, cash position month by month, and the highest land price at different sale prices and building costs")}
<figcaption>The money page of the sample report. Leave it out when the client shouldn't see it.</figcaption></figure></section>

<section class="client"><div class="wrap"><div><h2>What your client opens</h2>
<p>A PDF to attach, or a private link that opens on a phone without an account. The client picks the option they prefer and writes back on the same page.</p>
<p>Links stay out of search engines, end by themselves after 30 days, and stop at once when you say so.</p>
<div class="actions"><a class="btn solid" href="/sample-report">See a sample report</a></div></div>
<figure class="phone">{_pic("client-phone.webp", 600, 1200, "The sample report opened from its link on a phone: the cover with the building in 3D, then the options compared")}
<figcaption>The client link on a phone.</figcaption></figure></div></section>

<section class="local wrap"><h2>Who uses it, and when</h2>
<div><p><strong>Developers:</strong> compare what two or three designs earn before you brief a consultant.</p>
<p><strong>Land buyers:</strong> know your highest price before you make an offer.</p>
<p><strong>Architects:</strong> show a client options within a day, with floor plans, rooms and areas, then carry the chosen one on in Revit, IFC, DXF or Excel.</p>
<p><strong>Villa architects:</strong> start from the plot size and the number of bedrooms. You get the floors with majlis, kitchens, maid's room, parking, garden and pool, and you can change the size of the rooms. No prices are needed for that.</p></div></section>

<section class="limits wrap"><h2>A concept tool, not an approval</h2>
<div><p>ArchiTwin Concept gives early estimates from the figures you enter. It is not a valuation, and its checks do not replace an authority's review.</p>
<p><strong>A licensed consultant must confirm the design, the areas and the rules before you buy, submit or build.</strong></p></div></section>

<section class="plans wrap"><h2>Plans</h2><ul>{plans}</ul>
<p>One plan covers ArchiTwin Concept and ArchiTwin Hub, our app for reviewing the BIM model, quantities and progress once the design moves on. Payments are handled by Paddle, so we never see your card.</p>
<div class="actions">{start}<a class="btn quiet" href="/pricing">Compare plans</a></div></section>

<section class="local wrap" id="study">{_study_card(s)}</section>
</main>
{_footer(product, f'<a href="{_start_url(s)}">Sign in</a>')}""",
                desc="Test a Dubai plot in your browser: what fits on it, the highest land price for your target profit, and a client report the same day. Concept estimates; start free.",
                base=getattr(s, "base_url", ""), path="/")


REPORT_PAGES = (("The cover", "The answer in one sentence, with the main figures."),
                ("The options compared", "Homes, areas, parking, cost and land value side by side."),
                ("The recommended scheme", "Site plan, setback line and the mix of homes."),
                ("A typical floor", "Homes with their areas, corridor and cores."),
                ("Does it pay?", "Costs, cash by month, and what happens if prices, costs or timing move."),
                ("Checks and assumptions", "Every limit that is met or missed, and every price the study relies on."))
REPORT_ALT = ("Cover: sample project, 6,750 square metre plot, 252 homes, land worth up to AED 65.7 million",
              "Three options in columns with their figures",
              "Site plan of the recommended option with areas and homes by type",
              "Typical floor plan with 18 homes, their rooms and two stairs",
              "Income and cost table, monthly cash curve and a table of land prices",
              "List of checks marked met or not met, and the study's assumptions")


def sample_report_page(s) -> str:
    """The report the app makes from its sample project, page by page, with the PDF itself."""
    items = "".join(f'<li><div><h2>{escape(t)}</h2><p>{escape(d)}</p></div>'
                    + f'<a href="/media/report-{i}.webp">{_pic(f"report-{i}.webp", 1400, 990, alt, "" if i == 1 else 'loading="lazy" decoding="async"')}</a></li>'
                    for i, ((t, d), alt) in enumerate(zip(REPORT_PAGES, REPORT_ALT), 1))
    return page("Sample feasibility report for a Dubai plot | ArchiTwin Concept", f"""
{_public_header(s.product_name)}
<main class="wrap sample">
<h1>A sample client report</h1>
<p class="lede">ArchiTwin Concept made these six pages from its sample project. The plot and the prices are invented, so read it for the form, not the figures.</p>
<div class="actions"><a class="btn solid" href="/media/sample-report.pdf">Open the PDF</a><a class="btn quiet" href="{_start_url(s)}">Make one from the sample project</a></div>
<ol class="sheets">{items}</ol>
<section class="limits"><h2>A concept study, not an approval</h2><div><p>The report says so on every page. It is not a valuation, and a licensed consultant must confirm the design, the areas and the rules before anyone buys, submits or builds.</p></div></section>
</main>
{_footer(s.product_name)}""", desc="The six-page client report ArchiTwin Concept makes from its sample project: options, floor plan, land value, cash by month and checks. Sample figures.",
                base=s.base_url, path="/sample-report")


def choose(product: str, req_id: str, providers: list[tuple[str, str]], free: int, lang_url: str = "/login?lang=ar", lang: str = "en") -> str:
    buttons = "".join(f'<a class="provider" href="/auth/login/{escape(p)}?req={escape(req_id)}"><i>{ICONS.get(p, "•")}</i>Continue with {escape(label)}</a>'
                      for p, label in providers) or "<p>No sign-in providers are set up yet.</p>"
    return page(f"Sign in to {product}", f"""<div class="shell">
<aside class="side"><a class="mark" href="/">{MARK}<span>{escape(BRAND)}</span></a>{_skyline()}
<div><ul class="side-list"><li>ArchiTwin Concept: plot, massing, floor plans, daylight, cost and IFC export</li>
<li>ArchiTwin Hub: 3D BIM, schedules, BOQ, 4D and 5D, clashes, COBie handover</li>
<li>Work moves from one app to the other on the same project</li></ul>
<p>One account for ArchiTwin Concept and ArchiTwin Hub.</p></div></aside>
<main><div class="panel"><p class="lang">{_lang_link(lang_url, 'en' if lang == 'ar' else 'ar')}</p><h1>Sign in to ArchiTwin</h1>
<p>New here? The same buttons create your account, with {free} free credits and no card. We never see or store your password.</p>
{buttons}<p class="fine">By continuing you agree to the <a href="/terms">Terms</a> and <a href="/privacy">Privacy Policy</a>.</p></div></main></div>
{_footer(product)}""", index=False)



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

_APP_TAGS = {"ArchiTwin Concept": ["Plot from GIS", "Massing + KPIs", "Floor plans", "Daylight", "Parking", "IFC · DXF · Excel"],
             "ArchiTwin Hub": ["IFC in 3D", "Schedules", "BOQ + cost", "4D progress", "Issues + clashes", "COBie handover"]}


def account(product: str, st: dict, csrf: str, billing_ready: bool, apps: list[tuple[str, str]],
            plans: dict | None = None, waiting: bool = False, had_free: bool = False, lang: str = "") -> str:
    """waiting: a checkout was opened and Paddle has not confirmed it. had_free: an earlier, deleted account of this sign-in had the free credits.
    plans: {"monthly": "10 USD", "yearly": "100 USD"} (labels for the subscribe buttons; yearly only when sold).
    Home after sign-in: animated hero with the credit meter, both apps with their own animated drawings,
    quick starts, then plan, billing and account controls."""
    u, sub = st["user"], st["subscription"]
    head, words, act = subscription_words(sub)
    plan = head or f"{st['credits']} of {st['free_credits']} free credits left"
    who = f"<bdi>{escape(u['name'] or u['email'])}</bdi>" if u["name"] or u["email"] else "Signed in"
    credits, free = int(st.get("credits") or 0), max(int(st.get("free_credits") or 1), 1)
    if sub["active"]:
        meter = '<div class="meter"><div class="meter-top"><b>Unlimited</b><span>' + escape(head[0].lower() + head[1:]) + '</span></div><div class="bar"><i style="width:100%"></i></div><small>Both apps are covered by your subscription.</small></div>'
    else:
        pct = max(0, min(100, round(100 * credits / free)))
        low = billing_ready and credits <= free * 0.1
        see = '<a class="btn" href="/pricing">See plans</a>' if low else ""
        meter = (f'<div class="meter"><div class="meter-top"><b>{credits}</b><span>of {free} free credits left</span></div>'
                 f'<div class="bar"><i style="width:{pct}%"></i></div><small>{"Free credits are given once. This sign-in had them with an account that was deleted since." if had_free else "Credits are used only for heavy work such as analyses, exports and model uploads."}</small>{see}</div>')
    art = {"ArchiTwin Concept": _art_spacio(), "ArchiTwin Hub": _art_twin()}
    url = dict(apps)
    doors = "".join(
        f'<a class="door" href="{escape(u_)}"><div class="art">{art.get(name, "")}</div><h2>{escape(name)}</h2>'
        f'<p>{escape(APP_TEXT.get(name, ""))}</p><div class="tags">{"".join(f"<span>{escape(t)}</span>" for t in _APP_TAGS.get(name, []))}</div>'
        f'<span class="go">Open {escape(name)}</span></a>'
        for name, u_ in apps) or "<p>No apps are set up yet.</p>"
    quick = []
    if "ArchiTwin Concept" in url:
        quick.append(f'<a class="qa" href="{escape(url["ArchiTwin Concept"])}">{_Q_ICON["plot"]}<div><b>Test a plot</b><span>Draw or import a plot and see what it can hold.</span></div></a>')
    if "ArchiTwin Hub" in url:
        quick.append(f'<a class="qa" href="{escape(url["ArchiTwin Hub"])}">{_Q_ICON["model"]}<div><b>Review a BIM model</b><span>Upload an IFC model and open it in 3D.</span></div></a>')
    quick.append(f'<a class="qa" href="/media/intro.mp4">{_Q_ICON["play"]}<div><b>Watch the 30-second tour</b><span>From plot to built model, both apps.</span></div></a>')
    quick.append(f'<a class="qa" href="/revit">{_Q_ICON["model"]}<div><b>Link ArchiTwin Concept to Revit</b><span>Install REA for Revit; your design follows live in Revit.</span></div></a>')
    billing = ""
    if billing_ready:
        billing = ('<a class="btn quiet block" href="/billing/portal">Manage subscription (card, invoices, cancel)</a>' if sub["status"] != "none" else "") + \
                  ("" if sub["live"] else _subscribe_buttons(plans or {}))
    notice = ""
    if words:
        notice = f'<div class="notice{" bad" if sub["state"] in ("past_due", "paused") else ""}" role="status"><div><b>{escape(head)}</b><p>{escape(words)}</p></div>{f"""<a class="btn solid" href="{act[1]}">{escape(act[0])}</a>""" if act and billing_ready else ""}</div>'
    elif waiting:
        notice = '<div class="notice" role="status"><div><b>Checkout not finished</b><p>You opened the payment form, and Paddle has not confirmed a payment. If you did not pay, nothing was charged.</p></div><a class="btn" href="/billing/done">Check again</a></div>'
    signout = f'<form method="post" action="/logout"><input type="hidden" name="csrf" value="{escape(csrf)}"><button class="btn quiet" type="submit">Sign out of both apps</button></form>'
    return page(f"{product} home", f"""{_top(product, f'<nav class="nav-right" aria-label="Main">{_lang_link("/", "en") if lang == "ar" else _lang_link("/?lang=ar")}{signout}</nav>')}
<main class="wrap">
<section class="hhero"><div class="hhero-in"><div><h1>Welcome, {who}</h1>
<p>From plot to built model. Pick up a concept in ArchiTwin Concept or review the BIM model in ArchiTwin Hub: you stay signed in to both.</p>{meter}</div>
<div>{_skyline()}</div></div></section>
{notice}<div class="launch2">{doors}</div>
<div class="quick">{''.join(quick)}</div>
<section class="home-kit"><div class="stage"><div class="stage-head"><h3>What you can do in ArchiTwin Concept</h3><p>Open a card to start in the app.</p></div>
{fa.cards(fa.SPACIO, url.get("ArchiTwin Concept"))}</div>
<div class="stage"><div class="stage-head"><h3>What you can do in ArchiTwin Hub</h3><p>Open a card to start in the app.</p></div>
{fa.cards(fa.TWIN, url.get("ArchiTwin Hub"))}</div></section>
<section class="acct"><div><h2>Your account</h2><p class="who">{who}{(', <bdi>' + escape(u['email']) + '</bdi>') if u['email'] and u['name'] else ''}</p>
<dl class="facts"><div><dt>Plan</dt><dd>{plan}</dd></div><div><dt>Covers</dt><dd>ArchiTwin Concept and ArchiTwin Hub</dd></div></dl></div>
<div class="stack">{billing}
<a class="btn danger block" href="/account/delete">Delete my account</a></div></section>
<p class="note">Cloud projects are stored in your account. A project saved in your browser or in a folder on your computer is stored there, not on our server.</p></main>
{_footer(product, f'<span>Signed in as {who}</span>')}""", index=False)


def day(d) -> str:
    """1 February 2027, from a date or its text."""
    d = datetime.fromisoformat(d) if isinstance(d, str) else d
    return f"{d.day} {d.strftime('%B %Y')}" if d else ""


def subscription_words(sub: dict) -> tuple[str, str, tuple[str, str] | None]:
    """(heading, what it means, (button, address)) for the state of a subscription; the last two are empty when all is well."""
    state, until = sub.get("state"), day(sub["period_end"]) if sub.get("period_end") else ""
    if state == "ending":
        end = day(sub["ends_at"])
        return f"Subscription ends on {end}", f"You have cancelled it. Both apps stay covered until {end}, and nothing more is charged. After that your credits count again.", ("Manage subscription", "/billing/portal")
    if state == "past_due":
        return "Payment failed", ("Paddle could not charge your card and will try again. " + (f"Both apps stay covered until {until} at the latest. " if sub["active"] and until else "Your subscription does not cover the apps at the moment, so your credits count. ")
                                  + "Update your card to keep the subscription."), ("Update your card", "/billing/portal?to=card")
    if state == "paused":
        return "Subscription paused", (f"Both apps stay covered until {until}. " if sub["active"] and until else "It does not cover the apps at the moment, so your credits count. ") + "Open Manage subscription to go on with it or to cancel it.", ("Manage subscription", "/billing/portal")
    if state == "ended":
        return ("Subscription active until " + until, "", None) if sub["active"] else ("Subscription ended" + (f" on {until}" if until else ""), "Your projects are safe. Your credits count again, and you can subscribe again at any time.", None)
    return ("Subscription active", "", None) if state == "active" else ("", "", None)


DELETE_WORD = "DELETE"
DELETE_WORDS = (DELETE_WORD, "حذف")          # the Arabic page asks for the Arabic word; both always count


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def delete_page(product: str, st: dict, csrf: str, answers: list[tuple[str, dict | None]], began: bool, apps: dict,
                lang: str = "", wrong: bool = False) -> str:
    """What goes, who else loses something, a copy to keep, and a word to type. Nothing is deleted by opening this page."""
    boxes, silent = [], []
    for name, a in answers:
        if a is None:
            silent.append(name)
            continue
        c = {k: int(v) for k, v in (a.get("counts") or {}).items()}
        if name == "ArchiTwin Hub":
            rows = [_count(c.get("projects", 0), "project", "projects") + " with " + _count(c.get("models", 0), "model", "models") + ", and everything recorded in them",
                    _count(c.get("links", 0), "link", "links") + " to projects that you gave to other people"]
        else:
            rows = [_count(c.get("projects", 0), "cloud project", "cloud projects") + ", with earlier versions", _count(c.get("trash", 0), "project", "projects") + " in the trash",
                    _count(c.get("links", 0), "client link", "client links") + " and " + _count(c.get("replies", 0), "answer", "answers") + " of clients"]
        shared = a.get("shared") or []
        lost = ""
        if shared:
            names = "".join(f'<li><bdi>{escape(str(p.get("name") or "Untitled"))}</bdi>: {_count(int(p.get("people") or 0), "other person", "other people")}</li>' for p in shared[:20])
            more = f"<li>and {len(shared) - 20} more</li>" if len(shared) > 20 else ""
            lost = f'<div class="notice bad"><div><b>Other people lose {_count(len(shared), "project", "projects")}</b><p>They work in these projects of yours, and the projects are deleted for them too:</p><ul>{names}{more}</ul></div></div>'
        stays = ("<p>" + _count(c["elsewhere"], "project", "projects") + " of other people: you leave them. What you wrote there stays without your name.</p>") if c.get("elsewhere") else ""
        kept = f'<a class="btn quiet" href="{escape(apps[name].rstrip("/") + a["download"])}">Download a copy (ZIP)</a>' if a.get("download") and name in apps and (c.get("projects") or c.get("trash")) and not began else ""
        boxes.append(f'<section class="erase-box"><h2>{escape(name)}</h2><ul>{"".join(f"<li>{r}</li>" for r in rows)}</ul>{lost}{stays}{kept}</section>')
    credits = int(st.get("credits") or 0)
    boxes.append(f'<section class="erase-box"><h2>Your account</h2><ul><li>your name, your email address and your sign-in</li><li>your {_count(credits, "credit", "credits")}</li></ul>'
                 '<p>There is no running subscription. Paddle keeps its own invoices. Free credits are given once: if you come back with the same sign-in, there are none.</p></section>')
    if silent:
        end = f'<div class="notice bad" role="alert"><div><b>{escape(" and ".join(silent))} gave no answer</b><p>We cannot show you what would be deleted there, so nothing can be deleted now. Try again in a few minutes.</p></div></div><a class="btn quiet" href="/">Back</a>'
    else:
        no = '<p class="notice bad" id="confirm-no" role="alert"><b>Nothing was deleted: the word was not typed correctly.</b></p>' if wrong else ""
        end = (f'<form method="post" action="/account/delete" class="erase-go">{no}<input type="hidden" name="csrf" value="{escape(csrf)}"><label for="confirm">Type {DELETE_WORD} to confirm. This cannot be undone.</label>'
               f'<input id="confirm" name="confirm" autocomplete="off" autocapitalize="characters" spellcheck="false" required maxlength="20"{' autofocus aria-invalid="true" aria-describedby="confirm-no"' if wrong else ""}><div class="actions"><a class="btn quiet" href="/">Keep my account</a><button class="btn danger" type="submit">Delete account and projects</button></div></form>')
    lead = ('Deleting has begun and is not finished. The apps are closed to this account until it is. This is what is left:' if began else
            'This is what would be deleted. Projects in your browser or in a folder on your computer are not touched.')
    return page(f"Delete your account - {product}", f"""{_top(product, f'<nav class="nav-right" aria-label="Main">{_lang_link("/account/delete", "en") if lang == "ar" else _lang_link("/account/delete?lang=ar")}</nav>')}<main class="wrap erase-page"><h1>Delete your account</h1><p class="lede">{lead}</p>
{"".join(boxes)}{end}<p class="note"><a href="/privacy#delete">What stays after deleting</a></p></main>{_footer(product)}""", index=False)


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
</script>{_footer(product)}""", index=False)


def message(title: str, text: str, link: tuple[str, str] | None = None, product: str = "ArchiTwin") -> str:
    extra = f'<a class="btn solid" href="{escape(link[1])}">{escape(link[0])}</a>' if link else ""
    return page(title, f'<div class="solo"><div class="panel"><h1>{escape(title)}</h1><p>{escape(text)}</p>{extra}</div></div>{_footer(product)}', index=False)


def pricing_page(s, st: dict | None = None) -> str:
    """Public pricing page: Free, Pro (monthly or yearly) and Firm (by contact), then what uses a credit.
    st: the signed-in person's account status, or None for a visitor."""
    active = bool(st and (st["subscription"]["active"] or st["subscription"].get("live")))
    credits = int(st.get("credits") or 0) if st else 0
    note = ""
    if active:
        note = f'<p class="spent">{escape(subscription_words(st["subscription"])[0] or "Your subscription is active")}. Change the card, see invoices or cancel from <a href="/">your account</a>.</p>'
    elif st:
        note = (f'<p class="spent">You have {credits} credit{"" if credits == 1 else "s"} left. Pro has no credit limit.</p>' if credits else
                '<p class="spent">Your free credits are used up. Your projects are safe and you can still open, edit and save them. Subscribe to Pro to run analyses, exports and reports again.</p>')
    sub_m, sub_y = ("/billing/subscribe", "/billing/subscribe?plan=yearly") if st else ("/login?next=%2Fbilling%2Fsubscribe", "/login?next=%2Fbilling%2Fsubscribe%3Fplan%3Dyearly")
    lead = "Subscribe" if st else "Sign in to subscribe"
    free_btn = f'<a class="btn quiet" href="{_start_url(s)}">Start with {s.free_credits} free credits</a>' if not st else ""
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
                  + ("" if active else f'<a class="btn quiet" href="{sub_y}">{lead} yearly</a>'))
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
{_public_header(s.product_name, bool(st))}
<main class="wrap doc wide">
<h1>Pricing</h1>
{note}
<p class="lede">Start free. One plan covers both <strong>ArchiTwin Concept</strong> (plot feasibility, massing, floor plans and the Revit link) and <strong>ArchiTwin Hub</strong> (3D BIM review, quantities, 4D progress and handover).</p>

<div class="plan-grid">
  <div class="plan-card">
    <h2>Free</h2>
    <div class="price-tag">{s.free_credits} free credits</div>
    <div class="price-sub">Included on every new account · no card required</div>
    <ul>
      <li>Full access to ArchiTwin Concept and ArchiTwin Hub in the browser</li>
      <li>Viewing, editing, saving and in-browser renders are always free</li>
      <li>1 credit only for heavy analyses, exports and IFC uploads; the area schedule, project file and D5 file are free</li>
    </ul>
    {free_btn}
  </div>
  <div class="plan-card featured">
    <h2>Pro</h2>
    {price_html}
    <ul>
      <li>Unlimited heavy actions in ArchiTwin Concept and ArchiTwin Hub</li>
      <li>Feasibility reports, drawing sheets, IFC, DXF and Excel exports</li>
      <li>Live link to Revit with REA for Revit</li>
      <li>Cancel any time from your account; keep access until the period ends</li>
    </ul>
    {"" if active else f'<a class="btn solid" href="{sub_m}">{lead} monthly</a>'}
    {yearly}
  </div>{firm_card}
</div>

<div class="contact-card"><h2 style="margin:0 0 8px;padding:0;border:0">Feasibility study, done for you</h2>
<p>Send the plot and what you want to build. A structural and BIM engineer runs the study and sends you the options, the feasibility report and the Revit model. You'll get a quote and a delivery date by reply.</p>
<a class="btn quiet" href="{_mailto(s.contact_email, "Feasibility study request")}">Ask for a quote</a></div>

<h2>What uses a credit (heavy actions only)</h2>
<p>Opening projects, navigating 3D models, editing layouts, reviewing issues, saving projects and running in-browser renders do <strong>not</strong> use credits. Only the heavy actions below spend {DEFAULT_CREDITS} credit each, unless the list says otherwise (or 0 credits on an active subscription). Every button that spends one says so before you press it, with the number you have left:</p>

<div class="credit-grid">
  <div class="credit-box">
    <h3>ArchiTwin Hub</h3>
    <ul>{_paid_list("twin")}</ul>
  </div>
  <div class="credit-box">
    <h3>ArchiTwin Concept</h3>
    <ul>{_paid_list("spacio")}</ul>
  </div>
</div>
<p>A credit is taken when the work is done. If an action is refused or fails, nothing is taken.</p>

<h2 id="free">What is always free in ArchiTwin Concept</h2>
<ul>
  <li><strong>Area schedule</strong> as Excel or CSV, from the schedule itself</li>
  <li><strong>Project file</strong> with all designs, as a backup or to open again</li>
  <li><strong>D5 Render file</strong> (.glb), <strong>ArchiTwin Hub</strong> publishing, a picture of the view (JPG) and a photo render made on your computer</li>
  <li><strong>Printing</strong> the drawing sheets from your browser</li>
  <li>Money, comparing designs, checks and floor plans on the screen</li>
</ul>

<h2 id="zero">What happens at 0 credits</h2>
<p>Your projects stay where they are, and you can still open, edit and save them in ArchiTwin Concept. The analyses and exports listed above wait until you subscribe, and what is always free stays free; the app says so when you press the button and nothing is charged. In ArchiTwin Hub the actions listed above wait in the same way. The free credits are given once and are not filled up again each month.</p>

<h2>Billing, cancellation and refunds</h2>
<p>Payments, tax invoicing and subscription renewals are handled by <strong>Paddle</strong> as our merchant of record. You can cancel your subscription at any time from your account home page without contacting support. See our <a href="/refund-policy">Refund Policy</a> and <a href="/terms">Terms and Conditions</a> for details.</p>
</main>
{_footer(s.product_name)}""",
                desc=f"Start free with {s.free_credits} credits. Pro and Firm plans cover ArchiTwin Concept (plot feasibility) and ArchiTwin Hub (BIM review). Cancel any time.",
                base=s.base_url, path="/pricing")


def _paid_list(app: str) -> str:
    """The paid actions of one app, straight from the price table."""
    return "".join(f"<li>{escape(en)}{'' if c == DEFAULT_CREDITS else f' ({c} credits)'}</li>" for a, _k, c, en, _ar in ACTIONS if a == app)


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
<p>These Terms and Conditions govern your use of <strong>{escape(s.product_name)}</strong>, consisting of the web applications <strong>ArchiTwin Concept</strong> and <strong>ArchiTwin Hub</strong>, operated by <strong>{business}</strong> (registered in {country}).</p>

<h2>1. The service</h2>
<p>{escape(s.product_name)} provides browser-based tools for early-stage architectural plot feasibility (ArchiTwin Concept) and 3D BIM model review, quantity take-off, 4D coordination and handover (ArchiTwin Hub). Outputs and analyses are engineering and design aids; you remain responsible for verifying all drawings, quantities, compliance checks and decisions before construction or regulatory submission.</p>

<h2>2. Accounts and access</h2>
<ul>
  <li>You sign in using a third-party identity provider (Google, Microsoft, Facebook or GitHub). We do not create or store passwords.</li>
  <li>New accounts receive {s.free_credits} free credits (subject to anti-abuse device limits) to test heavy actions across both applications.</li>
  <li>You must keep your identity-provider account secure and must not attempt to bypass credit limits, access other users' projects or disrupt the service.</li>
</ul>

<h2>3. Subscriptions, billing and Paddle as Merchant of Record</h2>
<p>Paid subscriptions cover both ArchiTwin Concept and ArchiTwin Hub: a monthly plan at {monthly}{f", or a yearly plan at {yearly}" if yearly else ""}. A subscription renews at the end of each billing period (month{" or year" if yearly else ""}) unless cancelled before the renewal date via your account's Manage Subscription portal.</p>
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
<p>This Refund Policy applies to paid subscriptions for <strong>{escape(s.product_name)}</strong> (ArchiTwin Concept and ArchiTwin Hub), offered by <strong>{business}</strong>.</p>

<h2>1. Free credits before you pay</h2>
<p>Every new account includes {s.free_credits} free credits with no payment card required, so you can evaluate both ArchiTwin Concept and ArchiTwin Hub before subscribing.</p>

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


def privacy_page(s, lang: str = "en") -> str:
    """The privacy page in English or Arabic; its words are in privacy.py."""
    ar = lang == "ar"
    i = 1 if ar else 0
    contact = f'<a href="mailto:{escape(s.contact_email)}">{escape(s.contact_email)}</a>' if s.contact_email else _val(None, "contact email")
    values = {**privacy.FACTS, "session_days": s.session_days, "session_max": s.session_max_days, "contact": contact,
              "business": f"<strong>{_val(s.business_name, 'business name')}</strong>", "country": _val(s.business_country, "country of registration")}
    other = _lang_link("/privacy" if ar else "/privacy?lang=ar", "en" if ar else "ar")
    # header and footer are translated like those of the front page; title, description and text come in both languages from privacy.py
    marks = {"\ue000": privacy.TITLE[i], "\ue001": escape(privacy.DESC[i]), "\ue002": privacy.body(lang, values)}
    html = page(f"\ue000 | {BRAND}" if not ar else "\ue000", f"""
{_public_header(s.product_name, lang=other)}
<main class="wrap doc">
{_draft_note(s.legal_reviewed)}
\ue002
</main>
{_footer(s.product_name)}""", desc="\ue001")
    if ar:
        html = arabic.to_arabic(html, BRAND).replace('href="/privacy"', 'href="/privacy?lang=ar"').replace('href="/privacy#delete"', 'href="/privacy?lang=ar#delete"')
        html = html.replace('href="/privacy?lang=ar" hreflang="en"', 'href="/privacy" hreflang="en"')
    for mark, text in marks.items():
        html = html.replace(mark, text)
    return html


def revit_page(product: str, version: str | None) -> str:
    """Public page: what REA for Revit does, the download, and the three install steps."""
    ver = f" {escape(version)}" if version else ""
    download = ('<a class="btn solid" href="/downloads/rea-revit/REA-for-Revit-Setup.exe">Download REA for Revit' + ver + '</a>'
                if version else '<p class="note">The installer is being prepared. Check back soon.</p>')
    return page(f"REA for Revit — {product}", f"""
{_public_header(product)}
<main class="wrap doc">
<h1>REA for Revit</h1>
<p class="lede">Link ArchiTwin Concept to Revit. Your design is built in Revit as native levels, grids, floors, walls, rooms, windows and doors, and every change you make in ArchiTwin Concept follows in Revit within seconds. Each update is one undo step, and anything you change in Revit yourself is kept.</p>
<p>{download}</p>
<p class="note">Windows 10 or 11 · Revit 2022 to 2027 · installs for your Windows user only, no administrator rights · updates install automatically.</p>

<h2>Install in three steps</h2>
<ol>
<li><b>Download and run the installer.</b> Windows may say it protected your PC because the publisher is new; choose <b>More info › Run anyway</b>.</li>
<li><b>Tick your Revit versions and press Install.</b> If Revit is open, restart it.</li>
<li><b>In ArchiTwin Concept, choose Live link to Revit.</b> Revit asks you to allow the link and shows a code; check it matches the code in your browser and press <b>Allow</b>.</li>
</ol>

<h2>What stays private</h2>
<p>The link runs only on your own computer: ArchiTwin Concept in your browser talks to Revit on the same PC. Your design is not sent to our servers to reach Revit.</p>

<h2>Remove it</h2>
<p>Windows Settings › Apps › Installed apps › REA for Revit › Uninstall.</p>
</main>
{_footer(product)}""")


def contact_page(s) -> str:
    """Public contact page."""
    business = _val(s.business_name, "business name")
    country = _val(s.business_country, "country of registration")
    email_html = f'<a href="mailto:{escape(s.contact_email)}">{escape(s.contact_email)}</a>' if s.contact_email else _val(None, "contact email")

    help_mail = f'<a href="{_mailto(s.contact_email, "Help with ArchiTwin Concept or ArchiTwin Hub")}">write to {escape(s.contact_email)}</a>' if s.contact_email else "write to the support email above"

    return page(f"Contact — {s.product_name}", f"""
{_public_header(s.product_name)}
<main class="wrap doc">
<h1>Contact</h1>
<p class="lede">Get in touch regarding <strong>{escape(s.product_name)}</strong> (ArchiTwin Concept and ArchiTwin Hub), account access, privacy requests or billing support.</p>

<div class="contact-card">
  <dl class="facts">
    <div><dt>Business name</dt><dd>{business}</dd></div>
    <div><dt>Country of registration</dt><dd>{country}</dd></div>
    <div><dt>Support email</dt><dd>{email_html}</dd></div>
  </dl>
</div>

<h2>Help with the apps</h2>
<p>In ArchiTwin Concept, press <strong>Help</strong> at the top for a page on each tool. If that does not answer it, {help_mail}. Say what you wanted to do and what you saw; a picture of the screen and the name of the project help. The answer comes by email to the address you write from.</p>

<h2>Delete your account</h2>
<p>You can delete your account and your cloud projects yourself: sign in, open <a href="/">your account</a> and press <strong>Delete my account</strong> at the bottom. What is deleted is in the <a href="/privacy#delete">Privacy Policy</a>.</p>

<h2>Billing and refunds</h2>
<p>Subscription payments and invoices are processed by <strong>Paddle</strong> as Merchant of Record. To update your card, download invoices or cancel your subscription, sign in and open <strong>Manage subscription</strong> from your <a href="/">account home page</a>. For refund requests, see our <a href="/refund-policy">Refund Policy</a>.</p>
</main>
{_footer(s.product_name)}""")
