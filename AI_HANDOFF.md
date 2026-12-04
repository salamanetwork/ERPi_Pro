# AI Handoff — ERPi_Pro (`salamanetwork/ERPi_Pro`)

- **Last Updated:** 2026-12-04
- **Repository:** `https://github.com/salamanetwork/ERPi_Pro.git`
- **Active Branch:** `master` (synced with `origin/master`)
- **Latest Release Checkpoint:** `v2.20.3` (see `CHECKPOINT_V2_20_3.md`; prior: `v2.20.2`, `v2.20.1`)
- **Latest Code Commits:**
  - `509413c` — `chore(modules,frontend): pass all 32 module SOP contracts and rebuild 14-locale dist`
  - `5ba2e03` — `docs: add ACCEPTANCE_V2_20_0_AR.md Arabic QA & accounting acceptance guide`
  - `16ab3cd` — `feat(accounting,sales): v2.20.0 IFRIC 22 prepayment allocations & FX audit hardening`
  - `f69fbbd` — `feat(internal-messaging): fix caret emoji insertion, full-width compose with confirmation, and 14-language i18n`
  - `fa9a7f2` — `chore: ignore backup files and user-uploaded media directories`

---

## 1. Current Architecture & Stack
- **Backend:** Django (`erp-backbone/backbone`, modular apps under `erp-backbone/modules/*`).
- **Frontend:** Vue 3 + TypeScript + Vite (`erp-backbone/frontend`).
- **Official i18n System:**
  - Engine: `erp-backbone/frontend/src/i18n.ts` (`t(key)`, `isRtl`, `locale`, `SUPPORTED_LOCALES`).
  - Manifest: `erp-backbone/locales.json` (14 languages: `en`, `ar`, `fa`, `ur`, `fr`, `es`, `de`, `tr`, `hi`, `ja`, `zh-Hans`, `zh-Hant`, `pl`, `ru`).
  - Dictionaries: `erp-backbone/frontend/src/locales/*.json` (all 14 files must maintain identical key sets).
  - Build & Validation Pipeline: `cd erp-backbone/frontend && npm run build` (runs `npm run check:i18n && vue-tsc --noEmit && vite build`).

---

## 2. Completed Work (Up to Current Commit)

### A. Internal Messaging Module (`erp-backbone/modules/internal_messaging/`)
- **Backend (`views.py`, `urls.py`, `manifest.json`):**
  - Direct multi-recipient messaging (`@user` multi-select) and group messaging (`@group` multi-select).
  - Priority levels (`normal`, `important`, `urgent`), read receipts (`Read by`), message editing/deletion, fuzzy search, pagination, and bulk actions (mark read/unread, delete selected).
  - Permission-protected private attachments served via authenticated endpoint (`ProtectedAttachmentImage.vue` + backend file view) rather than unauthenticated public URLs.
  - Multi-user `@mention` parsing and in-app notifications.
- **Frontend UI (`ui/ModulePage.vue`):**
  - Migrated completely from hardcoded `isAr ? ... : ...` ternaries to official `t(key)` and `isRtl`.
  - Full-width compose experience with recipient/group fuzzy search chips, attachment size notice, and pre-send confirmation modal.
  - Dynamic RTL/LTR layout switching (`:dir="isRtl ? 'rtl' : 'ltr'"`) supporting Arabic, Persian (`fa`), Urdu (`ur`), and all 11 LTR locales.

### B. Rich Text Editor (`erp-backbone/frontend/src/RichTextEditor.vue`)
- Fixed caret-position emoji insertion so emojis insert accurately at the active text cursor/selection inside the `contenteditable` editor.
- Migrated all toolbar labels, emoji search placeholders, attachment upload states, preset names (`Simple`, `Medium`, `Large`, `Advanced`), and editor settings popovers to `t(key)` and reactive `isRtl` direction watching.

### C. Full 14-Language Localization (`erp-backbone/frontend/src/locales/*.json`)
- Added and synchronized 80 translation keys covering Internal Messaging and `RichTextEditor.vue` across all 14 locale files (`en`, `ar`, `fa`, `ur`, `fr`, `es`, `de`, `tr`, `hi`, `ja`, `zh-Hans`, `zh-Hant`, `pl`, `ru`).
- Verified against `frontend/scripts/check-i18n.mjs`, `vue-tsc --noEmit`, and `vite build`.

### D. Repository Hygiene & Git Sync
- Updated `.gitignore` to exclude backup artifacts (`*.bak`, `*.bak[0-9]*`) and runtime user-uploaded media directories (`erp-backbone/media/`, `erp-backbone/private_internal_messaging/`).
- Removed previously tracked `.bak` and runtime media files from Git index (`git rm --cached`) while preserving local working files.
- Pushed clean commits to `origin/master`.

### E. Accounting & Sales `v2.20.0` — IFRIC 22 Prepayment Allocations & FX Audit Hardening (`16ab3cd`)
- **Persistent Prepayment Allocations (`accounting`, `sales`):**
  - Added `SupplierPrepaymentAllocation` (`accounting/migrations/0022_supplierprepaymentallocation.py`) and `CustomerPrepaymentAllocation` (`sales/migrations/0007_customerprepaymentallocation.py`) with `select_for_update()` locking and **FIFO** tranche consumption in `payable_views.py` and `sales/ledger.py` to prevent double consumption across multiple invoices.
- **FX Orphan Audit Hardening (`audit_orphan_fx.py`):**
  - Updated `FxRevaluationLine` lookups to use `source_kind` and `source_id`, added `--as-of` cutoff support, severity-split reporting for offsetting closed-document orphans, and 3-decimal precision (`KWD`).
- **Automated Verification (`509413c`):**
  - **32 / 32** module contracts passed (`audit_modules`), **94 / 94** backend tests passing (**42 / 42** in `accounting` + `sales`), and **2,143** paired translations verified across **14** locales (`npm run build` clean).

---

## 3. Active Modules & Workspace Status
- `erp-backbone/modules/accounting/` & `erp-backbone/modules/sales/` — `v2.20.0` IFRIC 22 prepayment allocations, `audit_orphan_fx` hardening, and multi-period FX lifecycle tests committed (`16ab3cd`).
- `erp-backbone/modules/internal_messaging/` — Complete, 14-language i18n verified, pushed.
- `erp-backbone/modules/planner/` — Backend models/migrations/sync/tests & Vue UI (`PlannerPage.vue` / `ui/ModulePage.vue`) committed.
- `erp-backbone/modules/work_groups/` — Backend & Vue UI (`ui/ModulePage.vue`) committed.
- `erp-backbone/modules/projects/` — Updated views & `ProjectsPage.vue` committed.

---

## 4. Rules & Next-Agent Guidelines
1. **Never use hardcoded language ternaries (`isAr ? ... : ...`)** in Vue components; always import `t` and `isRtl` from `frontend/src/i18n.ts`.
2. **Keep all 14 locale JSON files in sync:** Any new key added to `en.json` must be added to all 13 other files in `frontend/src/locales/` before running `npm run build` (`check-i18n.mjs` enforces strict key parity).
3. **Always run `cd erp-backbone/frontend && npm run build`** after frontend or locale changes so `dist/` and type checks stay green.
4. **Do not commit `.bak` files or runtime media folders** (`erp-backbone/media/`, `erp-backbone/private_internal_messaging/`).
