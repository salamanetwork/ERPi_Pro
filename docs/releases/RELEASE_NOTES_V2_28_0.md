# Release Notes — `v2.28.0` (2026-12-08)

- **Branch:** `master`
- **Release Tag:** `v2.28.0`
- **Milestone:** Priority 16 — UAE Corporate Tax (`IAS 12` — 9% above 375,000 AED threshold), Revenue from Contracts with Customers (`IFRS 15` — Multi-Obligation SSP Allocation & POC Recognition), and Period-Close Gates #17 & #18

## Highlights (English)
1. **UAE Corporate Tax Engine (`IAS 12` — `modules/accounting/corporate_tax.py`, `accounting` migration `0038`, `views.py`, `backbone/urls.py`):**
  - Added `CorporateTaxAdjustment` (`addback` non-deductible expenses, `deduction`, `exempt` income) and `CorporateTaxReturn` supporting UAE Federal Corporate Tax computation (`0%` up to `375,000 AED` threshold, `9%` statutory rate above threshold).
  - Automated period-end current tax provision journal posting (`ias12_corporate_tax`) debiting `CORP-TAX-EXPENSE` and crediting `CORP-TAX-PAYABLE` with full idempotency and audit trail.
  - Added REST APIs: `GET/POST /api/accounting/corporate-tax/adjustments`, `GET /api/accounting/periods/<period_id>/corporate-tax-preview`, and `POST /api/accounting/periods/<period_id>/corporate-tax-run`.
2. **Revenue from Contracts with Customers (`IFRS 15` — `modules/accounting/ifrs15_contracts.py`, `accounting` migration `0038`, `views.py`, `backbone/urls.py`):**
  - Added `RevenueContract`, `PerformanceObligation`, and `ContractRevenueScheduleRun` supporting Standalone Selling Price (`SSP`) transaction price allocation across multi-obligation contracts.
  - Implemented Percentage-of-Completion (`POC`) revenue recognition across `cost_to_cost`, `milestone_pct`, and `point_in_time` obligations, automatically distinguishing unbilled revenue (`CONTRACT-ASSET`) from unearned customer billings (`CONTRACT-LIABILITY`) and posting balanced GL entries (`ifrs15_revenue`).
  - Added REST APIs: `GET/POST /api/accounting/revenue-contracts`, `GET /api/accounting/periods/<period_id>/contract-revenue-preview`, and `POST /api/accounting/periods/<period_id>/contract-revenue-run`.
3. **Period-Close Readiness Gates #17 & #18 (`modules/accounting/prepayment_audit.py`):**
  - Added Gate #17 (`uncalculated_corporate_tax`) and Gate #18 (`unrecognized_contract_revenue`) — expanding automated period-close governance to **18 gates**.
4. **Quality & Regression:**
  - Verified with `accounting.test_v228_corporate_tax_ifrs15` (`3/3` passing), full cross-module regression (`136 / 136` tests passing across `accounting`, `projects`, `inventory`, and `hr`), and `32 / 32` module contracts (`manage.py audit_modules`).

## أبرز التحديثات (العربية)
1. **محرك ضريبة الشركات الإماراتية وفق معيار `IAS 12` (`accounting` 0038):** احتساب الدخل الخاضع للضريبة بعد تعديل المصروفات غير القابلة للخصم (`addback`) والإيرادات المعفاة (`exempt`) وتطبيق الشريحة المعفاة (`375,000 درهم` بنسبة `0%`) ونسبة `9%` على ما يزيد عن الحد، مع ترحيل مخصص الضريبة (`CORP-TAX-EXPENSE` / `CORP-TAX-PAYABLE`) وربطه ببوابة الإغلاق **#17** (`uncalculated_corporate_tax`).
2. **محرك عقود الإيرادات ونسبة الإنجاز وفق معيار `IFRS 15` (`accounting` 0038):** توزيع سعر المعاملة على التزامات الأداء وفق سعر البيع المستقل (`SSP`)، والاعتراف بالإيرادات حسب نسبة الإنجاز (`cost_to_cost` / `milestone_pct` / `point_in_time`) مع التمييز الآلي بين أصول العقود غير المفوترة (`CONTRACT-ASSET`) والتزامات العقود (`CONTRACT-LIABILITY`) وربطه ببوابة الإغلاق **#18** (`unrecognized_contract_revenue`).
3. **الاعتماد والاختبارات:** اجتياز **136 / 136** اختباراً شاملاً عبر وحدات المحاسبة والمشاريع والمخزون والموارد البشرية مع **32 / 32** عقداً برمجياً.
