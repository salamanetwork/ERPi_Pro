# AI Handoff — ERPi_Pro (`salamanetwork/ERPi_Pro`)

## حالة الإصدار الحالي: `v2.20.12` (معتمد ومغلق — 2026-12-05)

- **المرجع في Git:** الوسم `v2.20.7` (`commit 2f93add` فوق `6eb2aea`).
- **وثيقة القبول:** `ACCEPTANCE_V2_20_7_AR.md`
- **أبرز التغييرات المعتمدة:**
  1. عزل `prepayment_carrying_amount` في `SupplierPrepaymentApplication` (`accounting.0026`) ومنع انحرافات `AP-PREPAY` عند اختلاف أسعار الصرف بين التطبيق والرد.
  2. ترقية `audit_orphan_fx` للمطابقة الثلاثية (`three_way_gl_drift` و `counterpart_fx_drift`) واحتساب قيود `fx_adjustment` الموثقة.
  3. تشديد عزل المواقع في `prepayment_audit.py` و `audit_prepayment_allocations.py` مع إلزام `--all-sites` للإصلاح الشامل.
  4. إغلاق التسوية التاريخية للدفعة `VP-000001` (`Entry#194`) واجتياز `audit_orphan_fx --strict --fail-on-orphan` بحالة `CLEAN` وجميع اختبارات `accounting` (`47/47`).

---


- **Last Updated:** 2026-12-04
- **Repository:** `[https://github.com/salamanetwork/ERPi_Pro.git](https://github.com/salamanetwork/ERPi_Pro.git)`
- **Active Branch:** `master` (synced with `origin/master`)
- **Latest Release Checkpoint:** `v2.20.6` (see `CHECKPOINT_V2_20_6.md`, `RELEASE_V2_20_6.md`, and `ACCEPTANCE_V2_20_6_AR.md`; prior: `v2.20.5`, `v2.20.4`, `v2.20.3`, `v2.20.2`, `v2.20.0`)
- **Latest Code Commits:**
  - `8fcc753` — `feat(accounting): add --site, --domain, and --batch-size support to prepayment audit (v2.20.6)`
  - `41b08be` / `23820a8` — `fix(accounting): v2.20.5 prepayment refund carrying amount and unified available balance`
  - `1437b74` / `676d288` — `docs(checkpoint): record v2.20.4 frontend, i18n, and API parity verification`
  - `509413c` — `chore(modules,frontend): pass all 32 module SOP contracts and rebuild 14-locale dist`
  - `16ab3cd` — `feat(accounting,sales): v2.20.0 IFRIC 22 prepayment allocations & FX audit hardening`

---

## 1. Current Architecture & Stack
- **Backend:** Django (`erp-backbone/backbone`, modular apps under `erp-backbone/modules/*`).
- **Frontend:** Vue 3 + TypeScript + Vite (`erp-backbone/frontend`).
- **Official i18n System:**
  - Engine: `erp-backbone/frontend/src/i18n.ts` (`t(key)`, `isRtl`, `locale`, `SUPPORTED_LOCALES`).
  - Manifest: `erp-backbone/locales.json` (14 languages: `en`, `ar`, `fa`, `ur`, `fr`, `es`, `de`, `tr`, `hi`, `ja`, `zh-Hans`, `zh-Hant`, `pl`, `ru`).
  - Dictionaries: `erp-backbone/frontend/src/locales/*.json` (all 14 files must maintain identical key sets — currently 2,146 paired keys).
  - Build & Validation Pipeline: `cd erp-backbone/frontend && npm run build` (runs `npm run check:i18n && vue-tsc --noEmit && vite build`).

---

## 2. Completed Work (Up to `v2.20.6`)

### A. Accounting & Sales Prepayment Hardening & Audit Tooling (`v2.20.0` → `v2.20.6`)
- **Persistent IFRIC 22 Prepayment Allocations (`v2.20.0` – `v2.20.3`):**
  - `SupplierPrepaymentAllocation` (`accounting/migrations/0022`–`0024`) and `CustomerPrepaymentAllocation` (`sales/migrations/0007`–`0009`) with `select_for_update()` row locking, FIFO tranche consumption, historical data repair migrations, and `manual_review` protection.
- **TOCTOU Lock Safety & Dynamic Ledger Currency (`v2.20.4`):**
  - Locked parent prepayment rows prior to re-evaluating allocation balances in `prepayment_audit.py` and resolved ledger currency dynamically via `entry.ledger.currency` in `payable_views.py`.
- **Prepayment Refund Carrying Amount & Unified Balance (`v2.20.5`):**
  - Added `SupplierPrepaymentRefund.carrying_amount` (`accounting/migrations/0025_supplierprepaymentrefund_carrying_amount.py`) and unified available prepayment balance calculations in `payable_views.py`.
- **Site-Scoped & Batched Audit Tooling (`v2.20.6`, `8fcc753`):**
  - Updated `audit_and_repair_prepayments()` (`modules/accounting/prepayment_audit.py`) and `manage.py audit_prepayment_allocations` to support `--site` (numeric ID or exact name), `--domain` (`all`, `ap`, `ar`), and `--batch-size` (default `200`, chunked atomic transactions) with acceptance coverage in `PrepaymentAuditBatchAndSiteTests`.

### B. Internal Messaging Module (`erp-backbone/modules/internal_messaging/`)
- **Backend (`views.py`, `urls.py`, `manifest.json`):**
  - Direct multi-recipient messaging (`@user`), group messaging (`@group`), priority levels (`normal`, `important`, `urgent`), read receipts, edit/delete, fuzzy search, pagination, bulk actions, and permission-protected private attachments (`ProtectedAttachmentImage.vue`).
- **Frontend UI (`ui/ModulePage.vue`):**
  - Migrated completely from hardcoded `isAr ? ... : ...` ternaries to official `t(key)` and `isRtl`, with full-width compose, fuzzy search chips, pre-send confirmation modal, and dynamic RTL/LTR switching across all 14 locales.

### C. Rich Text Editor & 14-Language Localization (`erp-backbone/frontend/`)
- Fixed caret-position emoji insertion in `RichTextEditor.vue` and migrated all editor controls/presets to `t(key)` and reactive `isRtl`.
- Verified **2,146** paired keys across all 14 locales (`check:i18n`), clean `vue-tsc --noEmit` + `vite build`, **57/57** passing tests in `accounting` + `sales`, and **32/32** passing module SOP contracts (`audit_modules`).

### D. Repository Hygiene & Git Sync
- `.gitignore` excludes backup artifacts (`*.bak`, `*.bak[0-9]*`) and runtime user-uploaded media directories (`erp-backbone/media/`, `erp-backbone/private_internal_messaging/`).

---

## 3. Active Modules & Workspace Status
- `erp-backbone/modules/accounting/` & `erp-backbone/modules/sales/` — At `v2.20.6` (`8fcc753`): IFRIC 22 allocations, refund `carrying_amount`, and site-scoped batched `audit_prepayment_allocations` verified and pushed.
- `erp-backbone/modules/internal_messaging/` — Complete, 14-language i18n verified, pushed.
- `erp-backbone/modules/planner/`, `work_groups/`, `projects/` — Backend & Vue UI committed and passing module contracts.

---

## 4. Rules & Next-Agent Guidelines
1. **Never use hardcoded language ternaries (`isAr ? ... : ...`)** in Vue components; always import `t` and `isRtl` from `frontend/src/i18n.ts`.
2. **Keep all 14 locale JSON files in sync:** Any new key added to `en.json` must be added to all 13 other files in `frontend/src/locales/` before running `npm run build` (`check-i18n.mjs` enforces strict key parity).
3. **Always run `cd erp-backbone/frontend && npm run build`** after frontend or locale changes so `dist/` and type checks stay green.
4. **Do not commit `.bak` files or runtime media folders** (`erp-backbone/media/`, `erp-backbone/private_internal_messaging/`).
5. **Run verification gates before tagging releases:** `python3 manage.py test accounting sales --noinput` and `python3 manage.py audit_modules`.

## Release v2.20.8 (2026-12-05)
- **Title:** Audit Precision, Explicit FX Adjustment Linking & Carrying Provenance
- **Key Changes:**
  - Grouped `FX-REALIZED` audit expectations by `entry_id` and tracked per-entry non-canceling drift (`counterpart_drift_entries`, `counterpart_abs_fx_drift`).
  - Added `FxAdjustmentLink` (`0027_fxadjustmentlink`) with automatic backfill for legacy adjustments (`Entry#194`), decoupling audit pairing from journal entry descriptions.
  - Added streaming `audit_carrying_amount_sources` command classifying provenance (`direct_gl_line`, `proportional_allocation`, `ambiguous_gl_lines`, `recomputed_fallback`).
  - Unified site resolution (`_resolve_site_filter`) across `--site` and `--site-name`.
- **Verification:** `52/52` accounting tests passing (`OK`); live `audit_orphan_fx`, `audit_carrying_amount_sources`, and `audit_prepayment_allocations` all `CLEAN`. See `ACCEPTANCE_V2_20_8_AR.md`.

## Release v2.20.11 (2026-12-05)
- **Prepayment Provenance & FX Adjustment Links Filtering:** Added `period_id`, `date_from`, and `date_to` filtering (`entry__date`) with strict validation (`400 Bad Request` on invalid/reversed dates) in `prepayment_audit.py` and `views.py`.
- **UI & i18n:** Added Financial Period selector, From/To date filters, Reset action, and auto-population from FX Revaluation in `AccountingPage.vue`; synchronized `'Financial period'` across all 14 locales (`2,162` paired keys).
- **Verification:** `148 / 148` tests passing (`accounting` + `backbone`), `audit_orphan_fx` `CLEAN` (`0` errors), `audit_carrying_amount_sources` `CLEAN` (`0` exceptions).

## Release v2.20.12 (2026-12-05)
- **CSV & PDF Export for Prepayment Provenance & FX Adjustment Links:**
  - Added `?export=csv` (`text/csv; charset=utf-8-sig` with BOM) to `/api/accounting/prepayment-provenance` and `/api/accounting/fx-adjustment-links` in `views.py`, preserving all active filters (`site_id`, `period_id`, `date_from`, `date_to`, `source`, `exceptions_only`).
  - Added `Export CSV` buttons (for both provenance records and FX adjustment links) and an `Export PDF` print-ready audit statement generator in `AccountingPage.vue`.
  - Synchronized `'Export PDF'` across all 14 locales (`2,163` paired keys verified via `check:i18n`).
- **Verification:** `148 / 148` tests passing (`accounting` + `backbone`), clean `vue-tsc --noEmit` + `vite build`, and `collectstatic`.

## Latest Release: v2.20.15 (Priority 4)
- Enforced chronological period close lock (`409 finance_prior_period_open`) and `prior_open_periods` readiness blocker.
- Added period-end FX revaluation guardrails (`unposted_fx_revaluation` blocker and `missing_fx_revaluation` warning).
- Synced 2,203 i18n keys across 14 locales and verified 57/57 `accounting` unit tests.

## v2.20.16 — Priority 5: Period-End FX Revaluation Wizard & Inline Readiness Integration (2026-12-05)
- **Completed:** Added `openInlineFxWizardForReadiness` and inline `showInlineFxWizard` preview/post panel inside the Period Close Readiness drawer in `erp-backbone/frontend/src/AccountingPage.vue`.
- **Auto-Refresh:** Posting an FX revaluation run automatically refreshes `periodReadiness`, clearing `missing_fx_revaluation` warnings (`WARN` -> `PASS`).
- **i18n & Build:** Synchronized 2,212 paired translation keys across all 14 locales; `npm run build` (`check:i18n`, `vue-tsc --noEmit`, `vite build`) clean.
- **Verification:** `58` accounting tests (`test_period_readiness_fx_revaluation_wizard_flow`), `94` backbone tests, and `32` module contracts passing.

## v2.20.17 — Priority 6: Period Close Roll-Forward & Provenance Drill-Down (2026-12-05)
- **Branch:** `master` | **Tag:** `v2.20.17`
- **Frontend (`AccountingPage.vue`):** Auto-advance readiness audit to next open period on close, inline `Open next period` CTA when closed with no subsequent open period, inline `Open` journal drill-down & period-scoped `Export exceptions CSV` in `provenance_exceptions` table, and clean FX wizard reset on period switch.
- **i18n:** `2,216` paired keys across all 14 locales.
- **Tests:** `153` tests passing (`accounting` + `backbone`), including `test_period_close_roll_forward_and_provenance_drilldown`.

- **Architecture Checkout Map:** Saved in `PROJECT_ARCHITECTURE_CHECKOUT.md` (verified at `v2.20.17` on `master`).
