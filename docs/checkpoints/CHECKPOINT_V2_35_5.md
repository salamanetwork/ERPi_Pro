# Checkpoint — `v2.35.5` (2026-12-12)

- **Version:** `2.35.5` (`.erp-release` = `2.35.5`)
- **Migrations:** `accounting.0050_v2355_share_capital` applied (`makemigrations --check --dry-run`: `No changes detected`)
- **Live Reconciliation (`Ledger ID: 1`):** `CLEAN 8/8` (`variance_base: 0.00` across `ar`, `ap`, `inventory`, `fixed_assets`, `eosb`, `bank_cash`, `associate_investments`, `dividend_receivable`)
- **Orphan Audit (`audit_orphan_entries --strict`):** `0` orphan POSTED financial records
- **AST & Guard Verification:** Zero `Entry.objects.bulk_create` / `Line.objects.bulk_create` in `modules/accounting/`; control-account bypasses blocked (`409`).
