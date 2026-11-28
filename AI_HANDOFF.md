# ERPi_Pro — Project State & Handoff Summary (v2.11.0 + Hardening Sprints #1–#3)

## 1. Repository & Workspace Overview
- **Repository:** `https://github.com/salamanetwork/ERPi_Pro.git`
- **Active Branch:** `master` (synced with `origin/master`)
- **Certified Release Tag:** `v2.11.0` (`d05f5da`) + **Hardening Sprint #2** (`dc8c0df`, `CHECKPOINT_HARDENING_SPRINT2.md`) + **Hardening Sprint #3** (`CHECKPOINT_HARDENING_SPRINT3.md`)
- **Workspace Path:** `C:\Users\SNW5578\Coding\ERPi_Pro` (WSL: `/mnt/c/Users/SNW5578/Coding/ERPi_Pro`)
- **Canonical Handoff Pack:** `ERPi_Pro_Handoff_Docs/` (`01_SESSION_HANDOFF.md` – `06_ACCEPTANCE.md`)

## 2. Architecture, Modules & Verification
- **Tech Stack:** Full-stack ERP web application (`erp-backbone`) built with **Django 5.2**, **Python 3.11**, and **Vue 3 + TypeScript + Vite** in WSL.
- **Module Registry (29 Contracts):** `python manage.py audit_modules` passes all 29 contracts (`RELEASE_VERSION = "2.11.0"`).
- **Test Suite Status (`242/242` Passing):**
  - Core platform suite (`manage.py test`): **94 passed**.
  - Hardening Sprint #2 modules (`bank_reconciliation`, `expenses`, `manufacturing`, `subscriptions`): **86 passed** (including **12 new Sprint #2 regression tests**).
  - Hardening Sprint #3 modules (`purchasing`: 15, `hr`: 29, `projects` & `workorders`: 18): **62 passed** (including **12 new Sprint #3 regression tests**).
- **Completed Hardening Sprints (#1, #2, #3):**
  - **Sprint #1 (`2f5439f`, `6c9b2a7`):** POS shift historical gross/top-items preservation, inventory row locking, and sales ledger invariants.
  - **Sprint #2 (`CHECKPOINT_HARDENING_SPRINT2.md`):** Authoritative `ledger_lock()` in `subscriptions` (`bill`, `sync`), `select_for_update()` line locking in `expenses` (`write_claim`), `ExceptionRequest` and `Batch` locking in `manufacturing` (`decide`, `undo-receipt`), and `BankMatch`/`BankStatementLine` locking in `bank_reconciliation` (`unmatch`).
  - **Sprint #3 (`CHECKPOINT_HARDENING_SPRINT3.md`):** Soft-deleted supplier and inactive-site row locks in `purchasing`; open-attendance-session guards and `Employee`/`PayrollRun` locking in `hr`/`payroll`; `ProjectMembership` manager demotion lock in `projects`; active-site and `ApprovalRun` locking in `workorders` & `maintenance`.
- **Frontend & Localization:** `npm run check:i18n` passes with **1,988 paired translations**, **77 help topics**, and **259 field explanations** across 9 locales; 88 active Vue components.

## 3. Repository Hygiene & Versioning Policy
- **`.gitignore` Rules:** Excludes `.venv/`, `**/__pycache__/`, `**/*.py[cod]`, `**/node_modules/`, `**/dist/`, `**/staticfiles/`, `**/*.zip`, `*.png`, and `.env`.
- **Environment Configuration:** `.env.example` is tracked with safe placeholder values (`ERP_RELEASE=2.11.0`); local `.env` remains untracked.
- **Scope Boundary (Deployment Deferred):** Production deployment, server provisioning, and production versioning scheme selection (e.g., `1.0.0` vs. CalVer `26.x`) are **explicitly deferred** by project owner decision. Do not spend cycles on production/deployment setup until requested.

## 4. Recommended Next Steps (`v2.12.0` Feature Cycle)
1. **Start `v2.12.0` Multi-Currency Feature Design & Implementation** on a clean working tree (`master` synced with `origin/master`):
   - Define currency master & exchange rate models (`Currency`, `ExchangeRate` with effective date & source rate locking).
   - Extend ledger postings (`accounting`) and multi-currency subledgers (`purchasing`, `sales`, `expenses`, `bank_reconciliation`) to store both transaction currency amounts and functional/base currency (`AED`) equivalents at posting time, plus realized/unrealized FX gain/loss rules.
   - Add currency & exchange rate management UI and 9-locale i18n keys, followed by full unit/concurrency regression tests.
