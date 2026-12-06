# Release Notes — `v2.23.0` (2026-12-06)

- **Branch:** `master`
- **Release Tag:** `v2.23.0` (`3f652c5`, merged at `ba92cd3`)
- **Milestone:** Priority 11 — Amortization Schedules (`IAS 38` / `IFRS 15`) and Comparative Financial Statements with Budget Variance Analysis (`IAS 1`)

## Highlights (English)
1. **Amortization Schedules & Period-Close Gate (`accounting.0032`, `amortization.py`, `prepayment_audit.py`, `accounting/views.py`):**
   - Added `AmortizationSchedule`, `AmortizationScheduleLine`, `AmortizationRun`, and `AmortizationRunLine` (`0032_amortizationrun_amortizationschedule_and_more`).
   - Supported both **Prepaid Expense** (`prepaid_expense`: DR Expense / CR Prepaid Asset) and **Deferred Revenue** (`deferred_revenue`: DR Deferred Revenue / CR Revenue) schedules using `straight_line` and `actual_days` allocation with final-period rounding absorption (`total_amount - allocated_so_far`).
   - Added idempotent APIs (`GET/POST /api/accounting/amortization-schedules`, `GET /api/accounting/amortization-schedules/<pk>`, `POST /api/accounting/amortization-schedules/<pk>/cancel`, `POST /api/accounting/amortization-run`, `GET /api/accounting/amortization-runs`, and `GET /api/accounting/reports/amortization` with `UTF-8-SIG` CSV export).
   - Added the **9th period-close readiness gate** (`unposted_period_amortization` in `prepayment_audit.py`), blocking period close (`BLOCK`) when due active amortization lines remain unposted.
2. **Comparative Financial Statements & Budget Variance Analysis (`IAS 1` — `comparative_statements.py`, `accounting/views.py`, `backbone/urls.py`):**
   - Added `GET /api/accounting/reports/comparative-income-statement` and `GET /api/accounting/reports/comparative-balance-sheet` comparing current vs. comparative periods (`variance_amount`, `variance_pct`), optional budget versions (`budget_version_id` with `budget_amount`, `budget_variance`, `budget_variance_pct`), `site_id` scoping, and `UTF-8-SIG` CSV export.
3. **Frontend UI, 14-Locale Parity & Verification (`AccountingPage.vue`, `test_amortization_and_comparative_statements.py`):**
   - Added the **Amortization** management tab (schedule creation, line breakdown, monthly batch run, cancellation, and CSV export) and **Comparative Income Statement** / **Comparative Balance Sheet** report views in `AccountingPage.vue`.
   - Synchronized `2,370` paired translation keys across all `14` locales with clean `check:i18n`, `vue-tsc --noEmit`, and `vite build`.

## أبرز التحسينات (العربية)
1. **جداول الإطفاء والترحيل الدوري وفق معياري IAS 38 و IFRS 15 (`accounting.0032`):**
   - إضافة نماذج `AmortizationSchedule` و`AmortizationScheduleLine` و`AmortizationRun` لإدارة إطفاء المصروفات المدفوعة مقدماً (`prepaid_expense`) والإيرادات المؤجلة (`deferred_revenue`) بطريقتي القسط الثابت (`straight_line`) والأيام الفعلية (`actual_days`) مع امتصاص فروق التقريب في القسط الأخير.
   - إضافة واجهات برمجية محمية بعدم التكرار (`Idempotency-Key`) لإنشاء الجداول ومعاينة الأقساط وتشغيل الإطفاء الشهري وتصدير التقارير بصيغة `CSV (UTF-8-SIG)`.
   - إضافة **البوابة التاسعة لجاهزية إقفال الفترة** (`unposted_period_amortization`) لمنع إقفال الفترة المالية قبل ترحيل سطور الإطفاء المستحقة.
2. **القوائم المالية المقارنة وتحليل انحرافات الموازنة وفق معيار IAS 1:**
   - إضافة تقارير **قائمة الدخل المقارنة** و**الميزانية العمومية المقارنة** لحساب الفروقات النقدية والنسبية بين فترتين ماليّتين، ومقارنة الأداء الفعلي مع نسخ الموازنة (`budget_version_id`) وتصفية المواقع (`site_id`) مع تصدير `CSV`.
3. **الواجهة الأمامية والتعريب والاختبارات:**
   - دمج تبويب الإطفاء والقوائم المقارنة في `AccountingPage.vue` ومزامنة **2,370 مفتاح ترجمة** عبر جميع اللغات الـ **14** مع اجتياز **71/71** اختباراً خلفياً (`OK`).

## Verification Summary
- Accounting Test Suite (`manage.py test accounting -v 2`): **71/71 tests passed (`OK`)**
- Frontend Production Build (`npm run check:i18n && vue-tsc --noEmit && vite build`): **2,370 paired keys across 14 locales**, clean production bundle
