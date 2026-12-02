# ERPi Pro (`erp-backbone`) — AI Engineering & Architecture Handoff (`v2.19.2`)

## 1. Project Identity & Repository State
- **Project:** `ERPi Pro` (`erp-backbone`) — Full-stack Enterprise Resource Planning platform.
- **Repository:** `https://github.com/salamanetwork/ERPi_Pro` (Repo root: `/mnt/c/Users/SNW5578/Coding/ERPi_Pro`, App root: `erp-backbone/`)
- **Current Release / Branch:** `master` at tag **`v2.19.2`** (`origin/master` & `origin/v2.19.2` synced).
- **Tech Stack:**
  - **Backend:** Python, Django (`erp-backbone/`), SQLite/PostgreSQL-ready ORM, custom `@endpoint` & `once()` idempotency framework, site-scoped RBAC (`visible()`, `require()`).
  - **Frontend:** Vue 3 (`<script setup lang="ts">`), TypeScript, Vite (`npm run build` runs `check:i18n && vue-tsc --noEmit && vite build`).
  - **Internationalization (`i18n`):** 9 strictly synchronized locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`) currently at **2075 paired keys** enforced by `erp-backbone/frontend/scripts/check-i18n.mjs`.

## 2. Architecture & Accounting Invariants (Must Preserve)
1. **Base Currency & Dual-Amount Ledger:**
   - Ledger base currency is `AED` (`1.00000000` rate). Foreign-currency postings store both `amount` (base currency) and `transaction_amount` / `currency` / `exchange_rate` on `JournalLine` and source documents.
   - Standard realized FX account is resolved via `control(ledger, "FX-REALIZED", "expense")` / `_fx_realized_account`.
2. **IAS 21 Multi-Currency Compliance (`v2.15.0` – `v2.19.2`):**
   - **Period-End Unrealized FX Revaluation (`IAS 21.23(a)` — `v2.17.0` & `v2.17.1`):** Implemented in `erp-backbone/modules/accounting/revaluation.py` (`FxRevaluationRun`, `FxRevaluationLine`, migration `0018_fx_revaluation_payroll_expenses`). Revalues open monetary `AR`, `AP`, `FC Bank Accounts`, `PayrollRun` (`PAY-NET`), and `ExpenseClaim` (`EMP-PAY`) at closing spot rate with optional next-period Day-1 auto-reversal.
   - **Multi-Currency Bank Reconciliation (`v2.18.0`):** `bank_reconciliation` (`0003_bank_fx_reconciliation`), native zero-dependency OFX 1.x SGML & OFX 2.x XML parser (`ofx_parser.py` supporting `UTF-8`, `CP1256`, `ISO-8859-1`), `1:1` and `1:N` `auto_suggest` matching, and `realized_fx` settlement adjustments.
   - **IAS 21.16 & IFRIC 22 Non-Monetary Prepayments, Refunds & Netting (`v2.19.0` – `v2.19.2`):**
     - Customer prepayments (`Document.kind = "prepayment"` / `"prepay_apply"`) and Supplier prepayments (`SupplierPrepayment`, `SupplierPrepaymentApplication`, `SupplierPrepaymentRefund` across migrations `0019`–`0021`) are recorded at historical exchange rates using `AR-PREPAY` and `AP-PREPAY`.
     - Excluded from period-end FX revaluation and applied to open invoices at the historical prepayment rate (`FC == 0` ⇔ `AED == 0` zero-orphan invariant).
     - Supplier prepayment refunds (`POST /api/ap/prepayments/<int:pk>/refund`) support partial/full refunds into any active cash/bank asset account (`bank_account_id`) and automatically post realized FX gain/loss (`FX-REALIZED`) between the historical deposit rate and refund spot rate.
     - Unused prepayments can be voided via `POST /api/ap/prepayments/<int:pk>/reverse` or edited via `PATCH /api/ap/prepayments/<int:pk>`.
3. **Concurrency, Idempotency & Validation Patterns:**
   - All mutating endpoints wrap database writes in `once(request, key, payload, commit)` and `transaction.atomic()`.
   - Any `select_for_update()` call must execute inside `transaction.atomic()`.
   - Every `t('...')` key must exist across all 9 JSON files in `erp-backbone/frontend/src/locales/` (plus `en.json` and `ar.json`).

## 3. Recent Completed Milestones (`v2.19.2`)
- **Backend (`accounting`):** `SupplierPrepaymentRefund` (`0021_supplierprepaymentrefund`), `POST /api/ap/prepayments/<int:pk>/refund` with partial/full amount support, `bank_account_id` selection, and IAS 21 `FX-REALIZED` calculation; `PATCH /api/ap/prepayments/<int:pk>` and `POST /api/ap/prepayments/<int:pk>/reverse` (`0020_supplierprepayment_po_and_reversal`); zero-orphan `remaining_amount` clamping.
- **Frontend & i18n:** `PayablesPage.vue` refund workflow with bank/cash account selector, explicit validation messages in `errors.json`, **2075 synchronized keys** across 9 locales, verified `npm run build`.

## 4. Documentation & Key File Map
- `AI_HANDOFF.md` & `erp-backbone/AI_HANDOFF.md`
- `erp-backbone/CHANGELOG.md`
- `erp-backbone/docs/ACCOUNT_CODES.md`
- `erp-backbone/docs/CREDIT_NOTES_FX_AUDIT.md`
