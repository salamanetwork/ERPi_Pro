# ERPi_Pro — Project State & Handoff Summary (v2.14.0 GA)

## 1. Repository & Workspace Overview
- **Repository:** `https://github.com/salamanetwork/ERPi_Pro.git`
- **Active Branch:** `master` (synced with `origin/master`)
- **Certified Release Tag:** `v2.14.0` GA (`b6f6e17`, `CHECKPOINT_V2_14_0.md`)
- **Previous Release Checkpoints:** `v2.11.0` (`CHECKPOINT_V2_11_0.md`), Hardening Sprints #2–#3 (`CHECKPOINT_HARDENING_SPRINT2.md`, `CHECKPOINT_HARDENING_SPRINT3.md`), `v2.12.0` (`a2d49bb`), `v2.13.0` (`a4874bc`)
- **Workspace Path:** `C:\Users\SNW5578\Coding\ERPi_Pro` (WSL: `/mnt/c/Users/SNW5578/Coding/ERPi_Pro`)
- **Canonical Handoff Pack:** `ERPi_Pro_Handoff_Docs/` (`01_SESSION_HANDOFF.md` – `06_ACCEPTANCE.md`)

## 2. Architecture, Modules & Verification
- **Tech Stack:** Full-stack ERP web application (`erp-backbone`) built with **Django 5.2**, **Python 3.11**, and **Vue 3 + TypeScript + Vite** in WSL.
- **Test Suite Status (`426 / 426` Passing):**
  - Core platform suite (`manage.py test backbone`): **94 passed**.
  - All ERP modules (`manage.py test modules`): **332 passed** (including **21** in `accounting` and **44** in `subscriptions`).
- **Multi-Currency & FX Architecture (`v2.12.0` – `v2.14.0` GA):**
  - **Core & Subledgers (`v2.12.0` – `v2.13.0`):** Currency master, dated exchange rates, functional currency (`AED`) base amount locking, realized/unrealized FX postings across `accounting`, `sales`, `purchasing`, `expenses`, and `bank_reconciliation` (including CSV `exchange_rate` column mapping).
  - **Projects & Manufacturing (`v2.14.0-beta.1`):** Dynamic ledger currency resolution and foreign PO base-currency conversion for project costs and manufacturing batch valuation.
  - **Subscriptions & FX Exposure Reporting (`v2.14.0-beta.2` – `v2.14.0` GA):** Multi-currency subscription plans, billing, deferred revenue schedules, settlement realized FX postings, auto-seeded `FX-GAIN`/`FX-LOSS` accounts, and `GET /api/accounting/reports/fx_exposure`.
- **Frontend, Localization & Docs:**
  - `npm run build` passes (`check:i18n`: **2,002 paired translations**, **77 help topics**, and **259 field explanations** across 9 locales `[en, ar, ur, fa, fr, es, de, tr, hi]`; `vue-tsc --noEmit` + `vite build` clean).
  - `242` bilingual (`en`/`ar`) module screenshots refreshed via `manage.py capture_module_docs`.

## 3. Repository Hygiene & Versioning Policy
- **`.gitignore` Rules:** Excludes `.venv/`, `**/__pycache__/`, `**/*.py[cod]`, `**/node_modules/`, `**/dist/`, `**/staticfiles/`, `**/*.zip`, and `.env` (while tracking `.env.example` and `backbone/static/docs/screenshots/**/*.png`).
- **Scope Boundary (Deployment Deferred):** Production deployment, server provisioning, and production versioning scheme selection (e.g., `1.0.0` vs. CalVer `26.x`) are **explicitly deferred** by project owner decision. Do not spend cycles on production/deployment setup until requested.

## 4. Recommended Next Steps (`v2.15.0` Feature Cycle)
1. **Frontend FX Exposure & Revaluation Workbench (`accounting` UI):**
   - Build a dedicated UI view/tab in `AccountingPage.vue` consuming `GET /api/accounting/reports/fx_exposure` with currency filters, open AR/AP exposure breakdown, unrealized vs. realized FX summary cards, and one-click period-end FX revaluation execution.
2. **Multi-Currency Payroll, Assets & Inter-Site Transfers (`payroll`, `assets`, `supply`):**
   - Extend functional-currency conversion and rate-locking rules to multi-currency employee allowances/reimbursements, fixed asset acquisitions, and inter-site stock transfer valuations.
3. **Frontend Bundle Code-Splitting Optimization:**
   - Split chunks exceeding 500 kB (`vendor-charts`, `help`) via dynamic imports / `manualChunks` in `vite.config.ts` to eliminate Vite chunk size warnings.
