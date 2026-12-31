"""Arabic of the pages of a signed-in person: the home page with the state of the subscription, paying, and deleting the account.
Marked for review by a native speaker (docs/ARABIC_REVIEW.md). Used by arabic.py; a text that is missing here is found by
tests/test_arabic_account.py."""

TEXT = {
    # ---------------------------------------------------------------- home
    "ArchiTwin home": "الصفحة الرئيسية في ArchiTwin", "Welcome,": "أهلاً،", "Welcome, Signed in": "أهلاً بك", "Signed in": "تم تسجيل الدخول", "Signed in as": "مسجل الدخول باسم", "Signed in as Signed in": "تم تسجيل الدخول",
    "From plot to built model. Pick up a concept in ArchiTwin Concept or review the BIM model in ArchiTwin Hub: you stay signed in to both.":
        "من الأرض إلى النموذج المبني. تابع تصميماً أولياً في ArchiTwin Concept أو راجع نموذج BIM في ArchiTwin Hub: تبقى مسجل الدخول في التطبيقين.",
    "Unlimited": "بلا حد", "Both apps are covered by your subscription.": "يشمل اشتراكك التطبيقين.", "See plans": "شاهد الباقات",
    "Credits are used only for heavy work such as analyses, exports and model uploads.": "لا يُستخدم الرصيد إلا في الأعمال الكبيرة مثل التحليلات والتصدير ورفع النماذج.",
    "Free credits are given once. This sign-in had them with an account that was deleted since.": "يُمنح الرصيد المجاني مرة واحدة. وقد حصل عليه تسجيل الدخول هذا مع حساب حُذف بعد ذلك.",
    "Sign out of both apps": "تسجيل الخروج من التطبيقين", "Open ArchiTwin Concept": "افتح ArchiTwin Concept", "Open ArchiTwin Hub": "افتح ArchiTwin Hub", "No apps are set up yet.": "لم تُضبط أي تطبيقات بعد.",
    "Test a plot: massing, floor plans, landscape and the numbers, then export to IFC, DXF and Excel.": "ادرس أرضاً: الكتل ومخططات الطوابق وتنسيق الموقع والأرقام، ثم صدّر إلى IFC وDXF وExcel.",
    "Review the built model: 3D BIM, schedules, quantities, cost, 4D progress and handover.": "راجع النموذج المبني: نموذج BIM ثلاثي الأبعاد والجداول والكميات والتكلفة وتقدم 4D والتسليم.",
    "Test a plot": "ادرس أرضاً", "Draw or import a plot and see what it can hold.": "ارسم أرضاً أو استوردها وشاهد ما الذي يتسع عليها.",
    "Review a BIM model": "راجع نموذج BIM", "Upload an IFC model and open it in 3D.": "ارفع نموذج IFC وافتحه بالأبعاد الثلاثة.",
    "Watch the 30-second tour": "شاهد الجولة في 30 ثانية", "From plot to built model, both apps.": "من الأرض إلى النموذج المبني في التطبيقين.",
    "Link ArchiTwin Concept to Revit": "اربط ArchiTwin Concept ببرنامج Revit", "Install REA for Revit; your design follows live in Revit.": "ثبّت REA for Revit ليظهر تصميمك مباشرة في Revit.",
    "What you can do in ArchiTwin Concept": "ما الذي يمكنك فعله في ArchiTwin Concept", "What you can do in ArchiTwin Hub": "ما الذي يمكنك فعله في ArchiTwin Hub", "Open a card to start in the app.": "افتح بطاقة لتبدأ في التطبيق.",
    "Plan": "الباقة", "Covers": "تشمل", "ArchiTwin Concept and ArchiTwin Hub": "ArchiTwin Concept وArchiTwin Hub", "Delete my account": "حذف حسابي",
    "Cloud projects are stored in your account. A project saved in your browser or in a folder on your computer is stored there, not on our server.":
        "تُخزَّن المشاريع السحابية في حسابك. أما المشروع المحفوظ في متصفحك أو في مجلد على جهازك فيُخزَّن هناك وليس على خادمنا.",
    # cards of the home page
    "Bring in a parcel from GIS, CAD or a sketch, with its area, frontage and north.": "أدخل قطعة الأرض من GIS أو CAD أو من رسم، مع مساحتها وواجهتها واتجاه الشمال.", "Plot from GIS or a drawing": "الأرض من GIS أو من رسم",
    "Massing with live numbers": "كتل بأرقام مباشرة", "Push and pull blocks and towers; GFA, coverage, FAR and home counts update as you work.": "ادفع الكتل والأبراج واسحبها؛ وتتحدث المساحة الطابقية ونسبة البناء ومعامل البناء وعدد الوحدات أثناء عملك.",
    "Floor plans with your home sizes": "مخططات طوابق بمساحات وحداتك", "Fit studios to 3-beds of fixed sizes around stair cores, with no dead-end corridors.": "رتّب الوحدات من الاستوديو إلى ثلاث غرف نوم بمساحات ثابتة حول نوى الأدراج، دون ممرات مسدودة.",
    "Daylight, sun and landscape": "الإضاءة الطبيعية والشمس وتنسيق الموقع", "Check sun and shadow, then lay out native planting, paving and open space.": "افحص الشمس والظل، ثم وزّع النباتات المحلية والأرصفة والمساحات المفتوحة.",
    "Rules and accessible routes": "الاشتراطات والمسارات الميسّرة", "Check the design against DBC and IBC rule sets and trace step-free routes.": "افحص التصميم وفق قواعد DBC وIBC وتتبّع المسارات الخالية من الدرجات.",
    "Cost plan and exports": "خطة التكلفة والتصدير", "Get an NRM1 cost plan and data sheet, then export BIM-ready IFC, DXF, Excel and renders.": "احصل على خطة تكلفة NRM1 وورقة بيانات، ثم صدّر IFC وDXF وExcel وصوراً جاهزة لـ BIM.",
    "Open the BIM model in 3D": "افتح نموذج BIM بالأبعاد الثلاثة", "Load IFC or link Autodesk Construction Cloud; select any element to see its properties.": "حمّل IFC أو اربط Autodesk Construction Cloud؛ واختر أي عنصر لترى خصائصه.",
    "Schedules, BOQ and boards": "الجداول وجداول الكميات واللوحات", "Revit-style schedules, bills of quantities, material take-offs and chart boards.": "جداول على نمط Revit وجداول كميات وحصر للمواد ولوحات رسوم بيانية.",
    "4D progress and 5D cost": "تقدم 4D وتكلفة 5D", "Play construction floor by floor and track cost and cash flow against plan.": "شاهد البناء طابقاً بعد طابق وتابع التكلفة والتدفق النقدي مقارنة بالخطة.",
    "Issues and clashes": "الملاحظات والتعارضات", "Find clashes, raise issues with owners and settle them in the decision room.": "اكتشف التعارضات وسجّل الملاحظات مع المسؤولين عنها واحسمها في غرفة القرار.",
    "Walk, fly and guided tours": "المشي والطيران والجولات الموجّهة", "Walk the site at eye level, fly to a unit, or record a tour for a client review.": "امشِ في الموقع بمستوى النظر، أو انتقل إلى وحدة، أو سجّل جولة لمراجعة العميل.",
    "Handover, COBie and GIS": "التسليم وCOBie وGIS", "Tag assets, build the handover pack and COBie workbook, and export to ArcGIS.": "صنّف الأصول وجهّز حزمة التسليم وملف COBie، وصدّر إلى ArcGIS.",
    # pictures, for those who cannot see them
    "A building model is built floor by floor, then a section plane moves through it": "يُبنى نموذج المبنى طابقاً بعد طابق، ثم يمر به مستوى قطع",
    "A camera flies a guided path around the buildings for a walk-through review": "تطير الكاميرا في مسار موجّه حول المباني لمراجعة المشروع", "A duct runs through a beam; the clash pulses and becomes an issue with an owner": "مجرى هواء يخترق كمرة؛ يومض التعارض ويصبح ملاحظة لها مسؤول",
    "A floor plate is split into homes of set sizes around a stair core and corridor": "يُقسم الطابق إلى وحدات بمساحات محددة حول نواة الدرج والممر", "A parcel map; the chosen plot outline draws itself and a pin drops on it": "خريطة قطع أراضٍ؛ تُرسم حدود القطعة المختارة وتُثبت عليها علامة",
    "A schedule fills row by row while a quantities chart builds beside it": "يمتلئ جدول صفاً بعد صف ويُبنى بجانبه رسم بياني للكميات", "An IFC building opens in 3D, one floor is selected with its properties, and a section plane moves through it": "يُفتح مبنى IFC بالأبعاد الثلاثة، ويُختار طابق مع خصائصه، ويمر به مستوى قطع",
    "Assets in the model are tagged and collected into a COBie handover workbook": "تُصنّف الأصول في النموذج وتُجمع في ملف COBie للتسليم", "Massing rises inside the setback while area, coverage, FAR and home counts update": "ترتفع الكتل داخل الارتداد وتتحدث المساحة ونسبة البناء ومعامل البناء وعدد الوحدات",
    "Plot outline, setback line, then massing and a tower rising": "حدود الأرض ثم خط الارتداد ثم الكتل وبرج يرتفع", "Rule checks tick off one by one and a step-free route draws from the gate to the entrance": "تُستكمل فحوص الاشتراطات واحداً بعد آخر ويُرسم مسار خالٍ من الدرجات من البوابة إلى المدخل",
    "The building rises floor by floor against a timeline while the cash-flow curve draws": "يرتفع المبنى طابقاً بعد طابق على خط زمني ويُرسم منحنى التدفق النقدي", "The concept is exported as IFC, DXF, Excel and PDF sheets that fan out from the model": "يُصدَّر التصميم إلى ملفات IFC وDXF وExcel وPDF تتفرع من النموذج",
    "The sun moves across the sky, the building shadow swings and native trees and a path appear": "تتحرك الشمس في السماء ويدور ظل المبنى وتظهر أشجار محلية وممر",
    # small labels on the cards
    "4D progress": "تقدم 4D", "ACC link": "ربط ACC", "BOQ + cost": "الكميات والتكلفة", "BOQ · materials · boards": "الكميات والمواد واللوحات", "Benchmarks": "المؤشرات المرجعية", "COBie handover": "تسليم COBie", "Cash flow": "التدفق النقدي", "Cinematic flight": "طيران سينمائي",
    "Clashes": "التعارضات", "Cost and cash flow": "التكلفة والتدفق النقدي", "Cost plan, data sheet and BIM-ready files": "خطة التكلفة وورقة البيانات وملفات جاهزة لـ BIM", "Coverage": "نسبة البناء", "DBC · IBC rule sets": "قواعد DBC وIBC", "DXF import": "استيراد DXF", "Daylight": "الإضاءة الطبيعية",
    "Decision room": "غرفة القرار", "Fire exits": "مخارج الحريق", "Floor plans": "مخططات الطوابق", "GIS export": "تصدير GIS", "GIS parcels": "قطع أراضٍ من GIS", "Grid": "الشبكة", "Guests": "الضيوف", "Handover pack": "حزمة التسليم", "Homes": "الوحدات", "Height": "الارتفاع", "IFC in 3D": "IFC بالأبعاد الثلاثة",
    "IFC viewer": "عارض IFC", "IFC · DXF · Excel": "IFC وDXF وExcel", "Issues": "الملاحظات", "Issues + clashes": "الملاحظات والتعارضات", "Massing + KPIs": "الكتل والمؤشرات", "NRM1 cost": "تكلفة NRM1", "Parcel boundary, area and frontage": "حدود الأرض ومساحتها وواجهتها", "Parking": "المواقف", "Pavements": "الأرصفة",
    "Planned vs actual": "المخطط والفعلي", "Plot from GIS": "الأرض من GIS", "Push-pull faces": "دفع الأوجه وسحبها", "Renders": "الصور", "Revision report": "تقرير المراجعات", "Rooms": "الغرف", "Rule checks": "فحص الاشتراطات", "Schedules": "الجداول", "Sections": "المقاطع", "Setbacks": "الارتدادات",
    "Stair cores": "نوى الأدراج", "Step-free route": "مسار بلا درجات", "Studio · 1 bed · 2 bed · 3 bed, fitted to the plate": "استوديو وغرفة وغرفتان وثلاث غرف، مرتبة في الطابق", "Sun path": "مسار الشمس", "Towers": "الأبراج", "UAE planting": "نباتات الإمارات", "Unit mix": "توزيع الوحدات", "Walk mode": "وضع المشي",
    "What-if ledger": "سجل «ماذا لو»", "Asset tags, handover pack, GIS": "تصنيف الأصول وحزمة التسليم وGIS",
    # ---------------------------------------------------------------- subscription
    "Subscription active": "الاشتراك سارٍ", "Subscription paused": "الاشتراك متوقف مؤقتاً", "Subscription ended": "انتهى الاشتراك", "Payment failed": "لم تنجح الدفعة", "Update your card": "تحديث بطاقتك", "Manage subscription": "إدارة الاشتراك",
    "Manage subscription (card, invoices, cancel)": "إدارة الاشتراك (البطاقة والفواتير والإلغاء)", "You have cancelled it.": "لقد ألغيته.", "After that your credits count again.": "بعد ذلك يُحتسب رصيدك من جديد.",
    "Paddle could not charge your card and will try again.": "لم تتمكن Paddle من التحصيل من بطاقتك وستحاول مرة أخرى.", "Update your card to keep the subscription.": "حدّث بطاقتك للاحتفاظ بالاشتراك.",
    "Your subscription does not cover the apps at the moment, so your credits count.": "لا يشمل اشتراكك التطبيقين في الوقت الحالي، لذلك يُحتسب رصيدك.", "It does not cover the apps at the moment, so your credits count.": "لا يشمل التطبيقين في الوقت الحالي، لذلك يُحتسب رصيدك.",
    "Open Manage subscription to go on with it or to cancel it.": "افتح إدارة الاشتراك لمتابعته أو إلغائه.", "Your projects are safe.": "مشاريعك محفوظة.", "Your credits count again, and you can subscribe again at any time.": "يُحتسب رصيدك من جديد، ويمكنك الاشتراك مرة أخرى في أي وقت.",
    "Checkout not finished": "لم يكتمل الدفع", "You opened the payment form, and Paddle has not confirmed a payment.": "فتحت نموذج الدفع ولم تؤكد Paddle أي دفعة.", "If you did not pay, nothing was charged.": "إذا لم تدفع، فلم يُحصَّل أي مبلغ.", "Check again": "تحقق مرة أخرى",
    "Thank you": "شكراً لك", "Your subscription is active.": "اشتراكك سارٍ.", "It covers ArchiTwin Concept and ArchiTwin Hub.": "وهو يشمل ArchiTwin Concept وArchiTwin Hub.", "Back to your apps": "العودة إلى تطبيقاتك",
    "No payment found": "لم نجد أي دفعة", "We know of no payment that is being processed.": "لا نعلم بأي دفعة قيد المعالجة.", "Nothing was charged by this page.": "لم تُحصّل هذه الصفحة أي مبلغ.", "Plans and prices": "الباقات والأسعار",
    "Not confirmed yet": "لم يتأكد بعد", "We have no confirmation of a payment yet.": "لم يصلنا تأكيد لأي دفعة بعد.", "If you paid, your subscription appears here by itself; you do not need to pay again.": "إذا دفعت، فسيظهر اشتراكك هنا تلقائياً؛ ولا حاجة إلى الدفع مرة أخرى.",
    "Waiting for Paddle": "في انتظار Paddle", "Paddle does not answer at the moment.": "لا تستجيب Paddle في الوقت الحالي.", "We are waiting for the confirmation of your payment.": "ننتظر تأكيد دفعتك.", "This page looks again by itself.": "تتحقق هذه الصفحة تلقائياً مرة أخرى.",
    "You already have a subscription": "لديك اشتراك بالفعل", "The last payment did not go through.": "لم تنجح آخر دفعة.", "Update your card and the subscription goes on; you do not need a second one.": "حدّث بطاقتك فيستمر الاشتراك؛ لا تحتاج إلى اشتراك ثانٍ.",
    "It is paused.": "وهو متوقف مؤقتاً.", "Open Manage subscription to go on with it; you do not need a second one.": "افتح إدارة الاشتراك لمتابعته؛ لا تحتاج إلى اشتراك ثانٍ.",
    "Payments not available": "الدفع غير متاح", "Payments are not set up on this server yet.": "لم يُضبط الدفع على هذا الخادم بعد.", "Nothing was charged.": "لم يُحصَّل أي مبلغ.", "Try again in a few minutes, or contact us and we will help you subscribe.": "حاول مرة أخرى بعد بضع دقائق، أو راسلنا لنساعدك على الاشتراك.",
    "Nothing to manage yet": "لا شيء لإدارته بعد", "No subscription to manage yet.": "لا يوجد اشتراك لإدارته بعد.", "Your subscription cannot be opened now": "لا يمكن فتح اشتراكك الآن", "Try again in a few minutes.": "حاول مرة أخرى بعد بضع دقائق.",
    "Paddle, our payment provider, does not answer at the moment.": "لا يستجيب مزود الدفع Paddle في الوقت الحالي.", "Unknown plan.": "باقة غير معروفة.", "The yearly plan is not available yet.": "الباقة السنوية غير متاحة بعد.",
    "Paddle returned no checkout link.": "لم تُرجع Paddle رابطاً للدفع.", "Set a default payment link in Paddle (Checkout settings).": "اضبط رابط الدفع الافتراضي في Paddle ‏(Checkout settings).",
    # ---------------------------------------------------------------- deleting the account
    "This is what would be deleted.": "هذا ما سيُحذف.", "Projects in your browser or in a folder on your computer are not touched.": "لا تتأثر المشاريع الموجودة في متصفحك أو في مجلد على جهازك.",
    "Deleting has begun and is not finished.": "بدأ الحذف ولم يكتمل.", "The apps are closed to this account until it is.": "ويبقى التطبيقان مغلقين أمام هذا الحساب حتى يكتمل.", "This is what is left:": "هذا ما تبقى:",
    "They work in these projects of yours, and the projects are deleted for them too:": "يعملون في مشاريعك هذه، وستُحذف لديهم أيضاً:", "Download a copy (ZIP)": "تنزيل نسخة (ZIP)",
    "your name, your email address and your sign-in": "اسمك وعنوان بريدك الإلكتروني وتسجيل دخولك", "There is no running subscription.": "لا يوجد اشتراك قائم.", "Paddle keeps its own invoices.": "تحتفظ Paddle بفواتيرها الخاصة.",
    "Free credits are given once: if you come back with the same sign-in, there are none.": "يُمنح الرصيد المجاني مرة واحدة: إذا عدت بتسجيل الدخول نفسه فلن تحصل عليه.",
    "Type DELETE to confirm.": "اكتب «حذف» أو DELETE للتأكيد.", "This cannot be undone.": "لا يمكن التراجع عن ذلك.", "Keep my account": "الاحتفاظ بحسابي", "Delete account and projects": "حذف الحساب والمشاريع", "What stays after deleting": "ما الذي يبقى بعد الحذف",
    "Nothing was deleted: the word was not typed correctly.": "لم يُحذف شيء: لم تُكتب الكلمة بشكل صحيح.", "Back": "رجوع",
    "We cannot show you what would be deleted there, so nothing can be deleted now.": "لا يمكننا عرض ما سيُحذف هناك، لذلك لا يمكن حذف شيء الآن.",
    "A payment is being processed": "هناك دفعة قيد المعالجة", "Paddle has your payment, but not the subscription yet.": "وصلت دفعتك إلى Paddle ولم يُنشأ الاشتراك بعد.", "Wait a minute, then cancel the subscription before you delete the account.": "انتظر دقيقة، ثم ألغِ الاشتراك قبل حذف الحساب.",
    "Your subscription could not be checked": "تعذر التحقق من اشتراكك", "Your account was not deleted, so that no subscription is left running without it.": "لم يُحذف حسابك حتى لا يبقى اشتراك قائم من دونه.",
    "Your subscription still runs": "اشتراكك لا يزال قائماً", "You can delete your account after that day.": "يمكنك حذف حسابك بعد ذلك اليوم.", "To delete it earlier, ask us to end the subscription now.": "إذا أردت حذفه قبل ذلك، فاطلب منا إنهاء الاشتراك الآن.",
    "Cancel the subscription first": "ألغِ الاشتراك أولاً", "Open Manage subscription and cancel it.": "افتح إدارة الاشتراك وألغِه.", "You can delete your account once the subscription has ended, so that Paddle cannot charge you any more.": "يمكنك حذف حسابك بعد انتهاء الاشتراك، حتى لا تتمكن Paddle من التحصيل منك بعد ذلك.",
    "Your account was not deleted": "لم يُحذف حسابك", "Not finished yet": "لم يكتمل بعد", "Finish deleting": "إكمال الحذف", "Your account stays until that data is deleted too, so that you can finish it.": "يبقى حسابك حتى تُحذف تلك البيانات أيضاً، لتتمكن من إكمال الحذف.",
    "If it does not work, write to us.": "إذا لم ينجح ذلك، فراسلنا.", "Account deleted": "حُذف الحساب", "Your account and your data in both apps were deleted.": "حُذف حسابك وبياناتك في التطبيقين.", "Our privacy page says what stays and for how long.": "توضح صفحة الخصوصية ما الذي يبقى وإلى متى.",
    "Please sign in again": "يرجى تسجيل الدخول مرة أخرى", "Your sign-in has ended or this page was too old.": "انتهى تسجيل دخولك أو أصبحت هذه الصفحة قديمة.", "Nothing was deleted.": "لم يُحذف شيء.",
    # ---------------------------------------------------------------- signing in and out
    "Signed out": "تم تسجيل الخروج", "You are signed out of ArchiTwin Concept and ArchiTwin Hub.": "سُجّل خروجك من ArchiTwin Concept وArchiTwin Hub.", "Sign in again": "تسجيل الدخول مرة أخرى",
    "Sign-in expired": "انتهت مهلة تسجيل الدخول", "Please start again.": "يرجى البدء من جديد.", "Sign-in cancelled": "أُلغي تسجيل الدخول", "Nothing was changed.": "لم يتغير شيء.", "Try again": "حاول مرة أخرى", "Sign-in failed": "لم ينجح تسجيل الدخول",
    "Account disabled": "الحساب موقوف", "Contact support.": "راسل الدعم.",
}
# a figure, date or name stands in each (…); counts are written after a colon, so that no Arabic plural can be wrong
PATTERNS = (
    (r"(\d+) of (\d+) free credits left", "الرصيد المجاني المتبقي: {0} من {1}"), (r"of (\d+) free credits left", "من {0} رصيداً مجانياً"),
    (r"[Ss]ubscription active", "الاشتراك سارٍ"), (r"[Ss]ubscription paused", "الاشتراك متوقف مؤقتاً"), (r"[Pp]ayment failed", "لم تنجح الدفعة"), (r"[Ss]ubscription ends on (.+)", "ينتهي الاشتراك في {0}"),
    (r"[Ss]ubscription active until (.+)", "الاشتراك سارٍ حتى {0}"), (r"Subscription ended on (.+)", "انتهى الاشتراك في {0}"),
    (r"Both apps stay covered until (.+), and nothing more is charged\.", "يبقى التطبيقان مشمولين حتى {0}، ولن يُحصَّل أي مبلغ آخر."), (r"Both apps stay covered until (.+) at the latest\.", "يبقى التطبيقان مشمولين حتى {0} على الأكثر."),
    (r"Both apps stay covered until (.+)\.", "يبقى التطبيقان مشمولين حتى {0}."), (r"You have cancelled it, and it ends on (.+)\.", "لقد ألغيته، وينتهي في {0}."),
    (r"Subscribe monthly", "اشترك شهرياً"), (r"Subscribe monthly \((.+) a month\)", "اشترك شهرياً ({0} في الشهر)"), (r"Subscribe yearly \((.+) a year\)", "اشترك سنوياً ({0} في السنة)"),
    (r"Delete your account - (.+)", "حذف حسابك - {0}"),
    (r"(\d+) cloud projects?, with earlier versions", "المشاريع السحابية، مع إصداراتها السابقة: {0}"), (r"(\d+) projects? in the trash", "المشاريع في سلة المهملات: {0}"),
    (r"(\d+) client links? and (\d+) answers? of clients", "روابط العملاء: {0}، وردود العملاء: {1}"), (r"(\d+) projects? with (\d+) models?, and everything recorded in them", "المشاريع: {0}، والنماذج: {1}، وكل ما سُجّل فيها"),
    (r"(\d+) links? to projects that you gave to other people", "روابط المشاريع التي أعطيتها لآخرين: {0}"), (r"(\d+) projects? of other people: you leave them\.", "مشاريع أشخاص آخرين ستغادرها: {0}."), (r"What you wrote there stays without your name\.", "يبقى ما كتبته هناك من دون اسمك."),
    (r"Other people lose (\d+) projects?", "المشاريع التي سيفقدها أشخاص آخرون: {0}"), (r": (\d+) other (?:person|people)", ": عدد الآخرين {0}"), (r"and (\d+) more", "ومشاريع أخرى: {0}"), (r"your (\d+) credits?", "رصيدك: {0}"),
    (r"(.+) gave no answer", "لم يستجب {0}"), (r"(.+) gave no answer, so nothing was deleted\.", "لم يستجب {0}، لذلك لم يُحذف شيء."), (r"(.+) gave no answer\.", "لم يستجب {0}."), (r"Your data in (.+) is deleted\.", "حُذفت بياناتك في {0}."),
    (r"(\w+) did not confirm the sign-in\.", "لم يؤكد {0} تسجيل الدخول."), (r"Paddle did not .+ \((\d+)\)\.", "لم تُكمل Paddle الطلب ({0})."),
)
KEEP = {"IFC", "DXF", "PDF", "XLSX", "BOQ", "COBie", "DBC · IBC", "4D", "GIS"}
CSS = """
html[dir=rtl] svg{direction:ltr}html[dir=rtl] .erase-box ul{padding-inline:22px 0}
"""
