# Checkpoint `v2.27.0` — IAS 2 Inventory Valuation, IAS 37 Provisions & Period-Close Gates #15–#16

- **Date:** 2026-12-08
- **Branch:** `master`
- **Previous Tag:** `v2.26.0` (`b120491`)
- **Release Tag:** `v2.27.0`
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.27.0` — Priority 15)
1. **Inventory Cost Layers & Lower of Cost or NRV (`IAS 2` — `modules/inventory/valuation.py`, `inventory` migration `0010`, `views.py`, `backbone/urls.py`):**
  - Added `InventoryCostLayer`, `InventoryNRVValuationRun`, and `InventoryNRVValuationLine` supporting `FIFO` and `AVCO` cost layer tracking and Lower of Cost or NRV write-down runs (`INV-NRV-LOSS` / `INV-NRV-ALLOWANCE`).
  - Exposed REST APIs: `GET/POST /api/inventory/valuation/nrv-preview`, `POST /api/inventory/valuation/nrv-run`, and `GET /api/inventory/valuation/cost-layers`.
2. **Provisions, Contingent Liabilities & Automated Warranties (`IAS 37` — `modules/accounting/provisions.py`, `accounting` migration `0037`, `sales/ledger.py`, `views.py`, `backbone/urls.py`):**
  - Added `ProvisionCase`, `ProvisionMovement`, `WarrantyProvisionPolicy`, and `WarrantyAccrualRecord` supporting obligation recognition, utilization, remeasurement, automated invoice warranty accrual during `process_sales`, and expired warranty release.
  - Exposed REST APIs: `GET/POST /api/accounting/provisions`, `POST /api/accounting/provisions/<pk>/move`, `GET/POST /api/accounting/provisions/warranty-policies`, and `POST /api/accounting/provisions/warranty-release`.
3. **Period-Close Readiness Gates #15 & #16 (`modules/accounting/prepayment_audit.py`):**
  - Added Gate #15 (`unreconciled_inventory_nrv`) and Gate #16 (`unreviewed_period_provisions`) — expanding total period-close governance checks to **16 automated gates**.
4. **Verification Gates:**
  - `modules/accounting/test_v227_ias2_ias37.py` (`4/4` passing).
  - Full `accounting` + `inventory` + `sales` regression suite: **`107 / 107` tests passing** and **`32 / 32` contracts passed**.
