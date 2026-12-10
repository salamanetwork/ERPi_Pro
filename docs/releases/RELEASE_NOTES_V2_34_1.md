# ERPi Pro (`erp-backbone`) — Release `v2.34.1` (2026-12-10)

## Conformance Verification Hardening, Canonical L1–L3 Lock Hierarchy & PostgreSQL Concurrency Stress Gate

### Highlights
- **Canonical `L1 → L2 → L3` Lock Hierarchy & `AB-BA` Deadlock Fix (`engine_base.py`, `provisions.py`):**
  - Formalized deterministic lock ordering across all financial engines: **L1** (`Ledger` via `lock_ledger` / `ledger_lock`) → **L2** (domain records via `lock_records` / `select_for_update`) → **L3** (`Account` ordered by `id` + `Entry`/`EntryLine` inside `posted_entry`).
  - Fixed an `L2 -> L1` lock-order inversion in `provisions.record_provision_movement` by acquiring `ledger_lock` prior to `ProvisionCase.objects.select_for_update()`.
- **Static AST Lock-Order Gate & 21-Engine Registry Parity (`test_v234_systematic_conformance.py`):**
  - Enforced AST verification across all registered financial engines ensuring zero raw `Entry.objects.create` calls and strict `L1 -> L2` lock ordering.
- **Per-Engine Runtime Conformance & Multi-Threaded PostgreSQL Stress Suite (`test_01`–`test_11`):**
  - Added full runtime conformance coverage for `IAS 10`, `IAS 41`, `IFRS 3`, `IAS 19`, and `IAS 28`, 3-way `AccountPurposeMapping` resolution tests, legacy backward-compatibility smoke tests (`v2.21`–`v2.32`), and a 3-thread concurrent PostgreSQL execution test (`IFRS 3` + `IAS 28` + `IFRS 16`) confirming zero deadlocks and zero orphan entries.

### Verification Summary (PostgreSQL `127.0.0.1:5432`)
- `python3 manage.py check` → `0 issues`
- `python3 manage.py makemigrations --check --dry-run` → `No changes detected`
- `python3 manage.py audit_modules` → `32 contracts passed.`
- `python3 manage.py audit_orphan_entries --strict` → `OK: 0 orphan POSTED financial records found.`
- `python3 manage.py test accounting.test_v234_systematic_conformance -v 2` → **11 / 11 passing**
- `python3 manage.py test accounting sales -v 1` → **147 / 147 passing**
