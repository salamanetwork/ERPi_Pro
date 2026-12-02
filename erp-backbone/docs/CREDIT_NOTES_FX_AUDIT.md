# Credit Notes & Prepayments Netting Realized FX Audit (`v2.19.0`)

- **Target Release:** `v2.19.0` (Path A — IFRS 15 & IAS 21 Realized FX Completeness)
- **Base Commit:** `f07908d` (`master` / `v2.18.0`)
- **Audit Status:** **COMPLETED**
- **Inspected Files:**
  - `modules/sales/views.py` (`credit`, `invoice_balance`, `receipt`)
  - `modules/sales/ledger.py` (`sales_lines` for `invoice`, `receipt`, `credit`, `return`)
  - `modules/accounting/payable_views.py` (`post_invoice`, `post_settlement`, `payments`, `credits`)
  - `modules/accounting/payables.py` (`exposure`, `transaction_exposure`, `return_split`)
  - `modules/accounting/services.py` (`resolve_rate`, `convert_to_base`)

---

## Executive Gap Summary

| # | Scenario | Standard | Audit Finding | Severity | v2.19.0 Action |
|---|---|---|---|---|---|
| 1A | **Sales Credit Note at Different FX Rate** | IFRS 15.70 / IAS 21.28 | **CONFIRMED GAP:** `views.credit()` hardcodes `exchange_rate=bill.exchange_rate` (line 394); `ledger.sales_lines()` (lines 73–78) posts no `FX-REALIZED` entry. | High (P&L) | **Fix in v2.19.0** (`resolve_sales_fx` + `FX-REALIZED` posting) |
| 1B | **Supplier Credit Note at Different FX Rate** | IAS 21.28 | **CONFIRMED GAP:** `payable_views.credits()` (lines 435–443) passes base-currency `part["amount"]` with default `currency_code="AED", rate=1` to `post_settlement()`, ignoring `current.currency` and credit FX rate delta. | High (P&L) | **Fix in v2.19.0** (currency/rate-aware AP credit settlement + `FX-REALIZED`) |
| 2 | **Multiple Partial Payments FX Rounding Drift** | IAS 21.28 | **PARTIAL GAP:** AP `payments()` (line 377) clamps final payment to `base_rem` when `tx_alloc == tx_rem`, eliminating rounding drift; AR `sales_lines()` (line 63) converts each tranche independently without final-tranche residual clamping. | Medium (BS) | **Fix in v2.19.0** (clamp final AR receipt allocation to remaining invoice base balance) |
| 3 | **Prepayment Netting / Application FX** | IAS 21.16 / IFRIC 22 | **ARCHITECTURAL GAP:** No `CustomerPrepayment` or `SupplierPrepayment` model/workflow exists yet in `sales` or `accounting` (only HR employee payroll advances exist). | Medium (Feature) | **Design & implement Customer/Vendor Prepayment + FX Netting** (or scope cleanly into v2.19.0 Phase C) |
| 4 | **Credit Note + Cash Refund on Paid Invoice** | IFRS 15 / IAS 21.28 | **CONFIRMED GAP:** Linked to Scenario 1A; issuing a credit note on a settled invoice uses original invoice rate instead of refund/credit rate. | High (P&L) | **Resolved via Scenario 1A + Refund FX test** |

---

## Detailed Code Trace & Scenarios

### Scenario 1A: Sales Credit Note at Different FX Rate (`modules/sales/`)
- **Reference Case:** Invoice `USD 1,000 @ 3.67 = AED 3,670.00`; Credit Note `USD 500 @ 3.70 = AED 1,850.00`.
- **Current Code (`modules/sales/views.py:393-395`):**
  ```python
  row = create(user, "credit", bill.site_id, bill.customer, day, lines, source=bill, order=bill.order,
               currency=bill.currency, exchange_rate=bill.exchange_rate,
               snapshot=bill.snapshot, status="issued", reason=string(data, "reason", 1000))
  ```
- **Current Ledger (`modules/sales/ledger.py:73-78`):**
  ```python
  if doc.kind == "credit":
      delivery = originating_rule(doc.source.source if doc.source.source_id else doc.source)
      return rule, [
          (delivery.revenue, base_amount, tx_val),
          (original.offset, -base_amount, -tx_val),
      ]
  ```
- **Expected Accounting (IFRS 15 + IAS 21.28):**
  - `Dr Revenue`: `1,835.00 AED` (`500 @ 3.67`, original invoice rate `source_rate`)
  - `Cr AR`: `-1,850.00 AED` (`500 @ 3.70`, credit note rate `rate`)
  - `Dr FX-REALIZED`: `+15.00 AED` (`base_amount - base_source`, realized FX loss on credit note)

### Scenario 1B: Supplier Credit Note at Different FX Rate (`modules/accounting/payable_views.py`)
- **Current Code (`modules/accounting/payable_views.py:435-443`):**
  - `credits()` builds `allocations` using `amount=Decimal(part["amount"])` (stock return base cost) and calls `post_settlement(..., currency_code="AED", rate=Decimal("1.00000000"))` by default, bypassing `current.currency`, `current.exchange_rate`, and `FX-REALIZED`.
- **Expected Accounting (IAS 21.28):**
  - Reduce `AP-CONTROL` at the invoice's carrying rate (`inv_base = convert_to_base(tx_credit, current.exchange_rate)`), credit `AP-RETURNS` at the credit/return rate (`credit_base = convert_to_base(tx_credit, credit_rate)`), and post `fx_diff = credit_base - inv_base` to `FX-REALIZED`.

### Scenario 2: Multiple Partial Payments FX Residual Clamping
- **AP (`modules/accounting/payable_views.py:377-380`):** Already handles final payment clamping (`elif tx_alloc == tx_rem: ap_base_alloc = base_rem`), ensuring zero base-currency residual when `tx_rem == 0`.
- **AR (`modules/sales/ledger.py:60-66`):** Currently computes `alloc_base = convert_to_base(alloc_tx, inv.exchange_rate)` per tranche. If `USD 1,000 @ 3.675` (`3,675.00 AED`) is settled in 3 tranches of `333.33 + 333.33 + 333.34`, individual rounding produces `1,224.99 + 1,224.99 + 1,225.02 = 3,675.00` (or `±0.01` drift on other rates). Clamping the final tranche when `invoice_balance(inv) == 0` guarantees exact base-currency zeroing.

### Scenario 3: Prepayments & Advance Netting (`IAS 21.16`)
- **Finding:** Neither `modules/sales` nor `modules/accounting` currently has a dedicated `CustomerPrepayment` / `SupplierPrepayment` document kind or netting endpoint.
- **Architectural Options for Phase C:**
  1. **Option C1 (Lightweight Document Kind):** Add `kind="prepayment"` to `sales.Document` (posts `Dr Bank / Cr Customer Advances` at deposit FX rate) and allow `receipt` / invoice settlement to net open `prepayment` documents against invoices, realizing FX between deposit rate and invoice rate (or locking revenue at deposit rate per IAS 21.16).
  2. **Option C2 (AP Advance Settlement):** Add `kind="advance"` to `SupplierSettlement` (posts `Dr Supplier Advances / Cr Bank` at payment FX rate) and net against `SupplierInvoice` on posting/settlement.

---

## Shared Helper Specification (`modules/accounting/services.py`)

```python
def compute_realized_fx_on_settlement(
    *,
    original_rate: Decimal,
    settlement_rate: Decimal,
    foreign_amount: Decimal,
    is_asset: bool,
) -> Decimal:
    """
    Compute signed base-currency realized FX gain/loss for ledger posting:
    - Positive (+) = Realized FX Loss (debit expense account FX-REALIZED)
    - Negative (-) = Realized FX Gain (credit expense account FX-REALIZED)
    """
    orig_base = convert_to_base(foreign_amount, original_rate)
    sett_base = convert_to_base(foreign_amount, settlement_rate)
    delta = sett_base - orig_base
    return -delta if is_asset else delta
```

---

## Implementation Status (`feature/v2.19.0-credit-notes-fx`)

- **Shared FX Settlement Helper (`modules/accounting/services.py`):** Added `compute_realized_fx_on_settlement()` for consistent IAS 21 realized FX gain/loss computation across AR and AP settlements.
- **Sales Credit Notes & Partial Receipts (`modules/sales/views.py`, `modules/sales/ledger.py`):**
  - Resolved spot exchange rate at credit note date via `resolve_sales_fx` (with optional explicit `exchange_rate` override).
  - Posted realized FX differences (`FX-REALIZED`) when credit note exchange rate differs from the original invoice rate.
  - Clamped final partial receipt base AR settlement to exact remaining invoice base balance to eliminate multi-tranche rounding drift.
- **Supplier Credit Notes (`modules/accounting/payable_views.py`):**
  - Extended `GET/POST /api/ap/invoices/<pk>/credits` to support foreign-currency supplier credit notes, rate resolution, and automatic `FX-REALIZED` posting via `post_settlement()`.
- **Verification:** Full test suite passed (`94/94` tests OK across all modules, including dedicated integration tests in `sales/tests.py` and `accounting/test_payables.py`).
