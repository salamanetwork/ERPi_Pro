# تحديث v2.6.2


## 0. خط الأساس الحالي — `v2.11.0` (2026-11-28)
- **الإصدار المعتمد:** `v2.11.0` (29 عقد وموديول متوافقين بالكامل عبر `manage.py audit_modules`).
- **الطباعة متعددة اللغات وهوية الشركة:** دعم طباعة كافة المستندات باللغات التسع (`en, ar, ur, fa, fr, es, de, tr, hi`) مع اتجاه `RTL`/`LTR` تلقائي (`backbone/print_i18n.py`)، وإضافة الرقم الضريبي (TRN) والسجل التجاري (CR) والعملة الافتراضية والعنوان في `CompanyProfile`.
- **حالة الترجمة والواجهة:** 1,988 مفتاح ترجمة متطابق، 77 موضوع مساعدة، و259 شرح حقل، مع إصلاح تنبيهات الواجهة (`useUnifiedNotice.ts`).
- **التفاصيل الكاملة:** راجع `CHECKPOINT_V2_11_0.md` ومجلد `ERPi_Pro_Handoff_Docs/`.

---

عقد الموديولات والتنقل وتوليد التطبيقات موثّق في MODULE_CONTRACT_AR.md.

# ERPi Pro — دليل معمارية الموديولات

مرجع الإصدار **v2.2.0**، بتاريخ 15 نوفمبر 2026. ينطبق على إضافات المستشفيات (Healthcare)، وإدارة الشبكات (IT)، والمعامل (Labs)، والهندسة (Engineering)، وأي موديول جديد.

## حدود الموديول وملكية البيانات

| القاعدة | التطبيق |
| --- | --- |
| **Database isolation** | كل موديول يملك جداول Django App الخاصة به وترحيلاتها. الجداول على PostgreSQL المشترك في هذا الإصدار. الترحيلات المكتوبة لأي موديول تُغيّر جداول الموديول نفسه. تعديل عقد مشترك أو إعداد، زي إضافة نوع حساب أو حجز، يُنفّذ بترحيل من الموديول المالك. |
| **Foreign keys** | استخدم FK إلى كيان يملك المعرّف، زي `inventory.Item` و`backbone.Site`. استخدم `PROTECT` عندما يجب الحفاظ على السجل التاريخي. الرابط أو المعرّف لا ينقل ملكية السجل ولا يمنح صلاحية قراءته. |
| **Shared services** | الموديول المستهلك يطلب العملية من خدمة المالك. المخزون يملك الرصيد والتقييم، المالية تملك القيود، وSales/Customers تملك سجل العميل. اقرأ بيانات التخطيط من الخدمات المحددة لهذا الغرض. يصح استخدام snapshot عندما يلزم تاريخ معتمد أو حقائق وقت تنفيذ الحركة. |
| **Site scope** | وثّق نطاق كل عملية عند بناء الـ API. تحقق من صلاحية الطلب ونطاق كل سجل مرتبط، وسجّل هوية المستخدم ومعرّفات السجلات في Audit Trail. إخفاء شاشة Vue يتحكم في التنقل وعرض الواجهة. |
| **الأرقام والتزامن** | مرّر الكميات والمبالغ كنصوص عشرية عبر JSON. اتبع ترتيب الأقفال الذي تعلنه خدمة المالك. نفّذ الأثر التشغيلي وسجل التدقيق ومفتاح إعادة الطلب داخل معاملة واحدة حيثما يكونوا جزءًا من نفس العملية. |

في v2.2، خدمة الحجز في Supply تقبل `owner_key` مؤهلًا باسم الموديول، مثل `manufacturing.material:123`. يستخدم فقط عبر خدمة موثوقة داخل السيرفر، ولا يدخل من العميل. الموديول المسؤول يحرر الحجز وفق دورة حياة سجله. FK هو الرابط المفضل للعلاقات الدائمة. مفاتيح ملكية الحجوزات وإشارات الأحداث عقود معرّفات لتفادي اعتماد الخدمة المشتركة على جداول كل موديول مستهلك.

## إضافة Django App موثوق

1. أضف package مستقلًا باسم بسيط، مثل `labs`، ويحتوي على `models.py` و`migrations/` و`urls.py` و`manifest.json`. استخدم AppConfig عند تسجيل receivers.
2. عرّف `id` مطابقًا لاسم الموديول، و`version` و`platform_compatibility` والاسم والوصف بالعربي والإنجليزي. استخدم `required_dependencies` للأجزاء المطلوبة فعليًا، و`optional_dependencies` للتكامل الاختياري. عرّف صلاحيات مستقرة مثل `labs.view` و`labs.manage` ومسار الواجهة.
3. ضيف اسم الـ package في `ERP_EXTENSION_APPS` في Django settings. التهيئة تربط `INSTALLED_APPS` والـ manifest ومسارات الـ API وSPA من نفس التسجيل. عرّف المسارات تحت `/api/labs/` واستخدم `endpoint(..., module="labs")` مع تحقق الصلاحية ونطاق الموقع داخل الـ view.
4. سجل صفحة Vue في `frontend/src/extensions.ts` وحدد مجموعة التنقل. جهّز ترجمة AR/EN. لو المجموعة جديدة، عرّفها في تهيئة القائمة. المجموعة الحالية Inventory تعرض صفحات الامتدادات المسجلة لها. اعمل build للواجهة وأدرج الـ package ضمن الملفات المسموحة في صورة Docker.
5. اعمل `python manage.py migrate` ثم `python manage.py check` واختبارات الترقية والصلاحيات. فعّل الموديول من **Module Manager** ووزّع أدواره من **Access control**. لو عنده معاملات لازم تتقفل قبل تعطيل الموديول أو الموقع، سجّل دالة الاستعلام في `ERP_EXTENSION_OPEN_RECORDS`.

الامتدادات الحالية **كود موثوق يُثبت وقت النشر** داخل Django، وتتشغل في نفس العملية وقاعدة البيانات. زر **Enable/Disable** يتحكم في الإتاحة بعد التثبيت. عزل التنفيذ أو قواعد بيانات مستقلة للخدمات ذات متطلبات خصوصية مختلفة يحتاج قرار نشر وعقد HTTP أو أحداث مستقل. الـ FK المحلي ينطبق داخل قاعدة واحدة. امتداد مملوك لطرف خارجي أو يعالج بيانات حساسة يحتاج مراجعة صلاحيات وعزل مناسبة قبل تشغيله.

## عقود الـ API والخدمات

- حافظ على توافق `openapi.yaml` وأسماء الأخطاء وحقول الاستجابة مع المستهلكين. اربط الواجهة بما يعيده السيرفر من صلاحيات وإجراءات. للكتابات استعمل `revision` عند تعديل سجل موجود، و`Idempotency-Key` عند إنشاء أثر قابل لإعادة الإرسال.
- v2.2 يستخدم `inventory.stock` للصرف والإرجاع وإضافة المنتج، و`supply.reservations` للحجز، وخدمات التخطيط في Inventory وSales وSupply Chain لقراءة العرض والطلب. تحويل اقتراح MRP يستدعي خدمة إنشاء المسودة داخل الموديول المالك. لا يكتب بيانات أو قيود في جداول تلك الموديولات بنفسه.
- أثر مخزون جديد يحتاج كود حركة ثابتًا وتسجيل دالة ترحيل في `ERP_STOCK_POSTING_HANDLERS`. المحاسبة تظل المسؤولة عن فتح الفترة والتحقق من توازن القيد وكتابته. دالة الأثر ترجع قرار القيد؛ العمليات اللي تتطلب ذرّية بين المخزون والـ GL تعتمد فقط عند نجاحهما معًا.
- عند تخصيص واجهة أو خدمة، ضيف عقدًا صغيرًا يمثل الحاجة الفعلية بدل كشف النموذج الداخلي بالكامل. وثّق صلاحياته، وتوافق الإصدارات، ووحدات البيانات، واستجابة التعارض.

## الأحداث وDjango Signals

يوفر `backbone.events.customer_created` مثالًا شغّالًا. عند إنشاء Customer عبر مسار Sales أو CRM العادي، Sales ينشر المعرّف **بعد commit**. إضافة Healthcare تسجل receiver في AppConfig الخاصة بها بدون تغيير CRM. الـ receiver القصير يسجل work item بمعرّف العميل ويتحقق من تفعيل الموديول. المعرّف وحده لا يبرر نسخ الاسم أو بيانات طبية أو منح صلاحية.

```python
# healthcare/receivers.py
from django.dispatch import receiver
from backbone.events import customer_created

@receiver(customer_created, dispatch_uid="healthcare.customer_created.v1")
def index_customer(sender, customer_id, **kwargs):
    enqueue_customer_index(customer_id=customer_id)
```

`enqueue_customer_index` خدمة يملكها موديول Healthcare عند تنفيذه. اجعل الاستهلاك قابلاً للإعادة بقيد فريد مثل نوع الحدث ومعرّف المصدر. الإشعار الحالي داخل العملية ويرتبط بإنشاء ORM المعتاد. مسارات `bulk_create` والاستيراد المباشر التي تتجاوز إشارات save تحتاج نشرًا صريحًا إذا كان الحدث جزءًا من عقدها. لو الحدث لازم يوصل حتى بعد تعطل التطبيق، اعتمد **transactional outbox** بحيث يُسجّل الحدث في نفس معاملة التغيير وتسحبه خدمة قابلة لإعادة المحاولة. العمليات الفورية التي تتطلب نجاحًا ذرّيًا تستدعي خدمة المالك داخل المعاملة.

## مراجعة امتداد قبل الدمج

اختبر ترقية قاعدة من الإصدار السابق، وتعطيل الموديول، والوصول المباشر للـ API بدون صلاحية، وعزل موقعين، وطلبات متزامنة وإعادة نفس الطلب. في أي تكامل بالأحداث اختبر commit وrollback والإعادة. وثّق خطوات التثبيت، وعقد الربط، وأثر الموديول على النسخ والاستعادة. خطط Healthcare وIT وLabs وEngineering تحتاج نطاقًا واعتمادًا عند بدء كل منها.

## توافق الإضافات وتسليم الأحداث في v2.4

- `platform_compatibility` نسخة عقد المنصة، و`core_version_range` نطاق PEP 440 لإصدار التطبيق. الامتدادات تُفحص من manifest قبل استيرادها. غياب النطاق في التعريفات القديمة يعني الاعتماد على توافق العقد.
- سجّل الامتداد الموثوق في `ERP_EXTRA_EXTENSIONS` أو في إعدادات التطبيق. ضمّن المصدر في صورة النشر وسجّل واجهة Vue إن لزم. شغّل `python manage.py erp_preflight` قبل الترحيلات. مشغّل WSL وCompose ينفّذانه تلقائيًا.
- سجّل الحدث وأهدافه داخل معاملة تغيير الدومين. Dispatcher يحجز سجلات PostgreSQL لمدة محدودة ويرسل معرّفاتها وlease token إلى Celery. العامل يعيد التحقق من حق الوصول قبل التسليم.
- Helpdesk يملك جداول البلاغات. تكامل Projects الاختياري يحتفظ بمعرف المهمة، ويعيد حلّها والتحقق من عضوية المشروع عند القراءة. رابط أمر الشغل يستخدم FK إلى Work Orders.


## v2.6.0 — Platform Services Foundation

- `publication` يملك PublicationSpace؛ ربطه بـ backbone.Site يحدد صلاحيات الإدارة ولا يمنح الزائر وصولًا داخليًا.
- `public_identity` يملك ExternalIdentity وMembership وSession وChallenge وIdentityAudit وRateBucket. لا تغيير لـ AUTH_USER_MODEL ولا إنشاء Sales.Customer عند التسجيل.
- SimpleJWT TokenBackend مستقل بتوقيع وaudience/issuer منفصلين. جلسات refresh يملكها public_identity، ولا نستخدم OutstandingToken.user المرتبط بالموظفين.
- Access في الذاكرة (5 دقائق)، Refresh في HttpOnly SameSite=Strict Cookie (7 أيام) مع CSRF. تدوير داخل معاملة وقفل Identity ثم Session. إعادة استخدام Refresh القديم تلغي الجلسة كاملة؛ الواجهة تتجنب Refresh متوازيًا.
- IdentityAudit يسجل هوية UUID الخارجية، وAuditEvent المركزي يسجل actor=external:<uuid> دون إسناد هوية عميل إلى actor_user_id الخاص بالموظفين.
- `media_service` يملك MediaAsset وUploadReceipt. كل ملف له مالك واحد (موظف أو عميل) وspace ومفتاح تخزين، وليس مسار قرص مطلقًا. رفع العميل خاص دائمًا؛ النشر العام للموظف المخوّل فقط.
- ملفات المستندات القديمة تظل في documents/<key>، والجديدة في assets/<key>. كلاهما تحت MEDIA_ROOT ويشملهما Backup/Restore. القراءة تستخدم Storage.open وليست path().
- MediaAsset يحتفظ بـ storage_alias لتمكين نقل مدروس للملفات إلى Backend آخر. تبديل إعدادات Local/S3 وحده لا ينقل بايتات الملفات؛ يلزم إجراء نقل والتحقق قبل تغيير المرجع.
- التحقق البريدي معاملة PostgreSQL مستقلة عن Redis. IdentityChallenge يحمل hash فقط، والرسالة تُولّد في مهمة Celery. dispatcher يستدعي محول Identity دون استدعاء SMTP داخل Register. تسليم البريد at-least-once؛ الرابط يُستهلك مرة واحدة.
- روابط التأكيد تحمل السر في URL fragment، وتستهلكه POST بعد تأكيد المستخدم. لا اعتماد GET ولا اعتماد على Host المرسل لبناء الرابط.
- Redis 8 في Docker اختيار النشر المعتمد. لا نستخدم Channels أو ننفذ Payments/Search/Blog في v2.6.0.

---

## Current Release Status Addendum — v2.19.0 (Updated 2026-12-02)

- **Active Release Tag:** `v2.19.0` (pushed to `origin/master` and `origin/v2.19.0`).
- **Completed Milestones (`v2.17.0` – `v2.19.0`):**
  - **`v2.17.0` & `v2.17.1`:** Period-end unrealized FX revaluation (`IAS 21.23(a)`) across AR, AP, foreign bank accounts, net payroll (`PAY-NET`), and employee expense claims (`EMP-PAY`) with next-period Day-1 auto-reversal.
  - **`v2.18.0`:** Multi-currency bank reconciliation with native `OFX/QFX` parser, `1:1` / `1:N` auto-match suggestions, and `realized_fx` settlement adjustments.
  - **`v2.19.0`:** `IAS 21.16` non-monetary customer & supplier prepayments (`AR-PREPAY`, `AP-PREPAY`, migration `accounting.0019_prepayments_ias21`), historical-rate invoice application with zero FX gain/loss, credit note realized FX netting (`IAS 21.28`), and partial-receipt base clamping.
- **Quality & Verification Gates:** **444 / 444** backend tests passing, **29 / 29** module contracts passing, and **2,047** synchronized i18n keys across 9 locales.
- **Canonical Reference Docs:** `AI_HANDOFF.md`, `CHECKPOINT_V2_19_0.md`, `FX_IAS21_COMPLETE_GUIDE.md`, and `ACCEPTANCE_V2_19_0_AR.md`.
