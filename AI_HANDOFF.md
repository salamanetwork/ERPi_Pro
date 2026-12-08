# ERPi_Pro — Single Source of Truth (`AI_HANDOFF.md`)

> **AI Agent Rule:** This is the ONLY canonical handoff file in the repository. Do not look for duplicates in `docs/` or `erp-backbone/`.

## 1. Current Verified Release (`v2.33.0` — 2026-12-08)
- **Branch:** `master` (tagged `v2.33.0`, committed & pushed to `origin/master`)
- **Official Release Tag:** `v2.33.0` (`https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.33.0`)
- **Previous Release Tag:** `v2.32.0` (`0ab1b3f` — IFRS 2 Share-based Payment & IAS 33 Earnings Per Share)
- **Latest Checkpoint:** `docs/checkpoints/CHECKPOINT_V2_33_0.md`
- **Acceptance Report (AR):** `docs/acceptance/ACCEPTANCE_V2_33_0_AR.md`
- **Release Notes:** `docs/releases/RELEASE_NOTES_V2_33_0.md` (and `docs/releases/RELEASE_NOTES.md`)

## 2. Canonical Monorepo Structure
- **Backend (Django + DRF):** `erp-backbone/` (Python 3.11 venv: `.venv/bin/python`)
- **Frontend (Vue 3 + TypeScript + Vite):** `erp-backbone/frontend/` (`14` locales, `2,548` synchronized keys)
- **Canonical Handoff & Checkpoint Files:**
  - `AI_HANDOFF.md` (Root — Architecture, verified baseline, release timeline)
  - `SESSION_HANDOFF.md` (Root — Active session state & release completion status)
  - `docs/checkpoints/CHECKPOINT_V2_33_0.md` (Latest verified checkpoint)
  - `docs/acceptance/ACCEPTANCE_V2_33_0_AR.md` (Latest Arabic acceptance report)
  - `docs/releases/RELEASE_NOTES_V2_33_0.md` (Latest release notes)
  - `docs/guides/erpi_pro_master_handoff_roadmap.md` (Master feature roadmap)

## 3. Verified Quality Gates (`v2.33.0`)
- **Accounting Regression Suite:** `99 / 99` tests passing (`python3 manage.py test accounting -v 2`, including `test_v233_all_remaining_ifrs_ias.py` covering `IAS 28`, `IFRS 3`, `IFRS 8`, `IAS 19`, `IAS 24`, `IAS 10`, `IAS 41`, `IFRS 18`, and Close Gates #27–#31)
- **Migrations & Schema:** `makemigrations --check --dry-run` → `No changes detected` (latest migration: `accounting.0043`)
- **Frontend & Localization:** `npm run check:i18n` (`2,548` keys across `14` locales), `vue-tsc --noEmit`, and `vite build` all passing cleanly
- **Period-Close Governance Readiness Gates:** **31 automated gates** active in `modules/accounting/prepayment_audit.py`:
  - Gates #1–#26: Core GL, sequential lock, bank rec, GRNI, IAS 21 FX, IAS 16 depreciation, IAS 38 amortization, IAS 7/VAT/IFRS 10, IAS 19 EOSB, IFRS 9 ECL, IFRS 16 leases, IAS 12 deferred/corporate tax, IAS 2 NRV, IAS 37 provisions/warranties, IFRS 15 contracts, IAS 36 impairment, IAS 23 borrowing costs, IAS 20 grants, IAS 40 investment property, IFRS 5 held-for-sale, IFRS 9 hedge accounting, IFRS 2 SBP, IAS 33 EPS.
  - Gate #27: `unprocessed_associate_investments` (`IAS 28`)
  - Gate #28: `unposted_business_combinations` (`IFRS 3`)
  - Gate #29: `unvalued_employee_benefits` (`IAS 19` Actuarial Plans)
  - Gate #30: `unresolved_adjusting_events` (`IAS 10`)
  - Gate #31: `unvalued_biological_assets` (`IAS 41`)
