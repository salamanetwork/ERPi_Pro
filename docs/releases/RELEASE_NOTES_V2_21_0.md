# Release Notes — `v2.21.0` (2026-12-06)

- **Branch:** `master`
- **Release Tag:** `v2.21.0`
- **Milestone:** Priority 9 — Automated Fixed-Asset Straight-Line Depreciation Engine & Period-Close Readiness Gate

## Highlights
1. **Fixed-Asset Straight-Line Depreciation Configuration (`modules/assets/models.py`, `0005_asset_accumulated_depreciation_and_more`):**
   - Extended `Asset` with `depreciation_method`, `useful_life_months`, `salvage_value`, `depreciation_start_date`, `accumulated_depreciation`, and `last_depreciated_on`, exposing `net_book_value` in asset detail APIs.
2. **Batch Period Depreciation Run Engine (`modules/accounting/depreciation.py`, `0030_depreciationrun_depreciationrunline_and_more`):**
   - Added `DepreciationRun` and `DepreciationRunLine` models with `(ledger, period)` uniqueness enforcement.
   - Added `GET /api/accounting/periods/<pk>/depreciation-preview`, `POST /api/accounting/periods/<pk>/depreciation-run` (protected by `once()` idempotency and site-grouped `DEPR-EXP` / `ACCUM-DEPR` journal entries with `Entry.kind="depreciation"`), and `GET /api/accounting/periods/<pk>/depreciation-runs`.
3. **Period-Close Readiness Gate (`evaluate_period_close_readiness`):**
   - Added `unposted_period_depreciation` check (8th readiness check) to flag unposted period depreciation prior to period close.
4. **Frontend UI, 14-Locale i18n & Integration Tests (`AssetDetailPage.vue`, `AccountingPage.vue`, `test_asset_depreciation_close.py`):**
   - Added asset depreciation configuration UI, batch period preview/post controls, 14-locale translations, and end-to-end tests.

## Verification Summary
- Accounting, Assets & Contract Tests (`manage.py test accounting assets backbone.test_module_contract`): **66/66 tests passed (`OK`)**
- Module Contracts Audit (`manage.py audit_modules`): **32 contracts passed**
- Frontend Production Build (`npm run build`): Clean across all 14 locales
