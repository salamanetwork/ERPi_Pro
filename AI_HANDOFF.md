# ERPi_Pro — Single Source of Truth (`AI_HANDOFF.md`)

> **AI Agent Rule:** This is the ONLY canonical handoff file in the repository. Do not look for duplicates in `docs/` or `erp-backbone/`.

## 1. Current Verified Release (`v2.20.19` — 2026-12-06)
- **Branch:** `master` (synced with `origin/master` at `a97e2e3`)
- **Official Release Tag:** `v2.20.19` (`[https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.20.19](https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.20.19)`)
- **Latest Checkpoint:** `docs/checkpoints/CHECKPOINT_V2_20_19.md`
- **Acceptance Report (AR):** `docs/acceptance/ACCEPTANCE_V2_20_19_AR.md`
- **Release Notes:** `docs/releases/RELEASE_NOTES_V2_20_19.md`

## 2. Canonical Monorepo Structure
- **Backend (Django + DRF):** `erp-backbone/` (Python 3.11 venv: `.venv/bin/python`)
- **Frontend (Vue 3 + TypeScript + Vite):** `erp-backbone/frontend/`
- **Canonical Handoff & Checkpoint Files:**
  - `AI_HANDOFF.md` (Root — Architecture, verified baseline, release timeline)
  - `SESSION_HANDOFF.md` (Root — Active session state & next priority)
  - `docs/checkpoints/CHECKPOINT_V2_20_19.md` (Latest verified checkpoint)
  - `docs/guides/erpi_pro_master_handoff_roadmap.md` (Master feature roadmap)

## 3. Verified Quality Gates (`v2.20.19`)
- **Django System Check:** `manage.py check` -> `0 issues (0 silenced)`
- **Module Contracts:** `manage.py audit_modules` -> `32/32 contracts passed`
- **Full Auto-Discovery Test Suite:** `manage.py test --noinput` -> `94/94 tests passed (OK)` (all auto-discovered module suites; cross-module explicit suite: `295/295` at `v2.20.18`)
- **Frontend i18n & Build:** `npm run check:i18n` (`2,233` paired keys across `14` locales, `77` help topics, `259` field explanations) + `vue-tsc --noEmit` + `vite build` (`896` modules transformed, built in `29.71s`) -> Clean

## 4. Recent Release Timeline (LIFO)
- **`v2.20.19` (2026-12-06, `a97e2e3`):** IFRIC 22 multi-rate prepayment FX isolation, `period_governance_summary` filter/KPI scope parity, `FX_IAS21_COMPLETE_GUIDE.md` Section 3.1 alignment, and `94/94` full auto-discovery test pass.
- **`v2.20.18` (2026-12-05):** Priority 7 — Period Close Governance & Override KPI Dashboard (`GET /api/accounting/periods/governance-summary`, 6-KPI dashboard in `AccountingPage.vue`, `UTF-8-SIG` CSV export, 14-locale parity).
- **`v2.20.17` (2026-12-05):** Full-suite verification (`294/294` tests, `32/32` contracts) & repository documentation cleanup under `docs/`.
- **`v2.20.16` (2026-12-04):** Priority 6 — Period Close/Reopen Audit Trail & Warning Override Governance.
