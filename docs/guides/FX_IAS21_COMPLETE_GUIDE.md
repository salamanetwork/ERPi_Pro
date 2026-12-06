# ERPi Pro — Complete IAS 21 Multi-Currency & FX Accounting Guide (`v2.15.0` – `v2.19.0`)

## 1. Core Principles & Control Accounts
- **Functional / Base Currency:** `AED` (`exchange_rate = 1.00000000`).
- **Dual-Amount Ledger (`JournalLine`):** Stores both `amount` (base currency) and `transaction_amount` / `currency` / `exchange_rate`.
- **Control Accounts:**
  - `FX-REALIZED`: Realized FX differences upon monetary settlement (`IAS 21.28`).
  - `FX-UNREALIZED-GAIN` / `FX-UNREALIZED-LOSS`: Period-end unrealized FX remeasurement (`IAS 21.23(a)`).
  - `SALES-PREPAY` (Liability): Non-monetary customer prepayments (`IAS 21.16`).
  - `AP-PREPAY` (Asset): Non-monetary supplier prepayments (`IAS 21.16`).

## 2. IAS 21 Accounting Matrix by Transaction Type

| Transaction / Workflow | IAS 21 Classification | Exchange Rate Rule | Realized / Unrealized FX | Release |
| :--- | :--- | :--- | :--- | :--- |
| **AR Invoice & Receipt** | Monetary (`IAS 21.23(a)`) | Invoice @ spot; Receipt @ settlement spot; final tranche base-clamped | Realized FX on receipt (`IAS 21.28`); open AR revalued at period end | `v2.14` / `v2.19.0` |
| **AP Invoice & Payment** | Monetary (`IAS 21.23(a)`) | Invoice @ spot; Payment @ settlement spot; final tranche base-clamped | Realized FX on payment (`IAS 21.28`); open AP revalued at period end | `v2.14` / `v2.17.0` |
| **Customer Prepayment (`prepayment` / `prepay_apply`)** | **Non-Monetary (`IAS 21.16`)** | Recorded at receipt spot rate; applied at **original prepayment rate** | **None** (excluded from period-end revaluation; zero FX on application) | **`v2.19.0`** |
| **Supplier Prepayment (`SupplierPrepayment`)** | **Non-Monetary (`IAS 21.16`)** | Recorded at payment spot rate; applied at **original prepayment rate** | **None** (excluded from period-end revaluation; zero FX on application) | **`v2.19.0`** |
| **Customer / Supplier Credit Note Netting** | Monetary adjustment (`IAS 21.28`) | Invoice reduced at invoice rate; credit valued at credit note rate | **Realized FX (`FX-REALIZED`)** posted for rate delta | **`v2.19.0`** |
| **Bank Reconciliation (`OFX/QFX`)** | Monetary (`IAS 21.23(a)`) | Statement lines matched 1:1 / 1:N with settlement FX adjustment | Realized FX on bank settlement; FC bank balance revalued at period end | `v2.18.0` |
| **Fixed Assets (`Asset`)** | Non-Monetary (`IAS 21.23(b)`) | Historical spot rate locked at `purchased_on` (`base_purchase_cost`) | None (depreciation based on locked historical base cost) | `v2.16.0` |
| **Multi-Currency Payroll & Expenses** | Monetary liability (`IAS 21.23(a)`) | Accrued at run/claim spot rate; paid at settlement spot rate | Realized FX on payout; open `PAY-NET` & `EMP-PAY` revalued at period end | `v2.16.0` / `v2.17.1` |

## 3. Journal Entry Blueprints (`v2.19.0`)

### 3.1 Customer Prepayment Lifecycle (`IAS 21.16` & `IFRIC 22`)
1. **Receive Customer Prepayment (`USD 1,000 @ 3.67 = AED 3,670.00`):** `Dr Bank 3,670.00 AED` / `Cr SALES-PREPAY 3,670.00 AED`
2. **Issue Customer Invoice (`USD 1,000` covered by prepayment @ historical `3.67` = `AED 3,670.00`, even if invoice spot is `3.70`):** `Dr SALES-AR 3,670.00 AED` / `Cr SALES-REV 3,670.00 AED` (IFRIC 22 locks covered revenue at prepayment rate; zero `FX-REALIZED`).
3. **Apply Prepayment to Invoice (`USD 1,000 @ 3.67`):** `Dr SALES-PREPAY 3,670.00 AED` / `Cr SALES-AR 3,670.00 AED` (balances `SALES-AR` to `0.00 AED` with zero FX gain/loss).

### 3.2 Supplier Prepayment Lifecycle (`IAS 21.16`)
1. **Pay Supplier Prepayment (`EUR 1,000 @ 4.00 = AED 4,000.00`):** `Dr AP-PREPAY 4,000.00 AED` / `Cr Bank 4,000.00 AED`
2. **Apply Prepayment to Supplier Invoice (`EUR 1,000 @ 4.00`):** `Dr AP-CONTROL 4,000.00 AED` / `Cr AP-PREPAY 4,000.00 AED` (zero FX gain/loss).

### 3.3 Foreign-Currency Credit Note Netting (`IAS 21.28`)
- Invoice `USD 1,000 @ 3.67`; Credit Note `USD 500 @ 3.70`: `Dr Revenue 1,835.00 AED` + `Dr FX-REALIZED 15.00 AED` / `Cr AR Control 1,850.00 AED`.
