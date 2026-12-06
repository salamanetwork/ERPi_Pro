# Checkpoint `v2.21.1` — Automated Depreciation Engine Hardening & IAS 16 Period-Close Gate

- **Date:** 2026-12-06
- **Branch:** `master`
- **Merge Commit:** `d6dc782` (release commit `93cea87`)
- **Previous Tag:** `v2.21.0`
- **Release Tag:** `v2.21.1`
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.21.1` — Hardening A+B+C+D+E+F)
1. **A — Supplementary Delta Depreciation Runs & Period Completeness (`erp-backbone/modules/accounting/depreciation.py`, `models.py`, `prepayment_audit.py` & `migrations/0031_remove_depreciationrun_fin_depr_run_period_uniq_and_more.py`):**
   - Replaced the single-run unique period constraint on `DepreciationRun` with `run_sequence` to enable supplementary depreciation batches for assets added or activated mid-period after an initial run.
   - Updated `preview_period_depreciation` and `prepayment_audit.py` to detect remaining unposted assets and return `unposted_period_depreciation` to `WARN` until the supplementary batch is posted.
2. **B — Strict Account Kind Validation (`erp-backbone/modules/accounting/depreciation.py`, `views.py`):**
   - Enforced `Account.kind` validation (`"expense"` for `DEPR-EXP`, `"asset"` for `ACCUM-DEPR`) before journal entry generation, rejecting mismatches with HTTP `409` (`finance_depreciation_account_kind_mismatch`).
3. **C — Final-Month Rounding Absorption (`erp-backbone/modules/accounting/depreciation.py`):**
   - Absorbed residual depreciable carrying value in the final month so Net Book Value (NBV) closes squarely at `salvage_value`.
4. **D & E — IAS 16.55 Available-for-Use Date & IAS 16.61 Prospective Estimate Changes (`erp-backbone/modules/assets/models.py`, `views.py`, `depreciation.py` & `migrations/0006_asset_available_for_use_date_and_more.py`):**
   - Added `available_for_use_date` (`assets` migration `0006`) and anchored depreciation commencement to it per IAS 16.55.
   - Recalculated future monthly depreciation prospectively from remaining NBV over remaining useful life when `useful_life_months` or `salvage_value` changes post-depreciation without modifying historical journal entries (IAS 16.61).
5. **F — Frontend UI, 14-Locale i18n & Regression Tests (`AssetDetailPage.vue`, `AccountingPage.vue`, `test_asset_depreciation_close.py`):**
   - Updated `AssetDetailPage.vue` and `AccountingPage.vue`, synchronized `2,278` paired translation keys across all `14` locales, and added 5 dedicated `v2.21.1` test cases in `test_asset_depreciation_close.py`.

## Full Verification Suite Results (2026-12-06)
1. **Accounting, Assets, Sales & Contract Tests:** `manage.py test accounting assets sales backbone.test_module_contract -v 2` -> **84/84 tests passed (`OK`)**.
2. **Module Contracts Audit:** `manage.py audit_modules` -> **32 contracts passed**.
3. **Frontend Production Build:** `npm run check:i18n && npm run build` -> Clean across all `14` locales (`2,278` paired keys).
