# ERPi_Pro — Single Source of Truth (`AI_HANDOFF.md`)

> **AI Agent Rule:** This is the ONLY canonical handoff file in the repository. Do not look for duplicates in `docs/` or `erp-backbone/`.

## 1. Current Verified Release (`v2.26.0` — 2026-12-07)
- **Branch:** `master` (tagged `v2.26.0`, commit `b120491`, implementation committed & pushed to `origin/master`)
- **Official Release Tag:** `v2.26.0` (`https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.26.0`)
- **Previous Release Tag:** `v2.25.0` (`b1735cb` — IAS 19 EOSB & IFRS 9 ECL)
- **Latest Checkpoint:** `docs/checkpoints/CHECKPOINT_V2_26_0.md`
- **Acceptance Report (AR):** `docs/acceptance/ACCEPTANCE_V2_26_0_AR.md`
- **Release Notes:** `docs/releases/RELEASE_NOTES_V2_26_0.md`

## 2. Canonical Monorepo Structure
- **Backend (Django + DRF):** `erp-backbone/` (Python 3.11 venv: `.venv/bin/python`)
- **Frontend (Vue 3 + TypeScript + Vite):** `erp-backbone/frontend/`
- **Canonical Handoff & Checkpoint Files:**
  - `AI_HANDOFF.md` (Root — Architecture, verified baseline, release timeline)
  - `SESSION_HANDOFF.md` (Root — Active session state & next priority)
  - `docs/checkpoints/CHECKPOINT_V2_26_0.md` (Latest verified checkpoint; `CHECKPOINT_V2_25_0.md` for Priority 13)
  - `docs/acceptance/ACCEPTANCE_V2_26_0_AR.md` (Latest Arabic acceptance report; `ACCEPTANCE_V2_25_0_AR.md` for Priority 13)
  - `docs/releases/RELEASE_NOTES_V2_26_0.md` (Latest release notes; `RELEASE_NOTES_V2_25_0.md` for Priority 13)
  - `docs/guides/erpi_pro_master_handoff_roadmap.md` (Master feature roadmap)

## 3. Verified Quality Gates (`v2.26.0`)
- **Accounting & HR Regression Suite:** `111 / 111` tests passing (`python3 manage.py test accounting hr --verbosity=1`)
  - Includes `accounting.test_v226_ifrs16_ias12` (IFRS 16 Leases, IAS 12 Deferred Tax, Close Gates #13–#14, and authenticated REST API roundtrip)
  - Includes `accounting.test_v225_ias19_ifrs9` (IAS 19 EOSB, IFRS 9 ECL, Close Gates #11–#12)
  - Includes `accounting.tests` & `hr.tests` full regression suites
- **Period-Close Governance Readiness Gates:** **14 automated gates** active in `modules/accounting/prepayment_audit.py`:
  1. Unbalanced/unposted draft entries
  2. Sequential prior-period lock enforcement
  3. Open bank reconciliation statements
  4. Unreconciled GRNI / clearing variances
  5. Orphan FX carrying-amount residuals (`audit_orphan_fx`)
  6. Period-end unrealized FX revaluation verification (`IAS 21`)
  7. Subledger-to-GL control account reconciliation (AR / AP / Inventory)
  8. `unposted_period_depreciation` (`IAS 16`)
  9. `unposted_period_amortization` (`IAS 38` / `IFRS 15`)
  10. `unfiled_period_vat_return` (`UAE / GCC VAT`)
  11. `unposted_period_eosb` (`IAS 19` End-of-Service Benefits)
  12. `unposted_period_ecl` (`IFRS 9` Expected Credit Loss)
  13. `unposted_period_leases` (`IFRS 16` Right-of-Use Depreciation & Lease Interest)
  14. `unposted_period_deferred_tax` (`IAS 12` Deferred Tax Assets & Liabilities)

## 4. Delivered Milestones (`v2.24.0` → `v2.26.0`)
- **`v2.24.0` (Priority 12 — `9e2a652`):** `IAS 7` Indirect Cash Flow Statement, 5-box UAE/GCC VAT Return & Gate #10 (`unfiled_period_vat_return`), and `IFRS 10` Multi-Entity Consolidation & Intercompany Eliminations (`accounting` migration `0033`).
- **`v2.25.0` (Priority 13 — `b1735cb`):**
  - **IAS 19 End-of-Service Benefits (`modules/hr/eosb.py`, `hr` migration `0011`):** `EOSBPolicy`, `EOSBAccrualRun`, `EOSBAccrualLine` (21 days/yr first 5 years, 30 days/yr thereafter), monthly accrual posting, offboarding settlement reconciliation, and Gate #11 (`unposted_period_eosb`).
  - **IFRS 9 Expected Credit Loss (`modules/accounting/ecl.py`, `accounting` migration `0035`):** `ECLProvisionRule`, `ECLRun` AR aging matrix (`0–30`, `31–60`, `61–90`, `90+` days), automated allowance/reversal postings, and Gate #12 (`unposted_period_ecl`).
- **`v2.26.0` (Priority 14 — `b120491`):**
  - **IFRS 16 Leases (`modules/accounting/leases.py`, `accounting` migration `0036`):** `LeaseContract`, `LeaseScheduleLine`, present-value discounting for `ROU-ASSET` & `LEASE-LIABILITY`, effective-interest & straight-line ROU depreciation schedules, batch period posting (`ifrs16_lease`), and Gate #13 (`unposted_period_leases`).
  - **IAS 12 Deferred Tax (`modules/accounting/deferred_tax.py`, `accounting` migration `0036`):** `DeferredTaxConfig` (default 9% UAE Corporate Tax rate), `DeferredTaxItem` (deductible & taxable temporary differences), `DeferredTaxRun` posting to `DEFERRED-TAX-ASSET`, `DEFERRED-TAX-LIABILITY`, and `DEFERRED-TAX-EXPENSE`, and Gate #14 (`unposted_period_deferred_tax`).

## 5. Critical Engineering Invariants (Do Not Violate)
- **Git Branch:** Always commit and push to `master` (never `main`).
- **General Ledger Postings:** `Account.detail` is a `BooleanField` (`detail=True`); `Line.cost_center` requires a `Reference` instance or `None`; `posted_entry` requires 4-tuples `(account, amount, None, None)` validated by `write_lines`.
- **REST API Security:** Mutating endpoints require authenticated sessions with `VERIFIED = stamp(device)` MFA and `HTTP_IDEMPOTENCY_KEY` headers; `ModuleState` must be enabled for active modules.
- **Next Priority (`v2.27.0` — Priority 15):** `IAS 2` Inventories (AVCO / FIFO cost layers & NRV write-down) and `IAS 37` Provisions & Contingent Liabilities with Period-Close Gates #15 & #16.
