# Release Notes — `v2.24.0` (2026-12-06)

- **Branch:** `master`
- **Release Tag:** `v2.24.0`
- **Milestone:** Priority 12 — Cash Flow Statement (`IAS 7`), VAT Return & Tax Audit Pack (Period-Close Gate #10), and Multi-Entity Consolidation & Intercompany Eliminations (`IFRS 10`)

## Highlights (English)
1. **Cash Flow Statement (`IAS 7` — Indirect Method — `accounting/cash_flow.py`, `accounting/views.py`, `backbone/urls.py`):**
   - Added `GET /api/accounting/reports/cash-flow` reconciling net income to operating cash flow via non-cash adjustments (depreciation, amortization, unrealized FX) and working-capital deltas (AR, inventory, prepayments, AP), alongside investing/financing sections and opening-to-closing cash reconciliation (`is_reconciled`).
   - Supported prior-period comparison (`compare_from`, `compare_to`), `site_id` filtering, and `UTF-8-SIG` CSV export.
2. **VAT Return, Tax Audit Pack & Period-Close Gate #10 (`accounting.0033`, `vat_return.py`, `prepayment_audit.py`, `accounting/views.py`):**
   - Added `TaxReturnFiling` (`0033_taxreturnfiling_intercompanyeliminationrule`) and `GET /api/accounting/reports/vat-return` computing the 5-box VAT return schedule (Standard-Rated Outputs, Zero-Rated/Exempt Outputs, Recoverable Standard-Rated Inputs, Non-Recoverable/Exempt Inputs, and Net VAT Payable/Refundable) with `UTF-8-SIG` CSV export.
   - Added `GET/POST /api/accounting/vat-filings` and `POST /api/accounting/vat-filings/<pk>/submit` to persist and finalize VAT filings (`draft` / `filed`).
   - Added the **10th period-close readiness gate** (`unfiled_period_vat_return` in `prepayment_audit.py`), blocking period close (`BLOCK`) when taxable VAT activity exists in a period without a filed `TaxReturnFiling`.
3. **Multi-Entity Consolidation & Intercompany Eliminations (`IFRS 10` — `accounting.0033`, `consolidation.py`, `accounting/views.py`):**
   - Added `IntercompanyEliminationRule` (`0033_taxreturnfiling_intercompanyeliminationrule`) for reciprocal `income_statement` and `balance_sheet` elimination pairs.
   - Added `GET/POST /api/accounting/intercompany-rules`, `DELETE /api/accounting/intercompany-rules/<pk>`, and `GET /api/accounting/reports/consolidation` generating 3-column statements (**Combined / Eliminations / Consolidated**) across Income Statement and Balance Sheet, reciprocal balance checks (`intercompany_balance_check`), `site_ids` scoping, and `UTF-8-SIG` CSV export.
4. **Frontend UI, 14-Locale Parity, Bilingual Media & Verification (`AccountingPage.vue`, `test_v224_ias7_vat_consolidation.py`):**
   - Added **Cash Flow Statement (IAS 7)**, **VAT Return & Filing**, and **Multi-Entity Consolidation (IFRS 10)** workspaces in `AccountingPage.vue`.
   - Synchronized `2,409` paired translation keys across all `14` locales (`check:i18n`, `vue-tsc --noEmit`, and `vite build` clean), refreshed bilingual guide screenshots, and verified **74/74** accounting tests (`91/91` cross-module + contract tests, `32/32` module contracts).

## أبرز التحسينات (العربية)
1. **قائمة التدفقات النقدية وفق معيار IAS 7 (الطريقة غير المباشرة):**
   - إضافة واجهة `/api/accounting/reports/cash-flow` لتسوية صافي الربح المحاسبي إلى صافي التدفقات النقدية التشغيلية عبر تعديلات البنود غير النقدية والتغيرات في رأس المال العامل، مع تصنيف الأنشطة الاستثمارية والتمويلية ومطابقة الرصيد النقدي الافتتاحي والختامي والمقارنة مع فترة سابقة وتصدير `CSV (UTF-8-SIG)`.
2. **إقرار ضريبة القيمة المضافة وحزمة التدقيق وبوابة الإغلاق العاشرة (`accounting.0033`):**
   - إضافة نموذج `TaxReturnFiling` وتقرير `/api/accounting/reports/vat-return` لحساب صناديق الإقرار الضريبي الخمسة وإدارة تقديم الإقرارات واعتمادها (`draft` / `filed`).
   - إضافة **البوابة العاشرة لجاهزية إقفال الفترة** (`unfiled_period_vat_return`) لمنع إقفال الفترة المحاسبية عند وجود حركات ضريبية غير مقدمة في إقرار معتمد.
3. **القوائم المالية الموحدة والاستبعادات المتبادلة وفق معيار IFRS 10 (`accounting.0033`):**
   - إضافة نموذج `IntercompanyEliminationRule` وتقرير `/api/accounting/reports/consolidation` لإصدار قائمة الدخل والميزانية العمومية الموحدة بالأعمدة الثلاثة (**مجمّع / الاستبعادات / موحد**) مع فحص توازن الحسابات المتبادلة وتصدير `CSV`.
4. **الواجهة الأمامية والتعريب والوسائط والاختبارات:**
   - دمج التقارير ولوحات الإدارة في `AccountingPage.vue` ومزامنة **2,409 مفتاح ترجمة** عبر جميع اللغات الـ **14** وتحديث الوسائط التوضيحية واجتياز **74/74** اختباراً خلفياً لوحدة المحاسبة (`OK`).

## Verification Summary
- Accounting Test Suite (`manage.py test accounting -v 2`): **74/74 tests passed (`OK`)**
- Full Cross-Module & Contract Suite (`accounting assets sales backbone.test_module_contract`): **91/91 tests passed (`OK`)**, `32/32` module contracts verified
- Frontend Production Build (`npm run check:i18n && vue-tsc --noEmit && vite build`): **2,409 paired keys across 14 locales**, clean production bundle
