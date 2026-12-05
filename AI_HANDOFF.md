# AI Handoff — ERPi_Pro (`salamanetwork/ERPi_Pro`)

> **LIFO Policy (الأحدث أولاً):** هذا الملف مرتّب تنازلياً من أحدث إصدار (`v2.20.17`) في الأعلى إلى الإصدارات الأقدم.

## حالة الإصدار الحالي: `v2.20.17` (معتمد ومغلق — 2026-12-05)

- **المرجع في Git:** الوسم `v2.20.17` (`commit 5c6160a`) على فرع `master` (متزامن مع `origin/master`).
- **الخريطة المعمارية المعتمدة:** `PROJECT_ARCHITECTURE_CHECKOUT.md` (765 ملف مصدري عبر النواة والموديولات وواجهة Vue 3).
- **وثيقة القبول:** `docs/acceptance/ACCEPTANCE_V2_20_17_AR.md` | **ملاحظات الإصدار:** `docs/releases/RELEASE_NOTES_V2_20_17.md` (إن وُجد)
- **تنظيم التوثيق (`docs/`):** تم نقل كافة تقارير القبول (`docs/acceptance/`)، ونقاط الفحص التفصيلية (`docs/checkpoints/`)، وملاحظات الإصدار (`docs/releases/`)، والأدلة المعمارية والتشغيلية (`docs/guides/`) من الجذر إلى مجلد `docs/` لإبقاء جذر المستودع نظيفاً وجاهزاً للنشر الإنتاجي (حيث يمكن استبعاد `docs/` بالكامل في بيئة الإنتاج).
- **بنية المشروع المعتمدة عند `v2.20.17`:**
  - **Core Backbone (`erp-backbone/backbone/`):** الهوية والصلاحيات (`iam.py`, `access.py`, `mfa.py`, `delegations.py`), عقود الوحدات (`module_contract.py`), التقارير والطباعة والاستيراد/التصدير (`services/`).
  - **Accounting Domain (`erp-backbone/modules/accounting/`):**
    - `models.py`: `Ledger`, `Account`, `Period`, `PeriodCloseAuditLog` (migration `0028`), `Entry`, `EntryLine`, `Posting`, `FxRate`, `FxRevaluationRun`, `SupplierPrepayment*`.
    - `views.py` & `services.py`: إقفال وإعادة فتح الفترات (`close`/`reopen`)، الجاهزية (`readiness`)، سجل التدقيق (`audit-log` + CSV)، أصل القيمة الدفترية (`prepayment-provenance` + CSV)، وإعادة تقييم العملات (`fx/revalue`).
    - `prepayment_audit.py` & `revaluation.py`: فحص سلامة المقدمات، تقييم جاهزية إقفال الفترة، ومحرك إعادة تقييم العملات غير المحققة (IAS 21).
  - **Frontend (`erp-backbone/frontend/src/`):** `AccountingPage.vue` + 14 لغة متزامنة في `locales/*.json` (`2,216` مفتاح مزدوج معتمد عبر `check-i18n.mjs`).
- **أبرز ما أُنجز في `v2.20.17` (Priority 6):**
  1. إقفال الفترة بنقرة واحدة مع الترحيل التلقائي (`Roll-Forward`) إلى الفترة المفتوحة التالية وزر `Open next period` المباشر.
  2. فحص تفصيلي مباشر (`Inline Provenance Exception Drill-Down`) لأصل القيمة الدفترية للمقدمات داخل درج جاهزية الإقفال مع تصدير `CSV` فوري (`GET /api/accounting/prepayment-provenance?period_id=...&exceptions_only=1&export=csv`).
  3. اجتياز `153` اختباراً (`59` في `accounting` + `94` في `backbone`) و`32` عقد موديول وبناء الواجهة بـ 14 لغة (`2,216` مفتاح).
- **نقطة التحقق التفصيلية:** `docs/checkpoints/CHECKPOINT_V2_20_17.md`
- **نتيجة التحقق الشامل (Full Verification Suite — 2026-12-05):**
  - اجتياز **294/294 اختبار Django** عبر كافة وحدات الأعمال والنواة (`backbone`, `accounting`, `assets`, `bank_reconciliation`, `billing_core`, `crm`, `expenses`, `helpdesk`, `hr`, `inventory`, `manufacturing`).
  - اجتياز **32/32 عقد موديول** (`manage.py audit_modules`) وفحص النظام (`manage.py check` — 0 issues).
  - تطابق **2,216 مفتاح ترجمة** عبر اللغات الـ 14 (`check:i18n`) واكتمال بناء الإنتاج (`vue-tsc --noEmit` + `vite build`) بدون أي اعتمادية مكسورة بعد تنظيم `docs/`.
- **الخطوة التالية المعتمدة:** البدء في تنفيذ **Priority 7 (`v2.20.18`): لوحة مؤشرات حوكمة إقفال الفترات والتجاوزات (`Period Close Governance & Override KPI Dashboard`)**.

---

## سجل الإصدارات السابقة (LIFO — من الأحدث إلى الأقدم)

### `v2.20.16` — Priority 5: معالج إعادة تقييم العملات في درج جاهزية الإقفال (2026-12-05)
- **المرجع في Git:** الوسم `v2.20.16` (`commit 3fb0e71`) | **القبول:** `docs/acceptance/ACCEPTANCE_V2_20_16_AR.md`
- **الملخص:** دمج معالج إعادة تقييم العملات بنهاية الفترة (`Preview & Post FX Revaluation`) مباشرة داخل درج جاهزية إقفال الفترة مع تحديث تلقائي لحالة الجاهزية ومزامنة 14 لغة (`2,212` مفتاح) و`58` اختبار محاسبة.

### `v2.20.15` — Priority 4: حوكمة القفل المتسلسل للفترات وضوابط إعادة تقييم العملات (2026-12-05)
- **المرجع في Git:** الوسم `v2.20.15` (`commit e6ceec5`) | **القبول:** `docs/acceptance/ACCEPTANCE_V2_20_15_AR.md`
- **الملخص:** فرض التسلسل الزمني لإقفال وإعادة فتح الفترات (`PeriodCloseAuditLog` migration `0028`) ومنع تجاوز أخطاء الإقفال الحرجة مع سجل تدقيق وتصدير CSV.

### `v2.20.12` — تصدير CSV وPDF لأصل القيمة الدفترية وروابط تسويات العملات (2026-12-05)
- **المرجع في Git:** الوسم `v2.20.12` (`commit d750c5a`)
- **الملخص:** إضافة تصدير CSV وPDF لتقارير `prepayment-provenance` و`fx-adjustment-links` مع فلاتر الفترة والنطاق الزمني (`v2.20.11`) والانتقال المباشر من شاشة إعادة التقييم (`v2.20.10`) ولوحة مراقبة التدقيق (`v2.20.9`).

### `v2.20.8` — دقة التدقيق وربط قيود تسوية العملات الصريح (2026-12-05)
- **المرجع في Git:** الوسم `v2.20.8` (`commit d70a28f`) | **القبول:** `docs/acceptance/ACCEPTANCE_V2_20_8_AR.md`
- **الملخص:** ربط قيود تسوية فروق العملة صراحةً بالمستندات وإضافة أمر `audit_carrying_amount_sources` واجتياز 52 اختباراً محاسبياً.

### `v2.20.7` — عزل القيمة الدفترية للتطبيقات والمطابقة الثلاثية (2026-12-04)
- **المرجع في Git:** الوسم `v2.20.7` (`commit cb30da5`) | **القبول:** `docs/acceptance/ACCEPTANCE_V2_20_7_AR.md`
- **الملخص:** عزل `prepayment_carrying_amount` في `SupplierPrepaymentApplication` (`accounting.0026`) وترقية `audit_orphan_fx` للمطابقة الثلاثية وإغلاق التسوية التاريخية (`47/47` اختباراً).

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
- **Verification:** `52/52` accounting tests passing (`OK`); live `audit_orphan_fx`, `audit_carrying_amount_sources`, and `audit_prepayment_allocations` all `CLEAN`. See `docs/acceptance/ACCEPTANCE_V2_20_8_AR.md`.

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
