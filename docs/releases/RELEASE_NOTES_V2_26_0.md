# Release Notes — `v2.26.0` (2026-12-07)

- **Branch:** `master`
- **Release Tag:** `v2.26.0` (`b120491`)
- **Milestone:** Priority 14 — Leases & Right-of-Use Assets (`IFRS 16`), Deferred Tax (`IAS 12`), and Period-Close Gates #13 & #14

## Highlights (English)
1. **Leases & Right-of-Use Assets (`IFRS 16` — `modules/accounting/leases.py`, `accounting` migration `0036`, `views.py`, `backbone/urls.py`):**
   - Added `LeaseContract` and `LeaseScheduleLine` with present-value discounting to recognize `ROU-ASSET` and `LEASE-LIABILITY` at commencement, generate monthly amortization & effective-interest schedules, and post batch period lease entries (`ifrs16_lease`).
   - Added REST APIs: `GET/POST /api/accounting/leases`, `GET /api/accounting/leases/<pk>/schedule`, and `POST /api/accounting/leases/period-run`.
2. **Deferred Tax Assets & Liabilities (`IAS 12` — `modules/accounting/deferred_tax.py`, `accounting` migration `0036`, `views.py`, `backbone/urls.py`):**
   - Added `DeferredTaxConfig` (default 9% UAE Corporate Tax rate), `DeferredTaxItem` (deductible & taxable temporary differences), and `DeferredTaxRun` posting net period movements across `DEFERRED-TAX-ASSET`, `DEFERRED-TAX-LIABILITY`, and `DEFERRED-TAX-EXPENSE`.
   - Added REST APIs: `GET/POST /api/accounting/deferred-tax/config`, `GET/POST /api/accounting/deferred-tax/items`, `GET /api/accounting/deferred-tax/preview`, and `POST /api/accounting/deferred-tax/run`.
3. **Period-Close Readiness Gates #13 & #14 (`modules/accounting/prepayment_audit.py`):**
   - Added Gate #13 (`unposted_period_leases`) and Gate #14 (`unposted_period_deferred_tax`) — expanding automated close governance to **14 gates**.
4. **Quality & Regression:**
   - Verified with `test_v226_ifrs16_ias12.py` and full `accounting` + `hr` regression suite (**111 / 111** tests passing).

## أبرز التحديثات (العربية)
1. **عقود الإيجار وأصول حق الاستخدام وفق معيار `IFRS 16` (`accounting` 0036):** خصم التدفقات بالقيمة الحالية للاعتراف بأصل حق الاستخدام (`ROU-ASSET`) والتزام الإيجار (`LEASE-LIABILITY`)، وجدولة الإهلاك والفائدة الفعّالة، والترحيل الدوري المجمّع مع بوابة الإغلاق **#13** (`unposted_period_leases`).
2. **الضرائب المؤجلة وفق معيار `IAS 12` (`accounting` 0036):** إدارة الفروق المؤقتة القابلة للخصم والخاضعة للضريبة بمعدل ضريبة الشركات (9% افتراضياً)، وترحيل صافي حركة `DEFERRED-TAX-ASSET` و `DEFERRED-TAX-LIABILITY` و `DEFERRED-TAX-EXPENSE` مع بوابة الإغلاق **#14** (`unposted_period_deferred_tax`).
3. **الاعتماد والاختبارات:** اجتياز **111 / 111** اختباراً شاملاً في وحدات المحاسبة والموارد البشرية.
