# Checkpoint `v2.20.17` — Verified Full-Suite & Repository Restructuring

- **Date:** 2026-12-05
- **Branch:** `master` (synced with `origin/master`)
- **Base Tag:** `v2.20.17` (`5c6160a`)
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`
- **Acceptance Report:** `docs/acceptance/ACCEPTANCE_V2_20_17_AR.md`

## Full Verification Suite Results (2026-12-05)
1. **Repository & Root Hygiene:** All historical acceptance, checkpoint, release, and guide markdown files organized under `docs/{acceptance,checkpoints,releases,guides}`; zero broken path dependencies in `erp-backbone/`.
2. **Django System & Contract Audit:** `manage.py check` (0 issues) + `manage.py audit_modules` (**32/32 module contracts passed**).
3. **Full Cross-Module Test Suite:** `manage.py test backbone accounting assets bank_reconciliation billing_core crm expenses helpdesk hr inventory manufacturing` -> **294/294 tests passed (`OK`)**.
4. **Frontend i18n & Production Build:** `npm run check:i18n` (**2,216 paired keys across 14 locales**, 77 help topics, 259 field explanations) + `vue-tsc --noEmit` + `vite build` succeeded cleanly.

## Next Step
- Ready to implement **Priority 7 (`v2.20.18`): Period Close Governance & Override KPI Dashboard**.
