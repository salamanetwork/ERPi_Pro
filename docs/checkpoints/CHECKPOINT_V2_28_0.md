# Checkpoint `v2.28.0` — UAE Corporate Tax (IAS 12), IFRS 15 Revenue Contracts & Period-Close Gates #17–#18

- **Date:** 2026-12-08
- **Branch:** `master`
- **Previous Tag:** `v2.27.0` (`cc8500c`)
- **Release Tag:** `v2.28.0`
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.28.0` — Priority 16)
1. **UAE Corporate Tax Engine (`IAS 12` — `modules/accounting/corporate_tax.py`, `accounting` migration `0038`, `views.py`, `backbone/urls.py`):**
  - Added `CorporateTaxAdjustment` and `CorporateTaxReturn` computing taxable profit (`0%` up to `375,000 AED`, `9%` above threshold) and posting balanced current tax provisions (`CORP-TAX-EXPENSE` / `CORP-TAX-PAYABLE`).
  - Exposed REST APIs: `GET/POST /api/accounting/corporate-tax/adjustments`, `GET /api/accounting/periods/<period_id>/corporate-tax-preview`, and `POST /api/accounting/periods/<period_id>/corporate-tax-run`.
2. **IFRS 15 Revenue Contracts & POC Engine (`modules/accounting/ifrs15_contracts.py`, `accounting` migration `0038`, `views.py`, `backbone/urls.py`):**
  - Added `RevenueContract`, `PerformanceObligation`, and `ContractRevenueScheduleRun` supporting SSP allocation, `cost_to_cost` / `milestone_pct` / `point_in_time` revenue recognition, and `CONTRACT-ASSET` / `CONTRACT-LIABILITY` balance sheet classification.
  - Exposed REST APIs: `GET/POST /api/accounting/revenue-contracts`, `GET /api/accounting/periods/<period_id>/contract-revenue-preview`, and `POST /api/accounting/periods/<period_id>/contract-revenue-run`.
3. **Period-Close Readiness Gates #17 & #18 (`modules/accounting/prepayment_audit.py`):**
  - Added Gate #17 (`uncalculated_corporate_tax`) and Gate #18 (`unrecognized_contract_revenue`) — expanding total period-close governance checks to **18 automated gates**.
4. **Verification Gates:**
  - `modules/accounting/test_v228_corporate_tax_ifrs15.py` (`3/3` passing).
  - Full `accounting` + `projects` + `inventory` + `hr` regression suite: **`136 / 136` tests passing** and **`32 / 32` contracts passed**.
