# ERPi_Pro — Active Session Handoff (`SESSION_HANDOFF.md`)

- **Baseline Version:** `v2.21.0` (Verified, Tagged & Committed on `master`, 2026-12-06)
- **Primary Reference:** `AI_HANDOFF.md`
- **Latest Checkpoint:** `docs/checkpoints/CHECKPOINT_V2_21_0.md`
- **Latest Acceptance Report:** `docs/acceptance/ACCEPTANCE_V2_21_0_AR.md`
- **Latest Release Notes:** `docs/releases/RELEASE_NOTES_V2_21_0.md`

## Completed in Last Session (`v2.21.0` — Priority 9)
1. **Asset Straight-Line Depreciation Configuration (`erp-backbone/modules/assets/models.py`, `views.py` & `0005_asset_accumulated_depreciation_and_more`):**
   - Extended `Asset` with `depreciation_method`, `useful_life_months`, `salvage_value`, `depreciation_start_date`, `accumulated_depreciation`, and `last_depreciated_on`, exposing full configuration and Net Book Value (`net_book_value`) in asset APIs.
2. **Idempotent Batch Period Depreciation Run Engine (`erp-backbone/modules/accounting/depreciation.py`, `models.py`, `views.py` & `0030_depreciationrun_depreciationrunline_and_more`):**
   - Added `DepreciationRun` and `DepreciationRunLine` models with `(ledger, period)` uniqueness enforcement.
   - Added `GET /api/accounting/periods/<pk>/depreciation-preview`, `POST /api/accounting/periods/<pk>/depreciation-run` (protected by `once()` idempotency key and grouped by site on `DEPR-EXP` / `ACCUM-DEPR` with `Entry.kind="depreciation"`), and `GET /api/accounting/periods/<pk>/depreciation-runs`.
3. **Period-Close Readiness Gate (`erp-backbone/modules/accounting/views.py`):**
   - Added `unposted_period_depreciation` warning gate to `evaluate_period_close_readiness` (expanding readiness checks from 7 to 8).
4. **Frontend UI, 14-Locale i18n & Full Test Verification (`AssetDetailPage.vue`, `AccountingPage.vue`, `test_asset_depreciation_close.py`):**
   - Added depreciation settings and NBV card in `AssetDetailPage.vue`, batch preview/run history controls in `AccountingPage.vue`, synchronized all 14 locale files and `errors.json`, and verified **66/66** accounting/assets/contract tests and **32/32** module contracts passing (`OK`).

## Standard Verification Commands
- **Accounting & Assets Suite:** `cd erp-backbone && set -a && source ../.env && set +a && ../.venv/bin/python manage.py test accounting assets backbone.test_module_contract`
- **Module Contracts Audit:** `cd erp-backbone && set -a && source ../.env && set +a && ../.venv/bin/python manage.py audit_modules`
- **Backend Auto-Discovery:** `cd erp-backbone && set -a && source ../.env && set +a && ../.venv/bin/python manage.py check && ../.venv/bin/python manage.py test --noinput`
- **Frontend:** `cd erp-backbone/frontend && npm run check:i18n && npx vue-tsc --noEmit && npm run build`

## Next Session Objective
- Working tree is clean on `master` at `v2.21.0` (push `master` and tag `v2.21.0` to `origin` if not yet pushed). Ready to define and implement **Priority 10** from `docs/guides/erpi_pro_master_handoff_roadmap.md` (e.g., Prepaid Expense & Deferred Revenue Amortization Schedules or Scheduled Outbox Webhook Escalation Subscribers).
