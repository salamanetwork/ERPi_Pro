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

## 2026-12-17 — v2.48.1 Unified Theme Engine & Visual Consistency Hardening

- **الفرع:** `feature/v2.48.0-visual-experience`
- **الالتزام الأساسي:** `c0936bf` (تعديلات غير ملتزمة للمراجعة قبل أي التزام أو دمج)
- **البنود المغطاة:** `UI-002`، `UI-003`، `UI-004`، `UI-005`، `UI-006`.
- **الملفات المعدّلة:**
  1. `erp-backbone/frontend/src/appearance.ts` — ضبط `html.style.colorScheme` وتصفير السمات عند تسجيل الخروج مع الحفاظ على `erpi:applications:v1:<username>`.
  2. `erp-backbone/frontend/src/appearance.css` — ترقية أولوية اللوحات إلى `:root[data-theme][data-palette="..."]` وإضافة تعريفات كاملة ومستقلة لـ `Snow`, `Midnight`, `Graphite`, `Ocean`, `Emerald`, `Executive` وألوان التمييز عالية التباين.
  3. `erp-backbone/frontend/src/style.css` — توحيد مجموعة المتغيرات الدلالية الكاملة وإزالة التكرارات (`--chart-secondary`, `--dashboard-welcome`) وتنظيف القيم الاحتياطية الثابتة (`--accent`, `--muted`, `--separator`, `--overlay`, `--shadow-md/lg`).
  4. `erp-backbone/frontend/src/iam.css` — استبدال ألوان الأسطح والنصوص وشارات الحالة (`.iam-status`) بالمتغيرات الدلالية.
  5. `erp-backbone/frontend/src/DashboardChart.vue` — مزامنة الرسوم والتلميحات مع `--chart-primary`, `--chart-secondary`, `--tooltip-bg`, `--tooltip-text` ومراقبة `data-theme`, `data-palette`, `data-accent`.
  6. `erp-backbone/frontend/src/PlannerPage.vue` — إعطاء الأولوية لـ `data-theme` في `isDark`، وإلغاء اللوحتين المعزولتين `.pl-root.pl-dark`/`.pl-light` لصالح متغيرات النظام الموحد، وتنظيف ألوان الأزرار والشارات والنوافذ مع إبقاء ألوان المستخدمين التجارية.
  7. `erp-backbone/modules/internal_messaging/ui/ModulePage.vue` — ربط `--line`, `--panel`, `--accent` بالمتغيرات الدلالية وتنظيف خلفيات النوافذ والشارات.
  8. `erp-backbone/modules/work_groups/ui/ModulePage.vue` — ربط `--line`, `--panel`, `--accent` بالمتغيرات الدلالية وتنظيف الشارات والظلال.
  9. `erp-backbone/frontend/src/UnifiedNoticeHost.vue` — ربط النوافذ والتنبيهات والأزرار بالمتغيرات الدلالية.
  10. `erp-backbone/frontend/src/RichTextEditor.vue` — ربط `--line`, `--panel`, `--accent` وألوان المحرر وشريط الأدوات بالمتغيرات الدلالية.
  11. `Documentation/Guidance/THEME_SYSTEM.md` (جديد) — دليل حوكمة نظام المظهر وقائمة التحقق البصري.
  12. `Documentation/Logs/CORRECTNESS_LOG.md` — توثيق `UI-002` إلى `UI-006`.
- **التحقق المنفّذ فعلياً:**
  - **تدقيق الألوان الثابتة الأولي:** 19 ملفاً، 717 تطابقاً (باستثناء `locales/`).
  - **فحص التباين الآلي (WCAG AA via Python):** 0 إخفاقات (`< 4.5:1`) عبر اللوحات الـ 7 (`Default`, `Snow`, `Midnight`, `Graphite`, `Ocean`, `Emerald`, `Executive`) في الوضعين الفاتح والداكن.
- **حالة التحقق:** `BUILD VERIFIED / PENDING VISUAL ACCEPTANCE` — نجح تشغيل `npm run build` على بيئة أحمد في WSL2:
  - `check:i18n`: `2,608` مفاتيح عبر `14` لغة، `77` موضوع مساعدة، `259` شرح حقل.
  - `vue-tsc --noEmit`: صفر أخطاء.
  - `vite build`: `906` وحدات في `33.53s` (مع تحذير الحجم المعروف مسبقاً لـ `index-Djmu_kU4.js` `529.01 kB`).
  - المتبقي قبل الإغلاق النهائي (`VERIFIED`): الفحص البصري الحي في المتصفح لجميع اللوحات (`Default`, `System`, `Midnight`, `Snow`, `Graphite`, `Ocean`, `Emerald`, `Executive`) في الوضعين العربي (`RTL`) والإنجليزي (`LTR`).
- **الاستثناءات/المتبقي:** `company-logo` و`company-preview img` (`background: white;` للشعارات)، وألوان اللوحات والتصنيفات المخصصة من المستخدم في `PlannerPage.vue`، وقالب الطباعة HTML في `AccountingPage.vue` (أسطر 1718–1728).

### Final Theme Hardening Pass (2026-12-17)
- **`PlannerPage.vue`:** إزالة `isDark` المحسوبة غير التفاعلية واستبدالها بـ `class="pl-root"` لوراثة المتغيرات الدلالية حياً دون إعادة تحميل أو remount.
- **الحدود المتاحة (Accessible Borders):** إضافة `--border-subtle`, `--border-strong`, `--input-border`, `--input-border-hover`, `--input-border-focus` في `style.css` وجميع اللوحات الـ 6 في `appearance.css` وتطبيقها على الحقول التفاعلية. جميع قياسات تباين `--input-border` ضد `--field-bg` تحقق `>= 3.0:1` (`3.63:1` – `4.93:1`، وhover `5.74:1` – `7.22:1`، صفر إخفاقات).
- **استكمال تدقيق `UI-006`:**
  - `TrainingCenter.vue`: استبدال جميع ألوان Lightbox الداكنة الثابتة بالمتغيرات الدلالية.
  - `modules/pos/ui/ModulePage.vue`: استبدال ألوان الأسطح والأزرار والتنبيهات والحقول والجداول والنوافذ بالمتغيرات الدلالية.
  - `AccountingPage.vue`: استبدال `var(--border, #d1d5db)` و`var(--border, #cbd5e1)` مع إبقاء قالب الطباعة (Class D).
  - `backbone/scaffold/page.vue.tpl`: خالٍ تماماً من الألوان الثابتة (`0` تطابقات).
- **العناصر المنقولة (`Teleport`):** كلٌّ من `CommandPalette.vue` و`TrainingCenter.vue` يستخدم `<Teleport to="body">` ويرث متغيرات `:root` تلقائياً.
- **سكريبت الانحدار:** إنشاء `erp-backbone/frontend/scripts/check-theme.mjs` (بدون تبعيات خارجية) للتحقق من اللوحات والأولوية والتباين وانتقالات `Snow→Ocean`, `Ocean→Emerald`, `Executive→Graphite` وسلوك `System`/`Escape`/العزل لكل مستخدم.
- **التنسيق:** حفظ نهايات الأسطر `LF` وترميز `UTF-8` في جميع الملفات المعدّلة (0 ملفات `CRLF`).
- **حالة القبول:** `PENDING VISUAL ACCEPTANCE` — يُرجى تشغيل `node scripts/check-theme.mjs && npm run build` في WSL2 ثم إتمام الفحص البصري في المتصفح.
- **???? WSL2 ?????? (`2026-12-17`):**
  - `git diff --check`: ???? ??? ????? `LF`.
  - `npm run build`: ???? (`check:i18n` `2608?14`? `vue-tsc --noEmit`? `vite build` `906` ????? ?? `37.58s`).
  - `node scripts/check-theme.mjs`: `Theme regression checks PASSED (7 palettes, WCAG AA text >= 4.5:1 & input borders >= 3.0:1).`
  - ??????: `BUILD & REGRESSION VERIFIED ? PENDING VISUAL ACCEPTANCE`.

## 2026-12-17 ? v2.49.0 Phase 1: Workspace Infrastructure & Tab Engine

- **?????:** `feature/v2.49.0-workspace-tabs`
- **?????? (Base SHA):** `d01d3e5`
- **??????:** `PHASE 1 IMPLEMENTED ? PENDING CHATGPT REVIEW`
- **??????? ???????:**
  - `erp-backbone/frontend/src/workspace/types.ts`
  - `erp-backbone/frontend/src/workspace/featureFlag.ts`
  - `erp-backbone/frontend/src/workspace/tabIdentity.ts`
  - `erp-backbone/frontend/src/workspace/useTabDirty.ts`
  - `erp-backbone/frontend/src/workspace/workspaceRouteContext.ts`
  - `erp-backbone/frontend/src/workspace/useWorkspaceTabs.ts`
  - `erp-backbone/frontend/src/workspace/WorkspaceTabBar.vue`
  - `erp-backbone/frontend/src/workspace/WorkspaceTabHost.vue`
  - `erp-backbone/frontend/src/workspace/index.ts`
  - `erp-backbone/frontend/scripts/test-workspace-tabs.mjs` (18 ???????? ???????)
  - `Documentation/Guidance/WORKSPACE_TABS.md`
  - `Documentation/Sessions/2026-12-17-05.md`
- **??????? ????????:**
  - `erp-backbone/frontend/src/App.vue` (??? ????? ??? `workspaceTabsEnabled = false` + ??? ??????? ???????? ?? `GET /workspace` + ??? ????????? ??? ?????? ??????? ?????? ?????? ?????????)
  - `erp-backbone/frontend/src/locales/*.json` (????? 10 ?????? ?????? ????? ?????? ??? 14 ????? ???????? `2,618` ???????)
  - `Documentation/Handoffs/SESSION_HANDOFF.md`
  - `Documentation/Logs/EVENT_LOG.md`
- **????? ?????? ?????? (Windows):**
  - ??? ?????? ??? 14 ?LF ???????? UTF-8 ????? ????? Hex ???????: `PASSED` (???? ??? ??????).
  - `node scripts/test-workspace-tabs.mjs`, `node scripts/check-theme.mjs`, `npm run build`, `bash dev_check.sh --all`: `NOT_VERIFIED` ?????? ???? ??? ???? `node`/`npm` ?? WSL ?? ??? ??????? ??? ??????? ?? ???? ?? WSL2 ??? ???????? ???????.

### Corrective Pass 01 ? TAB-001 through TAB-004 (`2026-12-17`)
- **????? WSL2 ??????? ???? ?????? ???????:** ???? ?????? Django ?34/34 ??? ?????? ?18/18 ?????? ????? ?check-theme ?2618?14 ?????? ????? 9 ????? TypeScript ?3 ??????? Vue lifecycle.
- **????????? ????????:**
  - `TAB-001`: ????? `WorkspaceTabView = DeepReadonly<WorkspaceTab>` ?`TabRouteSnapshotView` ?? `types.ts` ????????? ?? `useWorkspaceTabs.ts` ?`WorkspaceTabBar.vue` ?`WorkspaceTabHost.vue` ?`workspaceRouteContext.ts`? ?? `cloneRouteSnapshot()` ?? `tabIdentity.ts` ???? ????????? ????????? ??? `any` ?? `@ts-ignore` ?? ????? `readonly`.
  - `TAB-002`: ????? `useTabDirty.ts` ???? `getCurrentInstance()` ?? `getCurrentScope()`/`onScopeDispose`? ???? `dispose()` ????? ?????? (`idempotent`).
  - `TAB-003`: ????? `scripts/test-workspace-tabs.mjs` ?? 18 ??? 24 ???????? ??????? (???? ?????? ?? `effectScope`? ????? `dispose`? ????? ????? ??????? ????? ??? `beforeunload`? ??? ????????? ?????????? ?????? ??????? ??? ???????).
  - `TAB-004`: ????? `refreshWorkspace()` ?? `App.vue` ?? `workspaceRefreshEpoch` ?`workspaceRefreshUser` ?`resetWorkspaceRefreshState()` ???? ???? promise ?? ??????? ?????? ???? ??? ????? ??????? ???? ??? ??????? ???????? ?????????.
- **????? ????? ?????? ??? WSL2 (`2026-12-17`):**
  - `git diff --check`: ???? (??? ?????).
  - `bash dev_check.sh --all`: ??? ??????? (`System check: 0 issues`, `34 contracts passed`, `301 objects imported`, `PostgreSQL 14.25 | port 5432`, `No changes detected`, `2618?14`, `vue-tsc --noEmit` 0 errors, `vite build` 919 ???? ?? `34.47s`).
  - `node scripts/test-workspace-tabs.mjs`: **`24/24 PASSED`** (??? ??????? Vue lifecycle).
  - `node scripts/check-theme.mjs`: **`PASSED`** (`7 palettes, WCAG AA text >= 4.5:1 & input borders >= 3.0:1`).
  - `npm run build`: ??? (`919` ???? ?? `33.44s`).
- **??????:** `PHASE 1 VERIFIED ON WSL2 ? PENDING CHATGPT APPROVAL FOR PHASE 2` (`workspaceTabsEnabled = false`).

### Corrective Pass 02 ? TAB-005 through TAB-011 (`2026-12-18`)
- **??????? ???????? ????????:**
  - `erp-backbone/frontend/src/workspace/types.ts`
  - `erp-backbone/frontend/src/workspace/useWorkspaceTabs.ts`
  - `erp-backbone/frontend/src/workspace/workspaceRouteContext.ts`
  - `erp-backbone/frontend/src/workspace/WorkspaceTabHost.vue`
  - `erp-backbone/frontend/src/App.vue`
  - `erp-backbone/frontend/scripts/test-workspace-tabs.mjs` (`24` ? `35` ????????)
  - `Documentation/Guidance/WORKSPACE_TABS.md`
  - `Documentation/Logs/CORRECTNESS_LOG.md`
  - `Documentation/Handoffs/SESSION_HANDOFF.md`
- **????? ????? ?????? ??? WSL2 (`2026-12-18`):**
  - `git diff --check`: ???? (??? ?????).
  - `node scripts/test-workspace-tabs.mjs`: **`35/35 PASSED`** (Engine Unit + Vue Lifecycle + Vue Router `createMemoryHistory`).
  - `node scripts/check-theme.mjs`: **`PASSED`** (`7 palettes, WCAG AA text >= 4.5:1 & input borders >= 3.0:1`).
  - `npm run build`: ???? (`2618?14`, `vue-tsc --noEmit` ??? ?????? `vite build` `919` ???? ?? `33.99s`).
- **??????:** ???????? ???? ??????? ??????? (`Browser Acceptance`) ?? ???? `NOT_VERIFIED` ???? ????? ??????.
- **??????:** `PHASE 1 VERIFIED ON WSL2 (PASS 02) ? PENDING CHATGPT FINAL SOURCE REVIEW` (`workspaceTabsEnabled = false`).

### Corrective Pass 03 — TAB-008 & TAB-012 through TAB-015 (`2026-12-18`)
- **الملفات المضافة والمعدّلة:**
  - `erp-backbone/frontend/src/workspace/workspaceNavigationCoordinator.ts` (جديد) — منسّق تنقل مشترك بين الإنتاج (`App.vue`) واختبارات `createMemoryHistory`.
  - `erp-backbone/frontend/src/workspace/tabIdentity.ts` — سياسات `RouteIdentityPolicy` و`ROUTE_IDENTITY_POLICIES` للمعاملات غير القياسية.
  - `erp-backbone/frontend/src/workspace/useWorkspaceTabs.ts` — اشتراط `tabCompatible === true` صراحةً (`incompatible_screen`).
  - `erp-backbone/frontend/src/workspace/WorkspaceTabBar.vue` — إزالة `activateTab()` المبكر والاكتفاء بإطلاق `emit('activate', tab)`.
  - `erp-backbone/frontend/src/workspace/WorkspaceTabHost.vue` — تغيير `:key="tab.key"` إلى `:key="tab.instanceId"`.
  - `erp-backbone/frontend/src/workspace/index.ts` — تصدير `workspaceNavigationCoordinator`.
  - `erp-backbone/frontend/src/App.vue` — ربط `createWorkspaceNavigationCoordinator` مع `getFallbackPath`.
  - `erp-backbone/frontend/scripts/test-workspace-tabs.mjs` — ترجمة `workspaceNavigationCoordinator.ts` وإضافة `tabCompatible: true` للاختبارات القائمة واختبارات انحدار `TAB-008` و`TAB-012` و`TAB-013` و`TAB-014` و`TAB-015` (الإجمالي 40 اختباراً).
  - `erp-backbone/frontend/src/locales/*.json` (14 ملفاً) — استعادة الترتيب الأصلي للمفاتيح الـ 2,608 والإبقاء على المفاتيح الـ 10 الجديدة فقط (`11` إضافة / `1` حذف لكل ملف).
  - `Documentation/Guidance/WORKSPACE_TABS.md`, `Documentation/Logs/CORRECTNESS_LOG.md`, `Documentation/Handoffs/SESSION_HANDOFF.md`, `Documentation/Logs/EVENT_LOG.md`.
- **نتائج التحقق الفعلي على WSL2 (`2026-12-18`):**
  - `git diff --check`: نظيف (صفر أخطاء).
  - `git --no-pager diff --stat`: `19 files changed, 347 insertions(+), 21 deletions(-)` (ملفات الترجمة الـ 14 أصبحت `12 +-` لكل ملف).
  - `node scripts/test-workspace-tabs.mjs`: **`40/40 PASSED`** (بما في ذلك `TAB-008` و`TAB-012`–`TAB-015`؛ أثر `Error: router_boom` داخل اختبار `[35]` متعمد للتحقق من حفظ التبويب السابق عند استثناء الراوتر).
  - `node scripts/check-theme.mjs`: **`PASSED`** (`7 palettes, WCAG AA text >= 4.5:1 & input borders >= 3.0:1`).
  - `npm run build`: ناجح (`2618×14`، `77` موضوع مساعدة، `259` شرح حقل، `vue-tsc --noEmit` صفر أخطاء، `vite build` `920` وحدة في `32.03s`).
- **الفجوة المتبقية:** اختبارات قبول المتصفح الحية (`Browser Acceptance`) ما زالت `NOT_VERIFIED` لحين الفحص اليدوي.
- **الحالة:** `PHASE 1 — CORRECTIVE PASS 03 VERIFIED ON WSL2` (`workspaceTabsEnabled = false`).
