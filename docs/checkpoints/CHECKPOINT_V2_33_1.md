# Checkpoint `v2.33.1` — 2026-12-08

- **Scope:** Hotfix & Audit Hardening — IFRS 18 Revenue Completeness, Mandatory GL Posting Guard (`require_postable`), IAS 28 Equity Method Entry Separation & Loss Cap (`IAS 28.38`), and `audit_orphan_entries`
- **Base Release:** `v2.33.0` (`312a6b5`) on `master`
- **Database Migration:** `accounting.0044_v2331_gl_integration_and_ias28_hardening` (`audit_reason` on 4 valuation/run models, `distribution_entry` & `unrecognized_losses_base` on `AssociateEquityMethodRun` / `AssociateInvestment`; `makemigrations --check --dry-run` → `No changes detected`)
- **Key Code Hardening:**
  1. `modules/accounting/ifrs18_presentation.py`: Unified `kind__in=("revenue", "income", "expense")` so real `sales` invoices (`kind="revenue"`) and legacy `kind="income"` accounts appear in Operating Profit and Net Profit.
  2. `modules/accounting/services.py`, `business_combinations.py`, `employee_benefits.py`, `agriculture.py`: Added `require_postable()` pre-posting validation (`HTTP 409` on missing/non-postable accounts), required explicit `audit_reason` for zero-impact `POSTED` runs, and preserved `BiologicalAsset.carrying_amount` on failed postings.
  3. `modules/accounting/equity_associates.py`, `views.py`: Separated profit/loss `entry` from `distribution_entry`, enforced `IAS 28.38` zero carrying-amount floor with `unrecognized_losses_base` carryforward/recovery, and separated `declared` (`ASSOC-DIV-RECV`) vs. `received` dividends with `POST /api/accounting/associate-investments/<pk>/receive-dividend`.
  4. `modules/accounting/management/commands/audit_orphan_entries.py`: Post-hoc audit CLI detecting any `POSTED` valuation/run lacking required GL entries or `audit_reason`.
- **Verification:**
  - `python3 manage.py test --noinput accounting.test_v2331_gl_integration -v 2` → **10 / 10** passing (`6.679s`)
  - `python3 manage.py test --noinput accounting sales -v 2` → **123 / 123** passing (`306.989s`)
  - `python3 manage.py audit_orphan_entries` → `OK: 0 orphan POSTED financial records found.`
  - `python3 manage.py makemigrations --check --dry-run` → `No changes detected`
