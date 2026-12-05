# Checkpoint — ERPi Pro v2.20.6

**Date:** 2026-12-04
**Branch:** `master` (synced with `origin/master`)
**Tag:** `v2.20.6` (`8fcc753`)

## Summary of Changes (v2.20.5 → v2.20.6)
1. **Site/Branch Filtering (`--site`) in Prepayment Audit (`prepayment_audit.py`, `audit_prepayment_allocations.py`):**
   - Added `--site` parameter supporting both numeric site IDs and exact case-insensitive site names, raising `CommandError` when an unknown site is supplied.
   - Enforced strict site scoping across both AP (`SupplierPrepayment`) and AR (`CustomerPrepayment`) audit/repair queries.
2. **Domain Isolation (`--domain`):**
   - Added `--domain` (`all`, `ap`, `ar`) so operators can run targeted audits or repairs independently for Accounts Payable or Accounts Receivable.
3. **Batched Atomic Processing (`--batch-size`):**
   - Refactored `audit_and_repair_prepayments()` to iterate parent prepayments in deterministic ID chunks (default `200`, configurable via `--batch-size`), keeping `select_for_update()` row locks short-lived per batch to prevent lock contention on large multi-ledger databases.
4. **Acceptance & Regression Test Coverage (`accounting/tests.py`):**
   - Added `PrepaymentAuditBatchAndSiteTests` validating site filtering (by name and numeric ID), domain isolation (`ap`/`ar`), `batch_size=1` chunked repair, and `CommandError` handling for invalid sites.

## Verification Gates
- `manage.py test accounting sales --noinput`: **57 tests passed (OK)**
- `manage.py audit_prepayment_allocations --json`: **0 discrepancies, 0 manual_review**
- `manage.py audit_modules`: **32 contracts passed**
