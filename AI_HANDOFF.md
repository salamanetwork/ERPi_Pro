# ERPi_Pro — Single Source of Truth (`AI_HANDOFF.md`)

> **AI Agent Rule:** This is the ONLY canonical handoff file in the repository. Do not look for duplicates in `docs/` or `erp-backbone/`.

## 1. Current Verified Release (`v2.21.0` — 2026-12-06)
- **Branch:** `master` (tagged `v2.21.0`)
- **Official Release Tag:** `v2.21.0` (`[https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.21.0](https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.21.0)`)
- **Latest Checkpoint:** `docs/checkpoints/CHECKPOINT_V2_21_0.md`
- **Acceptance Report (AR):** `docs/acceptance/ACCEPTANCE_V2_21_0_AR.md`
- **Release Notes:** `docs/releases/RELEASE_NOTES_V2_21_0.md`

## 2. Canonical Monorepo Structure
- **Backend (Django + DRF):** `erp-backbone/` (Python 3.11 venv: `.venv/bin/python`)
- **Frontend (Vue 3 + TypeScript + Vite):** `erp-backbone/frontend/`
- **Canonical Handoff & Checkpoint Files:**
  - `AI_HANDOFF.md` (Root — Architecture, verified baseline, release timeline)
  - `SESSION_HANDOFF.md` (Root — Active session state & next priority)
  - `docs/checkpoints/CHECKPOINT_V2_21_0.md` (Latest verified checkpoint)
  - `docs/acceptance/ACCEPTANCE_V2_21_0_AR.md` (Latest Arabic acceptance report)
  - `docs/releases/RELEASE_NOTES_V2_21_0.md` (Latest release notes)
  - `docs/guides/erpi_pro_master_handoff_roadmap.md` (Master feature roadmap)

## 3. Verified Quality Gates (`v2.21.0`)
- **Accounting & Assets Test Suite + Contracts:** `manage.py test accounting assets backbone.test_module_contract` -> `66/66 tests passed (OK)`; `manage.py audit_modules` -> `32 contracts passed`
- **Frontend i18n & Build:** `npm run check:i18n` + `vite build` across `14` locales (`AssetDetailPage.vue`, `AccountingPage.vue`, `errors.json`) -> Clean

## 4. Recent Release Timeline (LIFO)
- **`v2.21.0` (2026-12-06, `7364b90`):** Priority 9 — Automated Fixed-Asset Straight-Line Depreciation Engine & Period-Close Readiness Gate (`assets` migration `0005_asset_accumulated_depreciation_and_more`, `accounting` migration `0030_depreciationrun_depreciationrunline_and_more`, `GET /api/accounting/periods/<pk>/depreciation-preview`, idempotent `POST /api/accounting/periods/<pk>/depreciation-run`, `GET /api/accounting/periods/<pk>/depreciation-runs`, `unposted_period_depreciation` 8th readiness check, `AssetDetailPage.vue` & `AccountingPage.vue` UI across 14 locales, `66/66` accounting/assets tests and `32/32` module contracts passing).
- **`v2.20.22` (2026-12-06, `a7355b5`):** Priority 8 — Period Close Governance Policies, Reopen Segregation of Duties (SoD) & Outbox Escalation Alerts (`GET/POST /api/accounting/periods/governance-policy`, migration `0029_period_governance_policies`, `finance_override_reason_required` & `finance_reopen_sod_violation` enforcement, async `OutboxEvent` alerts `period.warning_override` & `period.reopened`, `AccountingPage.vue` policy controls across 14 locales with `2,250` paired keys, and `62/62` accounting tests passing).
- **`v2.20.21` (2026-12-06):** Period Governance KPI Split — decoupled period-close governance metrics into `clean_closes`, `noted_clean_closes`, `warning_override_closes`, `total_reopens`, and `exception_events` with dedicated rates (`clean_close_rate_pct`, `warning_override_rate_pct`, `reopen_rate_pct`, `override_rate_pct`), updated `overrides_only=true` filtering, refreshed `AccountingPage.vue` KPI cards across 14 locales (`2,237` paired keys), and verified `50/50` accounting tests.
- **`v2.20.20` (2026-12-06, `87d19fc`):** Hotfix — applied historical prepayment tranche rates in `prepay_apply` (`modules/sales/ledger.py`).
- **`v2.20.19` (2026-12-06, `a97e2e3`):** IFRIC 22 multi-rate prepayment FX isolation, `period_governance_summary` filter/KPI scope parity, `FX_IAS21_COMPLETE_GUIDE.md` Section 3.1 alignment, and `94/94` full auto-discovery test pass.
- **`v2.20.18` (2026-12-05):** Priority 7 — Period Close Governance & Override KPI Dashboard (`GET /api/accounting/periods/governance-summary`, 6-KPI dashboard in `AccountingPage.vue`, `UTF-8-SIG` CSV export, 14-locale parity).
- **`v2.20.17` (2026-12-05):** Full-suite verification (`294/294` tests, `32/32` contracts) & repository documentation cleanup under `docs/`.
- **`v2.20.16` (2026-12-04):** Priority 6 — Period Close/Reopen Audit Trail & Warning Override Governance.
