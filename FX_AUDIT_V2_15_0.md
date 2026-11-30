# ERPi Pro v2.15.0 — Cross-Module FX Audit Report (Audit Only)

- **Date:** 2026-11-30
- **Scope:** Read-only architectural & accounting audit across `hr` (`payroll`), `assets`, and `supply` (inter-site transfers)
- **Objective:** Identify multi-currency gaps and hardcoded functional currency assumptions without modifying sensitive financial code in `v2.15.0`, establishing a zero-regression implementation blueprint for `v2.16.0`.

---

## 1. Executive Summary

| Module | Current FX Readiness | Risk Level | `v2.16.0` Target Scope |
| :--- | :--- | :--- | :--- |
| **`hr` (`payroll`)** | Single-currency (functional ledger currency only) | **High** (Recurring monthly GL postings & employee payslips) | Add contract/compensation currency, batch FX rate snapshot on `PayrollRun`, base-currency conversion for `PAY-*` GL lines, and realized FX variance on foreign bank payment settlement. |
| **`assets`** | Partial metadata (`purchase_currency` stored, no `exchange_rate` or `base_purchase_cost`) | **Medium** (Historical cost valuation under IAS 16 / IAS 21) | Store historical `exchange_rate` and locked `base_purchase_cost` at acquisition; use locked base cost for depreciation and asset disposal/transfer reporting. |
| **`supply`** | Functional-currency valuation with 1 hardcoded `"AED"` string (`modules/supply/accounting.py:25`) | **Low** (Non-monetary inventory movements; 1 metadata bug) | Replace hardcoded `"AED"` in `loss_movement()` `facts` payload with dynamic `ledger.currency`. |

---

## 2. Detailed Findings & `v2.16.0` Remediation Plan

### 2.1 Payroll (`modules/hr/models.py` & `modules/hr/payroll.py`)
- **Current Behavior:**
  - `Compensation` (`basic`, `allowance`), `PayrollInput` (`amount`), `Payslip` (`gross`, `deduction`, `net`), and `Payment` (`amount`) store raw `Decimal` amounts with no `currency`, `exchange_rate`, or `base_amount` fields.
  - `payroll_entry()` (`modules/hr/payroll.py:194–208`) posts `PAY-BASIC`, `PAY-ALLOW`, `PAY-EXTRA`, `PAY-NET`, and `PAY-DEDUCT` directly into the functional `ledger` assuming all compensation terms are denominated in `ledger.currency`.
  - `advance(action="pay")` (`modules/hr/payroll.py:267–281`) settles `PAY-NET` against bank account `1100` in functional currency only, with no realized FX calculation if paid from a foreign-currency bank account or settled at a different spot rate than the accrual date.
- **Recommended `v2.16.0` Changes:**
  1. Add `currency` (`CharField(max_length=3, blank=True)`, defaulting to `ledger.currency`) on `Compensation` (and optionally `PayrollInput`).
  2. Snapshot `fx_rates` (`JSONField`) on `PayrollRun` at `calculate` / `approve` time and store `currency`, `exchange_rate`, `base_gross`, `base_deduction`, and `base_net` inside `Payslip.snapshot` (or dedicated `base_*` columns).
  3. Post `payroll_entry()` lines in `ledger.currency` using `base_*` amounts, and post realized FX gain/loss (`FX-GAIN` / `FX-LOSS`) in `advance(action="pay")` when settlement rate differs from accrual rate.

### 2.2 Fixed Assets (`modules/assets/models.py` & `modules/assets/views.py`)
- **Current Behavior:**
  - `Asset` (`modules/assets/models.py:8–10`) stores `purchased_on`, `purchase_cost`, and `purchase_currency` (validated against `CURRENCIES` in `modules/assets/views.py:110–112`).
  - However, `Asset` lacks `exchange_rate` and `base_purchase_cost`. Under IAS 21 (non-monetary items carried at historical cost), foreign-currency fixed asset acquisitions must be translated using the exchange rate at the transaction (`purchased_on`) date and locked in functional currency.
- **Recommended `v2.16.0` Changes:**
  1. Add `exchange_rate` (`DecimalField(max_digits=18, decimal_places=8, null=True, blank=True)`) and `base_purchase_cost` (`DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)`) to `Asset`.
  2. Auto-resolve the spot rate on `purchased_on` when `purchase_currency != ledger.currency` (allowing explicit rate override on creation/edit) and compute `base_purchase_cost = convert_to_base(purchase_cost, exchange_rate)`.
  3. Expose `exchange_rate` and `base_purchase_cost` in `AssetDetailPage.vue` and `AssetsPage.vue`.

### 2.3 Supply & Inter-Site Transfers (`modules/supply/accounting.py`)
- **Current Behavior:**
  - Inventory transfers (`transfer_out`, `transfer_in`, `transfer_back`, `transfer_loss`) value stock movements in functional ledger currency (`move.value` and `facts["transit_value"]`).
  - In `loss_movement()` (`modules/supply/accounting.py:22–25`), the `Movement.facts` dictionary hardcodes `"currency": "AED"` instead of resolving `ledger.currency`.
- **Recommended `v2.16.0` Changes:**
  1. Replace `"currency": "AED"` in `modules/supply/accounting.py:25` with `"currency": ledger.currency` (matching the pattern implemented in `projects` and `manufacturing` in `v2.14.0-beta.1`).
  2. Add a regression test verifying `transfer_loss` records `ledger.currency` dynamically when the ledger is configured with a non-AED functional currency.
