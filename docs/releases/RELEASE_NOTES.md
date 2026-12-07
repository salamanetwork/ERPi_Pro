# Release Notes — `v2.27.0` (2026-12-08)

- **Branch:** `master`
- **Release Tag:** `v2.27.0`
- **Milestone:** Priority 15 — Inventory Valuation & NRV (`IAS 2`), Provisions & Contingent Liabilities (`IAS 37`), Automated Sales Warranties, and Period-Close Gates #15 & #16

## Highlights (English)
1. **Inventory Cost Layers & Lower of Cost or NRV (`IAS 2` — `modules/inventory/valuation.py`, `inventory` migration `0010`, `views.py`, `backbone/urls.py`):**
  - Added `InventoryCostLayer`, `InventoryNRVValuationRun`, and `InventoryNRVValuationLine` supporting `FIFO` and `AVCO` (Weighted Average Cost) cost layer tracking across receipts and issues.
  - Added period-end Lower of Cost or Net Realizable Value (`NRV`) assessment and automated write-down journal posting (`ias2_nrv`) debiting `INV-NRV-LOSS` and crediting `INV-NRV-ALLOWANCE` (with NRV recovery reversals up to original cost).
  - Added REST APIs: `GET/POST /api/inventory/valuation/nrv-preview`, `POST /api/inventory/valuation/nrv-run`, and `GET /api/inventory/valuation/cost-layers`.
2. **Provisions, Contingent Liabilities & Automated Warranties (`IAS 37` — `modules/accounting/provisions.py`, `accounting` migration `0037`, `sales/ledger.py`, `views.py`, `backbone/urls.py`):**
  - Added `ProvisionCase`, `ProvisionMovement`, `WarrantyProvisionPolicy`, and `WarrantyAccrualRecord` supporting present-obligation recognition (`PROVISION-EXP` / `PROVISION-LIAB`), utilization, increase/reversal remeasurements, and contingent liability disclosure tracking.
  - Integrated automated sales-invoice warranty provisioning (`apply_invoice_warranty_provision` during `process_sales`) and batch expired-warranty release (`POST /api/accounting/provisions/warranty-release`).
  - Added REST APIs: `GET/POST /api/accounting/provisions`, `POST /api/accounting/provisions/<pk>/move`, `GET/POST /api/accounting/provisions/warranty-policies`, and `POST /api/accounting/provisions/warranty-release`.
3. **Period-Close Readiness Gates #15 & #16 (`modules/accounting/prepayment_audit.py`):**
  - Added Gate #15 (`unreconciled_inventory_nrv`) and Gate #16 (`unreviewed_period_provisions`) — expanding automated close governance to **16 gates**.
4. **Quality & Regression:**
  - Verified with `accounting.test_v227_ias2_ias37` (`4/4` passing), full cross-module regression (`107 / 107` tests passing across `accounting`, `inventory`, and `sales`), and `32 / 32` module contracts (`manage.py audit_modules`).

## أبرز التحديثات (العربية)
1. **تقييم المخزون وطبقات التكلفة وصافي القيمة القابلة للتحقق وفق معيار `IAS 2` (`inventory` 0010):** تتبع طبقات التكلفة بنظامي `FIFO` و `AVCO`، وتقييم التكلفة أو صافي القيمة القابلة للتحقق أيهما أقل (`NRV`) مع ترحيل مخصص الهبوط (`INV-NRV-LOSS` / `INV-NRV-ALLOWANCE`) وربطه ببوابة الإغلاق **#15** (`unreconciled_inventory_nrv`).
2. **المخصصات والالتزامات المحتملة ومخصصات الضمان الآلية وفق معيار `IAS 37` (`accounting` 0037):** إدارة قضايا المخصصات وحركات الاستخدام والزيادة والعكس، والاحتساب والترحيل الآلي لمخصصات الضمان عند ترحيل فواتير المبيعات وتحرير المخصصات المنتهية مع بوابة الإغلاق **#16** (`unreviewed_period_provisions`).
3. **الاعتماد والاختبارات:** اجتياز **107 / 107** اختباراً شاملاً عبر وحدات المحاسبة والمخزون والمبيعات مع **32 / 32** عقداً برمجياً.
