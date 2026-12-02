# ERPi Pro (`erp-backbone`) — AI Engineering & Architecture Handoff (`v2.19.0`)

## 1. Project Identity & Repository State
- **Project:** `ERPi Pro` (`erp-backbone`) — Full-stack Enterprise Resource Planning platform.
- **Repository:** `[https://github.com/salamanetwork/ERPi_Pro](https://github.com/salamanetwork/ERPi_Pro)` (Repo root: `/mnt/c/Users/SNW5578/Coding/ERPi_Pro`, App root: `erp-backbone/`)
- **Current Release / Branch:** `master` at tag **`v2.19.0`** (`origin/master` & `origin/v2.19.0` synced).
- **Tech Stack:**
  - **Backend:** Python, Django (`erp-backbone/`), SQLite/PostgreSQL-ready ORM, custom `@endpoint` & `once()` idempotency framework, site-scoped RBAC (`visible()`, `require()`).
  - **Frontend:** Vue 3 (`<script setup lang="ts">`), TypeScript, Vite (`npm run build` runs `check:i18n && vue-tsc --noEmit && vite build`).
  - **Internationalization (`i18n`):** 9 strictly synchronized locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`) currently at **2,047 paired keys** enforced by `erp-backbone/frontend/scripts/check-i18n.mjs`.

## 2. Architecture & Accounting Invariants (Must Preserve)
1. **Base Currency & Dual-Amount Ledger:**
   - Ledger base currency is `AED` (`1.00000000` rate). Foreign-currency postings store both `amount` (base currency) and `transaction_amount` / `currency` / `exchange_rate` on `JournalLine` and source documents.
   - Standard realized FX account is resolved via `_fx_realized_account`.
2. **IAS 21 Multi-Currency Compliance (`v2.15.0` – `v2.19.0`):**
   - **Period-End Unrealized FX Revaluation (`IAS 21.23(a)` — `v2.17.0` & `v2.17.1`):** Implemented in `erp-backbone/modules/accounting/revaluation.py` (`FxRevaluationRun`, `FxRevaluationLine`, migration `0018_fx_revaluation_payroll_expenses`). Revalues open monetary `AR`, `AP`, `FC Bank Accounts`, `PayrollRun` (`PAY-NET`), and `ExpenseClaim` (`EMP-PAY`) at closing spot rate with optional next-period Day-1 auto-reversal.
   - **Multi-Currency Bank Reconciliation (`v2.18.0`):** `bank_reconciliation` (`0003_bank_fx_reconciliation`), native zero-dependency OFX 1.x SGML & OFX 2.x XML parser (`ofx_parser.py` supporting `UTF-8`, `CP1256`, `ISO-8859-1`), `1:1` and `1:N` `auto_suggest` matching, and `realized_fx` settlement adjustments.
   - **IAS 21.16 Non-Monetary Prepayments & Credit Note FX Netting (`v2.19.0`):**
     - Customer prepayments (`Document.kind = "prepayment"` / `"prepay_apply"`) and Supplier prepayments (`SupplierPrepayment` / `SupplierPrepaymentApplication` in migration `0019_prepayments_ias21`) are recorded at historical exchange rates using control accounts `AR-PREPAY` and `AP-PREPAY`.
     - Excluded from period-end FX revaluation and settled against open invoices at the original prepayment exchange rate with zero realized FX gain/loss.
     - Netting foreign-currency credit notes (`sales` `credit` or `AP` supplier credits) against open invoices at differing exchange rates computes and posts realized FX gain/loss automatically (`erp-backbone/docs/CREDIT_NOTES_FX_AUDIT.md`).
3. **Concurrency, Idempotency & Validation Patterns:**
   - All mutating endpoints wrap database writes in `once(request, key, payload, commit)` and `transaction.atomic()`.
   - Any `select_for_update()` call must execute inside `transaction.atomic()`.
   - Every `t('...')` key must exist across all 9 JSON files in `erp-backbone/frontend/src/locales/` (plus `en.json` and `ar.json`).

## 3. Recent Completed Milestones (`v2.19.0`)
- **Backend:** `SupplierPrepayment` & `SupplierPrepaymentApplication` (`0019_prepayments_ias21`), `GET/POST /api/ap/prepayments`, `POST /api/ap/prepayments/<int:pk>/apply`, `sales` `prepayment` & `prepay_apply`, `prepayment_balance()`, realized FX on credit notes, and partial receipt base clamping.
- **Frontend & i18n:** `SalesPage.vue` prepayment creation & application, `PayablesPage.vue` Supplier prepayments tab & settlement display, **2,047 synchronized keys** across 9 locales, verified `npm run build`.
- **Verification:** **444 / 444** backend tests passing, **29 / 29** module contracts passing, `v2.19.0` tagged and pushed.

## 4. Documentation & Key File Map
- `AI_HANDOFF.md` & `erp-backbone/AI_HANDOFF.md`
- `CHECKPOINT_V2_19_0.md` & `erp-backbone/CHECKPOINT_V2_19_0.md`
- `FX_IAS21_COMPLETE_GUIDE.md` & `erp-backbone/docs/FX_IAS21_COMPLETE_GUIDE.md`
- `ACCEPTANCE_V2_19_0_AR.md` & `erp-backbone/docs/ACCEPTANCE_V2_19_0_AR.md`
- `erp-backbone/docs/CREDIT_NOTES_FX_AUDIT.md`
- `ARCHITECTURE_GUIDE.md`, `PRODUCT_ROADMAP.md`, `erpi_pro_master_handoff_roadmap.md`, `ERP_Backbone_Decisions_AR.md`

## 5. Collaboration Instructions for Next AI Session
- Inspect existing code/patterns before editing; match existing Django `@endpoint` / `Problem(...)` error conventions and Vue `<script setup lang="ts">` style.
- Keep all 9 locale files synchronized (`npm run check:i18n`).
- Verify changes with `python manage.py test` and `cd erp-backbone/frontend && npm run build` before committing.
- **Current Objective:** Ready to plan and implement **`v2.20.0`** features on top of `v2.19.0`.
