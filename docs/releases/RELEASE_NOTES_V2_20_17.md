# Release Notes — ERPi_Pro v2.20.17 (Priority 6)

## Highlights
- **One-Click Period Close & Roll-Forward Advance:** Closing a financial period from the Period Close Readiness drawer now automatically advances the audit view to the next open period, or surfaces an inline **Open next period** action when no subsequent open period exists yet.
- **Inline Prepayment Provenance Drill-Down & Export:** Added direct **Open** journal entry drill-down actions and a period-scoped **Export exceptions CSV** link inside the readiness drawer's prepayment provenance exceptions table.
- **Clean Period Switching:** Automatically resets any open FX revaluation preview panel when switching periods in the readiness selector.

## Verification
- **i18n Sync:** `2,216` paired keys verified across all 14 locales.
- **Frontend Production Build:** `vue-tsc --noEmit` and `vite build` passed cleanly.
- **Backend Test Suite:** `153` tests passed (`accounting` + `backbone`), including `test_period_close_roll_forward_and_provenance_drilldown`.
