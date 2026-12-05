# ERPi Pro — Engineering Checkpoint (`v2.16.0` GA / `v2.16.1`)

**Date:** December 1, 2026  
**Baseline Tags:** `v2.15.0` (`19c4e1b`), `v2.16.0` (`a3a853b`), `v2.16.1` (Partial FX QA + Documentation)  
**Test Suite Status:** **429 / 429 Passing** (`backbone` + `modules`) | **29 / 29 Module Contracts Passing**  
**Frontend i18n & Build:** `2,015` paired keys across 9 locales (`npm run check:i18n` & `npm run build` verified)

---

## 1. Release Continuity (`v2.14.0` -> `v2.16.1`)

* **`v2.15.0` (`19c4e1b`):** Delivered FX Exposure Workbench, cross-module FX audit, optional manual FX rate override in bank reconciliation, and `echarts`/`zrender` vendor bundle code-splitting.
* **`v2.16.0` (`a3a853b`):** Completed cross-module multi-currency support across:
  * **Supply (`supply`):** Dynamic `ledger.currency` resolution in `modules/supply/accounting.py`.
  * **Fixed Assets (`assets` — IAS 21):** Historical spot FX rate locking (`exchange_rate`, `base_purchase_cost` in `assets.0004_asset_fx_historical_cost`) and 9-locale UI in `AssetDetailPage.vue` (`test_87`).
  * **HR & Payroll (`hr`/`payroll`):** Foreign-currency `Compensation.currency` (`hr.0009_multicurrency_payroll`), `PayrollRun.fx_rates` snapshotting, functional currency GL posting, and `FX-REALIZED` variance posting on settlement (`test_86`).
* **`v2.16.1`:** Added partial-payment realized FX acceptance coverage (`test_88_multicurrency_payroll_partial_payment_realized_fx`) and finalized release checkpoint documentation.

---

## 2. Approved Next-Stage Roadmap (Risk-Isolated)

| Version | Scope | Key Guardrails |
| :--- | :--- | :--- |
| **`v2.17.0`** | Period-End Unrealized FX Revaluation (`IAS 21.23(a)`) for **AR + AP + Cash/Bank** + Minimal Exposure/Revaluation UI | Reuse `FX-UNREALIZED` (`accounting.0016`) and `ExchangeRate.RateType.CLOSING`; support `auto_reverse_next_period`. |
| **`v2.17.1`** | Extend Unrealized FX Revaluation to **Payroll & Expenses** | Isolate complex payroll/claim liability structures from core AR/AP/Bank run. |
| **`v2.18.0`** | Fixed Asset GL Acquisition Integration (`assets` <-> `purchasing`/`accounting`) | Enforce single-entry PO -> GRN -> Asset capitalization link to prevent double-entry misstatement. |
