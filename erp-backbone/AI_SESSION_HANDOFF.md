## v2.46.0 Official Release — Executive BI & Workflow Automation Modules (2026-12-16)
- **Branch & Tag:** `master` | `v2.46.0` | `.erp-release`: `2.46.0` | `frontend/package.json`: `2.46.0`
- **Executive BI & Forecasting (`bi_analytics`):** Site-scoped liquidity KPIs, 30/60/90-day cash flow forecasting (AR, AP, IFRS 16 leases), multi-site benchmarking, `OutboxEvent` threshold breach alerts, CSV export, and Vue 3 dashboard (`modules/bi_analytics/ui/ModulePage.vue`).
- **Workflow Automation (`automation`):** Site-scoped JSON predicate rule engine (`evaluate_predicate` without `eval`/`AST`), idempotency keys, chain-depth loop guard, permitted actions (`notice`, `task`, `emit_event` — zero direct GL mutations), dry-run simulator, and Vue 3 studio (`modules/automation/ui/ModulePage.vue`).
- **Build & Test Verification:** `python manage.py test bi_analytics automation` (`6/6 PASS`), `npm run check:i18n` (`2,569` keys × `14` locales), `vue-tsc --noEmit` (`0` errors), and `vite build` (`902` modules) PASS.
- **Canonical Docs:** `docs/releases/RELEASE_NOTES_V2_46_0.md` | `docs/checkpoints/CHECKPOINT_V2_46_0.md` | `erp-backbone/ACCEPTANCE_V2_46_0_AR.md` | `docs/acceptance/ACCEPTANCE_V2_46_0_AR.md`

---

## v2.45.0 Official Release — 100% Unified Frontend UI & Verified IFRS/IAS Closure (2026-12-15)
- **Branch & Tag:** `master` | `v2.45.0` | `.erp-release`: `2.45.0` | `frontend/package.json`: `2.45.0`
- **Accounting & Subledger Parity (`v2.38.1`):** `261 / 261` accounting tests passing, `18 / 18 CLEAN` subledger-to-GL reconciliation invariants (`Variance: 0.00`), `IAS 34` / `IFRS 7` / `IFRS 13` / BS `3900` Share Capital disclosures verified, and `32` automated period-close gates active (`2026-09`, `2026-10`, `2026-11` closed; `2026-12` open with `can_close: True`, `blockers_count: 0`).
- **Frontend 100% UI Standardization (`v2.39.0` → `v2.45.0`):** All primary, secondary, administrative, reporting, and detail views standardized on unified `.section-tabs`, default page size `10`, `TableToolbar`, and instant fuzzy search (`fuzzyMatches`).
- **Build & Localization Verification:** `npm run check:i18n` (`2,569` keys × `14` locales), `vue-tsc --noEmit` (`0` errors), and `vite build` (`896` modules) PASS.
- **Canonical Docs:** `docs/releases/RELEASE_NOTES_V2_45_0.md` | `docs/checkpoints/CHECKPOINT_V2_45_0.md` | `erp-backbone/ACCEPTANCE_V2_45_0_AR.md` | `docs/acceptance/ACCEPTANCE_V2_45_0_AR.md`

---

# ERPi_Pro — AI & Session Hand-off / Checkpoint State (v2.35.2)

- **Last Updated:** `2026-12-11 17:49:35 UTC`
- **Active Git Branch:** `master` (NEVER use `main`)
- **Latest Release Tag:** `v2.35.2`
- **Database & Ledger Status (`Ledger ID: 1`):**
  - `2026-09` (`Period ID: 6`): **CLOSED** (`PeriodCloseAuditLog ID: 1`, `closed_at: 2026-12-11T17:07:35.108880+00:00`)
  - `2026-10` (`Period ID: 1`): **CLOSED** (`PeriodCloseAuditLog ID: 2`, `closed_at: 2026-12-11T17:16:29.536794+00:00`)
  - `2026-11` (`Period ID: 2`): **CLOSED** (`PeriodCloseAuditLog ID: 3`, `closed_at: 2026-12-11T17:28:11.577586+00:00`)
  - `2026-12` (`Period ID: 8`): **OPEN** (`can_close: True`, `blockers_count: 0`, `warnings_count: 10` — standard unclosed month items)
- **Live Subledger Reconciliation (Gate 32 — `audit_subledger_reconciliation`):**
  - Status: `CLEAN | Passed: 8/8 | Tolerance: 0.01 | Variance: 0.00`
  - Balances: `bank_cash = 2,876,815.00`, `inventory = 838,373.75` (post-Dec NRV reversal; `805,321.25` at `2026-11-30`), `eosb = 340,241.73`, `ar = 0.00`, `ap = 0.00`, `fixed_assets = 0.00`, `associate_investments = 0.00`, `dividend_receivable = 0.00`
- **Test Suite Verification:**
  - `python3 manage.py test accounting` -> **151 tests OK** (`283.42s`)
  - `python3 manage.py test inventory hr` -> **42 tests OK** (`95.17s`)
  - **Total Verified:** **193 / 193 PASS**
- **Next Recommended Roadmap Milestone (`v2.36.0`):**
  1. End-of-year `2026-12` (`Period ID: 8`) close preparation (year-end `IAS 19 EOSB`, `IAS 2 NRV`, `UAE Corporate Tax` annual return, and `IAS 21` FX revaluation).
  2. Next feature sprint (`v2.36.0`) on `master`.
