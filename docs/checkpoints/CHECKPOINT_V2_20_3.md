# Checkpoint — `v2.20.3` (Historical Prepayment Migration Backfill, Subquery Parity & Concurrency Race Hardening)

- **Release Tag:** `v2.20.3`
- **Date:** 2026-12-04
- **Branch Merged:** `hotfix/v2.20.3-historical-backfill-and-race-tests` -> `master`

## Delivered Scope (`v2.20.3`)
1. **Historical Prepayment Backfill (`accounting.0024` & `sales.0009` + `audit_prepayment_allocations`):**
   - Repairs `v2.20.1` -> `v2.20.2` upgraded allocations where `consumed_transaction_amount` was initialized to full `transaction_amount`, restoring true consumption from posted applications and flagging refund conflicts for manual review.
2. **List vs. Detail Base-Currency Rounding Parity (`payable_views.py`):**
   - Aligns `ann_reserved_base` subquery annotation with detail serializer rounding using dynamic ledger currency precision.
3. **PostgreSQL Concurrency Race Verification (`PrepaymentConcurrencyRaceTests`):**
   - Multi-connection `ThreadPoolExecutor` + `Barrier` tests validating `select_for_update()` serialization on concurrent prepayment refunds (`[201, 409]`).
4. **Verification Gates:**
   - `makemigrations --check --dry-run`: Clean (`No changes detected`).
   - Full test suite: `94/94 OK`.
   - 32 Module SOP contracts (`backbone.test_module_contract`): `3/3 OK`.
