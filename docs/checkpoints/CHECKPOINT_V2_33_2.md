# Checkpoint `v2.33.2` — 2026-12-09

- **Scope:** Dividend Tracking Lifecycle Hardening & GL Integration Gap Closure (`v2.33.2`)
- **Base Release:** `v2.33.1` (`921ae3b`) on `master`
- **Database Migration:** `accounting.0045_v2332_dividend_tracking_and_gl_hardening` (`makemigrations --check --dry-run` → `No changes detected`)
- **Key Code & Audit Hardening:**
  1. **IAS 28 Dividend Lifecycle & Partial Receipt Tracking (`modules/accounting/equity_associates.py`, `models.py`, `views.py`, `backbone/urls.py`):** Hardened declared vs. received dividend workflows (`ASSOC-DIV-RECV`), tracking partial cash receipts, remaining open dividend receivables, and idempotent GL postings (`POST /api/accounting/associate-investments/<pk>/receive-dividend`).
  2. **Gross GL Posting for Offsetting Associate & Biological Asset Movements (`modules/accounting/equity_associates.py`, `agriculture.py`):** Ensured two associates with opposite P&L shares or two biological assets with opposite fair-value deltas still generate balanced GL journal entries and individual lines instead of being skipped as net-zero runs.
  3. **Strict `require_postable()` & `audit_reason` Enforcement (`modules/accounting/services.py`, `business_combinations.py`, `employee_benefits.py`, `agriculture.py`):** Rejected inactive/non-postable accounts with explicit account purpose details and enforced explicit `audit_reason` without falling back to general `notes`.
  4. **Upgraded `audit_orphan_entries --strict` (`modules/accounting/management/commands/audit_orphan_entries.py`):** Verified strict detection of non-zero `POSTED` records missing GL entries (even when `audit_reason` is populated) as well as zero-impact `POSTED` records lacking `audit_reason`.
- **Verification Gates (`2026-12-09`):**
  - `python3 manage.py check` → `System check identified no issues (0 silenced).`
  - `python3 manage.py makemigrations --check --dry-run` → `No changes detected`
  - `python3 manage.py audit_modules` → `32 contracts passed.`
  - `python3 manage.py audit_orphan_entries --strict` → `OK: 0 orphan POSTED financial records found.` (exit code `0`)
  - `python3 manage.py test --noinput accounting sales -v 2` → **129 / 129** passing (`279.172s`, including `test_v2332_gl_integration_gaps.py` `6/6` and `test_v2331_gl_integration.py` `10/10`)
