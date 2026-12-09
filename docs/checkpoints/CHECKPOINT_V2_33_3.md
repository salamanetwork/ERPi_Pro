# Checkpoint `v2.33.3` — 2026-12-09

- **Scope:** Strict Period Guards, `AccountPurposeMapping`, Account Kind Validation & Associate Dividend Migration Audit (`v2.33.3`)
- **Base Release:** `v2.33.2` (`194c800`) on `master`
- **Database Migration:** `accounting.0046_v2333_period_guard_and_account_purpose_mapping`
- **Key Enhancements:**
  1. **Period Boundary & Open-Period Enforcement (`modules/accounting/equity_associates.py`):** Verified `declared_date` and `received_date` fall within open accounting periods and blocked cash receipt dates earlier than `declared_date`.
  2. **Flexible Purpose Mapping & Account Kind Validation (`modules/accounting/models.py`, `services.py`):** Introduced `AccountPurposeMapping` and validated account `kind` and active status before posting.
  3. **Associate Dividend Migration Audit Command (`modules/accounting/management/commands/audit_associate_dividend_migration.py`):** Added automated detection and opening-balance reconciliation for historical associate dividend subledger migrations.
- **Verification Gates (`2026-12-09`):**
  - `python3 manage.py check` → `System check identified no issues (0 silenced).`
  - `python3 manage.py audit_modules` → `32 contracts passed.`
  - `python3 manage.py test accounting sales` → **133 / 133** passing (`test_v2333_period_account_and_migration.py` `4/4`).
