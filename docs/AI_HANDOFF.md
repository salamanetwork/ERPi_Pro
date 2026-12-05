# AI Handoff Log


---

## Release v2.20.9 — Accounting Audit Observability & Provenance UI (2026-12-05)
- **Backend APIs (`modules/accounting/views.py`, `urls.py`, `prepayment_audit.py`):**
  - Added `/api/accounting/prepayment-provenance` and `/api/accounting/fx-adjustment-links` protected by accounting report permissions.
  - Implemented `build_carrying_provenance_report` and `list_fx_adjustment_links` aligned with `FxAdjustmentLink` schema (`supplier_prepayment`, `supplier_prepayment_application`, `supplier_prepayment_refund`, `note`).
- **Frontend & i18n (`AccountingPage.vue`, 14 locales):**
  - Added `Prepayment provenance & FX links` report under Accounting → Reports with 4 provenance summary cards, filterable provenance table, FX adjustment links table, and direct `openEntry` drill-down.
  - Synced `2,161` paired translations across all 14 locales and rebuilt frontend bundle.
- **Verification:** `147/147` tests passing (`accounting` + `backbone`), live audits `CLEAN`, documented in `docs/ACCEPTANCE_V2_20_9_AR.md`.


---

## Release v2.20.10 — Direct Provenance Navigation from FX Revaluation (2026-12-05)
- **Frontend Navigation (`AccountingPage.vue`):**
  - Added `openProvenanceFromRevaluation()` and a direct shortcut button (`Prepayment provenance & FX links`) inside the `FX revaluation` setup tab (`Accounting setup -> FX revaluation`) that switches to `Reports`, selects `prepayment_provenance`, resets filters, and triggers `loadReport()` immediately.
- **Build & Static Assets:** Rebuilt frontend bundle (`npm run build`) and updated collected static files (`collectstatic`).

## `v2.20.18` — Priority 7: Period Close Governance & Override KPI Dashboard (2026-12-05)
- **Release Tag:** `v2.20.18` (`e9bed36`) | **Head Commit:** `5328943`
- **Status:** Verified & Released (`295/295` Django tests, `32/32` module contracts, `2,233` i18n keys across 14 locales, `vue-tsc` + `vite build` clean).
- **Delivered:** `GET /api/accounting/periods/governance-summary` (KPIs, top actors, filters, `UTF-8-SIG` CSV export) + `AccountingPage.vue` governance dashboard (6 KPI cards, filter bar, actors breakdown, audit table).
- **Artifacts:**
  - `docs/checkpoints/CHECKPOINT_V2_20_18.md`
  - `docs/acceptance/ACCEPTANCE_V2_20_18_AR.md`
  - `docs/releases/RELEASE_NOTES_V2_20_18.md`
