# ERPi_Pro — Single Source of Truth (`AI_HANDOFF.md`)

> **AI Agent Rule:** This is the ONLY canonical handoff file in the repository. Do not look for duplicates in `docs/` or `erp-backbone/`.

## 1. Current Verified Release (`v2.24.0` — 2026-12-06)
- **Branch:** `master` (tagged `v2.24.0`, implementation committed & pushed to `origin/master`)
- **Official Release Tag:** `v2.24.0` (`https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.24.0`)
- **Latest Checkpoint:** `docs/checkpoints/CHECKPOINT_V2_24_0.md`
- **Acceptance Report (AR):** `docs/acceptance/ACCEPTANCE_V2_24_0_AR.md`
- **Release Notes:** `docs/releases/RELEASE_NOTES_V2_24_0.md`

## 2. Canonical Monorepo Structure
- **Backend (Django + DRF):** `erp-backbone/` (Python 3.11 venv: `.venv/bin/python`)
- **Frontend (Vue 3 + TypeScript + Vite):** `erp-backbone/frontend/`
- **Canonical Handoff & Checkpoint Files:**
  - `AI_HANDOFF.md` (Root — Architecture, verified baseline, release timeline)
  - `SESSION_HANDOFF.md` (Root — Active session state & next priority)
  - `docs/checkpoints/CHECKPOINT_V2_24_0.md` (Latest verified checkpoint)
  - `docs/acceptance/ACCEPTANCE_V2_24_0_AR.md` (Latest Arabic acceptance report)
  - `docs/releases/RELEASE_NOTES_V2_24_0.md` (Latest release notes)
  - `docs/guides/erpi_pro_master_handoff_roadmap.md` (Master feature roadmap)

## 3. Verified Quality Gates (`v2.24.0`)
- **Accounting, Assets, Sales & Contract Tests:** `manage.py test accounting assets sales backbone.test_module_contract -v 2` -> `89/89 tests passed (OK)`; `manage.py audit_modules` -> `32 contracts passed`
- **Frontend i18n & Build:** `npm run check:i18n` + `npx vue-tsc --noEmit` + `vite build` across `14` locales (`2,409` paired keys across `14` locales (`AccountingPage.vue`, `AssetDetailPage.vue`, `errors.json`)) -> Clean

## 4. Recent Release Timeline (LIFO)
- **`v2.24.0` (2026-12-06):** Priority 12 — Indirect Cash Flow Statement (`IAS 7`, `GET /api/accounting/reports/cash-flow` with non-cash & working-capital reconciliation, prior-period comparison, and `UTF-8-SIG` CSV export), VAT Return & Tax Audit Pack (`TaxReturnFiling`, `accounting` migration `0033`, 5-box `GET /api/accounting/reports/vat-return`, filing workflow `GET/POST /api/accounting/vat-filings` + `.../submit`, and **Period-Close Gate #10** `unfiled_period_vat_return`), and Multi-Entity Consolidation & Intercompany Eliminations (`IFRS 10`, `IntercompanyEliminationRule`, 3-column `Combined / Eliminations / Consolidated` Income Statement & Balance Sheet with reciprocal balance check), `AccountingPage.vue` across 14 locales (`2,409` paired keys), refreshed bilingual screenshots, `74/74` accounting tests (`89/89` cross-module + contract tests) and `32/32` module contracts verified.
- **`v2.23.0` (2026-12-06, `ba92cd3`):** Priority 11 — Amortization Schedules (`IAS 38` / `IFRS 15`, `accounting` migration `0032`, `prepaid_expense` & `deferred_revenue`, `straight_line` & `actual_days`, idempotent `POST /api/accounting/amortization-run`, Period-Close Gate #9 `unposted_period_amortization`) and Comparative Financial Statements with Budget Variance Analysis (`IAS 1`, `comparative-income-statement` & `comparative-balance-sheet`), `AccountingPage.vue` across 14 locales (`2,370` paired keys), `71/71` accounting tests (`86/86` cross-module + contract tests) and `32/32` module contracts verified.
- **`v2.22.0` (2026-12-06, `dfcac28`):** Priority 10 — Fixed-Asset Disposal & Derecognition (`IAS 16.67–72`, `assets` migration `0007`, idempotent `POST /api/assets/<pk>/dispose`, composite `asset_disposal` journal posting, `ASSET-DISPOSAL-GAIN` / `ASSET-DISPOSAL-LOSS`, unposted-depreciation guardrails) and Fixed-Asset Register & Roll-Forward Schedule (`IAS 16.73(e)`, `GET /api/accounting/reports/asset-register`, GL reconciliation, `UTF-8-SIG` CSV export), `AssetDetailPage.vue` & `AccountingPage.vue` across 14 locales (`2,312` paired keys), `86/86` tests and `32/32` module contracts verified.
- **`v2.21.1` (2026-12-06, `d6dc782`):** Automated Depreciation Engine Hardening & IAS 16 Period-Close Gate — supplementary delta runs (`run_sequence`, `accounting` migration `0031`), `WARN` downgrade on `unposted_period_depreciation` for late-added assets, strict `Account.kind` validation (`409 finance_depreciation_account_kind_mismatch`), final-month rounding absorption to `salvage_value`, `available_for_use_date` commencement (`assets` migration `0006`, IAS 16.55), prospective estimate recalculation preserving historical entries (IAS 16.61), `AssetDetailPage.vue` & `AccountingPage.vue` updates across 14 locales (`2,278` paired keys), `84/84` tests passing and `32/32` module contracts verified.
- **`v2.21.0` (2026-12-06, `7364b90`):** Priority 9 — Automated Fixed-Asset Straight-Line Depreciation Engine & Period-Close Readiness Gate (`assets` migration `0005`, `accounting` migration `0030`, `depreciation-preview`, idempotent `depreciation-run`, `depreciation-runs`, `unposted_period_depreciation` 8th readiness check, `66/66` tests and `32/32` module contracts passing).
- **`v2.20.22` (2026-12-06, `a7355b5`):** Priority 8 — Period Close Governance Policies, Reopen Segregation of Duties (SoD) & Outbox Escalation Alerts (`GET/POST /api/accounting/periods/governance-policy`, migration `0029`, `finance_override_reason_required` & `finance_reopen_sod_violation` enforcement, async `OutboxEvent` alerts, `62/62` accounting tests passing).
- **`v2.20.21` (2026-12-06):** Period Governance KPI Split — decoupled period-close governance metrics into `clean_closes`, `noted_clean_closes`, `warning_override_closes`, `total_reopens`, and `exception_events` with dedicated rates, `2,237` paired keys, and `50/50` accounting tests.
- **`v2.20.20` (2026-12-06, `87d19fc`):** Hotfix — applied historical prepayment tranche rates in `prepay_apply` (`modules/sales/ledger.py`).
- **`v2.20.19` (2026-12-06, `a97e2e3`):** IFRIC 22 multi-rate prepayment FX isolation, `period_governance_summary` filter/KPI scope parity, `FX_IAS21_COMPLETE_GUIDE.md` Section 3.1 alignment, and `94/94` full auto-discovery test pass.
- **`v2.20.18` (2026-12-05):** Priority 7 — Period Close Governance & Override KPI Dashboard (`GET /api/accounting/periods/governance-summary`, 6-KPI dashboard in `AccountingPage.vue`, `UTF-8-SIG` CSV export, 14-locale parity).
- **`v2.20.17` (2026-12-05):** Full-suite verification (`294/294` tests, `32/32` contracts) & repository documentation cleanup under `docs/`.
- **`v2.20.16` (2026-12-04):** Priority 6 — Period Close/Reopen Audit Trail & Warning Override Governance.
