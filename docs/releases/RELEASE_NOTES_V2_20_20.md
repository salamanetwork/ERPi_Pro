# Release Notes — `v2.20.20` (2026-12-06)

- **Branch:** `hotfix/v2.20.20-apply-historical-rate`
- **Release Tag:** `v2.20.20`

## Highlights
1. **Historical Rate Prepayment Allocation Consumption (`modules/sales/ledger.py`):**
   - Eliminated proportional AR carrying-base fallback in `prepay_apply` when matching `CustomerPrepaymentAllocation` tranches exist, consuming reserved slices strictly at each prepayment's historical exchange rate (resolving the `7.80 AED` multi-rate application discrepancy and guaranteeing zero `FX-REALIZED` on `prepay_apply`).
   - Added split handling when an application spans both a reserved historical slice and an unreserved remainder.
2. **Order-Reversal Invariance & Multi-Rate Acceptance Coverage (`modules/sales/tests.py`):**
   - Added `test_ifric22_multi_prepayment_apply_order_reversal_invariance` proving that applying `$300 @ 3.68` first then `$400 @ 3.65` produces the exact same `1,110.00 AED` open `SALES-AR` balance and `0.00 AED` `FX-REALIZED` as forward order.
   - Updated `test_ifric22_multi_rate_prepayment_classifies_to_revenue_not_fx_realized` and verified `test_fx_ias21_complete_guide_prepayment_lifecycle_consistency`.
3. **FX & IAS 21 Guide Terminology Alignment (`docs/guides/FX_IAS21_COMPLETE_GUIDE.md`):**
   - Replaced remaining `AR-PREPAY` control account reference with canonical `SALES-PREPAY`.
4. **Supply Period-Close Governance Parity (`modules/supply/tests.py`):**
   - Updated `test_split_shipment_and_posting_queue` to explicitly pass `{"acknowledge_warnings": True}` when closing the accounting period under period-close governance enforcement.

## Verification Summary
- `manage.py check`: `0 issues (0 silenced)`
- Full Cross-Module Regression Suite (`backbone`, `accounting`, `sales`, `purchasing`, `bank_reconciliation`, `assets`, `hr`, `expenses`, `billing_core`, `subscriptions`, `pos`, `inventory`, `supply`, `manufacturing`, `workorders`, `crm`, `projects`, `planner`, `helpdesk`, `marketing`, `media_service`, `parties`, `public_identity`, `publication`, `scheduling`): **487/487 tests passed (`OK`)**
