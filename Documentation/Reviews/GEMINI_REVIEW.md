# سجل Gemini

استخدم [صيغة المراجعة الموحدة](README.md). أضف مراجعة مؤرخة عند توفر الدليل.

## 2026-12-17 — v2.48.1 Regression Test Hardening

### TEST-001
- **التاريخ:** 2026-12-17
- **الفرع:** `feature/v2.48.0-visual-experience`
- **SHA:** `51284a167be504d6e90f6c429578a2461f802394`
- **الأولوية:** متوسطة (اختبارات انحدار)
- **الملف والسطر:** `erp-backbone/backbone/tests.py:46-55` (ويُورَث في `erp-backbone/backbone/test_master_admin.py`)
- **المشكلة:** فشل اختبار `test_fresh_workspace_and_independent_modules` في كلٍّ من `BackboneTests` و`MasterAdminTests`.
- **طريقة التكرار:** `bash dev_test.sh backbone.tests.BackboneTests.test_fresh_workspace_and_independent_modules backbone.test_master_admin.MasterAdminTests.test_fresh_workspace_and_independent_modules`
- **السبب المثبت:** الاختبار يفترض أن الموديولات المفعّلة في مساحة عمل جديدة هي `{"platform"}` فقط، بينما تُرجع `effective_modules()` في `backbone/compatibility.py` كل موديول يحمل `category == "platform_core"` (وهي الآن `platform` و`automation` وفق `manifest.json` لكل منهما).
- **الإصلاح المنفّذ:** اشتقاق `expected_core` ديناميكياً من `MANIFESTS` بحسب `category == "platform_core"`، والتحقق الصريح من وجود `{"platform", "automation"} <= expected_core`، وتطابق المفعَّل مع `expected_core`، وبقاء بقية الموديولات معطّلة، مع الإبقاء على كافة فحوصات استقلالية الموديولات (`assets` و`workorders`).
- **اختبار القبول:** تشغيل الأمر أعلاه ثم `bash dev_check.sh --backend`.
- **حالة الإغلاق:** `NOT_VERIFIED` — نجح فحص الصياغة (`py_compile`) محلياً، وتعذّر تشغيل `dev_test.sh` و`dev_check.sh --backend` من بيئة العزل على Windows بسبب `Bash/E_ACCESSDENIED` (يتطلب التشغيل من WSL).

### TEST-002
- **التاريخ:** 2026-12-17
- **الفرع:** `feature/v2.48.0-visual-experience`
- **SHA:** `51284a167be504d6e90f6c429578a2461f802394`
- **الأولوية:** متوسطة (اختبارات انحدار عقود الموديولات)
- **الملف والسطر:** `erp-backbone/backbone/test_module_contract.py:14-27`
- **المشكلة:** فشل اختبار `ModuleContractTests.test_declarations_and_shared_metadata`.
- **طريقة التكرار:** `bash dev_test.sh backbone.test_module_contract.ModuleContractTests.test_declarations_and_shared_metadata`
- **السبب المثبت:** الاختبار يحصر `contract_version == "1.0"` بشكل ثابت في `{"expenses", "bank_reconciliation", "subscriptions"}`، بينما تبيّن من فحص جميع ملفات `manifest.json` الـ 34 أن `automation` و`bi_analytics` يحملان أيضاً `contract_version: "1.0"` (بإجمالي 5 موديولات على `"1.0"` و29 موديولاً على `"0.1"`).
- **الإصلاح المنفّذ:** التحقق من أن جميع الموديولات الـ 34 تستخدم إصدار عقد مدعوم (`{"0.1", "1.0"}`)، وتثبيت مجموعة الانحدار `{"expenses", "bank_reconciliation", "subscriptions", "automation", "bi_analytics"}` على `"1.0"` لمنع أي تراجع صامت، مع الحفاظ على فحص التبعيات وإضافة مطابقة `description_en` بجانب `description_ar` والتأكد من وجود `{"platform", "automation"} <= enabled_modules()`.
- **اختبار القبول:** تشغيل الأمر أعلاه ثم `bash dev_check.sh --backend`.
- **حالة الإغلاق:** `NOT_VERIFIED` — نجح فحص الصياغة (`py_compile`) محلياً، وتعذّر تشغيل `dev_test.sh` و`dev_check.sh --backend` من بيئة العزل على Windows بسبب `Bash/E_ACCESSDENIED` (يتطلب التشغيل من WSL).

### TEST-003 — Invalid mandatory dependency and module audit validation gap
- **التاريخ:** 2026-12-17
- **الفرع:** `feature/v2.48.0-visual-experience`
- **SHA:** `51284a167be504d6e90f6c429578a2461f802394`
- **الأولوية:** عالية (سلامة سجل الموديولات والتوافق)
- **الملفات والأسطر:**
  - `erp-backbone/modules/automation/manifest.json:18-23`
  - `erp-backbone/backbone/management/commands/audit_modules.py:21-27`
  - `erp-backbone/backbone/compatibility.py:48-56`
  - `erp-backbone/backbone/test_module_contract.py:9-85`
- **المشكلة:** أعلن `modules/automation/manifest.json` عن تبعية إلزامية على `"backbone"` (اسم حزمة Django) بدلاً من `"platform"` (معرّف الموديول المسجّل في `backbone/core_manifest.json`). كما لم يرفض `audit_modules` التبعيات الإلزامية غير الموجودة، ولم يستبعد `compatible_modules()` الموديولات ذات التبعيات المفقودة لأن التقاطع كان محصوراً ضمن `manifests.keys() - compatible`.
- **السبب المثبت:** الخلط بين اسم الحزمة البرمجية (`backbone`) ومعرّف الموديول (`platform`)، مع غياب تحقق عضوية `required_dependencies` في `MANIFESTS` داخل `audit_modules` و`compatible_modules()`.
- **الإصلاح المنفّذ:**
  1. تعديل `dependencies` و`required_dependencies` في `modules/automation/manifest.json` إلى `["platform"]`.
  2. إضافة فحص في `audit_modules.py` يرفع `CommandError` موضحاً معرّف الموديول والتبعيات الإلزامية المفقودة، مع إبقاء التبعيات الاختيارية اختيارية.
  3. تحديث شرط `compatible_modules()` إلى `set(manifests[key].get("required_dependencies", [])) <= compatible` لضمان استبعاد التبعيات المفقودة وغير المتوافقة والانتقالية.
  4. تحسين رسالة خطأ اختبار التبعيات في `test_module_contract.py` وإضافة اختبارات انحدار للتحقق من تبعية `automation`، ورفض التبعية المجهولة في `audit_modules`، وقواعد `compatible_modules()`، وقبول التبعية الاختيارية المفقودة.
- **اختبار القبول:** تشغيل اختبارات `backbone.test_module_contract` و`audit_modules` محلياً على WSL2.
- **حالة الإغلاق:** `NOT_VERIFIED` — بانتظار تشغيل الاختبارات محلياً من أحمد على WSL2.

### TEST-004 — Bootstrap manifest dependency resolution regression
- **التاريخ:** 2026-12-17
- **الفرع:** `feature/v2.48.0-visual-experience`
- **SHA:** `51284a167be504d6e90f6c429578a2461f802394`
- **الأولوية:** حرجة (تهيئة Django / bootstrap واستبعاد امتدادات صالحة)
- **الملفات والأسطر:**
  - `erp-backbone/backbone/manifest_loader.py` (جديد)
  - `erp-backbone/backbone/settings.py:6-7,42-50`
  - `erp-backbone/backbone/registry.py:1-8`
  - `erp-backbone/backbone/test_module_contract.py`
- **المشكلة:** بعد تشديد `compatible_modules()` لرفض التبعيات الإلزامية المفقودة، قيّم `backbone/settings.py` قاموس `ERP_EXTENSION_MANIFESTS` بمعزل عن الموديولات المدمجة (`platform`، `hr`، `accounting`، `inventory`، `sales`). نتيجةً لذلك، استُبعدت امتدادات صالحة مثل `projects`، ما أدى لانخفاض الكائنات المستوردة من 301 إلى 252 وظهور أخطاء `fields.E300` و`fields.E307` وفشل `accounting.0039` لغياب `projects.0001_initial`.
- **التمييز المعماري:**
  1. **اكتشاف المانيفست أثناء التهيئة (`manifest_loader.py`):** تحميل ملفات الموديولات المدمجة وملفات الامتدادات بدون استيراد نماذج Django أو `registry.py` أو `django.conf.settings` مع رفض أي معرّف مكرر.
  2. **تقييم التوافق (`compatibility.py`):** تشغيل `compatible_modules()` على الخريطة الموحدة الكاملة للتحقق من توافق النواة والتبعيات الإلزامية والانتقالية.
  3. **تسجيل تطبيقات Django (`settings.py`):** إضافة الامتدادات المتوافقة فقط إلى `ERP_COMPATIBLE_EXTENSION_APPS` و`INSTALLED_APPS` بنفس ترتيب الإعلان الأصلي.
  4. **تفعيل الموديولات وقت التشغيل (`registry.py` / `ModuleState`):** تحديد الموديولات المفعّلة للمستخدمين والـ API عبر `effective_modules()` (دون الخلط بينها وبين تسجيل التطبيقات في Django).
- **الإصلاح المنفّذ:**
  1. إنشاء `erp-backbone/backbone/manifest_loader.py` يضم `MANIFEST_FILES` و`load_builtin_manifests()` و`merge_manifests()` بالاعتماد على المكتبة القياسية فقط.
  2. تحديث `settings.py` لتحميل المدمجات ودمجها مع الامتدادات قبل استدعاء `compatible_modules()` ورفع `ImproperlyConfigured` عند تكرار المعرّفات.
  3. إعادة استخدام `manifest_loader` في `registry.py` مع الحفاظ على واجهتي `MANIFEST_FILES` و`MANIFESTS`.
  4. فحص جميع مواقع استدعاء `compatible_modules()` (`compatibility.py`، `registry.py`، `settings.py`) والتأكد من تمرير السياق الكامل لها.
  5. إضافة اختبارات انحدار شاملة في `test_module_contract.py` تغطي التبعيات المدمجة والمختلطة، `projects`→`hr`، `automation`→`platform`، رفض المكررات والمفقودة، السماح بالاختيارية المفقودة، وتسجيل `projects.Project` وجميع الامتدادات المتوافقة.
- **اختبار القبول:** تشغيل اختبارات `backbone.test_module_contract` و`dev_check.sh --backend` محلياً على WSL2.
- **حالة الإغلاق:** `NOT_VERIFIED` — بانتظار تشغيل الاختبارات محلياً من أحمد على WSL2.

## 2026-12-17 — WSL2 Verification Update (`v2.48.1`)

- **المرجع المختبَر:** شجرة العمل المحلية المبنية على الالتزام `51284a167be504d6e90f6c429578a2461f802394` مع إصلاحات الانحدار غير الملتزمة (`TEST-001`–`TEST-004`). الالتزام `51284a1` نفسه لا يحتوي على هذه الإصلاحات.
- **حالة الإصدار:** `TECHNICALLY VERIFIED — PENDING FINAL VISUAL ACCEPTANCE AND GITHUB MERGE`
- **نتائج التحقق الفعلية من بيئة أحمد على WSL2:**
  - الاختبارات المستهدفة: **12/12 passed** خلال `3.157` ثانية.
  - مجموعة اختبارات الانحدار الكاملة: **745/745 passed** خلال `838.331` ثانية.
  - قاعدة البيانات: `PostgreSQL 14.25` على المنفذ `5432`.
  - فحص Django (`manage.py check`): صفر مشاكل.
  - عقود الموديولات (`audit_modules`): **34/34 passed**.
  - الكائنات المستوردة في Django: **301**.
  - الترحيلات (`migrations`): لا توجد ترحيلات معلّقة.
  - مطابقة الدفاتر الفرعية في قاعدة الاختبار: **`CLEAN 18/18`**.
  - القيود المالية المرحّلة اليتيمة في قاعدة الاختبار: **0**.
  - بناء الواجهة الأمامية: **906** وحدات.
  - التدويل (`i18n`): **2,608** مفاتيح عبر **14** لغة.
- **ملاحظة مفتوحة (`TEST-005` — `OPEN`):** ظهر `RuntimeWarning` بسبب تاريخ/وقت غير مدرك للمنطقة الزمنية (`naive datetime`) في `Entry.posted_at`.
- **بنود مؤجلة (`Backlog`):**
  - كشف التبعيات الدائرية بين الموديولات (`Circular module dependency detection`).
  - ملف `favicon.ico` المفقود.
  - تحسين حجم حزم الواجهة الأمامية (`Frontend bundle optimization`).
  - تكرار طلبات `/api/workspace`.
- **حالة `TEST-001` إلى `TEST-004`:** `VERIFIED` (أُبقيت الإدخالات التاريخية أعلاه كما هي لحفظ تسلسل المراجعة).
- **مرجع الجلسة:** [2026-12-17-03](../Sessions/2026-12-17-03.md).
