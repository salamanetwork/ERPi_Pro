# ERPi Pro — Hardening Sprint #3 Checkpoint (Post-v2.11.0)

- **Date:** 2026-11-28
- **Branch / Base Tag:** `master` (on top of `v2.11.0`, commit `d05f5da`, and Sprint #2 `dc8c0df`)
- **Module Contracts:** `29 contracts passed` (`python manage.py audit_modules`)
- **Test Verification:** `62 passed` across Sprint #3 target modules (`15` in `purchasing`, `29` in `hr`, `18` in `projects` & `workorders`, including `12` new Sprint #3 regression tests) — bringing cumulative verified backend suite coverage to **242 passing tests** (`94` core + `86` Sprint #2 + `62` Sprint #3).

## 1. Concurrency & Invariant Hardening Patches

1. **Purchasing (`modules/purchasing/orders.py`, `modules/purchasing/views.py`):**
   - Enforced `select_for_update()` locking on `Supplier` and `Site` (via `require_active_site(..., lock=True)`) during PO creation, editing, issuing, and cancellation to block transactions against soft-deleted suppliers or inactive sites.
   - Added row-level locking on pending `ApprovalRun` records during requisition/PO review decisions.
2. **HR & Payroll (`modules/hr/payroll.py`):**
   - Acquired `select_for_update()` locks on `Employee` and `PayrollRun` rows during `submit`, `approve`, and `post` transitions.
   - Blocked payroll submission and approval when open/active `AttendanceSession` records exist for employees in the run (`payroll_open_attendance_session`).
   - Hardened duplicate reference and overlapping period guards before ledger posting.
3. **Projects (`modules/projects/views.py`):**
   - Locked `ProjectMembership` rows via `select_for_update()` before evaluating active manager count during membership updates (`mutate`), closing a race window that could demote or deactivate the sole active project manager (`project_needs_manager`).
4. **Work Orders & Maintenance (`modules/workorders/views.py`, `modules/workorders/approvals.py`, `modules/workorders/maintenance.py`):**
   - Enforced `require_active_site(row.site_id, lock=True)` inside `workorders` `review()` and `maintenance` `execution()` state transitions so orders cannot be approved or executed on deactivated sites (`site_inactive`).
   - Locked pending `ApprovalRun` rows via `select_for_update()` inside `apply_decision()` to serialize concurrent reviewer actions.

## 2. Regression Test Coverage (+12 Tests)

- `modules/purchasing/test_orders.py` (+3): Soft-deleted supplier rejection on PO creation, inactive site rejection on PO issue, concurrent approval/review serialization.
- `modules/hr/tests.py` (+6): Payroll submit/approve blocked by open attendance sessions, duplicate payroll period/reference rejection, concurrent payroll transition lock integrity.
- `modules/projects/tests.py` (+1): Demoting the last active project manager rejected (`409 project_needs_manager`).
- `modules/workorders/tests.py` (+1): Work order review decision rejected on inactive site (`409 site_inactive`).
- `modules/workorders/test_maintenance.py` (+1): Maintenance execution transition rejected on inactive site (`409 site_inactive`).
