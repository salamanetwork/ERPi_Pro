# Release Notes — v2.20.16

**Release Date:** 2026-12-05
**Focus:** Priority 5 — Period-End FX Revaluation Wizard & Inline Period Close Readiness Integration

## Highlights

- **Inline Period-End FX Revaluation Wizard (`AccountingPage.vue`):**
  - Added a direct **Preview FX revaluation** trigger on the `missing_fx_revaluation` check card inside the Period Close Readiness drawer.
  - Automatically targets `periodReadiness.period.end` as the valuation date and runs an immediate dry-run preview (`POST /api/accounting/revalue-fx` with `dry_run: true`).
  - Displays unrealized gain/loss totals, net delta, line-by-line revaluation breakdown (`number`, `kind`, `currency`, `open_tx_amount`, `carrying_base_amount`, `closing_rate`, `revalued_base_amount`, `unrealized_fx_diff`), memo notes, and the `auto_reverse_next_period` toggle.
- **Automatic Readiness Refresh on Post:**
  - Posting the FX revaluation run automatically refreshes FX run history and reloads period readiness so `missing_fx_revaluation` transitions immediately from `WARN` to `PASS`.
- **Full 14-Locale i18n Synchronization:**
  - Synchronized `2,212` paired translation keys across all 14 supported locales (`npm run check:i18n` passing).
- **Verification:**
  - Added `test_period_readiness_fx_revaluation_wizard_flow` to `accounting.tests` (58 accounting tests passing, 94 backbone tests passing, 32 module contracts passing).
