# Release Notes — `v2.22.0` (2026-12-06)

## `v2.24.0` — 2026-12-06
- **Priority 12 — Cash Flow Statement (`IAS 7`), VAT Return & Tax Audit Pack (Period-Close Gate #10), and Multi-Entity Consolidation (`IFRS 10`):**
  - Added indirect-method `IAS 7` Cash Flow Statement (`GET /api/accounting/reports/cash-flow`) with non-cash adjustments, working-capital deltas, investing/financing breakdown, opening/closing cash reconciliation, prior-period comparison, and `UTF-8-SIG` CSV export.
  - Added `TaxReturnFiling` (`accounting` migration `0033`), 5-box UAE/GCC VAT Return report (`GET /api/accounting/reports/vat-return`), filing workflow (`GET/POST /api/accounting/vat-filings`, `POST .../submit`), and **Period-Close Gate #10** (`unfiled_period_vat_return`).
  - Added `IntercompanyEliminationRule` (`accounting` migration `0033`), rule management APIs (`GET/POST /api/accounting/intercompany-rules`, `DELETE .../<pk>`), and 3-column `IFRS 10` Consolidated Statements (`GET /api/accounting/reports/consolidation`) across Income Statement and Balance Sheet with reciprocal balance checks and CSV export.
  - Updated `AccountingPage.vue`, synchronized `2,409` paired translation keys across all `14` locales, refreshed bilingual screenshots, and passed **74/74** accounting tests (**89/89** cross-module + contract tests, `32/32` contracts).

- **Branch:** `master`
- **Release Tag:** `v2.22.0` (`dfcac28`, implementation `90c6d6d`)
- **Milestone:** Priority 10 — Fixed-Asset Disposal & Derecognition (`IAS 16.67–72`) and Fixed-Asset Register & Roll-Forward Schedule (`IAS 16.73(e)`)
- **Details:** See `RELEASE_NOTES_V2_22_0.md` and `CHECKPOINT_V2_22_0.md`.

## Highlights
1. **Fixed-Asset Disposal & Derecognition (`assets.0007`, `POST /api/assets/<pk>/dispose`):** Composite `asset_disposal` journal entries clearing `ACCUM-DEPR` and `FIXED-ASSETS`, recording proceeds and `ASSET-DISPOSAL-GAIN` / `ASSET-DISPOSAL-LOSS`, retiring `AssetProfile`, and enforcing unposted-depreciation guardrails (`409 finance_asset_unposted_depreciation_before_disposal`).
2. **Fixed-Asset Register & Roll-Forward Schedule (`GET /api/accounting/reports/asset-register`):** Full `IAS 16.73(e)` roll-forward table (Opening Cost, Additions, Disposals, Closing Cost, Accum. Depr. Roll-Forward, Closing NBV) with automated GL reconciliation and `UTF-8-SIG` CSV export.
3. **Frontend, 14-Locale i18n & Quality Gate:** Updated `AssetDetailPage.vue` and `AccountingPage.vue` across 14 locales (`2,312` paired keys), `86/86` tests passing, and `32/32` module contracts verified.

---

# Release Notes — `v2.21.1` (2026-12-06)

- **Branch:** `master`
- **Release Tag:** `v2.21.1` (`d6dc782`)
- **Milestone:** Automated Depreciation Engine Hardening & IAS 16 Period-Close Gate (`A+B+C+D+E+F`)
- **Details:** See `RELEASE_NOTES_V2_21_1.md` and `CHECKPOINT_V2_21_1.md`.

## Highlights
1. **Supplementary Delta Runs & Period Completeness (`accounting.0031`):** Replaced strict single-run uniqueness on `DepreciationRun` with `run_sequence` to support supplementary batches for late-added assets and downgrade `unposted_period_depreciation` back to `WARN` until posted.
2. **Strict Account Kind Validation:** Enforced `Account.kind` checks (`expense` / `asset`), rejecting mismatches with HTTP `409` (`finance_depreciation_account_kind_mismatch`).
3. **Final-Month Rounding Absorption:** Absorbed remaining depreciable carrying value in the final month so NBV lands squarely on `salvage_value`.
4. **IAS 16.55 & IAS 16.61 Compliance (`assets.0006`):** Added `available_for_use_date` commencement baseline and prospective estimate recalculation preserving historical journal entries.
5. **Frontend, 14-Locale i18n & Quality Gate:** Updated `AssetDetailPage.vue` and `AccountingPage.vue` across 14 locales (`2,278` paired keys), `84/84` tests passing, and `32/32` module contracts verified.

---

# Release Notes — `v2.20.22` (2026-12-06)

## `v2.21.0` (2026-12-06)
- **Milestone:** Priority 9 — Automated Fixed-Asset Straight-Line Depreciation Engine & Period-Close Readiness Gate.
- **Asset Depreciation Setup (`assets` `0005`):** Extended `Asset` with `depreciation_method`, `useful_life_months`, `salvage_value`, `depreciation_start_date`, `accumulated_depreciation`, and `last_depreciated_on`.
- **Batch Period Depreciation Engine (`accounting` `0030`):** Added `DepreciationRun` / `DepreciationRunLine`, `depreciation-preview`, idempotent `depreciation-run` (`DEPR-EXP` / `ACCUM-DEPR` grouped by site), `depreciation-runs`, and `unposted_period_depreciation` readiness check.
- **UI, i18n & Tests:** Added `AssetDetailPage.vue` & `AccountingPage.vue` controls across 14 locales, with **66/66** accounting/assets/contract tests and **32/32** module contracts passing (`RELEASE_NOTES_V2_21_0.md`).

- **Branch:** `master`
- **Release Tag:** `v2.20.22`
- **Milestone:** Priority 8 — Period Close Governance Policies, Reopen Segregation of Duties (SoD) & Outbox Escalation Alerts

## Highlights
1. **Ledger-Scoped Period Close Governance Policies (`modules/accounting/models.py`, `0029_period_governance_policies`):**
   - Added configurable governance controls on `Ledger`: `require_override_reason`, `min_governance_reason_length`, `enforce_reopen_sod`, and `emit_governance_outbox_alerts`.
2. **Governance Policy API, SoD & Outbox Escalation (`modules/accounting/views.py`, `backbone/urls.py`):**
   - Added `GET/POST /api/accounting/periods/governance-policy` (`period_governance_policy`).
   - Enforced minimum reason length (`400 finance_override_reason_required`) when closing periods with acknowledged warnings or reopening closed periods.
   - Enforced Segregation of Duties (`403 finance_reopen_sod_violation`) when `enforce_reopen_sod=True` so the closer cannot reopen the same period.
   - Emitted `OutboxEvent` records (`period.warning_override` and `period.reopened`) for governance exception escalation.
3. **Frontend Governance Policy Controls & 14-Locale Parity (`AccountingPage.vue`, `errors.json`, `locales/*.json`):**
   - Added the **Period close governance policies** configuration card and client-side reason validation in `AccountingPage.vue`.
   - Synchronized `errors.json` and all 14 locales (`2,250` paired keys).

## Verification Summary
- `manage.py check`: `0 issues (0 silenced)`
- Accounting Test Suite (`manage.py test accounting`): **62/62 tests passed (`OK`)**
- Frontend Build (`npm run check:i18n && vue-tsc --noEmit && vite build`): **2,250 paired keys across 14 locales**, **896 modules transformed**

---

# ERPi Pro — Release Notes

## `v2.20.6` (2026-12-04) — Site-Scoped & Batched Prepayment Audit Tooling
- **Site Filtering (`--site`):** Added support for filtering prepayment audits and repairs by numeric site ID or exact site name (`prepayment_audit.py`, `audit_prepayment_allocations.py`), raising `CommandError` on unknown sites.
- **Domain Isolation (`--domain`):** Added `all` / `ap` / `ar` domain selector to isolate Accounts Payable and Accounts Receivable audit runs.
- **Batched Locking (`--batch-size`):** Processed parent prepayments in deterministic chunks (default `200`) with short-lived `select_for_update()` transactions to avoid lock contention.
- **Tests (`PrepaymentAuditBatchAndSiteTests`):** Verified site-level isolation, `batch_size=1` chunking, and invalid site validation (**57/57** `accounting` + `sales` tests passing; **32/32** module contracts passing).
- **Details:** See `RELEASE_V2_20_6.md` and `CHECKPOINT_V2_20_6.md`.

---

## `v2.20.5` (2026-12-04) — Prepayment Refund Carrying Amount & Unified Available Balance
- **Carrying Amount Persistence (`accounting.0025`):** Added `carrying_amount` to `SupplierPrepaymentRefund` (`0025_supplierprepaymentrefund_carrying_amount.py`) to preserve exact historical functional carrying value on AP prepayment refunds.
- **Unified Balance Calculation (`payable_views.py`):** Unified available prepayment balance calculations across AP views and refund endpoints.
- **Acceptance Tests (`PrepaymentV2205AcceptanceTests`):** Verified multi-invoice partial applications, refund carrying amount FX gain/loss, and remaining balance accuracy.

---

## `v2.20.4` (2026-12-04) — Audit Concurrency Locks, Dynamic Ledger Currency & Parity Verification
- **TOCTOU Lock Hardening (`prepayment_audit.py`):** Locked parent prepayment rows (`select_for_update()`) prior to reading active applications/refunds and recalculating allocation balances.
- **Dynamic Ledger Currency (`payable_views.py`):** Resolved ledger currency dynamically via `entry.ledger.currency` instead of hardcoded `"AED"`.
- **Migration Visibility (`accounting.0024`, `sales.0009`):** Emitted structured JSON warnings when historical allocations require `manual_review`.
- **Full Stack Parity (`CHECKPOINT_V2_20_4.md`):** Verified 2,146 paired keys across 14 locales, clean `vue-tsc` + `vite build`, and 429 resolved Django URLs.

---

## `v2.20.3` (2026-12-04) — Historical Prepayment Migration Repair & Concurrency Race Tests
- Added data migrations (`accounting.0024`, `sales.0009`) to repair historical prepayment consumption discrepancies with `manual_review` protection, unified rounding parity, and PostgreSQL multi-thread concurrency tests.

---

## `v2.20.2` (2026-12-04) — Partial Prepayment Reservation Hardening & IFRIC 22 Refund Protection
- Hardened partial prepayment reservations, eliminated N+1 balance subqueries, and enforced IFRIC 22 refund guards.

---

## `v2.20.0` (2026-12-03) — IFRIC 22 Prepayment Allocations & FX Audit Hardening
- Introduced `SupplierPrepaymentAllocation` and `CustomerPrepaymentAllocation` with FIFO tranche consumption, `audit_orphan_fx` cutoff hardening, and 14-locale frontend build.

## `v2.23.0` (2026-12-06)
- **Priority 11 — Amortization Schedules (IAS 38 / IFRS 15) & Comparative Financial Statements with Budget Variance (IAS 1):**
  - Implemented `AmortizationSchedule` & `AmortizationRun` (`accounting` migration `0032`) supporting `prepaid_expense` and `deferred_revenue` with `straight_line` and `actual_days` allocation, final-period rounding absorption, idempotent monthly batch posting, and 9th period-close gate `unposted_period_amortization`.
  - Implemented Comparative Income Statement and Comparative Balance Sheet (`comparative_statements.py`) with period variance, budget variance (`budget_version_id`), `site_id` filtering, and `UTF-8-SIG` CSV export.
  - Updated `AccountingPage.vue` across all `14` locales (`2,370` paired keys); verified `71/71` accounting tests passing.
  - Full details: `docs/releases/RELEASE_NOTES_V2_23_0.md`

