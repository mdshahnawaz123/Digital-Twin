"""Arabic of the pages of the account website: the front page, signing in, the account with its subscription, and deleting the account.

The English page is made as always and its texts are exchanged here, so prices, links and pictures cannot differ between the
two. tests/test_arabic_pages.py fails when a text of those pages has no Arabic yet."""
from __future__ import annotations

import re
from html import escape, unescape
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

from . import arabic_account

# names and codes that stay as they are
KEEP = {"ArchiTwin Concept", "ArchiTwin Hub", "English", "العربية", "Google", "Microsoft", "Facebook", "GitHub", "G", "f", "⊞", "⌥", "•", "N"}

TEXT = {
    "What is a Dubai plot worth, and what fits on it? ArchiTwin Concept": "كم تساوي الأرض في دبي وما الذي يتسع عليها؟ ArchiTwin Concept",
    "Test a Dubai plot in your browser: what fits on it, the highest land price for your target profit, and a client report the same day. Concept estimates; start free.":
        "ادرس أرضاً في دبي من متصفحك: ما الذي يتسع عليها، وأعلى سعر للأرض يحقق ربحك المستهدف، وتقرير للعميل في اليوم نفسه. تقديرات أولية، والبداية مجانية.",
    "Sample report": "تقرير نموذجي", "Pricing": "الأسعار", "Sign in": "تسجيل الدخول", "Terms": "الشروط", "Refund policy": "سياسة الاسترداد", "Privacy": "الخصوصية",
    "Delete your account": "حذف حسابك", "Contact": "اتصل بنا", "Main": "القائمة الرئيسية", "Site links": "روابط الموقع",
    "Know what a Dubai plot is worth and what fits on it.": "اعرف كم تساوي الأرض في دبي وما الذي يتسع عليها.",
    "For architects, developers and land buyers. Draw or import the plot, compare apartment buildings, offices or villas with their floor plans, and see the highest land price that still leaves your profit. Send your client the report the same day.":
        "للمعماريين والمطورين ومشتري الأراضي. ارسم الأرض أو استوردها، وقارن بين مباني الشقق أو المكاتب أو الفلل مع مخططات طوابقها، واعرف أعلى سعر للأرض يبقي لك ربحك. وأرسل التقرير إلى عميلك في اليوم نفسه.",
    "See a sample report": "شاهد تقريراً نموذجياً",
    "Sign in with Google, Microsoft or another account you already have. No card needed to start.": "سجّل الدخول بحساب Google أو Microsoft أو حساب آخر لديك. لا حاجة إلى بطاقة دفع للبدء.",
    "Money screen of the sample project: for 20 percent profit, pay no more than AED 65.7 million for the land. Below it, three designs compared, a cost breakdown, cash by month and what happens if prices or costs move.":
        "شاشة المالية في المشروع النموذجي: لربح 20% لا تدفع أكثر من 65.7 مليون درهم للأرض. تحتها مقارنة ثلاثة تصاميم وتفصيل التكاليف والنقد شهرياً وأثر تغير الأسعار أو التكاليف.",
    "The Money screen in ArchiTwin Concept. Sample project, sample figures.": "شاشة المالية في ArchiTwin Concept. مشروع نموذجي وأرقام نموذجية.",
    "What fits on the plot": "ما الذي يتسع على الأرض",
    "Set the limits from the plot's affection plan: floor area ratio, coverage, height and setbacks. Draw the buildings yourself or let ArchiTwin Concept propose them. It counts homes, areas and parking as you change the design.":
        "أدخل الحدود من مخطط الأرض الرسمي: معامل البناء ونسبة البناء والارتفاع والارتدادات. ارسم المباني بنفسك أو دع ArchiTwin Concept يقترحها. ويحسب عدد الوحدات والمساحات والمواقف كلما غيّرت التصميم.",
    "Every report lists which limits a design meets and which it misses.": "يبين كل تقرير الحدود التي يحققها التصميم والتي لا يحققها.",
    "Typical floor of the sample project: studios and one, two and three bedroom homes with their rooms along one corridor, a stair and lift core and a second stair":
        "الطابق المتكرر في المشروع النموذجي: استوديوهات وشقق من غرفة إلى ثلاث غرف نوم على ممر واحد، مع نواة درج ومصاعد ودرج ثانٍ",
    "A typical floor from the sample report, with 18 homes.": "طابق متكرر من التقرير النموذجي وفيه 18 وحدة سكنية.",
    "What the land is worth to you": "كم تساوي الأرض بالنسبة إليك",
    "Enter your own sale price, building cost and target profit. You get the most you can pay for the land, the cash needed month by month, and the same answer if prices fall, costs rise or construction runs late.":
        "أدخل سعر البيع وتكلفة البناء والربح المستهدف. تحصل على أعلى مبلغ يمكنك دفعه للأرض، والنقد المطلوب شهراً بشهر، والنتيجة نفسها إذا انخفضت الأسعار أو ارتفعت التكاليف أو تأخر البناء.",
    "The app starts with placeholder prices and says so until you replace them. It doesn't supply market data.": "يبدأ التطبيق بأسعار مؤقتة ويذكّرك بذلك حتى تستبدلها. ولا يقدم بيانات عن السوق.",
    "The report page Does it pay: income and costs, cash position month by month, and the highest land price at different sale prices and building costs":
        "صفحة الجدوى في التقرير: الإيرادات والتكاليف، والوضع النقدي شهراً بشهر، وأعلى سعر للأرض عند أسعار بيع وتكاليف بناء مختلفة",
    "The money page of the sample report. Leave it out when the client shouldn't see it.": "صفحة المالية في التقرير النموذجي. يمكنك حذفها إذا كان العميل لا ينبغي أن يراها.",
    "What your client opens": "ما الذي يفتحه عميلك",
    "A PDF to attach, or a private link that opens on a phone without an account. The client picks the option they prefer and writes back on the same page.": "ملف PDF ترفقه، أو رابط خاص يفتح على الهاتف دون حساب. يختار العميل الخيار الذي يفضله ويرد عليك في الصفحة نفسها.",
    "Links stay out of search engines, end by themselves after 30 days, and stop at once when you say so.": "لا تظهر الروابط في محركات البحث، وتنتهي تلقائياً بعد 30 يوماً، ويمكنك إيقافها فوراً متى شئت.",
    "The sample report opened from its link on a phone: the cover with the building in 3D, then the options compared": "التقرير النموذجي مفتوحاً من رابطه على الهاتف: الغلاف وفيه المبنى ثلاثي الأبعاد، ثم مقارنة الخيارات",
    "The client link on a phone.": "رابط العميل على الهاتف.",
    "Who uses it, and when": "من يستخدمه ومتى",
    "Developers:": "المطورون:", "compare what two or three designs earn before you brief a consultant.": "قارنوا عائد تصميمين أو ثلاثة قبل تكليف الاستشاري.",
    "Land buyers:": "مشترو الأراضي:", "know your highest price before you make an offer.": "اعرفوا أعلى سعر يناسبكم قبل تقديم العرض.",
    "Architects:": "المعماريون:", "show a client options within a day, with floor plans, rooms and areas, then carry the chosen one on in Revit, IFC, DXF or Excel.":
        "اعرضوا على العميل خيارات خلال يوم، مع مخططات الطوابق والغرف والمساحات، ثم تابعوا العمل على الخيار المختار في Revit أو IFC أو DXF أو Excel.",
    "Villa architects:": "معماريو الفلل:", "start from the plot size and the number of bedrooms. You get the floors with majlis, kitchens, maid's room, parking, garden and pool, and you can change the size of the rooms. No prices are needed for that.":
        "ابدؤوا من أبعاد الأرض وعدد غرف النوم. تحصلون على الطوابق وفيها المجلس والمطابخ وغرفة العاملة والمواقف والحديقة والمسبح، ويمكنكم تغيير مساحات الغرف. ولا تحتاجون إلى إدخال أي أسعار لذلك.",
    "A concept tool, not an approval": "أداة للتصميم الأولي وليست اعتماداً",
    "ArchiTwin Concept gives early estimates from the figures you enter. It is not a valuation, and its checks do not replace an authority's review.": "يقدم ArchiTwin Concept تقديرات أولية من الأرقام التي تدخلها. وهو ليس تقييماً عقارياً، ولا تغني فحوصاته عن مراجعة الجهة المختصة.",
    "A licensed consultant must confirm the design, the areas and the rules before you buy, submit or build.": "يجب أن يؤكد استشاري مرخص التصميم والمساحات والاشتراطات قبل الشراء أو التقديم أو البناء.",
    "Plans": "الباقات", "Free": "المجانية", "Pro": "الاحترافية", "Firm": "المكاتب",
    "Both apps in full. A credit is spent only on heavy work such as an analysis, an export or a client report.": "التطبيقان كاملان. لا يُستهلك الرصيد إلا في الأعمال الكبيرة مثل تحليل أو تصدير أو تقرير للعميل.",
    "No credit limit. Cancel any time from your account.": "دون حد للرصيد. يمكنك الإلغاء في أي وقت من حسابك.",
    "One plan covers ArchiTwin Concept and ArchiTwin Hub, our app for reviewing the BIM model, quantities and progress once the design moves on. Payments are handled by Paddle, so we never see your card.":
        "تشمل الباقة الواحدة ArchiTwin Concept وArchiTwin Hub، وهو تطبيقنا لمراجعة نموذج BIM والكميات والتقدم بعد تطور التصميم. تتولى Paddle المدفوعات، فلا نرى بطاقتك أبداً.",
    "Compare plans": "قارن الباقات",
    "Rather have the study done for you?": "تفضّل أن نعد لك الدراسة؟",
    "Send the plot and what you want to build. A structural and BIM engineer runs ArchiTwin Concept on it and sends you the options, the feasibility report and the Revit model. You'll get a quote and a delivery date by reply.":
        "أرسل الأرض وما تريد بناءه. يدرسها مهندس إنشائي ومختص BIM باستخدام ArchiTwin Concept ويرسل إليك الخيارات وتقرير الجدوى ونموذج Revit. ويصلك في الرد عرض السعر وموعد التسليم.",
    "Get a study done for you": "اطلب دراسة", "Your account": "حسابك",
    # sign-in
    "A plot outline is drawn, then a district of buildings rises on it": "تُرسم حدود الأرض ثم ترتفع عليها مجموعة من المباني",
    "ArchiTwin Concept and ArchiTwin Hub: plot feasibility and BIM model review in the browser, with one sign-in.": "ArchiTwin Concept وArchiTwin Hub: دراسة جدوى الأراضي ومراجعة نماذج BIM في المتصفح بتسجيل دخول واحد.",
    "ArchiTwin Concept: plot, massing, floor plans, daylight, cost and IFC export": "ArchiTwin Concept: الأرض والكتل ومخططات الطوابق والإضاءة الطبيعية والتكلفة والتصدير إلى IFC",
    "ArchiTwin Hub: 3D BIM, schedules, BOQ, 4D and 5D, clashes, COBie handover": "ArchiTwin Hub: نموذج BIM ثلاثي الأبعاد والجداول وجداول الكميات و4D و5D والتعارضات وتسليم COBie",
    "Work moves from one app to the other on the same project": "ينتقل العمل من تطبيق إلى آخر في المشروع نفسه",
    "One account for ArchiTwin Concept and ArchiTwin Hub.": "حساب واحد لتطبيقي ArchiTwin Concept وArchiTwin Hub.",
    "Sign in to ArchiTwin Concept and ArchiTwin Hub": "تسجيل الدخول إلى ArchiTwin Concept وArchiTwin Hub",
    "No sign-in providers are set up yet.": "لم تُضبط أي وسيلة لتسجيل الدخول بعد.",
    "Draft: to be reviewed before taking payments.": "مسودة: تجب مراجعتها قبل استلام المدفوعات.",
    "By continuing you agree to the": "بالمتابعة فإنك توافق على", "and": "و", "Privacy Policy": "سياسة الخصوصية", ".": ".",
}
# texts with a figure or a name in them; the figure is put back as it was
PATTERNS = [(re.compile(f"^{a}$"), b) for a, b in (
    (r"Start free with (.+) credits", "ابدأ مجاناً مع {0} رصيداً"), (r"(\S+) credits", "{0} رصيداً"), (r"(.+) per user a month", "{0} لكل مستخدم شهرياً"), (r"(.+) a month", "{0} شهرياً"),
    (r"Or (.+) a year\. No credit limit\. Cancel any time from your account\.", "أو {0} سنوياً. دون حد للرصيد. يمكنك الإلغاء في أي وقت من حسابك."),
    (r"For (.+) users or more, with one invoice and help setting up\.", "لعدد {0} مستخدمين أو أكثر، مع فاتورة واحدة ومساعدة في الإعداد."),
    (r"Continue with (.+)", "المتابعة باستخدام {0}"), (r"Sign in to (.+)", "تسجيل الدخول إلى {0}"), (r"(.+): ArchiTwin Concept and ArchiTwin Hub", "{0}: ArchiTwin Concept وArchiTwin Hub"),
    (r"New here\? The same buttons create your account, with (.+) free credits and no card\. We never see or store your password\.", "مستخدم جديد؟ الأزرار نفسها تنشئ حسابك مع {0} رصيداً مجانياً ودون بطاقة دفع. لا نرى كلمة مرورك ولا نحفظها."),
)]
CSS = """
html[dir=rtl] body{--display:"Segoe UI","Noto Kufi Arabic","Geeza Pro",Tahoma,system-ui,sans-serif;--text:"Segoe UI","Noto Sans Arabic","Geeza Pro",Tahoma,system-ui,sans-serif}
html[dir=rtl] :is(h1,h2,h3,strong,b,.mark){letter-spacing:0!important}html[dir=rtl] h1.big{line-height:1.25;max-width:16ch}html[dir=rtl] :is(h2,.panel h1){line-height:1.35!important}
html[dir=rtl] .side-list li{padding-left:0;padding-right:22px}html[dir=rtl] .side-list li::before{left:auto;right:2px}
html[dir=rtl] .plans li{padding:18px 0 20px 24px}html[dir=rtl] .plans li+li{border-left:0;border-right:1px solid var(--line);padding:18px 24px 20px}
@media (max-width:620px){html[dir=rtl] .plans li,html[dir=rtl] .plans li+li{border-right:0;border-top:1px solid var(--line);padding:18px 0}html[dir=rtl] .plans li:first-child{border-top:0}}
"""
TEXT = {**arabic_account.TEXT, **TEXT}
KEEP |= arabic_account.KEEP
PATTERNS += [(re.compile("^" + a.replace("(.+)", r"((?:(?![.!?] [A-Z]).)+)") + "$"), b) for a, b in arabic_account.PATTERNS]          # a value never reaches into the next sentence
CSS += arabic_account.CSS
MONTHS = dict(zip("January February March April May June July August September October November December".split(),
                  "يناير فبراير مارس أبريل مايو يونيو يوليو أغسطس سبتمبر أكتوبر نوفمبر ديسمبر".split()))


def _part(value: str) -> str:
    """A figure, date or name inside a sentence: dates and "and" in Arabic, the rest as it is."""
    value = re.sub(r"(\d+) (%s) (\d{4})" % "|".join(MONTHS), lambda m: f"{m[1]} {MONTHS[m[2]]} {m[3]}", value)
    return "\u2068" + value.replace(" and ", " و") + "\u2069"


def _known(one: str):
    """The Arabic of one sentence or label, or None."""
    if one in TEXT:
        return TEXT[one]
    for pattern, arabic in PATTERNS:
        m = pattern.match(one)
        if m:
            return arabic.format(*map(_part, m.groups()))
    return None


missing: set[str] = set()          # filled while a page is translated; the test reads it


def text(english: str) -> str:
    """Arabic for one piece of text; what is not known stays as it is and is noted in `missing`."""
    one = " ".join(unescape(english).split())
    if not one or one in KEEP or not re.search(r"[A-Za-z.]", one):
        return english
    out = _known(one)
    if out is None:               # several sentences put together: each by itself
        each = [_known(p) for p in re.split(r"(?<=[.!?]) (?=[A-Z])", one)]
        out = " ".join(each) if all(each) else None
    if out is None:
        missing.add(one)
        return english
    lead, tail = english[:len(english) - len(english.lstrip())], english[len(english.rstrip()):]
    return lead + escape(out, quote=True) + tail


def to_arabic(page: str, brand: str) -> str:
    head, style, rest = page.partition("<style>")
    css, end, body = rest.partition("</style>")

    def exchange(html: str) -> str:
        # what a person or another service wrote stands in <bdi> and is never translated; short labels drawn inside a picture stay as drawn
        html = re.sub(r"(<bdi>[^<]*</bdi>|<text[ >][^<]*</text>|<text[ >].*?</text>|<[^>]*>)|([^<]+)", lambda m: m.group(1) or (m.group(2) if m.group(2).strip() == brand else text(m.group(2))), html)
        html = re.sub(r'((?:alt|aria-label)=")([^"]*)(")', lambda m: m.group(1) + text(m.group(2)) + m.group(3), html)
        return re.sub(r'(name="description" content=")([^"]*)(")', lambda m: m.group(1) + text(m.group(2)) + m.group(3), html)

    head = exchange(head).replace('<html lang="en">', '<html lang="ar" dir="rtl">')
    body = exchange(body).replace('href="/login?next=', 'href="/login?lang=ar&amp;next=')
    body = body.replace('<a class="mark" href="/">', '<a class="mark" href="/?lang=ar">')
    return head + style + css + CSS + end + body


OWN = ("/account/delete", "/billing/", "/logout")          # pages of a signed-in person, besides "/"


def is_own(path: str) -> bool:
    return path == "/" or path.startswith(OWN)


def with_lang(url: str) -> str:
    """The same address on this website, in Arabic; also the way on after signing in. Other addresses stay as they are."""
    u = urlsplit(url)
    if u.scheme or u.netloc or not (is_own(u.path) or u.path in ("/login", "/privacy")):
        return url
    q = [(k, with_lang(v) if k == "next" else v) for k, v in parse_qsl(u.query, keep_blank_values=True) if k != "lang"] + [("lang", "ar")]
    return u.path + "?" + urlencode(q, quote_via=quote) + (f"#{u.fragment}" if u.fragment else "")


def own_page(html: str, brand: str) -> str:
    """A page of a signed-in person in Arabic; its links and forms stay in Arabic."""
    html = to_arabic(html, brand)
    return re.sub(r'((?:href|action)=")(/[^"]*)(")(?! hreflang="en")', lambda m: m[1] + escape(with_lang(unescape(m[2]))) + m[3], html)
