# Canonical Control Account Codes & Aliases (`v2.19.1`)

| Canonical Code | Kind | IFRS / IAS Reference | Documentation Aliases |
| :--- | :--- | :--- | :--- |
| `SALES-AR` | `asset` | IFRS 15 / IAS 21 / IFRIC 22 | `AR-CONTROL` |
| `SALES-PREPAY` | `liability` | IFRS 15 / IAS 21.16 / IFRIC 22 | `AR-PREPAY`, `CONTRACT-LIABILITY` |
| `AP-CONTROL` | `liability` | IAS 21 / IFRIC 22 | `PAYABLES-CONTROL` |
| `AP-PREPAY` | `asset` | IAS 21.16 / IFRIC 22 | `SUPPLIER-ADVANCES` |
| `FX-REALIZED` | `expense` | IAS 21.28 | `REALIZED-FX-GAIN-LOSS` |
| `FX-UNREALIZED-GAIN` | `revenue` | IAS 21.28 | `FX-UNREALIZED` |
| `FX-UNREALIZED-LOSS` | `expense` | IAS 21.28 | `FX-UNREALIZED` |

> **Measurement Rule (IFRIC 22):** Non-monetary customer and supplier prepayments are translated at the historical exchange rate on initial recognition (`IAS 21.16`). When the related revenue or expense/asset is recognized, the covered portion is measured at that historical prepayment rate (`IFRIC 22 para 8–9`), ensuring zero orphaned base-currency residuals upon settlement.

## Fixed-Asset Control & Disposal Accounts (`IAS 16` — `v2.22.0`)

| Canonical Code | Kind | IFRS / IAS Reference | Role |
| :--- | :--- | :--- | :--- |
| `FIXED-ASSETS` | `asset` | IAS 16.15 / IAS 16.73(e) | Historical acquisition cost of property, plant, and equipment |
| `ACCUM-DEPR` | `asset` | IAS 16.50 / IAS 16.73(e) | Contra-asset accumulated depreciation balance |
| `DEPR-EXP` | `expense` | IAS 16.48 | Periodic straight-line depreciation expense |
| `ASSET-DISPOSAL-GAIN` | `income` | IAS 16.68 / IAS 16.71 | Net gain recognized upon derecognition (`proceeds > NBV`) |
| `ASSET-DISPOSAL-LOSS` | `expense` | IAS 16.68 / IAS 16.71 | Net loss recognized upon derecognition or scrap (`proceeds < NBV`) |

## Amortization Schedules (`v2.23.0` — IAS 38 / IFRS 15)
- Uses configured `prepaid_account` (`asset`) and `expense_account` (`expense`) for `prepaid_expense` schedules, and `deferred_account` (`liability`) and `revenue_account` (`revenue`) for `deferred_revenue` schedules (`Entry.kind = "amortization"`).

## UAE Corporate Tax & IFRS 15 Contract Accounts (`v2.28.0` — IAS 12 / IFRS 15)

| Canonical Code | Kind | IFRS / IAS Reference | Role |
| :--- | :--- | :--- | :--- |
| `CORP-TAX-EXPENSE` | `expense` | IAS 12.58 / UAE CT Law | Current corporate income tax expense (`9%` above `375,000 AED`) |
| `CORP-TAX-PAYABLE` | `liability` | IAS 12.12 | Current corporate income tax liability payable to FTA |
| `CONTRACT-ASSET` | `asset` | IFRS 15.107 | Unbilled revenue recognized in excess of customer billings |
| `CONTRACT-LIABILITY` | `liability` | IFRS 15.106 | Customer billings/advances in excess of revenue recognized |
| `CONTRACT-REVENUE` | `revenue` | IFRS 15.31 / IFRS 15.35 | Over-time (POC) and point-in-time contract revenue |

## Associates, Business Combinations, Actuarial & Biological Asset Accounts (`v2.33.0` / `v2.33.1`)

| Canonical Code | Kind | IFRS / IAS Reference | Role |
| :--- | :--- | :--- | :--- |
| `INV-ASSOC` | `asset` | IAS 28.10 | Carrying amount of equity-method investments in associates & joint ventures |
| `ASSOC-DIV-RECV` | `asset` | IAS 28.10 / IFRS 9 | Dividends declared by associate and receivable prior to cash settlement (`v2.33.1`) |
| `ASSOC-PROFIT-SHARE` | `revenue` | IAS 28.10 | Investor's share of associate profit (`entry` separate from `distribution_entry`) |
| `ASSOC-LOSS-SHARE` | `expense` | IAS 28.10 / IAS 28.38 | Investor's share of associate loss (capped at zero carrying amount; excess tracked in `unrecognized_losses_base`) |
| `GOODWILL` | `asset` | IFRS 3.32 | Goodwill recognized on business combination acquisition |
| `BARGAIN-GAIN` | `revenue` | IFRS 3.34 | Gain from bargain purchase when identifiable net assets exceed consideration + NCI |
| `DBO-LIABILITY` | `liability` | IAS 19.63 | Defined-benefit obligation net liability |
| `ACTUARIAL-EXPENSE` | `expense` | IAS 19.120 | Current service cost and net interest cost on defined-benefit plans |
| `OCI-ACTUARIAL` | `equity` | IAS 19.120(c) | Remeasurements of net defined-benefit liability recognized in OCI |
| `BIOLOGICAL-ASSET` | `asset` | IAS 41.12 | Living animals and plants measured at fair value less costs to sell (`FVLCD`) |
| `BIO-FV-GAIN` | `revenue` | IAS 41.26 | Gain arising on initial recognition or change in FVLCD of biological assets |
| `BIO-FV-LOSS` | `expense` | IAS 41.26 | Loss arising on initial recognition or change in FVLCD of biological assets |

## Per-Ledger `AccountPurposeMapping` Purposes (`v2.33.3` – `v2.34.0`)

`AccountPurposeMapping` (`accounting.0046`) binds semantic accounting purposes per `Ledger` to validated, active, postable detail accounts (`resolve_active_account` / `FinancialEngine.resolve_account`), taking precedence over canonical fallback codes:

| Semantic `purpose` | Allowed `Account.kind` | Canonical Fallback Code | IFRS / IAS Engine (`Module`) |
| :--- | :--- | :--- | :--- |
| `associate_investment` | `asset` | `INV-ASSOC` | `IAS 28` (`equity_associates.py`) |
| `associate_dividend_receivable` | `asset` | `ASSOC-DIV-RECV` | `IAS 28` (`equity_associates.py`, `audit_associate_dividend_migration.py`) |
| `associate_dividend_cash` | `asset` | `CASH` / `BANK` | `IAS 28` (`equity_associates.py`) |
| `associate_cash_or_dividend_receivable` | `asset` | `ASSOC-DIV-RECV` | `IAS 28` (`equity_associates.py`) |
| `associate_profit_share` | `revenue`, `income` | `ASSOC-PROFIT-SHARE` | `IAS 28` (`equity_associates.py`) |
| `associate_loss_share` | `expense` | `ASSOC-LOSS-SHARE` | `IAS 28` (`equity_associates.py`) |
| `biological_asset` | `asset` | `BIOLOGICAL-ASSET` | `IAS 41` (`agriculture.py`) |
| `biological_fair_value_gain` | `revenue`, `income` | `BIO-FV-GAIN` | `IAS 41` (`agriculture.py`) |
| `biological_fair_value_loss` | `expense` | `BIO-FV-LOSS` | `IAS 41` (`agriculture.py`) |
| `business_combination_net_assets_and_goodwill` | `asset` | `GOODWILL` | `IFRS 3` (`business_combinations.py`) |
| `business_combination_consideration_counterparty` | `asset`, `liability`, `equity` | `CASH` / `AP-CONTROL` | `IFRS 3` (`business_combinations.py`) |
| `defined_benefit_obligation_liability` | `liability` | `DBO-LIABILITY` | `IAS 19` (`employee_benefits.py`) |
| `employee_benefit_service_and_interest_expense` | `expense` | `ACTUARIAL-EXPENSE` | `IAS 19` (`employee_benefits.py`) |
| `subsequent_event_adjusting_expense` | `expense` | `SUBSEQ-ADJ-EXP` | `IAS 10` (`subsequent_events.py`) |
| `subsequent_event_adjusting_liability` | `liability` | `SUBSEQ-ADJ-LIAB` | `IAS 10` (`subsequent_events.py`) |
