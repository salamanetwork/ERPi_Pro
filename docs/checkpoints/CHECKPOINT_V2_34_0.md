# Checkpoint `v2.34.0` — 2026-12-10

- **Scope:** Systematic Architectural Conformance Across All 19 Financial Engines (`FinancialEngine` Base Architecture, Pessimistic Row Locking & Unified GL Posting Pipeline)
- **Base Release:** `v2.33.4` (`0748d5f`) on `master`
- **Database Engine Verified:** PostgreSQL (`127.0.0.1:5432` — `erp_backbone`)
- **Database Migration Status:** `makemigrations --check --dry-run` → `No changes detected` (schema `accounting.0047` intact)
- **Key Architectural & Conformance Enhancements:**
  1. **Unified `FinancialEngine` Base Contract (`modules/accounting/engine_base.py`):** Introduced `FinancialEngine` and `REGISTERED_FINANCIAL_ENGINES` (19 IFRS/IAS engines) providing standardized `lock_ledger`, `lock_records`, `validate_period`, `derive_period`, `guard_postable`, `resolve_account`, `post_journal`, and `audit_event` primitives.
  2. **Elimination of Raw `Entry.objects.create` Bypasses:** Retrofitted `agriculture.py` (`IAS 41`), `business_combinations.py` (`IFRS 3`), `employee_benefits.py` (`IAS 19`), `equity_associates.py` (`IAS 28`), and `subsequent_events.py` (`IAS 10`) to route all GL entries exclusively through `FinancialEngine.post_journal` → `posted_entry` → `write_lines`, normalizing 2-tuple `(account, amount)` lines to `(account, amount, None, None)` and enforcing `validate_entry_period` + active/detail account checks.
  3. **Universal Pessimistic Row-Level Locking (`select_for_update`):** Standardized row-level locking across all 18 posting financial engines (`borrowing_costs.py`, `corporate_tax.py`, `deferred_tax.py`, `hedge_accounting.py`, `ifrs15_contracts.py`, `impairment.py`, `leases.py`, and existing locked engines) to prevent concurrent race conditions on PostgreSQL.
  4. **Point-in-Time Historical Audit Hardening (`audit_associate_dividend_migration.py`):** Hardened `--as-of` cutoff handling using historical audit log state.
  5. **Automated Static AST & PostgreSQL Runtime Conformance Gate (`modules/accounting/test_v234_systematic_conformance.py`):** Added 3 architectural gate tests verifying that all 19 registered engines exist, zero engines call raw `Entry.objects.create`, all posting engines enforce `select_for_update` + unified GL posting, and `IAS 10` rejects closed periods and inactive mapped accounts.
- **Verification Gates (`2026-12-10` on PostgreSQL `127.0.0.1:5432`):**
  - `python3 manage.py check` → `System check identified no issues (0 silenced).`
  - `python3 manage.py makemigrations --check --dry-run` → `No changes detected`
  - `python3 manage.py audit_modules` → `32 contracts passed.`
  - `python3 manage.py audit_orphan_entries --strict` → `OK: 0 orphan POSTED financial records found.` (exit code `0`)
  - `python3 manage.py test accounting sales -v 1` → **139 / 139** passing (`288.787s`, including `v2.34.0` conformance gate `3 / 3` and `v2.33.1`–`v2.33.4` acceptance suite `23 / 23`).
