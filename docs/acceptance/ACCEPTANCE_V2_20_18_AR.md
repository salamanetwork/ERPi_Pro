# تقرير القبول الفني والتشغيلي — الإصدار `v2.20.18` (الأولوية 7: لوحة مؤشرات حوكمة إغلاق الفترات وتجاوزات التحذير)

- **تاريخ الاعتماد:** 2026-12-05
- **الفرع والوسم:** `master` — الوسم الرسمي `v2.20.18` (مبني على `v2.20.17` / `5c6160a`)
- **نقطة التحقق المرجعية:** `docs/checkpoints/CHECKPOINT_V2_20_18.md`
- **الحالة النهائية:** **مقبول ومعتمد للإنتاج (ACCEPTED)**

---

## 1. نطاق الإنجاز المسلّم (Priority 7)

1. **واجهة برمجة تحليلات الحوكمة وتصدير CSV (`GET /api/accounting/periods/governance-summary`):**
   - احتساب مؤشرات الأداء الرئيسية لإغلاق الفترات المحاسبية: إجمالي الفترات (`total_periods`)، الفترات المغلقة (`closed_periods`)، الفترات المفتوحة (`open_periods`)، إجمالي عمليات الإغلاق (`total_closes`)، إجمالي عمليات إعادة الفتح (`total_reopens`)، عمليات الإغلاق المصحوبة بتجاوز تحذيرات الجاهزية (`warning_override_closes`)، ونسبة التجاوز (`override_rate_pct`).
   - ترتيب أكثر المستخدمين تنفيذاً لإجراءات الحوكمة (`top_actors`)، مع دعم التصفية حسب السنة (`year`)، نوع الإجراء (`closed` / `reopened`)، المنفّذ (`actor`)، وعلم الاستثناءات والتجاوزات فقط (`overrides_only=true`).
   - دعم التصدير المباشر بصيغة `CSV` بترميز `UTF-8-SIG` المتوافق مع Microsoft Excel عبر المعامل `export=csv`.

2. **لوحة مؤشرات الحوكمة والاستثناءات في الواجهة الأمامية (`AccountingPage.vue`):**
   - إضافة قسم لوحة مؤشرات حوكمة إغلاق الفترات داخل شاشة الفترات المحاسبية (`Periods`) يضم **6 بطاقات KPI** تفاعلية، وشريط تصفية متكامل (السنة، نوع الإجراء، المنفّذ، مفتاح إظهار التجاوزات فقط)، وشارات أعلى المنفّذين، وجدول سجل أحداث الحوكمة عبر الفترات، وزر تصدير `CSV` بنقرة واحدة.

3. **الاختبارات والتعريب الشامل (14 لغة):**
   - إضافة اختبار الوحدة والتكامل `test_period_governance_summary_kpis_filtering_and_csv_export` في `erp-backbone/modules/accounting/tests.py` للتحقق من دقة المؤشرات والفلاتر وتصدير CSV.
   - إضافة **17 مفتاح ترجمة جديداً** عبر جميع ملفات اللغات الـ **14** ليصل الإجمالي إلى **2,233 مفتاحاً متطابقاً** دون أي نقص أو تفاوت.

---

## 2. نتائج بوابات الفحص والتحقق الشامل

| بوابة الفحص | الأمر المنفّذ | النتيجة | التفاصيل |
| :--- | :--- | :--- | :--- |
| **فحص سلامة نظام Django** | `manage.py check` | **PASS** | `0 issues (0 silenced)` |
| **تدقيق عقود الوحدات** | `manage.py audit_modules` | **PASS** | اجتياز **32 / 32** عقد وحدة (`32 contracts passed`) |
| **حزمة الاختبارات الشاملة** | `manage.py test backbone accounting assets bank_reconciliation billing_core crm expenses helpdesk hr inventory manufacturing` | **PASS** | نجاح **295 / 295** اختباراً (`OK`) |
| **تطابق الترجمة (i18n)** | `npm run check:i18n` | **PASS** | **2,233** مفتاحاً متطابقاً عبر **14** لغة، و77 موضوع مساعدة، و259 شرح حقل |
| **فحص الأنواع وبناء الإنتاج** | `vue-tsc --noEmit` & `vite build` | **PASS** | بناء نظيف بدون أخطاء TypeScript أو تحذيرات حزم |

---

## 3. الملفات المشمولة في الاعتماد

- **الخلفية البرمجية (Backend):**
  - `erp-backbone/backbone/urls.py`
  - `erp-backbone/modules/accounting/views.py`
  - `erp-backbone/modules/accounting/tests.py`
- **الواجهة الأمامية والتعريب (Frontend & i18n):**
  - `erp-backbone/frontend/src/AccountingPage.vue`
  - `erp-backbone/frontend/src/en.json` و `erp-backbone/frontend/src/ar.json`
  - `erp-backbone/frontend/src/locales/*.json` (جميع اللغات الـ 14)
- **التوثيق ونقاط التحقق:**
  - `docs/checkpoints/CHECKPOINT_V2_20_18.md`
  - `docs/acceptance/ACCEPTANCE_V2_20_18_AR.md`
  - `CHECKOUT_POINTS.md`

---

## 4. التوصية والخطوة التالية

- الإصدار **`v2.20.18`** جاهز ومعتمد بالكامل للإغلاق التشغيلي ووسم الإصدار في Git، مع إمكانية الانتقال مباشرة إلى **الأولوية 8 (Priority 8)** في خارطة تطوير **ERPi_Pro**.
