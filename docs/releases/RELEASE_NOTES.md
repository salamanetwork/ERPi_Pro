# Release Notes — ERPi_Pro `v2.45.0` (2026-12-15)

**Branch:** `master` | **Tag:** `v2.45.0` | **Status:** Production Ready (`BUILD PASSED`)

## Highlights
- **100% Unified Frontend UI Architecture (`v2.39.0` – `v2.45.0`):**
  - Completed full architectural standardization across every module, admin grid, report, and detail view in `erp-backbone/frontend/`.
  - **Unified Top-Level Navigation (`.section-tabs`):** Replaced ad-hoc/nested button bars across Accounting, Payables, Budgeting, Purchasing, Sales, Orders, Inventory, Supply, HR, Maintenance, Assets, Projects, Manufacturing, CRM, Helpdesk, Marketing, Admin/Audit/Reports, and Gateway integrations with consistent accessible `.section-tabs`.
  - **Standardized Default Page Size (`10`):** Set default pagination to `10` rows across all tables and directories (`DataTable`, `TableToolbar`, `HistoryTable`, `PlannerPage`).
  - **Instant Fuzzy Search (`fuzzyMatches`):** Enabled instant client-side token and subsequence matching across all data grids alongside server-side filtering.
- **Verified IFRS/IAS Accounting Foundation (`v2.36.0` – `v2.38.1`):**
  - 18/18 subledger-to-GL reconciliation invariants (`CLEAN`, `0.00` variance) including POS and Subscriptions (`RL73`).
  - Full `IAS 34` Interim Reporting, `IFRS 7` Financial Instruments Disclosures, `IFRS 13` Fair Value Measurements, and `IAS 1.79(a)` Share Capital (`3900`) Balance Sheet disclosures (`261 / 261` accounting tests passing).

## Verification
- **i18n Audit (`npm run check:i18n`):** `2,569` keys synchronized across `14` languages (`0` missing).
- **TypeScript (`vue-tsc --noEmit`):** Passed with zero errors.
- **Production Bundle (`vite build`):** `896` modules compiled cleanly.
- **Acceptance & Checkpoint Docs:** `erp-backbone/ACCEPTANCE_V2_45_0_AR.md` | `docs/acceptance/ACCEPTANCE_V2_45_0_AR.md` | `docs/checkpoints/CHECKPOINT_V2_45_0.md`

---

# Release Notes — `v2.34.0` (2026-12-10)

- **Branch:** `master`
- **Release Tag:** `v2.34.0`
- **Previous Release:** `v2.33.4` (`0748d5f`)
- **Milestone:** Systematic Architectural Conformance Across All 19 Financial Engines (`FinancialEngine` Base Contract, Pessimistic Locking & Unified GL Posting Pipeline)

## Highlights (English)
1. **Unified `FinancialEngine` Base Contract (`modules/accounting/engine_base.py`):**
   - Created `FinancialEngine` and `REGISTERED_FINANCIAL_ENGINES` governing all 19 IFRS/IAS calculation and posting engines under a single architectural contract (`lock_ledger`, `lock_records`, `validate_period`, `derive_period`, `guard_postable`, `resolve_account`, `post_journal`, `audit_event`).
2. **Elimination of Raw `Entry.objects.create` Bypasses (`IAS 41`, `IFRS 3`, `IAS 19`, `IAS 28`, `IAS 10`):**
   - Retrofitted `agriculture.py`, `business_combinations.py`, `employee_benefits.py`, `equity_associates.py`, and `subsequent_events.py` so every journal entry passes through `FinancialEngine.post_journal` → `posted_entry` → `write_lines`, enforcing period boundary validation (`validate_entry_period`), active/detail account checks, and `AccountPurposeMapping`.
3. **Universal Pessimistic Row-Level Locking (`select_for_update`):**
   - Standardized `select_for_update` / `FinancialEngine.lock_records` across all 18 posting financial engines (`borrowing_costs.py`, `corporate_tax.py`, `deferred_tax.py`, `hedge_accounting.py`, `ifrs15_contracts.py`, `impairment.py`, `leases.py`, plus all previously locked engines) for safe concurrent execution on PostgreSQL.
4. **Static AST & PostgreSQL Runtime Conformance Gate (`modules/accounting/test_v234_systematic_conformance.py`):**
   - Added 3 automated architectural tests (`test_01`–`test_03`) verified against live PostgreSQL (`127.0.0.1:5432`), bringing the `accounting` + `sales` regression suite to **139 / 139** passing tests, **32 / 32** module contracts, `0` orphan entries (`--strict`), and `No changes detected` on `makemigrations --check --dry-run`.

## أبرز التحديثات (العربية)
1. **طبقة الأساس الموحدة للمحركات المالية (`FinancialEngine` — `modules/accounting/engine_base.py`):** توحيد جميع المحركات المحاسبية والمالية (**١٩ محركاً** عبر معايير IFRS/IAS) تحت عقد برمجي ومعماري واحد لإدارة القفل المتشائم، وحراسة الفترات، وحل الحسابات، والترحيل الموحد، وسجل التدقيق.
2. **إلغاء الترحيل المباشر عبر `Entry.objects.create`:** تحويل محركات `agriculture.py`، و`business_combinations.py`، و`employee_benefits.py`، و`equity_associates.py`، و`subsequent_events.py` للمرور الإلزامي عبر `FinancialEngine.post_journal` -> `posted_entry` -> `write_lines`.
3. **توحيد القفل المتشائم على مستوى الصفوف (`select_for_update`):** تعميم قفل الصفوف على كافة المحركات المُرحِّلة (١٨ محرك ترحيل) لمنع التعارض التزامني على قاعدة بيانات PostgreSQL.
4. **بوابة المطابقة المنهجية الآلية (`test_v234_systematic_conformance.py`):** اجتياز **١٣٩ / ١٣٩** اختبار انحدار على PostgreSQL، و**٣٢ / ٣٢** عقد تكامل، و**٠** قيود يتيمة.
