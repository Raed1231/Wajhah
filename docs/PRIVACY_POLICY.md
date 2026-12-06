<!--
مسودة. قبل النشر:
1. عبّئ كل ما بين [ ]: اسم الجهة المسؤولة، بريد التواصل، تاريخ السريان، مزوّد الاستضافة وقاعدة البيانات.
2. مزوّد الذكاء الاصطناعي: بحسب شروط Gemini API وقت كتابة هذه المسودة، المستوى المجاني (Unpaid Services) يسمح لـ Google
   باستخدام ما يُرسل لتحسين منتجاتها، والمستوى المدفوع لا يسمح بذلك. راجع الشروط الحالية، واختر: المستوى المدفوع، أو أبقِ الفقرة 5.2
   كما هي. وعند تغيير المزوّد (OpenAI / Claude) تُحدَّث الفقرة 5.
3. تُنشر على رابط عام (مثلًا صفحة في موقع وجهة) لأن متجر Chrome يطلب رابطًا، ويُطابق نصّها ما في شاشة الموافقة في الإضافة.
كُتبت من الكود كما هو في 28 نوفمبر 2026 (backend/, extension/). إذا تغيّر ما يُرسل أو يُحفظ، تُحدَّث هذه الصفحة معه.
-->

# سياسة الخصوصية — وجهة

**تاريخ السريان:** [تاريخ السريان]
**الجهة المسؤولة:** [اسم الجهة المسؤولة] — للتواصل: [البريد الإلكتروني للتواصل]

وجهة تساعدك تعرف الجهة الحكومية المناسبة لشكواك، وترشدك في نموذج الجهة نفسها. **وجهة لا تقدّم أي شكوى أو طلب نيابة عنك**: أنت
من يعبّئ ويرفق ويرسل.

## 1. موقع وجهة

**ما يُرسل عند تحليل شكواك:** نص الشكوى الذي تكتبه، والمحادثة التي تلحقها، وأي ملف ترفقه (صورة أو PDF). تذهب إلى خادم وجهة ثم إلى
مزوّد الذكاء الاصطناعي (الفقرة 5) لتحديد الجهة والخدمة المناسبة.

**ما يُحفظ:** لا تحفظ وجهة نص شكواك ولا ملفاتك على خوادمها، إلا إذا اخترت أنت حفظ الطلب في حسابك (الفقرة التالية). سياق المحادثة
يبقى في صفحة متصفحك فقط (في رمز موقَّع)، ويضيع عند إغلاق الصفحة. الملفات تُقرأ في الذاكرة وقت التحليل ولا تُخزَّن أبدًا.

**الحساب (اختياري):** إذا أنشأت حسابًا نحفظ: الاسم، البريد الإلكتروني، رقم الجوال، الفئة (مواطن، مقيم، زائر، حاج)، وكلمة المرور
**مشفّرة تشفيرًا لا يُعكس** (scrypt). رمز التحقق يُرسل إلى بريدك، ويُحفظ مشفّرًا وينتهي بعد 10 دقائق. تستطيع تعديل بياناتك، وحذف
حسابك نهائيًا من صفحة الحساب (بكلمة المرور)؛ الحذف يزيل الحساب وكل جلسات الدخول وكل الشكاوى المحفوظة فيه.

**كلمة المرور:** تستطيع إعادة تعيينها برمز من 6 أرقام يُرسل إلى بريدك المسجل (صالح 10 دقائق ولمرة واحدة، و5 محاولات كحد أعلى)،
وإعادة التعيين تُنهي كل جلسات الدخول. وتستطيع تغييرها من صفحة الحساب بكلمة المرور الحالية، فتُنهى جلساتك على الأجهزة الأخرى.

**حفظ الطلب في حسابك (اختياري، بضغطة منك فقط):** بعد التوجيه تستطيع حفظ الطلب لمتابعته، وتُعرض عليك قبل الحفظ كل البيانات التي
ستُحفظ: وصف الشكوى، والنص الرسمي إن أنشأته، والجهة والخدمة، وتاريخ الحفظ، والحالة. **المرفقات لا تُحفظ.** يُحفظ الوصف والنص الرسمي
**مشفّرين** (AES-256) ولا يراهما غيرك. تستطيع لاحقًا تسجيل تاريخ تقديم الشكوى لدى الجهة ورقمها المرجعي وتحديث حالتها بنفسك؛ وجهة لا
تتصل بموقع الجهة ولا تطّلع على حالة طلبك هناك. تستطيع حذف أي شكوى محفوظة في أي وقت، فتُحذف بكل ما فيها.

## 2. إضافة المتصفح «وجهة — مرشد تعبئة النموذج»

**أين تعمل:** فقط على مواقع الجهات التي تغطيها وجهة: tawasul.moe.gov.sa، و937.moh.gov.sa، وselfservice.hrsd.gov.sa،
وmisa.gov.sa، وinvestsaudi.sa، وe.gmedia.gov.sa، وعلى موقع وجهة نفسه لاستلام شكواك منه. لا تقرأ أي موقع آخر.

**متى تقرأ الصفحة:** بعد موافقتك في شاشة «ماذا يُرسَل؟»، وعندما تضغط «حلّل»، أو تلقائيًا إذا انتقلت إلى صفحة جديدة بعد أول تحليل
(تستطيع إيقاف «تابعني تلقائيًا»).

**ما يُرسل إلى خادم وجهة ثم إلى مزوّد الذكاء الاصطناعي:**
- عناوين الحقول وأنواعها، وهل هي إلزامية أو معبّأة (لا قيمتها)، وخيارات القوائم.
- نصوص العناوين والأزرار والروابط ورسائل التنبيه الظاهرة في الصفحة.
- عنوان الصفحة **بدون** ما بعد علامتي ؟ و#.
- نص شكواك في خانة الإضافة، وسؤالك إن سألت، وفئتك إن اخترتها.

**ما لا يُرسل:** ما كتبته داخل حقول نموذج الجهة، وما اخترته من القوائم (إلا ما في الفقرة 3 إذا فعّلت «ساعد غيرك»)، وكلمات المرور، والملفات.

**الحجب التلقائي قبل الإرسال:** تُحجب من نصوص الصفحة الأرقام الطويلة (8 أرقام فأكثر: هوية، جوال، آيبان)، والبريد الإلكتروني.
**لا يمكن حجب الأسماء**: قد يظهر اسمك إذا كانت الصفحة تعرضه بعد تسجيل الدخول.

**ما يُحفظ في متصفحك فقط:** نص شكواك وإعداداتك وموافقتك، ورقم عشوائي يميّز هذا التثبيت. لا يُرسل الرقم العشوائي إلا إذا فعّلت
«ساعد غيرك» (الفقرة 3). تستطيع سحب موافقتك من إعدادات الإضافة في أي وقت.

**التعبئة:** الإضافة لا تكتب في أي حقل إلا بزر تضغطه أنت، ولا تكتب أبدًا في حقول بياناتك الشخصية ولا كلمات المرور ولا المرفقات،
ولا تضغط زر الإرسال أو الحفظ.

## 3. «ساعد غيرك» (اختياري، مطفأ افتراضيًا)

إذا فعّلته، تحفظ وجهة **شكل** صفحات نموذج الجهة ليُرشَد غيرك بشكل أدق: عناوين الحقول وأنواعها وهل هي إلزامية، وخيارات القوائم،
وأسماء أقسام النموذج، وعنوان الصفحة بدون ؟ و#، والزر الذي ضغطته للوصول من صفحة إلى التي بعدها.

- إذا اخترت من قائمة فظهرت حقول جديدة، يُرسل ويُحفظ **الخيار الذي اخترته في تلك القائمة وأسماء الحقول التي ظهرت** (مثل: «فرد» في «نوع المخالف» يطلب «رقم الهوية»)،
  لتعرف وجهة مسبقًا ما يطلبه كل خيار. لا يُرسل الخيار إذا لم يغيّر النموذج، ولا يُرسل أبدًا من القوائم الشخصية (الجنس، الجنسية،
  الحالة الاجتماعية، الديانة، العمر).
- في المواقع المبنية بأداة نماذج معروفة (حاليًا Form.io)، تقرأ الإضافة **تعريف النموذج** الموجود في الصفحة (الحقول، والقوائم،
  وأي خيار يُظهر أي حقول) وتُرسله. هذا وصف النموذج نفسه، لا ما كتبته أو اخترته، ولا تُغيّر الإضافة شيئًا في الصفحة بقراءته.
- **لا يُحفظ أبدًا** ما كتبته في الحقول، ولا نص شكواك، ولا سؤالك.
- بدل الرقم العشوائي للتثبيت يُحفظ **رمز مشتق منه بمفتاح سري** (hash)، فقط لنعرف أن أكثر من مستخدم رأى الشكل نفسه. لا يرتبط
  هذا الرمز باسمك ولا بحسابك.
- لا يُعرض أي شكل محفوظ للآخرين إلا بعد أن يراه عدد من التثبيتات المختلفة.
- النسخ السابقة من شكل النموذج تبقى محفوظة، ويُعرض أحدث نسخة مؤكدة.
- تستطيع إيقافه في أي وقت من إعدادات الإضافة. ولأن المحفوظ لا يرتبط بك، لا نستطيع تحديد ما ساهمت به لحذفه.

## 4. السجلات والحماية

- يسجّل الخادم لكل طلب: رقمًا عشوائيًا للطلب، والمسار، والنتيجة، والمدة، وعدد محاولات الذكاء الاصطناعي. **لا يسجّل نص الشكوى ولا
  محتوى الصفحات.**
- عنوان IP يُستخدم **في الذاكرة فقط** لتحديد عدد الطلبات في الدقيقة، ولا يُكتب في قاعدة بيانات.
- مزوّد الاستضافة [مزوّد الاستضافة] قد يحتفظ بسجلاته الخاصة (مثل عنوان IP) بحسب سياسته: [مدة احتفاظه بالسجلات].

## 5. من يستقبل بياناتك

1. **خادم وجهة** المستضاف لدى [مزوّد الاستضافة]، وقاعدة الحسابات لدى [مزوّد قاعدة البيانات].
2. **مزوّد الذكاء الاصطناعي: Google (Gemini API)**، يستقبل ما في الفقرتين 1 و2 لتحليله. [إن بقي المستوى المجاني:] بحسب شروط
   Google، قد تستخدم Google ما يُرسل إليها لتحسين منتجاتها، وقد يطّلع عليه مراجعون لديها؛ لذلك لا تكتب في شكواك ما لا تريد مشاركته.
3. **البريد الإلكتروني:** رمز التحقق يُرسل عبر [مزوّد البريد].

لا نبيع بياناتك، ولا نستخدمها للإعلانات.

## 6. التواصل والتغييرات

لأي سؤال أو طلب يخص بياناتك: [البريد الإلكتروني للتواصل]. إذا تغيّر ما نجمعه أو نرسله نحدّث هذه الصفحة وتاريخها، وتطلب الإضافة
موافقتك من جديد إذا تغيّر ما تُرسله.

---

# Privacy policy — Wajhah (English summary)

**Effective:** [effective date] · **Controller:** [responsible entity] · **Contact:** [contact e-mail]

Wajhah finds the right Saudi government authority for a complaint and guides you through that authority's own form. **It never submits
anything for you.**

- **Website:** your complaint text, follow-up messages and attachments are sent to Wajhah's server and to the AI provider for analysis.
  They are not stored on Wajhah's servers unless you choose to save a request to your account; the conversation lives in a signed
  token in your browser page. Optional account: name, e-mail, phone, user type, scrypt-hashed password; you can delete the account
  (with all sessions and saved complaints) from the account page. Password reset uses a 6-digit e-mail code (10 minutes, single use,
  5 attempts) and signs out every session. **Saved requests (opt-in, one press, after seeing what is stored):** the complaint
  description, the formal text if made, the authority and service, the save date and a status you update yourself; the description
  and text are encrypted (AES-256); attachments are never saved; you can delete a saved complaint at any time.
- **Extension:** runs only on the covered authorities' sites and the Wajhah site. After your consent, when you press «حلّل» (or
  automatically on a new page after the first analysis), it sends field labels and types, required/filled flags (never values), list
  choices, visible headings, button/link/alert texts, the page address without query or fragment, and your complaint text and
  question. It never sends what you typed into the form, your list picks (except as below), passwords or files. Long numbers (8+ digits) and e-mail addresses are masked
  first; **names cannot be masked**. It fills a field only when you press a button, never personal fields, passwords or attachments,
  and never presses submit or save.
- **"Help others" (opt-in, off by default):** stores the form's *shape* only (labels, types, required flags, choices, section names,
  page address, the link pressed to get there) with a keyed hash of a random install id — never your input, complaint or question.
  When picking a list choice brings up new fields, that choice and the new fields' labels are kept, so Wajhah knows what each choice
  asks for; never for lists about you (gender, nationality, marital status, religion, age). On sites built with a known form library
  (Form.io for now) the form's own definition in the page is read and sent: the form's description, not your input, and reading it
  changes nothing on the page.
  Shown to others only after several different installs saw it. Not linked to you, so contributions cannot be singled out for deletion.
- **Logs:** request id, path, status, timings and AI attempt count; no complaint or page content. IP addresses are used in memory for
  rate limiting only. The hosting provider may keep its own logs.
- **Recipients:** Wajhah's server ([hosting provider]), the accounts database ([database provider]), the AI provider (Google Gemini
  API — [on the free tier Google may use submitted content to improve its products]), and [e-mail provider] for verification codes.
  No sale of data, no advertising.
