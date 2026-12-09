# Checkpoint `v2.33.4` — 2026-12-09

- **Scope:** Declaration Receivable Account Lock, DB CheckConstraint Integrity & Point-in-Time Multi-Associate Migration Audit (`v2.33.4`)
- **Base Release:** `v2.33.3` (`061a334`) on `master`
- **Database Migration:** `accounting.0047_v2334_declaration_receivable_account_and_constraint` (`makemigrations --check --dry-run` → `No changes detected`)
- **Key Code & Database Integrity Enhancements:**
  1. **Locked Declaration Receivable Account (`modules/accounting/models.py`, `equity_associates.py`, `accounting.0047`):** Persisted `receivable_account` ForeignKey on `AssociateDividendDeclaration` at declaration time and enforced `receive_associate_distribution` to credit `decl.receivable_account` exclusively during cash settlement.
  2. **Database-Level CheckConstraint (`fin_assoc_div_decl_entry_or_opening_reason_chk`):** Enforced at the PostgreSQL schema level that every `AssociateDividendDeclaration` has either a `declaration_entry` or a non-empty `audit_reason` for migrated opening balances.
  3. **Point-in-Time (`--as-of`) & Explicit Multi-Associate (`--allocations`) Migration Audit (`modules/accounting/management/commands/audit_associate_dividend_migration.py`):** Computed subledger balances as of `--as-of` (`declarations <= as_of` minus `receipts <= as_of`), mandated explicit `--allocations` when multiple associates exist, enforced zero-tolerance post-reconciliation checks, and rejected negative diffs.
- **Verification Gates (`2026-12-09`):**
  - `python3 manage.py check` → `System check identified no issues (0 silenced).`
  - `python3 manage.py makemigrations --check --dry-run` → `No changes detected`
  - `python3 manage.py audit_modules` → `32 contracts passed.`
  - `python3 manage.py audit_orphan_entries --strict` → `OK: 0 orphan POSTED financial records found.` (exit code `0`)
  - `python3 manage.py test accounting sales -v 1` → **136 / 136** passing (`364.235s`, including `v2.33.1`–`v2.33.4` acceptance suite `23 / 23`).
