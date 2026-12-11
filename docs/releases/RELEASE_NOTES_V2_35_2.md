# Release Notes — ERPi_Pro `v2.35.2`

## v2.35.2 — Official Period Closes (2026-09, 2026-10, 2026-11), Gate 32 Parity & 193/193 Test Verification (2026-12-11)

### Key Accomplishments & Governance Milestones
- **Sequential Period Closes Executed (`Ledger ID: 1`):**
  - **`2026-09` (`Period ID: 6`):** Closed at `2026-12-11T17:07:35.108880+00:00` (`PeriodCloseAuditLog ID: 1`, `warnings_count: 3`, `ack: True`) after legacy bank opening tranche alignment (`V2351-OPEN`).
  - **`2026-10` (`Period ID: 1`):** Closed at `2026-12-11T17:16:29.536794+00:00` (`PeriodCloseAuditLog ID: 2`, `warnings_count: 1`, `ack: True`) with posted **IAS 19 EOSB** runs (`IDs: 2..5`, `330,528.98`) and **UAE Corporate Tax** return (`ID: 1`).
  - **`2026-11` (`Period ID: 2`):** Closed at `2026-12-11T17:28:11.577586+00:00` (`PeriodCloseAuditLog ID: 3`, `warnings_count: 1`, `ack: True`) with posted **IAS 19 EOSB** runs (`IDs: 6..9`, cumulative `340,241.73`), **UAE Corporate Tax** return (`ID: 2`), and **IAS 2 Inventory NRV** valuation run (`ID: 1`, net inventory `805,321.25`).
- **Active Open Period (`2026-12` / `Period ID: 8`):** Verified `can_close: True`, `blockers_count: 0`, and live **Gate 32** parity `CLEAN 8/8` (`bank_cash: 2,876,815.00`, `inventory: 838,373.75`, `eosb: 340,241.73`, `variance: 0.00`).
- **Gate 32 Subledger Reconciliation (`audit_subledger_reconciliation`):** Verified `CLEAN 8/8` (`Variance: 0.00`) across all cut-off dates (`2026-09-30`, `2026-10-31`, `2026-11-30`, and current open state).
- **Automated Regression & Conformance Suite:** **193 / 193 tests PASS (`OK`)** — `151` Accounting & Gate 32 unit tests (`283.42s`) + `42` Inventory NRV & HR EOSB tests (`95.17s`).

---

## ملحق الاعتماد والإقفال الرسمي للإصدار v2.35.2 (2026-12-11)

- **حالة الفرع والوسم البرمجي:** `master` | الوسم `v2.35.2` | حالة المستودع: نظيف ومُعتمد بالكامل.
- **الفترات المالية المُقفلة رسمياً في `Ledger ID: 1`:**
  1. **سبتمبر ٢٠٢٦ (`2026-09` — `Period ID: 6`):** أُقفلت بتاريخ `2026-12-11T17:07:35.108880+00:00` (`PeriodCloseAuditLog ID: 1`) بعد تسوية شرائح البنوك الافتتاحية (`1,771,920.00`).
  2. **أكتوبر ٢٠٢٦ (`2026-10` — `Period ID: 1`):** أُقفلت بتاريخ `2026-12-11T17:16:29.536794+00:00` (`PeriodCloseAuditLog ID: 2`) بعد ترحيل مخصص نهاية الخدمة `IAS 19 EOSB` (`330,528.98`) وضريبة الشركات الإماراتية (`Return ID: 1`).
  3. **نوفمبر ٢٠٢٦ (`2026-11` — `Period ID: 2`):** أُقفلت بتاريخ `2026-12-11T17:28:11.577586+00:00` (`PeriodCloseAuditLog ID: 3`) بعد ترحيل `IAS 19 EOSB` (`340,241.73`) وضريبة الشركات (`Return ID: 2`) وتقييم المخزون `IAS 2 NRV` (`Run ID: 1` بقيمة صافية `805,321.25`).
- **الفترة الجارية المفتوحة (`2026-12` — `Period ID: 8`):** مفتوحة وسليمة تماماً (`can_close: True` | `blockers_count: 0`) وبأرصدة مطابقة ١٠٠٪.
- **مطابقة بوابة ٣٢ (`audit_subledger_reconciliation`):** `CLEAN 8/8` (`Variance: 0.00`) عبر جميع تواريخ القطع الزمنية (`2026-09-30`، `2026-10-31`، `2026-11-30`، والوضع الحي).
- **نتائج حزمة الاختبارات الشاملة:** اجتياز **١٩٣ / ١٩٣ اختباراً (`OK`)** (`151` اختباراً في `accounting` + `42` اختباراً في `inventory` و `hr`).
