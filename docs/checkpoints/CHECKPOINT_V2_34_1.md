# Checkpoint `v2.34.1` — 2026-12-10

- **Scope:** Conformance Verification Hardening, Canonical L1–L3 Lock Ordering (`AB-BA` Deadlock Prevention), 21-Engine Registry Parity & Multi-Threaded PostgreSQL Concurrency Stress Gate
- **Base Release:** `v2.34.0` (`12bbca4`) on `master` (hotfix branch `hotfix/v2.34.1-conformance-verification`)
- **Database Engine Verified:** PostgreSQL (`127.0.0.1:5432` — `erp_backbone`)
- **Database Migration Status:** `makemigrations --check --dry-run` → `No changes detected` (schema `accounting.0047` intact)
- **Key Architectural & Conformance Enhancements:**
  1. **Canonical L1 → L2 → L3 Lock Hierarchy & L3 Sub-Ordering (`modules/accounting/engine_base.py`):** Documented and enforced a deterministic lock acquisition contract across all 21 registered financial engines:
     - **L1:** `Ledger` row lock (`FinancialEngine.lock_ledger` / `ledger_lock`) acquired first before any domain row locks.
     - **L2:** Domain entity / run / contract row locks (`FinancialEngine.lock_records` / `.select_for_update()`) acquired only after L1.
     - **L3:** Core GL posting locks (`Account` ordered by `id` → `Entry` / `EntryLine`) executed exclusively inside `posted_entry` / `FinancialEngine.post_journal`.
  2. **Elimination of `AB-BA` Lock Inversion in `provisions.py` (`record_provision_movement`):** Reordered `ledger_lock(apps, provision.ledger_id)` ahead of `ProvisionCase.objects.select_for_update()` so concurrent provision movements never invert `L2 -> L1` against `L1 -> L2` engines on PostgreSQL.
  3. **21-Engine Registry Parity & AST Lock-Order Gate (`modules/accounting/test_v234_systematic_conformance.py`):** Expanded `REGISTERED_FINANCIAL_ENGINES` parity validation to cover all 21 financial engines (`depreciation`, `amortization`, `revaluation`, `ecl`, `leases`, `deferred_tax`, `corporate_tax`, `provisions`, `ifrs15_contracts`, `impairment`, `borrowing_costs`, `grants`, `investment_property`, `held_for_sale`, `hedge_accounting`, `share_based_payment`, `earnings_per_share`, `equity_associates`, `business_combinations`, `employee_benefits`, `subsequent_events`, `agriculture`), enforcing via Python AST inspection that every posting engine acquires `L1` (`ledger_lock` / `lock_ledger` / `post_journal`) prior to `L2` (`select_for_update` / `lock_records`).
  4. **Expanded Runtime Conformance & Multi-Threaded PostgreSQL Concurrency Tests (`test_01`–`test_11`):**
     - Verified `AccountPurposeMapping` 3-way resolution fallback (`mapped -> default -> 409`).
     - Added full runtime conformance suites for all 5 retrofitted engines (`IAS 10`, `IAS 41`, `IFRS 3`, `IAS 19`, `IAS 28`), verifying period-lock rejections, inactive account rejections, `audit_reason` enforcement, and `posted_entry` GL creation.
     - Added backward-compatibility smoke tests across legacy engines (`v2.21`–`v2.32`).
     - Added a 3-thread concurrent PostgreSQL transaction stress test (`IFRS 3` + `IAS 28` + `IFRS 16` executing concurrently on the same `Ledger` and `AccountingPeriod`) verifying zero deadlocks and zero orphan `POSTED` entries.
- **Verification Gates (`2026-12-10` on PostgreSQL `127.0.0.1:5432`):**
  - `python3 manage.py check` → `System check identified no issues (0 silenced).`
  - `python3 manage.py makemigrations --check --dry-run` → `No changes detected`
  - `python3 manage.py audit_modules` → `32 contracts passed.`
  - `python3 manage.py audit_orphan_entries --strict` → `OK: 0 orphan POSTED financial records found.` (exit code `0`)
  - `python3 manage.py test accounting.test_v234_systematic_conformance -v 2` → **11 / 11** passing (`8.027s`)
  - `python3 manage.py test accounting sales -v 1` → **147 / 147** passing (`291.100s`)
