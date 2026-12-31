"""The privacy page, in English and Arabic side by side, so that one cannot say something the other does not.

It describes what the code does today (audit C13, C22). Whoever changes what is stored, sent or deleted changes this page in
the same commit; tests/test_privacy_page.py ties the figures here to the code. `x` becomes a code word, {x} a setting."""
from __future__ import annotations

import re
from html import escape

CHANGED = ("31 December 2026", "31 ديسمبر 2026")
TITLE = ("Privacy Policy", "سياسة الخصوصية")
DESC = ("What the web versions of ArchiTwin Concept and ArchiTwin Hub store, who else receives data, and what is left after you delete your account.",
        "ما الذي تخزنه نسختا الويب من ArchiTwin Concept وArchiTwin Hub، ومن يتلقى البيانات أيضاً، وما الذي يبقى بعد حذف حسابك.")

# (kind, English, Arabic). Kinds: p, h2, h2#id, li; a list item is (label, text) in each language.
BLOCKS = [
    ("p", "This page says what {business}, registered in {country}, stores when you use the web versions of ArchiTwin Concept and ArchiTwin Hub, who else receives data, and what is left after you delete your account.",
          "توضح هذه الصفحة ما الذي تخزنه {business}، المسجلة في {country}، عند استخدامك نسختي الويب من ArchiTwin Concept وArchiTwin Hub، ومن يتلقى البيانات أيضاً، وما الذي يبقى بعد حذف حسابك."),

    ("h2", "1. What we store", "1. ما الذي نخزنه"),
    ("li", ("Your account", "the name, the email address and the identifier that your sign-in provider gives us. We never receive your password."),
           ("حسابك", "الاسم وعنوان البريد الإلكتروني والمعرّف التي يعطينا إياها مزود تسجيل الدخول. لا نتلقى كلمة مرورك أبداً.")),
    ("li", ("Sign-ins", "the time, your IP address, the type of your browser and a number we give to your browser. The key of your account sign-in is kept only as a SHA-256 hash."),
           ("عمليات تسجيل الدخول", "الوقت وعنوان IP ونوع المتصفح ورقم نعطيه لمتصفحك. ولا يُحفظ مفتاح تسجيل الدخول إلى حسابك إلا على شكل بصمة SHA-256.")),
    ("li", ("Credit ledger", "every credit you receive or use, with the app, the action and the time."),
           ("سجل الرصيد", "كل رصيد تحصل عليه أو تستخدمه، مع التطبيق والإجراء والوقت.")),
    ("li", ("Subscription", "your Paddle customer number and subscription number, the status and the end of the paid period. Your card details never reach our servers."),
           ("الاشتراك", "رقم العميل ورقم الاشتراك لدى Paddle، وحالة الاشتراك ونهاية الفترة المدفوعة. لا تصل بيانات بطاقتك إلى خوادمنا أبداً.")),
    ("li", ("Cloud projects in ArchiTwin Concept", "everything you enter in them, with their pictures, comments and earlier versions, and the language you chose. We also note which account wrote a comment or saved a version, so that a name can be taken out later."),
           ("المشاريع السحابية في ArchiTwin Concept", "كل ما تدخله فيها، مع صورها وتعليقاتها وإصداراتها السابقة، واللغة التي اخترتها. ونسجل أيضاً أي حساب كتب تعليقاً أو حفظ إصداراً، حتى يمكن إزالة الاسم لاحقاً.")),
    ("li", ("Projects in ArchiTwin Hub", "the model files you upload, the data read from them, and what you record there, such as issues, costs and documents. The Hub also keeps a list of who changed or exported what, and when."),
           ("المشاريع في ArchiTwin Hub", "ملفات النماذج التي ترفعها والبيانات المقروءة منها وما تسجله هناك مثل الملاحظات والتكاليف والمستندات. ويحتفظ Hub أيضاً بقائمة بمن غيّر أو صدّر ماذا ومتى.")),
    ("li", ("Server logs", "the account service and ArchiTwin Hub write down each request: the time, the IP address and the web address that was asked for. ArchiTwin Concept writes no such log."),
           ("سجلات الخادم", "تسجل خدمة الحسابات وArchiTwin Hub كل طلب: الوقت وعنوان IP وعنوان الويب المطلوب. ولا يكتب ArchiTwin Concept سجلاً كهذا.")),

    ("h2", "2. Projects you keep on your own computer", "2. المشاريع التي تحتفظ بها على جهازك"),
    ("p", "A project saved in your browser or in a folder on your computer is stored there and not on our server. Some functions still send a part of it: the words of an address search, the area around the plot, the coordinates for ground levels and weather, and the name of the action when a credit is used. The design itself is sent only when you make a cloud copy or send it to ArchiTwin Hub.",
          "المشروع المحفوظ في متصفحك أو في مجلد على جهازك يُخزَّن هناك وليس على خادمنا. ومع ذلك ترسل بعض الوظائف جزءاً منه: كلمات البحث عن عنوان، والمنطقة المحيطة بالأرض، والإحداثيات اللازمة لمناسيب الأرض والطقس، واسم الإجراء عند استخدام رصيد. ولا يُرسل التصميم نفسه إلا عندما تنشئ نسخة سحابية أو ترسله إلى ArchiTwin Hub."),

    ("h2", "3. Who can see your projects", "3. من يمكنه رؤية مشاريعك"),
    ("p", "A cloud project is open only to you until you share it.", "المشروع السحابي متاح لك وحدك حتى تشاركه."),
    ("li", ("People you invite", "can read the whole project with its money figures and copy it into their own account. If you let them edit, they can also change it and go back to earlier versions. If you remove somebody, a copy they made stays with them. People in a project see each other's names and who has it open."),
           ("من تدعوهم", "يمكنهم قراءة المشروع كاملاً مع أرقامه المالية ونسخه إلى حساباتهم. وإذا سمحت لهم بالتعديل، يمكنهم أيضاً تغييره والرجوع إلى الإصدارات السابقة. وإذا أزلت شخصاً، تبقى معه النسخة التي أنشأها. ويرى المشاركون في المشروع أسماء بعضهم ومن يفتحه الآن.")),
    ("li", ("Client report links", "are public to anyone who has the address: no account is needed, and the link can be passed on. We ask search engines not to list them. A link ends after {share_days} days, or earlier when you stop it, delete the project or mark it confidential. We keep the pages of the report, how often and when it was last opened, and the name, choice and comment that a client sends."),
           ("روابط تقارير العملاء", "متاحة لكل من لديه العنوان: لا حاجة إلى حساب، ويمكن تمرير الرابط إلى غيره. ونطلب من محركات البحث عدم إدراجها. ينتهي الرابط بعد {share_days} يوماً، أو قبل ذلك عندما توقفه أو تحذف المشروع أو تجعله سرياً. ونحتفظ بصفحات التقرير وعدد مرات فتحه وآخر مرة فُتح فيها، وبالاسم والاختيار والتعليق الذي يرسله العميل.")),
    ("li", ("Links to a project in ArchiTwin Hub", "work the same way: anyone with the address can look at that project until the date you chose, at most {hub_link_days} days. We count how often the link was opened."),
           ("روابط المشاريع في ArchiTwin Hub", "تعمل بالطريقة نفسها: يمكن لكل من لديه العنوان مشاهدة ذلك المشروع حتى التاريخ الذي اخترته، بحد أقصى {hub_link_days} يوماً. ونحسب عدد مرات فتح الرابط.")),
    ("li", ("A design you send to ArchiTwin Hub", "is copied into the Hub project you choose, with its figures, your prices and the profit. People who can open that project see the design; only its editors and admins see the money. The copy stays there when you change or delete the project in ArchiTwin Concept. A confidential project can only be sent to a Hub project that is marked confidential."),
           ("التصميم الذي ترسله إلى ArchiTwin Hub", "يُنسخ إلى مشروع Hub الذي تختاره، مع أرقامه وأسعارك والربح. يرى التصميمَ كل من يستطيع فتح ذلك المشروع، ولا يرى الأموال إلا محرروه ومديروه. وتبقى النسخة هناك عند تغيير المشروع أو حذفه في ArchiTwin Concept. ولا يمكن إرسال مشروع سري إلا إلى مشروع Hub محدد على أنه سري.")),
    ("li", ("Your firm in ArchiTwin Hub", "other people in the same firm, and guests of a project, see it according to their role."),
           ("شركتك في ArchiTwin Hub", "يرى الأشخاص الآخرون في الشركة نفسها وضيوف المشروع محتواه بحسب أدوارهم.")),
    ("li", ("Confidential projects in ArchiTwin Concept", "are open only to their owner. Marking a project confidential removes the people you invited and ends its invite links and client links."),
           ("المشاريع السرية في ArchiTwin Concept", "متاحة لمالكها وحده. وجعل المشروع سرياً يزيل من دعوتهم وينهي روابط الدعوة وروابط العملاء.")),
    ("li", ("Whoever runs our server", "can technically reach what is stored on it. Projects are not encrypted with a key of your own."),
           ("من يشغّل خادمنا", "يمكنه تقنياً الوصول إلى ما هو مخزن عليه. فالمشاريع ليست مشفرة بمفتاح خاص بك.")),

    ("h2", "4. How long we keep it", "4. مدة الاحتفاظ بالبيانات"),
    ("li", ("Trash", "a deleted project in ArchiTwin Concept can be restored for {trash_days} days. After that it is removed the next time you open the trash or delete another project."),
           ("سلة المهملات", "يمكن استعادة المشروع المحذوف في ArchiTwin Concept خلال {trash_days} يوماً. وبعد ذلك يُزال في المرة التالية التي تفتح فيها سلة المهملات أو تحذف مشروعاً آخر.")),
    ("li", ("Earlier versions", "up to {versions} versions of each project in ArchiTwin Concept. They are not removed when the project is deleted, only when you delete your account."),
           ("الإصدارات السابقة", "ما يصل إلى {versions} إصداراً لكل مشروع في ArchiTwin Concept. ولا تُزال عند حذف المشروع، بل عند حذف حسابك فقط.")),
    ("li", ("Projects deleted in ArchiTwin Hub", "their records and files are removed at once. There is no trash in the Hub."),
           ("المشاريع المحذوفة في ArchiTwin Hub", "تُزال سجلاتها وملفاتها فوراً. ولا توجد سلة مهملات في Hub.")),
    ("li", ("Backups", "the last {backup_nights} nightly copies, the last {backup_full} full copies and the last {backup_update} copies made before an update. Something you delete stays in them until newer copies take their place. An encrypted copy may also be kept in a second place."),
           ("النسخ الاحتياطية", "آخر {backup_nights} نسخة ليلية، وآخر {backup_full} نسخ كاملة، وآخر {backup_update} نسخ أُنشئت قبل التحديثات. ويبقى ما تحذفه فيها حتى تحل محلها نسخ أحدث. وقد تُحفظ أيضاً نسخة مشفرة في مكان ثانٍ.")),
    ("li", ("Sign-ins, credit ledger and logs", "we have not set a date after which these are removed."),
           ("عمليات تسجيل الدخول وسجل الرصيد والسجلات", "لم نحدد تاريخاً تُزال بعده.")),

    ("h2", "5. Who else receives data", "5. من يتلقى البيانات أيضاً"),
    ("li", ("Oracle Cloud", "runs our server, in a data centre in Dubai, United Arab Emirates. Everything named above is stored there."),
           ("Oracle Cloud", "تستضيف خادمنا في مركز بيانات في دبي بالإمارات العربية المتحدة. ويُخزَّن هناك كل ما ذُكر أعلاه.")),
    ("li", ("Google, Microsoft, Facebook or GitHub", "only the one you sign in with. It learns that you sign in to ArchiTwin and gives us your name, your email address and an identifier."),
           ("Google أو Microsoft أو Facebook أو GitHub", "فقط المزود الذي تسجل الدخول به. فهو يعلم أنك تسجل الدخول إلى ArchiTwin ويعطينا اسمك وعنوان بريدك الإلكتروني ومعرّفاً.")),
    ("li", ("Paddle", "sells the subscription as Merchant of Record. When you subscribe we send it your name, your email address, your account number and the plan. The payment form comes from Paddle, so it also sees your IP address and your browser."),
           ("Paddle", "تبيع الاشتراك بصفتها التاجر المسجل. عند اشتراكك نرسل إليها اسمك وعنوان بريدك الإلكتروني ورقم حسابك والباقة. ويأتي نموذج الدفع من Paddle، لذلك ترى أيضاً عنوان IP ومتصفحك.")),
    ("h3#maps", "Maps, places and weather in ArchiTwin Concept", "الخرائط والأماكن والطقس في ArchiTwin Concept"),
    ("li", ("Map pictures", "come from OpenStreetMap, `tile.openstreetmap.org`. Your browser loads them directly, so OpenStreetMap sees your IP address, your browser and which part of the map you look at."),
           ("صور الخريطة", "تأتي من OpenStreetMap عبر `tile.openstreetmap.org`. يحمّلها متصفحك مباشرة، لذلك يرى OpenStreetMap عنوان IP ومتصفحك والجزء الذي تشاهده من الخريطة.")),
    ("li", ("Address search", "goes from our server to Nominatim, a service of OpenStreetMap. It receives the words you type, not your IP address and not your name."),
           ("البحث عن عنوان", "ينتقل من خادمنا إلى Nominatim، وهي خدمة تابعة لـ OpenStreetMap. وتتلقى الكلمات التي تكتبها، وليس عنوان IP ولا اسمك.")),
    ("li", ("Roads and buildings around the plot", "are asked by our server from the Overpass servers `overpass-api.de` or `overpass.kumi.systems`. They receive the corners of the area."),
           ("الطرق والمباني حول الأرض", "يطلبها خادمنا من خادمي Overpass وهما `overpass-api.de` أو `overpass.kumi.systems`. ويتلقيان زوايا المنطقة.")),
    ("li", ("Ground levels and past weather", "are asked by our server from Open-Meteo. It receives coordinates on and around the plot. Our server keeps the weather of a place for later use, without a name."),
           ("مناسيب الأرض والطقس السابق", "يطلبها خادمنا من Open-Meteo. وتتلقى إحداثيات على الأرض وحولها. ويحتفظ خادمنا ببيانات طقس المكان لاستخدامها لاحقاً دون أي اسم.")),
    ("h3#ai", "AI and Revit", "الذكاء الاصطناعي وRevit"),
    ("li", ("AI providers", "receive nothing from the web versions of ArchiTwin Concept and ArchiTwin Hub. AI is part of the desktop version; on our server no AI provider is connected."),
           ("مزودو الذكاء الاصطناعي", "لا يتلقون شيئاً من نسختي الويب من ArchiTwin Concept وArchiTwin Hub. فالذكاء الاصطناعي جزء من نسخة سطح المكتب، ولا يوجد مزود ذكاء اصطناعي متصل بخادمنا.")),
    ("li", ("REA for Revit", "exchanges your design with your browser on your own computer. It asks our server for a newer version at most every {revit_hours} hours, so your IP address appears in the server log."),
           ("REA for Revit", "يتبادل تصميمك مع متصفحك على جهازك نفسه. ويسأل خادمنا عن إصدار أحدث مرة كل {revit_hours} ساعة على الأكثر، لذلك يظهر عنوان IP في سجل الخادم.")),

    ("h2", "6. Cookies and what your browser keeps", "6. ملفات تعريف الارتباط وما يحتفظ به متصفحك"),
    ("p", "We use these cookies only. All of them are needed for signing in.", "نستخدم ملفات تعريف الارتباط التالية فقط، وكلها لازمة لتسجيل الدخول."),
    ("li", ("`rea_session`", "keeps you signed in to both apps. It ends {session_days} days after your last visit, at the latest {session_max} days after you signed in."),
           ("`rea_session`", "يبقيك مسجل الدخول في التطبيقين. وينتهي بعد {session_days} يوماً من آخر زيارة، أو بعد {session_max} يوماً من تسجيل الدخول كحد أقصى.")),
    ("li", ("`rea_device`", "a number for your browser, kept for {device_years} years. With it we limit how many accounts get free credits from one browser."),
           ("`rea_device`", "رقم لمتصفحك يُحفظ لمدة {device_years} سنة. ونحدّ به عدد الحسابات التي تحصل على رصيد مجاني من متصفح واحد.")),
    ("li", ("`rea_login`", "ties a sign-in to the browser that started it. It lasts {login_minutes} minutes."),
           ("`rea_login`", "يربط عملية تسجيل الدخول بالمتصفح الذي بدأها. ويستمر {login_minutes} دقائق.")),
    ("li", ("`session_id`", "keeps you signed in to ArchiTwin Hub for {hub_hours} hours. People who open a Hub project link get it too."),
           ("`session_id`", "يبقيك مسجل الدخول في ArchiTwin Hub لمدة {hub_hours} ساعة. ويحصل عليه أيضاً من يفتح رابط مشروع في Hub.")),
    ("p", "Your browser also remembers settings for itself: the language, the name you show, the last view of a project, your favourites and the address of an AI program on your own computer. Projects you save in this browser are kept there as well.",
          "ويتذكر متصفحك أيضاً إعدادات لنفسه: اللغة، والاسم الذي تعرضه، وآخر عرض للمشروع، والمفضلة، وعنوان برنامج ذكاء اصطناعي على جهازك. وتُحفظ فيه كذلك المشاريع التي تختار حفظها في هذا المتصفح."),

    ("h2", "7. What we do not collect", "7. ما الذي لا نجمعه"),
    ("li", ("No tracking", "we use no analytics, no advertising and no tracking cookies."), ("لا تتبع", "لا نستخدم أدوات تحليل ولا إعلانات ولا ملفات تعريف ارتباط للتتبع.")),
    ("li", ("No passwords and no card numbers", "these stay with your sign-in provider and with Paddle."), ("لا كلمات مرور ولا أرقام بطاقات", "فهي تبقى لدى مزود تسجيل الدخول ولدى Paddle.")),
    ("li", ("No position of your device", "you choose the place on the map yourself. We do not ask your browser where you are."), ("لا موقع لجهازك", "تختار المكان على الخريطة بنفسك. ولا نسأل متصفحك عن مكانك.")),
    ("li", ("No sale of data", "we do not sell your data, and we do not give your projects to advertisers."), ("لا بيع للبيانات", "لا نبيع بياناتك ولا نعطي مشاريعك للمعلنين.")),

    ("h2#delete", "8. Delete your account, and what stays", "8. حذف حسابك وما الذي يبقى"),
    ("p", "Sign in, open [your account] and press Delete my account. The page that opens lists what would go: your projects, the projects that other people work in with you, your links and your credits. You can download a copy of your projects there. Nothing is deleted until you type the word it asks for. After that it cannot be undone.",
          "سجّل الدخول وافتح [حسابك] واضغط على حذف حسابي (Delete my account). تعرض الصفحة التي تُفتح ما سيُحذف: مشاريعك، والمشاريع التي يعمل فيها آخرون معك، وروابطك ورصيدك. ويمكنك تنزيل نسخة من مشاريعك منها. ولا يُحذف شيء حتى تكتب الكلمة المطلوبة. وبعد ذلك لا يمكن التراجع."),
    ("p", "While a subscription runs, the account cannot be deleted. This also holds when you have cancelled it and its last day has not come yet, so that Paddle cannot charge an account that no longer exists. Write to us if you want it to end earlier.",
          "لا يمكن حذف الحساب ما دام الاشتراك قائماً. وينطبق ذلك أيضاً إذا ألغيته ولم يحن يومه الأخير بعد، حتى لا تستطيع Paddle تحصيل مبلغ من حساب لم يعد موجوداً. راسلنا إذا أردت إنهاءه قبل ذلك."),
    ("p", "This is removed at once:", "يُزال ما يلي فوراً:"),
    ("li", ("Your account", "your name, your email address, the link to your sign-in provider, your credit ledger, and the times, IP addresses and browser types of your sign-ins. All sign-ins end."),
           ("حسابك", "اسمك وعنوان بريدك الإلكتروني والارتباط بمزود تسجيل الدخول وسجل رصيدك، وأوقات تسجيل دخولك وعناوين IP وأنواع المتصفحات الخاصة بها. وتنتهي جميع عمليات تسجيل الدخول.")),
    ("li", ("ArchiTwin Concept", "your cloud projects, also for the people you shared them with, trash, earlier versions, invite links, client links with their answers, and your place in other people's projects."),
           ("ArchiTwin Concept", "مشاريعك السحابية، ولمن شاركتها معهم أيضاً، وسلة المهملات والإصدارات السابقة وروابط الدعوة وروابط العملاء مع ردودها، ومشاركتك في مشاريع الآخرين.")),
    ("li", ("ArchiTwin Hub", "your user, your sign-ins and your place in other firms. Your own firm goes with all its projects, uploaded files and links, also for its guests and members. Only if it is also the own firm of somebody else does it stay, with its projects."),
           ("ArchiTwin Hub", "مستخدمك وعمليات تسجيل دخولك ومكانك في الشركات الأخرى. وتُحذف شركتك مع جميع مشاريعها وملفاتها المرفوعة وروابطها، ولضيوفها وأعضائها أيضاً. ولا تبقى مع مشاريعها إلا إذا كانت أيضاً الشركة الأصلية لشخص آخر.")),
    ("p", "The account service asks both apps to do this through `/internal/delete-user`. If one of them does not answer, your account stays closed but is not removed yet, and the page lets you finish the deletion.",
          "تطلب خدمة الحسابات ذلك من التطبيقين عبر `/internal/delete-user`. وإذا لم يستجب أحدهما، يبقى حسابك مغلقاً لكنه لا يُزال بعد، وتتيح لك الصفحة إكمال الحذف."),
    ("p", "This stays:", "ويبقى ما يلي:"),
    ("li", ("What you wrote in other people's projects", "your comments and the versions you saved stay there, under the words Former member in ArchiTwin Concept and deleted user in ArchiTwin Hub. Names that you or others typed into a text or a title stay as they were typed. Copies that others made of your projects stay too."),
           ("ما كتبته في مشاريع الآخرين", "تبقى تعليقاتك والإصدارات التي حفظتها هناك باسم «عضو سابق» (Former member) في ArchiTwin Concept و«deleted user» في ArchiTwin Hub. وتبقى الأسماء التي كتبتها أنت أو غيرك داخل نص أو عنوان كما كُتبت. وتبقى أيضاً النسخ التي أنشأها الآخرون من مشاريعك.")),
    ("li", ("A mark for the free credits", "free credits are given once for each sign-in. If you had them, we keep a keyed hash of your sign-in provider and your identifier there. Nobody can read your name or your address from it. It only tells us, if you come back with the same sign-in, that the free credits were given before."),
           ("علامة للرصيد المجاني", "يُمنح الرصيد المجاني مرة واحدة لكل تسجيل دخول. إذا حصلت عليه، نحتفظ ببصمة مشفرة بمفتاح لمزود تسجيل الدخول ولمعرّفك لديه. ولا يمكن لأحد أن يقرأ منها اسمك أو عنوانك. وهي تخبرنا فقط، إذا عدت بتسجيل الدخول نفسه، أن الرصيد المجاني مُنح من قبل.")),
    ("li", ("Numbers without your name", "your account number with your Paddle customer number and subscription number, so that a payment that arrives late is stopped, and the number of your browser from `rea_device`, no longer tied to an account."),
           ("أرقام بلا اسمك", "رقم حسابك مع رقم العميل ورقم الاشتراك لدى Paddle، حتى يوقَف أي دفع يصل متأخراً، ورقم متصفحك من `rea_device` دون ارتباط بأي حساب.")),
    ("li", ("Backups and server logs", "as described in section 4. If we have to go back to a backup, what you deleted since then is in it again, and we delete it once more."), ("النسخ الاحتياطية وسجلات الخادم", "كما هو موضح في القسم 4. وإذا اضطررنا إلى استعادة نسخة احتياطية، يعود فيها ما حذفته منذ ذلك الحين، فنحذفه مرة أخرى.")),
    ("li", ("Paddle and your sign-in provider", "keep their own records. Ask them directly."), ("Paddle ومزود تسجيل الدخول", "يحتفظان بسجلاتهما الخاصة. اسألهما مباشرة.")),
    ("p", "Projects in your browser or in a folder on your computer are yours to delete there.", "أما المشاريع الموجودة في متصفحك أو في مجلد على جهازك فتحذفها أنت من هناك."),

    ("h2", "9. Contact", "9. التواصل"),
    ("p", "To ask what we store about you, to have it corrected, or for help with deleting it, write to {contact}.",
          "لمعرفة ما نخزنه عنك أو لتصحيحه أو للمساعدة في حذفه، راسلنا على {contact}."),
]

# figures that live in other parts of the platform; tests/test_privacy_page.py compares them with that code
FACTS = {"share_days": 30, "hub_link_days": 90, "trash_days": 30, "versions": 20, "backup_nights": 14, "backup_full": 2, "backup_update": 6,
         "revit_hours": 12, "device_years": 2, "login_minutes": 10, "hub_hours": 12}


def _inline(text: str, values: dict, account: str) -> str:
    out = escape(text, quote=False)
    out = re.sub(r"`([^`]+)`", r'<code dir="ltr">\1</code>', out)
    out = re.sub(r"\[([^\]]+)\]", lambda m: f'<a href="{account}">{m.group(1)}</a>', out)
    return re.sub(r"\{(\w+)\}", lambda m: str(values[m.group(1)]), out)


def body(lang: str, values: dict) -> str:
    """The inside of the page: heading, date and all blocks in one language. values: ready HTML for {business}, {country}, {contact} and figures."""
    at, account = (2 if lang == "ar" else 1), ("/?lang=ar" if lang == "ar" else "/")
    i = 1 if lang == "ar" else 0
    changed = ("آخر تغيير: " if lang == "ar" else "Last changed: ") + CHANGED[i]
    out, listing = [f"<h1>{TITLE[i]}</h1>", f'<p class="note">{changed}</p>'], False
    for b in BLOCKS:
        kind, _, anchor = b[0].partition("#")
        if listing != (kind == "li"):
            out.append("</ul>" if listing else "<ul>")
            listing = not listing
        if kind == "li":
            label, text = b[at]
            out.append(f"<li><strong>{_inline(label, values, account)}{':' }</strong> {_inline(text, values, account)}</li>")
        else:
            out.append(f'<{kind}{f" id={chr(34)}{anchor}{chr(34)}" if anchor else ""}>{_inline(b[at], values, account)}</{kind}>')
    if listing:
        out.append("</ul>")
    return "\n".join(out)
