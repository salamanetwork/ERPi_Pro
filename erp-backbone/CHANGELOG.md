# Changelog

All notable changes to **ERPi Pro (`erp-backbone`)** are documented in this file.

## [2.19.0] - 2026-12-02

### Added
- **IAS 21.16 Non-Monetary Prepayments & Netting (`sales`, `accounting`):** Added full lifecycle support for customer prepayments (`prepayment` / `prepay_apply` via `/api/sales/documents`) and supplier prepayments (`SupplierPrepayment` / `SupplierPrepaymentApplication` via `GET/POST /api/ap/prepayments` and `POST /api/ap/prepayments/<id>/apply`). Prepayments are recorded at historical transaction exchange rates, excluded from period-end unrealized FX revaluation, and applied to open invoices at the original prepayment exchange rate without generating realized FX gains or losses.
- **Credit Note Realized FX Settlement (`sales`, `accounting`):** Standardized realized FX gain/loss accounting when netting foreign-currency credit notes against open invoices across differing exchange rates.
- **Payables & Sales Prepayment UI (`SalesPage.vue`, `PayablesPage.vue`):** Added customer prepayment creation/application workflows in `SalesPage.vue`, a dedicated **Supplier prepayments** tab in `PayablesPage.vue`, and unified prepayment settlement display on supplier invoice detail views.
- **9-Locale Internationalization (`i18n`):** Added synchronized translations across all 9 supported locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`), bringing total paired keys to 2,047.

### Database & Migrations
- Added `accounting` migration `0019_prepayments_ias21` introducing `SupplierPrepayment` and `SupplierPrepaymentApplication` models and `AP-PREPAY` / `AR-PREPAY` control accounts.

## [2.18.0] - 2026-12-02

### Added
- **Multi-Currency Bank Reconciliation (`bank_reconciliation`):** Support for foreign-currency bank statements with per-line exchange rates (`exchange_rate`), base-currency amount conversion (`base_amount`), and realized FX gain/loss settlement adjustments (`realized_fx`) routed through the standard realized FX account (`_fx_realized_account`).
- **Zero-Dependency OFX / QFX Parser (`ofx_parser.py`):** Native parser supporting both OFX 1.x (SGML) and OFX 2.x (XML) statement files with automatic character encoding detection (`UTF-8`, `CP1256`, `ISO-8859-1`), currency extraction, and statement ledger balance verification via `POST /api/bank_reconciliation/statements/<id>/preview_ofx` and `import_ofx`.
- **Smart Auto-Match Suggestions (`auto_suggest`):** Automated `1:1` and `1:N` reconciliation candidate matching (`GET /api/bank_reconciliation/statements/<id>/auto_suggest`) with one-click selection and confirmation in `ModulePage.vue`.
- **FX Revaluation Run History (`accounting`):** Historical audit tab in `AccountingPage.vue` powered by `GET /api/accounting/fx-revaluation-runs`, displaying `FxRevaluationRun` summaries, linked journal entries, and expandable `FxRevaluationLine` breakdowns with automatic refresh upon posting.
- **9-Locale Internationalization (`i18n`):** Complete UI translations across all 9 supported locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`) covering 2,035 synchronized keys.

### Database & Migrations
- Added `bank_reconciliation` migration `0003_bank_fx_reconciliation` for multi-currency statement tracking and realized FX reconciliation support.

## [2.17.1] - 2026-12-01

### Added
- **IAS 21.23(a) FX Revaluation for Payroll Liabilities & Expense Claims:** Extended `modules/accounting/revaluation.py` to evaluate open foreign-currency `PayrollRun` liabilities (`PAY-NET`) and out-of-pocket `ExpenseClaim` liabilities (`EMP-PAY`) as of `as_of_date`, accounting for partial payments and reimbursements settled on or before the closing date.
- **Audit Trail Persistence:** Added `PAYROLL_LIABILITY` (`payroll_liability`) and `EXPENSE_CLAIM` (`expense_claim`) to `FxRevaluationLine.SourceKind` via migration `0018_fx_revaluation_payroll_expenses.py`.
- **Acceptance Testing:** Added `test_period_end_fx_revaluation_payroll_and_expenses` in `modules/accounting/tests.py` verifying unrealized FX gains/losses, partial settlements, and `FxRevaluationLine` audit records.
- **9-Locale UI & i18n Support:** Updated `AccountingPage.vue` preview/post grid and added paired translations (`Payroll liabilities`, `Expense claims`) across all 9 supported locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`).

## [2.17.0] - 2026-12-01

### Added
- **Core Period-End Unrealized FX Revaluation Engine (`IAS 21.23(a)`):** Introduced closing-rate revaluation for open foreign-currency Accounts Receivable (`AR`), Accounts Payable (`AP`), and Foreign-Currency Bank Accounts.
- **Revaluation Controls & Auto-Reversal:** Added preview vs. post modes, period-lock validation, duplicate-run guards per period/site, and automated reversal journal entries on the first day of the next accounting period (`auto_reverse_next_period=True`).
- **Audit Models & Accounting Workspace:** Introduced `FxRevaluationRun` and `FxRevaluationLine` models alongside the **FX Revaluation (IAS 21.23)** tab in `AccountingPage.vue`.
