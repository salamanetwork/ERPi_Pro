# Checkpoint — `v2.17.0` (IAS 21.23(a) Period-End Unrealized FX Revaluation)

- **Release Tag:** `v2.17.0`
- **Date:** 2026-12-01
- **Quality Gates:**
  - `python3 manage.py audit_modules`: **29/29 module contracts passed**
  - `accounting.tests` (14/14 including `test_period_end_unrealized_fx_revaluation_run_and_auto_reversal`): **OK**
  - `npm run check:i18n`: **2,022 paired translations across 9 locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`)**
  - `npm run build` (`vue-tsc --noEmit && vite build`): **OK**

## Delivered Scope
1. **Persistence & Audit Trail (`accounting.0017_unrealized_fx_revaluation`):**
   - Added `FxRevaluationRun` (`FXR-000001`) and `FxRevaluationLine` (`ar_invoice`, `ap_invoice`, `bank_account`) models.
   - Seeded control accounts `FX-UNREALIZED-GAIN` (revenue) and `FX-UNREALIZED-LOSS` (expense).
2. **Revaluation Engine (`modules/accounting/revaluation.py`):**
   - Evaluates open foreign AR invoices, open foreign AP supplier invoices, and foreign-currency `BankProfile` balances against `CLOSING` exchange rates as of period end.
   - Supports `dry_run` preview mode, duplicate-run guard (`409 finance_fx_revaluation_already_posted`), and automatic reversal entry on the first day of the next open period (`auto_reverse_next_period=True`).
3. **Frontend & 9-Locale Support (`frontend/src/AccountingPage.vue`):**
   - Upgraded IAS 21.23 revaluation wizard with preview/post workflow, auto-reversal toggle, notes, run/reversal entry links, and AR/AP/Bank line breakdown.
