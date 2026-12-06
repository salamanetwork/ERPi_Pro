# Release Notes — `v2.20.19` (2026-12-06)

- **Tag:** `v2.20.19`
- **Merge Commit:** `a97e2e3` (handoff sync: `ebaa220`)
- **Branch:** `master`

## Highlights
1. **IFRIC 22 Multi-Rate Customer Prepayment FX Isolation (`modules/sales/ledger.py`):**
   - Covered revenue slices are now measured at their historical prepayment exchange rates rather than generating erroneous `FX-REALIZED` entries upon invoice posting.
   - Realized FX differences are isolated strictly to the uncovered invoice balance, preserving full zero-FX settlement on `prepay_apply`.
2. **Period Close Governance Scope & Filter Parity (`modules/accounting/views.py`):**
   - Unified KPI computation (`warning_override_closes`, `override_rate_pct`, `top_actors`) and filtered table rows/count in `GET /api/accounting/periods/governance-summary` via a shared `_is_override(item)` predicate.
3. **FX & IAS 21 Guide Alignment (`docs/guides/FX_IAS21_COMPLETE_GUIDE.md`):**
   - Updated Section 3.1 to match `SALES-PREPAY` and `IFRIC 22` balanced accounting (`3,670.00 AED`), enforced by an automated acceptance test in `modules/accounting/tests.py`.

## Verification Summary
- `manage.py check`: `0 issues (0 silenced)`
- `manage.py test --noinput` (full auto-discovery): **94/94 tests passed (`OK`)**
