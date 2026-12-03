# Checkpoint — `v2.20.0` (IFRIC 22 Permanent Prepayment Allocations & Orphan FX Audit Hardening)

- **Release Tag:** `v2.20.0`
- **Release Head Commit:** `509413c` (Feature Commit: `16ab3cd`)
- **Date:** 2026-12-03
- **Quality Gates:**
  - `python manage.py makemigrations --check --dry-run`: **No changes detected**
  - `python manage.py audit_modules`: **32 / 32 module contracts passed**
  - `python manage.py test accounting sales`: **42 / 42 tests passing**
  - `python manage.py test`: **94 / 94 discovered tests passing**
  - `npm run check:i18n`: **2,143 paired translations across 14 locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`, `ja`, `zh-Hans`, `zh-Hant`, `pl`, `ru`), 77 help topics & 259 field explanations**
  - `npm run build` (`vue-tsc --noEmit && vite build`): **OK (896 modules transformed)**

## Delivered Scope (`v2.20.0`)

1. **IFRIC 22 Permanent Prepayment Allocations (`accounting`, `sales`):**
   - Added persistent allocation models `SupplierPrepaymentAllocation` (`accounting/migrations/0022_supplierprepaymentallocation.py`) and `CustomerPrepaymentAllocation` (`sales/migrations/0007_customerprepaymentallocation.py`) to track historical-rate prepayment consumption per invoice permanently.
   - Enforced row-level concurrency locking (`select_for_update()`) and deterministic **FIFO** tranche prioritization in `payable_views.py` and `sales/ledger.py`, preventing double consumption when multiple invoices are posted prior to prepayment application.

2. **Orphan FX Audit Command Hardening (`audit_orphan_fx.py`):**
   - Fixed `FxRevaluationLine` lookup in `audit_orphan_fx.py` to query via `source_kind` and `source_id`.
   - Added historical `--as-of` cutoff evaluation, severity-split reporting (`high` vs. `info` offsetting document orphans where account net balance is `0.00`), and 3-decimal currency precision support (e.g., `KWD`).

3. **Regression & Multi-Period Lifecycle Test Coverage (`accounting/tests.py`, `sales/tests.py`):**
   - Added `test_v220_ap_two_invoices_one_prepayment_before_apply_both_orders` and corresponding AR tests verifying FIFO tranche isolation across both invoice application orders.
   - Added `test_v220_audit_orphan_fx_offsetting_documents_and_severity_split` covering offsetting closed-document orphans, `--as-of`, and `KWD` 3dp rounding.
   - Added `test_v220_multi_period_revaluation_and_credit_note_with_reversal` and `test_v220_multi_period_revaluation_and_credit_note_without_reversal` validating full multi-period FX lifecycles (Prepayment + Partial Invoice -> Month-End Revaluation -> Partial Credit Note -> Next-Month Settlement).

## Next Roadmap Steps
1. **Tag & Push `v2.20.0`:** Create annotated tag `v2.20.0` on `master` and push commits and tags to `origin`.
2. **Audit & Frontend Verification Gate:** Run `python manage.py audit_modules` and `cd erp-backbone/frontend && npm run build` to verify module contracts and 14-locale parity before starting `v2.21.0`.
3. **Next Functional Milestone (`v2.21.0`):** Review deferred items in `PRODUCT_ROADMAP.md` and `erpi_pro_master_handoff_roadmap.md` (e.g., E-invoicing country compliance adapters, Work Center scheduling/costing, or Payroll country-specific rules) and lock acceptance criteria before implementation.
