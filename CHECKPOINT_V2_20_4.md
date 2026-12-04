# Checkpoint — ERPi Pro v2.20.4

**Date:** 2026-12-04  
**Branch:** `hotfix/v2.20.4-audit-lock-ledger-currency` → `master`  
**Tag:** `v2.20.4`

## Summary of Fixes
1. **AP Prepayment Refund Journal Direction (`ACCEPTANCE_V2_20_3_AR.md`):** Corrected documented double-entry examples for AP prepayment refunds (`Dr Bank`, `Cr AP-PREPAY`, and `Cr`/`Dr FX-REALIZED` for FX gain/loss).
2. **TOCTOU Concurrency Lock Safety (`prepayment_audit.py`):** Locked parent prepayment rows (`select_for_update()`) prior to querying active applications/refunds and re-evaluating allocation balances.
3. **Dynamic Ledger Currency Resolution (`payable_views.py`):** Updated `_prepayment_balances()` to resolve ledger currency dynamically via `row.entry.ledger.currency` (`select_related(..., "entry__ledger")`) instead of hardcoded `"AED"`.
4. **Upgrade Migration Visibility (`accounting.0024`, `sales.0009`):** Emitted structured JSON warnings during migration runs whenever allocations require `manual_review`.
5. **Regression & Concurrency Test Coverage (`accounting/tests.py`):** Added 4 PostgreSQL tests covering refund FX gain/loss lines, multi-thread race locking, non-AED ledger currency resolution, and `manual_review` immutability.

## Verification Gates
- `manage.py test accounting sales --noinput`: **54 tests passed (OK)**
- `manage.py audit_prepayment_allocations --json`: **0 discrepancies, 0 manual_review**
- `manage.py audit_modules`: **32 contracts passed**
