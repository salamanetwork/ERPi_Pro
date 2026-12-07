# Release Notes — `v2.25.0` (2026-12-07)

- **Branch:** `master`
- **Release Tag:** `v2.25.0` (`b1735cb`)
- **Milestone:** Priority 13 — Employee End-of-Service Benefits (`IAS 19`), Expected Credit Loss (`IFRS 9`), and Period-Close Gates #11 & #12

## Highlights (English)
1. **Employee End-of-Service Benefits (`IAS 19` — `modules/hr/eosb.py`, `hr` migration `0011`, `payroll.py`):**
   - Added `EOSBPolicy`, `EOSBAccrualRun`, and `EOSBAccrualLine` supporting UAE Labor Law gratuity tiers (21 days/year for the first 5 years, 30 days/year thereafter) and custom GCC policies, monthly accrual GL postings, and offboarding settlement reconciliation.
   - Added **Period-Close Gate #11** (`unposted_period_eosb`) in `prepayment_audit.py`.
2. **Expected Credit Loss (`IFRS 9` — `modules/accounting/ecl.py`, `accounting` migration `0035`, `views.py`):**
   - Added `ECLProvisionRule` and `ECLRun` implementing AR aging-bucket ECL provisioning (`0–30`, `31–60`, `61–90`, `90+` days) with automated net impairment/reversal journal postings.
   - Added **Period-Close Gate #12** (`unposted_period_ecl`) in `prepayment_audit.py`.

## أبرز التحديثات (العربية)
1. **مخصص مكافأة نهاية الخدمة وفق معيار `IAS 19` (`hr` 0011):** احتساب آلي لمخصص نهاية الخدمة وفق قانون العمل الإماراتي (21 يوماً لأول 5 سنوات و30 يوماً لما بعدها) مع الترحيل الشهري، تسوية إنهاء الخدمة، وبوابة الإغلاق **#11** (`unposted_period_eosb`).
2. **مخصص خسائر الائتمان المتوقعة وفق معيار `IFRS 9` (`accounting` 0035):** مصفوفة أعمار الذمم المدينة (`0–30`, `31–60`, `61–90`, `90+` يوماً) مع الترحيل الآلي للزيادة أو العكس وبوابة الإغلاق **#12** (`unposted_period_ecl`).
