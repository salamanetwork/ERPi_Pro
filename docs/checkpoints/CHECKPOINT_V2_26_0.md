# Checkpoint `v2.26.0` — IFRS 16 Leases, IAS 12 Deferred Tax & Period-Close Gates #13–#14

- **Date:** 2026-12-07
- **Branch:** `master`
- **Previous Tag:** `v2.25.0`
- **Release Tag:** `v2.26.0` (`b120491`)
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.26.0` — Priority 14)
1. **Leases & Right-of-Use Assets (`IFRS 16` — `modules/accounting/leases.py`, `accounting` migration `0036`, `views.py`, `backbone/urls.py`):**
   - Added `LeaseContract` and `LeaseScheduleLine` computing present-value discounted `LEASE-LIABILITY` and `ROU-ASSET` (including initial direct costs and prepaid lease payments).
   - Automated initial recognition entries and monthly period batch runs (`ifrs16_lease`) separating `LEASE-INTEREST`, `LEASE-LIABILITY` principal amortization, and `ROU-DEPRECIATION` / `ROU-ACCUM-DEPR`.
   - Exposed REST APIs: `GET/POST /api/accounting/leases`, `GET /api/accounting/leases/<pk>/schedule`, `POST /api/accounting/leases/period-run`.
2. **Deferred Tax Assets & Liabilities (`IAS 12` — `modules/accounting/deferred_tax.py`, `accounting` migration `0036`, `views.py`, `backbone/urls.py`):**
   - Added `DeferredTaxConfig` (default `0.0900` / 9% UAE Corporate Tax statutory rate), `DeferredTaxItem` (deductible & taxable temporary differences), and `DeferredTaxRun`.
   - Automated period-end net movement GL postings across `DEFERRED-TAX-ASSET`, `DEFERRED-TAX-LIABILITY`, and `DEFERRED-TAX-EXPENSE`.
   - Exposed REST APIs: `GET/POST /api/accounting/deferred-tax/config`, `GET/POST /api/accounting/deferred-tax/items`, `GET /api/accounting/deferred-tax/preview`, `POST /api/accounting/deferred-tax/run`.
3. **Period-Close Readiness Gates #13 & #14 (`modules/accounting/prepayment_audit.py`):**
   - Added Gate #13 (`unposted_period_leases`) and Gate #14 (`unposted_period_deferred_tax`) — expanding total period-close governance checks to **14 automated gates**.
4. **Verification Gates:**
   - `modules/accounting/test_v226_ifrs16_ias12.py` (`4/4` passing, including MFA + Idempotency REST API roundtrips).
   - Full `accounting` + `hr` regression suite: **`111 / 111` tests passing**.
