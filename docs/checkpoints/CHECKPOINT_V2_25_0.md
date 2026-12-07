# Checkpoint `v2.25.0` — IAS 19 End-of-Service Benefits (EOSB) & IFRS 9 Expected Credit Loss (ECL)

- **Date:** 2026-12-07
- **Branch:** `master`
- **Previous Tag:** `v2.24.0`
- **Release Tag:** `v2.25.0` (`b1735cb`)
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.25.0` — Priority 13)
1. **Employee End-of-Service Benefits (`IAS 19` — `modules/hr/eosb.py`, `hr` migration `0011`, `modules/hr/payroll.py`):**
   - Added `EOSBPolicy`, `EOSBAccrualRun`, and `EOSBAccrualLine` modeling UAE/GCC gratuity tiers (21 days/year for first 5 years, 30 days/year thereafter) with monthly accrual runs and offboarding settlement reconciliation.
   - Integrated **Period-Close Gate #11** (`unposted_period_eosb`) into `prepayment_audit.py`.
2. **Expected Credit Loss Matrix (`IFRS 9` — `modules/accounting/ecl.py`, `accounting` migration `0035`, `views.py`, `backbone/urls.py`):**
   - Added `ECLProvisionRule` and `ECLRun` mapping AR aging buckets (`0–30`, `31–60`, `61–90`, `90+` days) to loss allowance percentages with automated net impairment/reversal GL postings.
   - Integrated **Period-Close Gate #12** (`unposted_period_ecl`) into `prepayment_audit.py`.
3. **Verification:**
   - Added `modules/accounting/test_v225_ias19_ifrs9.py` validating EOSB accruals, ECL provisioning, and Gates #11–#12.
