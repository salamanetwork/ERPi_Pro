# Changelog

All notable changes to **ERPi Pro (`erp-backbone`)** are documented in this file.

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
