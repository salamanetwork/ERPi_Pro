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
