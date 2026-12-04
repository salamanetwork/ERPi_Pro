# Checkpoint — `v2.20.1` (AP Prepayment Refund Reservation Consistency & List Aggregation Hotfix)

- **Release Tag:** `v2.20.1`
- **Date:** 2026-12-04
- **Quality Gates:**
  - `python manage.py makemigrations --check --dry-run`: **No changes detected**
  - `python manage.py audit_modules`: **32 / 32 module contracts passed**
  - `python manage.py test --noinput accounting`: **33 / 33 tests passing** (`103.315s`)
  - Full system suite (`backbone` + 27 modules): **454 / 456 passing** (2 pre-existing `planner` middleware test assertions unrelated to accounting)

## Delivered Scope (`v2.20.1`)

1. **AP Prepayment Refund Reservation Consistency (`erp-backbone/modules/accounting/payable_views.py`):**
   - Updated `SupplierPrepaymentRefundCreateView` to lock the prepayment row with `select_for_update()` and compute `available_for_refund` by deducting **both** posted `SupplierPrepaymentApplication` records and unapplied `SupplierPrepaymentAllocation` reservations (matching `SupplierPrepaymentApplyView` and `SupplierPrepaymentListView`).
   - Prevented refunding funds already reserved by posted/open supplier invoices prior to explicit prepayment application.

2. **AP Prepayment List View Cartesian Product Fix (`erp-backbone/modules/accounting/payable_views.py`):**
   - Refactored `SupplierPrepaymentListView` away from chained multi-table `Sum(...)` annotations (`applications__amount`, `allocations__amount`, `refunds__amount`) that caused row-multiplication overcounting when multiple applications/allocations and refunds coexisted.
   - Replaced with isolated `Subquery` aggregations (`applied_amount`, `allocated_amount`, `refunded_amount`) and unified `remaining_amount = amount - applied_amount - reserved_unapplied - refunded_amount`.

3. **Regression & Invariant Test Coverage (`erp-backbone/modules/accounting/tests.py`):**
   - Added `test_v2201_ap_prepayment_refund_blocks_reserved_and_allows_free` verifying reservation enforcement on prepayment refunds (`400` when exceeding free unreserved balance, `201` within free balance).
   - Added `test_v2201_ap_prepayment_list_multi_apps_and_refunds_consistency` verifying exact `applied_amount`, `allocated_amount`, `refunded_amount`, and `remaining_amount` under multiple applications and multiple refunds without Cartesian inflation.
