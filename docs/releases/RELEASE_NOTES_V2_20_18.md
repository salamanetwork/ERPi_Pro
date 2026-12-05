# Release Notes — `v2.20.18` (2026-12-05)

## Overview
**`v2.20.18`** delivers **Priority 7: Period Close Governance & Override KPI Dashboard**, completing the financial period close readiness, audit trail, and governance analytics suite in **ERPi_Pro**.

---

## Highlights & New Capabilities

### 1. Period Close Governance Analytics & CSV Export API
- **New Endpoint:** `GET /api/accounting/periods/governance-summary`
- **KPI Aggregations:** Computes `total_periods`, `closed_periods`, `open_periods`, `total_closes`, `total_reopens`, `warning_override_closes`, and `override_rate_pct`.
- **Top Actors & Filtering:** Ranks top governance actors (`top_actors`) and supports filtering by `year`, `action` (`closed` / `reopened`), `actor`, and `overrides_only=true`.
- **CSV Export:** Supports direct `UTF-8-SIG` CSV download via `?export=csv`.

### 2. Governance & Override KPI Dashboard UI (`AccountingPage.vue`)
- Added an interactive **Period Close Governance & Override KPI** dashboard directly inside the **Periods** view with:
  - **6 KPI summary cards** (Periods, Closed/Open ratio, Total Closes, Total Reopens, Warning Overrides, Override Rate %).
  - **Multi-criteria filter toolbar** (Year, Action, Actor, Overrides-only toggle).
  - **Top Governance Actors** breakdown badges and cross-period audit events table.
  - **One-click CSV export**.

### 3. Localization & Quality Assurance
- Added **17 new i18n keys** across all **14 supported locales** (`2,233` paired keys in total).
- Added unit & integration test `test_period_governance_summary_kpis_filtering_and_csv_export` in `erp-backbone/modules/accounting/tests.py`.

---

## Verification & Quality Gates
- **Django System Check:** `manage.py check` — `0 issues`
- **Module Contracts Audit:** `manage.py audit_modules` — `32/32 contracts passed`
- **Cross-Module Test Suite:** `295/295 tests passed (OK)`
- **Frontend i18n Parity:** `npm run check:i18n` — `2,233 paired keys across 14 locales`
- **TypeScript & Production Build:** `vue-tsc --noEmit` & `vite build` — Passed cleanly

---

## References
- **Checkpoint:** `docs/checkpoints/CHECKPOINT_V2_20_18.md`
- **Arabic Acceptance Report:** `docs/acceptance/ACCEPTANCE_V2_20_18_AR.md`
