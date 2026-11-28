# ERPi_Pro — Project State & Handoff Summary (v2.11.0 + Hardening Sprint #2)

## 1. Repository & Workspace Overview
- **Repository:** `[https://github.com/salamanetwork/ERPi_Pro.git](https://github.com/salamanetwork/ERPi_Pro.git)`
- **Active Branch:** `master` (synced with `origin/master`)
- **Certified Release Tag:** `v2.11.0` (`d05f5da`) + **Hardening Sprint #2** (`CHECKPOINT_HARDENING_SPRINT2.md`)
- **Workspace Path:** `C:\Users\SNW5578\Coding\ERPi_Pro` (WSL: `/mnt/c/Users/SNW5578/Coding/ERPi_Pro`)
- **Canonical Handoff Pack:** `ERPi_Pro_Handoff_Docs/` (`01_SESSION_HANDOFF.md` – `06_ACCEPTANCE.md`)

## 2. Architecture, Modules & Verification
- **Tech Stack:** Full-stack ERP web application (`erp-backbone`) built with **Django 5.2**, **Python 3.11**, and **Vue 3 + TypeScript + Vite** in WSL.
- **Module Registry (29 Contracts):** `python manage.py audit_modules` passes all 29 contracts (`RELEASE_VERSION = "2.11.0"`).
- **Test Suite Status (`180/180` Passing):**
  - Core platform suite (`manage.py test`): **94 passed**.
  - Secondary modules suite (`bank_reconciliation`, `expenses`, `manufacturing`, `subscriptions`): **86 passed** (including **12 new Hardening Sprint #2 regression tests**).
- **Hardening Sprint #1 & #2 Completed:**
  - Sprint #1 (`2f5439f`, `6c9b2a7`): POS shift historical gross/top-items preservation, inventory row locking, and sales ledger invariants.
  - Sprint #2 (`CHECKPOINT_HARDENING_SPRINT2.md`): Authoritative `ledger_lock()` in `subscriptions` (`bill`, `sync`), `select_for_update()` line locking in `expenses` (`write_claim`), `ExceptionRequest` and `Batch` locking in `manufacturing` (`decide`, `undo-receipt`), and `BankMatch`/`BankStatementLine` locking in `bank_reconciliation` (`unmatch`).
- **Frontend & Localization:** `npm run check:i18n` passes with **1,988 paired translations**, **77 help topics**, and **259 field explanations** across 9 locales; 88 active Vue components.

## 3. Repository Hygiene & Environment Safety
- **`.gitignore` Rules:** Excludes `.venv/`, `**/__pycache__/`, `**/*.py[cod]`, `**/node_modules/`, `**/dist/`, `**/staticfiles/`, `**/*.zip`, `*.png`, and `.env`.
- **Environment Configuration:** `.env.example` is tracked with safe placeholder values (`ERP_RELEASE=2.11.0`); local `.env` remains untracked.

## 4. Recommended Next Steps (`v2.12.0`)
1. Begin `v2.12.0` feature and release cycle on a clean working tree (`git status` clean).
2. Execute Hardening Sprint #3 if needed across remaining operational modules (`purchasing`, `hr`, `projects`, `helpdesk`) or proceed directly to `v2.12.0` roadmap deliverables.
3. Configure production environment variables (`DJANGO_SECRET_KEY`, `ALLOWED_HOSTS`, HTTPS/HSTS flags) before live deployment.
