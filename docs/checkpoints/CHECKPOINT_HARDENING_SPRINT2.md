# ERPi Pro — Hardening Sprint #2 Checkpoint (Post-v2.11.0)

- **Date:** 2026-11-28
- **Branch / Base Tag:** `master` (on top of `v2.11.0`, commit `d05f5da`)
- **Module Contracts:** `29 contracts passed` (`python manage.py audit_modules`)
- **Test Verification:** `180 passed` (`94` core platform tests + `86` module tests across `bank_reconciliation`, `expenses`, `manufacturing`, `subscriptions`, including `12` new Sprint #2 regression tests)

## 1. Concurrency & Invariant Hardening Patches

1. **Subscriptions (`modules/subscriptions/engine.py`, `modules/subscriptions/gl.py`):**
   - Acquired authoritative `ledger_lock()` at the start of `bill()` and `sync()` before reading or mutating cycle billing and revenue recognition schedules, enforcing strict lock ordering against concurrent posting workers.
2. **Expenses (`modules/expenses/views.py`):**
   - Enforced row-level `select_for_update()` on existing `ExpenseLine` rows inside `write_claim()` to prevent race conditions with concurrent receipt uploads that could otherwise orphan uploaded receipt files.
3. **Manufacturing (`modules/manufacturing/production.py`, `modules/manufacturing/views.py`):**
   - Locked `ExceptionRequest` rows via `select_for_update(of=("self",))` inside `decide()` and `Batch` rows via `select_for_update()` during `undo-receipt` operations to prevent double-approval and double-undo race conditions.
4. **Bank Reconciliation (`modules/bank_reconciliation/views.py`):**
   - Enforced `select_for_update()` row locking on `BankMatch` and associated `BankStatementLine` rows during `unmatch` transactions to eliminate concurrent double-unmatch/rematch corruption.

## 2. Regression Test Coverage (+12 Tests)

- `modules/bank_reconciliation/tests.py` (+3): Double-unmatch rejection & clean rematch, rounding adjustment tolerance boundary rejection, close blocked with uncleared lines.
- `modules/expenses/tests.py` (+3): Line deletion blocked when receipt is attached (`409 receipt_attached`), reimbursement exceeding balance due rejected, duplicate submit idempotency preservation.
- `modules/manufacturing/tests.py` (+3): Over-issue without approved exception rejected (`409 mfg_approval_required`), self-review of exception rejected (`403 mfg_separate_reviewer`), close blocked on short material (`409 mfg_material_short`).
- `modules/subscriptions/test_gl.py` (+3): `bill()` idempotency returning existing cycle, full-cycle recognition completion, `sync()` idempotency without duplicate GL postings.
