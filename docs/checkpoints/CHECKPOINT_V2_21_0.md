# Checkpoint `v2.21.0` — Automated Fixed-Asset Straight-Line Depreciation Engine & Period-Close Gate

- **Date:** 2026-12-06
- **Branch:** `master`
- **Merge Commit:** `99bcf46` (readiness test alignment `7364b90`)
- **Previous Tag:** `v2.20.22`
- **Release Tag:** `v2.21.0`
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.21.0` — Priority 9)
1. **Asset Straight-Line Depreciation Fields (`erp-backbone/modules/assets/models.py`, `views.py` & `migrations/0005_asset_accumulated_depreciation_and_more.py`):**
   - Added `depreciation_method`, `useful_life_months`, `salvage_value`, `depreciation_start_date`, `accumulated_depreciation`, and `last_depreciated_on` on `Asset`, with serialized `net_book_value` and monthly depreciation metadata.
2. **Depreciation Run Engine & APIs (`erp-backbone/modules/accounting/depreciation.py`, `models.py`, `views.py` & `migrations/0030_depreciationrun_depreciationrunline_and_more.py`):**
   - Added `DepreciationRun` and `DepreciationRunLine` scoped by `(ledger, period)` with uniqueness constraint.
   - Implemented `GET /api/accounting/periods/<pk>/depreciation-preview`, `POST /api/accounting/periods/<pk>/depreciation-run` (with `once()` idempotency key and site-grouped `DEPR-EXP` / `ACCUM-DEPR` posting under `Entry.kind="depreciation"`), and `GET /api/accounting/periods/<pk>/depreciation-runs`.
3. **Period-Close Readiness Gate (`erp-backbone/modules/accounting/views.py`):**
   - Added `unposted_period_depreciation` warning gate to `evaluate_period_close_readiness` (8 total readiness checks).
4. **Frontend UI, 14-Locale i18n & End-to-End Tests (`AssetDetailPage.vue`, `AccountingPage.vue`, `test_asset_depreciation_close.py`):**
   - Added depreciation configuration and NBV display in `AssetDetailPage.vue` and batch preview/posting controls in `AccountingPage.vue`.
   - Synchronized all 14 locale files and `errors.json`, and verified end-to-end depreciation posting and period-close gate resolution.

## Full Verification Suite Results (2026-12-06)
1. **Accounting, Assets & Contract Tests:** `manage.py test accounting assets backbone.test_module_contract` -> **66/66 tests passed (`OK`)**.
2. **Module Contracts Audit:** `manage.py audit_modules` -> **32 contracts passed**.
3. **Frontend Production Build:** `npm run build` -> Clean across all 14 locales.
