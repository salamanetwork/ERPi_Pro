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
