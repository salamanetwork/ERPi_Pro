# Checkpoint `v2.20.19` — IFRIC 22 Multi-Rate Prepayment FX, Governance Scope Parity & Auto-Discovery Suite

- **Date:** 2026-12-06
- **Branch:** `master`
- **Merge Commit:** `a97e2e3` (feature commit `cd59e12`)
- **Previous Tag:** `v2.20.18` (`0e51c2e`)
- **Release Tag:** `v2.20.19`
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.20.19`)
1. **IFRIC 22 Multi-Rate Prepayment FX Accuracy (`erp-backbone/modules/sales/ledger.py`):**
  - Measured prepayment-covered revenue slices at historical prepayment rates instead of triggering erroneous `FX-REALIZED` entries on invoice posting, isolating realized FX strictly to uncovered portions.
  - Added multi-rate prepayment allocation and `prepay_apply` regression tests in `erp-backbone/modules/sales/tests.py`.
2. **Period Close Governance Scope & Filter Parity (`erp-backbone/modules/accounting/views.py`):**
  - Unified filtering and KPI aggregation (`warning_override_closes`, `override_rate_pct`, `top_actors`) in `period_governance_summary` via `_is_override(item)` so KPI cards and filtered event rows match identically across all filters.
3. **FX & IAS 21 Guide Alignment (`docs/guides/FX_IAS21_COMPLETE_GUIDE.md`):**
  - Updated Section 3.1 to reflect `SALES-PREPAY` and `IFRIC 22` balanced revenue measurement (`3,670.00 AED`), backed by `test_fx_ias21_complete_guide_prepayment_lifecycle_consistency` in `erp-backbone/modules/accounting/tests.py`.

## Full Verification Suite Results (2026-12-06)
1. **Django System & Contract Audit:** `manage.py check` (**0 issues**) + `manage.py audit_modules` (**32/32 module contracts passed**).
2. **Full Auto-Discovery Test Suite:** `manage.py test --noinput` -> **94/94 tests passed (`OK`)** across all discovered modules.
3. **Frontend i18n & Production Build:** `npm run check:i18n` (**2,233 paired keys across 14 locales**, `77` help topics, `259` field explanations) + `vue-tsc --noEmit` + `vite build` (**896 modules transformed**, built cleanly in `29.71s`).
