> **Latest Verified Release:** v2.47.0 (2026-12-16) — Scheduled Automation, Signed HMAC-SHA256 Webhooks, Unified Customer/Supplier/Employee Self-Service Portal, and Multi-Format Custom Financial Report Builder (JSON/CSV/XLSX/PDF). See AI_HANDOFF.md and docs/releases/RELEASE_NOTES_V2_47_0.md.
## v2.46.0 Official Release — Executive BI & Workflow Automation Modules (2026-12-16)
- **Branch & Tag:** `master` | `v2.46.0` | `.erp-release`: `2.46.0` | `frontend/package.json`: `2.46.0`
- **Executive BI & Forecasting (`bi_analytics`):** Site-scoped liquidity KPIs, 30/60/90-day cash flow forecasting (AR, AP, IFRS 16 leases), multi-site benchmarking, `OutboxEvent` threshold breach alerts, CSV export, and Vue 3 dashboard (`modules/bi_analytics/ui/ModulePage.vue`).
- **Workflow Automation (`automation`):** Site-scoped JSON predicate rule engine (`evaluate_predicate` without `eval`/`AST`), idempotency keys, chain-depth loop guard, permitted actions (`notice`, `task`, `emit_event` — zero direct GL mutations), dry-run simulator, and Vue 3 studio (`modules/automation/ui/ModulePage.vue`).
- **Build & Test Verification:** `python manage.py test bi_analytics automation` (`6/6 PASS`), `npm run check:i18n` (`2,569` keys × `14` locales), `vue-tsc --noEmit` (`0` errors), and `vite build` (`902` modules) PASS.
- **Canonical Docs:** `docs/releases/RELEASE_NOTES_V2_46_0.md` | `docs/checkpoints/CHECKPOINT_V2_46_0.md` | `erp-backbone/ACCEPTANCE_V2_46_0_AR.md` | `docs/acceptance/ACCEPTANCE_V2_46_0_AR.md`

---

## v2.45.0 Official Release — 100% Unified Frontend UI & Verified IFRS/IAS Closure (2026-12-15)
- **Branch & Tag:** `master` | `v2.45.0` | `.erp-release`: `2.45.0` | `frontend/package.json`: `2.45.0`
- **Accounting & Subledger Parity (`v2.38.1`):** `261 / 261` accounting tests passing, `18 / 18 CLEAN` subledger-to-GL reconciliation invariants (`Variance: 0.00`), `IAS 34` / `IFRS 7` / `IFRS 13` / BS `3900` Share Capital disclosures verified, and `32` automated period-close gates active (`2026-09`, `2026-10`, `2026-11` closed; `2026-12` open with `can_close: True`, `blockers_count: 0`).
- **Frontend 100% UI Standardization (`v2.39.0` → `v2.45.0`):** All primary, secondary, administrative, reporting, and detail views standardized on unified `.section-tabs`, default page size `10`, `TableToolbar`, and instant fuzzy search (`fuzzyMatches`).
- **Build & Localization Verification:** `npm run check:i18n` (`2,569` keys × `14` locales), `vue-tsc --noEmit` (`0` errors), and `vite build` (`896` modules) PASS.
- **Canonical Docs:** `docs/releases/RELEASE_NOTES_V2_45_0.md` | `docs/checkpoints/CHECKPOINT_V2_45_0.md` | `erp-backbone/ACCEPTANCE_V2_45_0_AR.md` | `docs/acceptance/ACCEPTANCE_V2_45_0_AR.md`

---

## v2.35.2 Official Release & Period Close State (2026-12-11 18:04:12 UTC)
- **Branch & Tag:** `master` | `v2.35.2` | `.erp-release`: `2.35.2`
- **Closed Periods (`Ledger ID: 1`):** `2026-09` (`Period ID: 6`, `Log ID: 1`), `2026-10` (`Period ID: 1`, `Log ID: 2`), `2026-11` (`Period ID: 2`, `Log ID: 3`) with posted **IAS 19 EOSB**, **UAE Corporate Tax**, and **IAS 2 Inventory NRV**.
- **Active Open Period:** `2026-12` (`Period ID: 8`, `can_close: True`, `blockers_count: 0`)
- **Gate 32 Subledger Reconciliation:** `CLEAN 8/8` (`Variance: 0.00`) across all historical cut-offs and live balances
- **Test Verification:** **193 / 193 PASS** (`151` accounting + `42` inventory & HR)
- **Canonical Docs:** `docs/releases/RELEASE_NOTES_V2_35_2.md` | `docs/checkpoints/CHECKPOINT_V2_35_2.md` | `docs/acceptance/ACCEPTANCE_V2_35_2_AR.md`

---

# ERPi_Pro — Project Architecture Map & Checkout Reference (v2.33.4)

**Default Git Branch:** `master`  
**Current Verified Tag:** `v2.33.4`  
**Snapshot Scope:** 795+ source files (including 47 accounting migrations & 31 close gates) across Core Backbone, Business Modules, and Vue 3 TypeScript Frontend.

---

## 1. Repository Tree & Module Responsibilities

```text
ERPi_Pro/
├── AI_HANDOFF.md                         # سجل التسليم المستمر وحالة الإصدارات
├── CHECKOUT_POINTS.md                    # نقاط المراجعة المرجعية لكل إصدار
├── PROJECT_ARCHITECTURE_CHECKOUT.md      # الخريطة الشجرية والمعمارية المعتمدة (هذا الملف)
├── docs/                                 # مجلد التوثيق التطويري (يُستبعد في الإنتاج)
│   ├── acceptance/                       # تقارير القبول (ACCEPTANCE_*.md)
│   ├── checkpoints/                      # نقاط الفحص التفصيلية (CHECKPOINT_*.md)
│   ├── releases/                         # ملاحظات الإصدارات (RELEASE_NOTES_*.md)
│   └── guides/                           # الأدلة المعمارية والتشغيلية والعقود
└── erp-backbone/
    ├── manage.py & docker-compose.yml & locales.json
    ├── backbone/                         # النواة المركزية للمنصة (Core Platform & Kernel)
    │   ├── models.py / settings.py / urls.py / views.py / http.py / gateway.py
    │   ├── iam.py / access.py / delegations.py / mfa.py / security_health.py / deletion.py
    │   ├── module_contract.py / test_module_contract.py   # عقود الموديولات والامتثال المعماري
    │   ├── registry.py / navigation.py / menu_api.py / dashboard_studio.py / company_profile.py
    │   ├── services/                     # Outbox, Inbox, Reports, Printing, CSV, Numbering, Saved Views
    │   └── management/commands/          # audit_modules, erp_preflight, seed_demo, erp_backup
    │
    ├── modules/                          # وحدات الأعمال المستقلة (Plug-in Business Modules)
    │   ├── accounting/                   # المحاسبة العامة، العملات المتعددة، المقدمات، وإقفال الفترات
    │   │   ├── models.py                 # Ledger, Account, Period, PeriodCloseAuditLog, Entry, Posting, FX, Prepayments
    │   │   ├── views.py                  # نقاط نهاية الفترات، الجاهزية، التدقيق (audit-log)، القيود، وإعادة تقييم FX
    │   │   ├── services.py               # محرك القيود والترحيل وقفل الفترات (close / reopen)
    │   │   ├── prepayment_audit.py       # فحص أصل القيمة الدفترية للمقدمات + تقييم جاهزية إقفال الفترة
    │   │   ├── revaluation.py            # محرك إعادة تقييم العملات غير المحققة والعكس التلقائي (IAS 21)
    │   │   ├── payables.py / payable_views.py / budgeting.py / centers.py / chart.py
    │   │   └── tests.py / test_budgeting.py / test_payables.py
    │   │
    │   ├── assets/                       # الأصول الثابتة والإهلاك والتكلفة التاريخية بالعملات
    │   ├── bank_reconciliation/          # التسوية البنكية (Engine + OFX Parser + UI)
    │   ├── billing_core/                 # الفوترة الأساسية والإشعارات الدائنة
    │   ├── crm/                          # إدارة علاقات العملاء والفرص وعروض الأسعار
    │   ├── expenses/                     # مصروفات الموظفين والعُهد
    │   ├── helpdesk/                     # الدعم الفني واتفاقيات مستوى الخدمة (SLA)
    │   ├── hr/                           # الموارد البشرية، الحضور والانصراف، والرواتب متعددة العملات
    │   ├── internal_messaging/           # المراسلات الداخلية
    │   ├── inventory/                    # المخزون والمستودعات والحركات المخزنية
    │   ├── manufacturing/                # التصنيع وقوائم المواد (BOM) وأوامر الإنتاج
    │   └── marketing/                    # التسويق والقوالب
    │
    └── frontend/                         # واجهة Vue 3 + TypeScript + Vite
        ├── scripts/check-i18n.mjs        # أداة التحقق من تزامن مفاتيح الترجمة الـ 14 (2,216 مفتاح)
        └── src/
            ├── AccountingPage.vue        # الواجهة المحاسبية الكاملة (القيود، التقارير، FX، المقدمات، الإقفال)
            ├── App.vue / SidebarNavigation.vue / CommandPalette.vue / WorkspacePage.vue
            ├── api.ts / i18n.ts / formValidation.ts / useUnifiedNotice.ts
            └── locales/ (ar, en, de, es, fa, fr, hi, ja, pl, ru, tr, ur, zh-Hans, zh-Hant)
```

---

## 2. Accounting Domain Reference (`v2.33.0` Baseline)

* **Models (`erp-backbone/modules/accounting/models.py`):**
  * `Ledger`, `Account`, `Period`, `PeriodCloseAuditLog` (migration `0028`), `Entry`, `EntryLine`, `Posting`, `FxRate`, `FxRevaluationRun`, `SupplierPrepayment`, `SupplierPrepaymentAllocation`, `SupplierPrepaymentApplication`, `SupplierPrepaymentRefund`.
* **Endpoints (`erp-backbone/modules/accounting/views.py`):**
  * `GET /api/accounting/periods/<pk>/readiness` -> `evaluate_period_close_readiness`
  * `POST /api/accounting/periods/<pk>/close` & `POST /api/accounting/periods/<pk>/reopen`
  * `GET /api/accounting/periods/<pk>/audit-log` (`?export=csv`)
  * `GET /api/accounting/prepayment-provenance` (`?period_id=...&exceptions_only=1&export=csv`)
  * `POST /api/accounting/fx/revalue` & `GET /api/accounting/fx/revaluations`
* **Frontend (`erp-backbone/frontend/src/AccountingPage.vue`):**
  * Period-close readiness drawer with inline FX revaluation wizard (`v2.20.16`), one-click period close, automatic roll-forward to next open period, inline `Open next period` CTA, and inline provenance drill-down + CSV export (`v2.33.4`).

---

## 3. Verification Commands

```bash
npm --prefix erp-backbone/frontend run build
.venv/bin/python erp-backbone/manage.py test accounting backbone --verbosity=1
.venv/bin/python erp-backbone/manage.py test backbone.test_module_contract --verbosity=1
```

- **Latest Verified Baseline (`v2.20.22` — 2026-12-06):** Priority 8 Period Close Governance Policies, Reopen SoD (`finance_reopen_sod_violation`), Override Justification Enforcement (`finance_override_reason_required`), and `OutboxEvent` Escalation Alerts (`62/62` accounting tests, `2,250` i18n keys across `14` locales).

- **Latest Verified Baseline (`v2.21.0` — 2026-12-06):** Priority 9 Automated Fixed-Asset Straight-Line Depreciation Engine (`assets` `0005`, `accounting` `0030`, `depreciation-preview` / `depreciation-run` / `depreciation-runs`), `unposted_period_depreciation` 8th period-close readiness gate, `AssetDetailPage.vue` & `AccountingPage.vue` UI across `14` locales (`66/66` accounting/assets/contract tests, `32/32` module contracts).

- **Latest Verified Baseline (`v2.33.4` — 2026-12-08):** Hotfix & Audit Hardening — `IFRS 18` revenue completeness (`revenue` + `income`), mandatory `require_postable()` & `audit_reason` across `IFRS 3` / `IAS 19` / `IAS 41` (`accounting.0044`), `IAS 28` entry separation (`entry` vs. `distribution_entry`), `IAS 28.38` zero carrying-amount floor & `unrecognized_losses_base`, `ASSOC-DIV-RECV` dividend lifecycle, and `audit_orphan_entries` (`123/123` accounting & sales tests passing, `0` orphans, `31` close gates).

- **Latest Verified Baseline (`v2.34.0` — 2026-12-10):** Systematic Architectural Conformance Across All 19 Financial Engines — unified `FinancialEngine` base contract (`modules/accounting/engine_base.py`), zero raw `Entry.objects.create` bypasses (`posted_entry` + `write_lines` enforced across `IAS 41`, `IFRS 3`, `IAS 19`, `IAS 28`, `IAS 10`), universal pessimistic row-level locking (`select_for_update`) across all 18 posting engines, and AST + PostgreSQL runtime conformance gate (`139/139` accounting & sales tests passing on PostgreSQL `127.0.0.1:5432`, `32/32` module contracts, `0` orphan entries).
