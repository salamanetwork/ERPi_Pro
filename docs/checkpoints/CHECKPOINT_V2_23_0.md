# Checkpoint `v2.23.0` — Amortization Schedules (IAS 38 / IFRS 15) and Comparative Financial Statements with Budget Variance (IAS 1)

- **Date:** 2026-12-06
- **Branch:** `master`
- **Implementation Commit:** `3f652c5` (merged at `ba92cd3`)
- **Previous Tag:** `v2.22.0`
- **Release Tag:** `v2.23.0`
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.23.0` — Priority 11)
1. **Amortization Schedules & Automated Period Posting (`IAS 38` / `IFRS 15` — `accounting` migration `0032`, `amortization.py`, `accounting/views.py`, `backbone/urls.py`):**
   - Added `AmortizationSchedule`, `AmortizationScheduleLine`, `AmortizationRun`, and `AmortizationRunLine` (`0032_amortizationrun_amortizationschedule_and_more`).
   - Supported both **Prepaid Expense** (`prepaid_expense`: DR Expense / CR Prepaid Asset) and **Deferred Revenue** (`deferred_revenue`: DR Deferred Revenue Liability / CR Revenue) schedules across `straight_line` and `actual_days` allocation methods with final-period rounding absorption (`total_amount - allocated_so_far`).
   - Added idempotent APIs: `GET/POST /api/accounting/amortization-schedules`, `GET /api/accounting/amortization-schedules/<pk>`, `POST /api/accounting/amortization-schedules/<pk>/cancel`, `POST /api/accounting/amortization-run` (`once()` idempotency), `GET /api/accounting/amortization-runs`, and `GET /api/accounting/reports/amortization` (`format=csv` with `UTF-8-SIG`).
2. **Period-Close Readiness Gate #9 (`prepayment_audit.py`):**
   - Added `unposted_period_amortization` check to `evaluate_period_close_readiness`, blocking period closure (`BLOCK`) when due active amortization lines remain unposted for the target accounting period.
3. **Comparative Financial Statements & Budget Variance Analysis (`IAS 1` — `comparative_statements.py`, `accounting/views.py`, `backbone/urls.py`):**
   - Added `GET /api/accounting/reports/comparative-income-statement` and `GET /api/accounting/reports/comparative-balance-sheet` supporting current vs. prior period comparison (`variance_amount`, `variance_pct`), optional budget comparison (`budget_version_id` with `budget_amount`, `budget_variance`, `budget_variance_pct`), `site_id` filtering, and `UTF-8-SIG` CSV export.
4. **Frontend UI, 14-Locale Parity & Verification (`AccountingPage.vue`, `test_amortization_and_comparative_statements.py`):**
   - Added **Amortization** management tab (schedule creation, line inspection, monthly batch run, cancellation, and CSV export) and **Comparative Income Statement** / **Comparative Balance Sheet** report views in `AccountingPage.vue`.
   - Synchronized `2,370` paired translation keys across all `14` locales (`check:i18n` clean, `vue-tsc --noEmit` clean, `vite build` clean).

## Verification Suite Results (2026-12-06)
1. **Accounting Tests (`manage.py test accounting -v 2`):** **71/71 tests passed (`OK`)**.
2. **Frontend i18n, TypeCheck & Production Build:** `npm run check:i18n && vue-tsc --noEmit && vite build` -> **2,370 paired keys across 14 locales**, clean production bundle.
