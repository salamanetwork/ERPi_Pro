# Checkpoint `v2.22.0` — Fixed-Asset Disposal & Derecognition (IAS 16.67–72) and Register Roll-Forward (IAS 16.73(e))

- **Date:** 2026-12-06
- **Branch:** `master`
- **Merge Commit:** `dfcac28` (release commit `90c6d6d`)
- **Previous Tag:** `v2.21.1`
- **Release Tag:** `v2.22.0`
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.22.0` — Priority 10)
1. **Fixed-Asset Disposal & Derecognition (`IAS 16.67–72` — `assets` migration `0007`, `depreciation.py`, `assets/views.py`):**
   - Added `disposal_date`, `disposal_type` (`sale` | `scrap`), `disposal_proceeds`, `disposal_gain_loss`, `disposal_entry_id`, and `disposal_notes` on `Asset`.
   - Added idempotent endpoint `POST /api/assets/<pk>/dispose` (`once()` + optimistic `revision` check) posting composite `Entry.kind = "asset_disposal"` entries (`BANK`/proceeds + `ACCUM-DEPR` debits, `FIXED-ASSETS` credit, and `ASSET-DISPOSAL-GAIN` / `ASSET-DISPOSAL-LOSS` net gain/loss) and updating `AssetProfile.state` to `"retired"`.
   - Added guardrails preventing duplicate disposals (`409 asset_already_disposed`), non-zero scrap proceeds (`400 invalid_disposal_proceeds`), invalid dates (`400 invalid_disposal_date`), and disposals while prior ended periods have unposted depreciation (`409 finance_asset_unposted_depreciation_before_disposal`).
2. **Fixed-Asset Register & Roll-Forward Schedule (`IAS 16.73(e)` — `depreciation.py`, `accounting/views.py`, `backbone/urls.py`):**
   - Added `GET /api/accounting/reports/asset-register` supporting `date_from`, `date_to`, `site_id`, `category_id`, `status`, `group_by` (`none` | `site` | `category`), and `format=csv` (`UTF-8-SIG`).
   - Reconciles register closing cost and accumulated depreciation against posted GL balances (`FIXED-ASSETS` and `ACCUM-DEPR`) and reports `is_reconciled` and variance breakdown.
3. **Frontend UI, 14-Locale Parity & Integration Tests (`AssetDetailPage.vue`, `AccountingPage.vue`, `test_asset_disposal_and_register.py`):**
   - Added disposal workflow modal/card and post-disposal summary on `AssetDetailPage.vue`.
   - Added Fixed-Asset Register & Roll-Forward schedule tab/report with GL reconciliation indicator and CSV export on `AccountingPage.vue`.
   - Synchronized `2,312` paired keys across all `14` locales and `src/errors.json`, and added integration suite `modules/accounting/test_asset_disposal_and_register.py`.

## Full Verification Suite Results (2026-12-06)
1. **Accounting, Assets, Sales & Contract Tests:** `manage.py test accounting assets sales backbone.test_module_contract` -> **86/86 tests passed (`OK`)**.
2. **Module Contracts Audit:** `manage.py audit_modules` -> **32 contracts passed**.
3. **Frontend Production Build:** `npm run check:i18n && npx vue-tsc --noEmit && npm run build` -> Clean across all `14` locales (`2,312` paired keys).
