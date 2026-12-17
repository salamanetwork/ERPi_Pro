<!-- erpi-version --> **Working version | إصدار العمل**: `v2.48.1`

## v2.48.1 · مرشح الدمج | Review candidate

اعتمد أحمد المظهر بصرياً على WSL2. تظل تعديلات المظهر المحلية بانتظار التحقق من إدراجها في فرع الدمج. يشمل النطاق توحيد تحميل العقود وبيئة التطوير و[تنسيق الملفات ومزامنة الإصدار](Documentation/Guidance/FILE_FORMATTING.md).

### v2.48.0 · مراجعة التطبيقات والمظهر

الفرع `feature/v2.48.0-visual-experience` قيد المراجعة. المرجع المستقر `v2.47.1`. راجع [نقطة التسليم](docs/checkpoints/CHECKPOINT_V2_48_0.md) و[اختبارات القبول](docs/acceptance/ACCEPTANCE_V2_48_0_AR.md) قبل الدمج.

## v2.47.1 Official Release — Financial integrity and automation hardening

Use tag `v2.47.1` at `9e79e4f` as the verified baseline. PR #1 merged into `master` after WSL2 acceptance.

- Custom reports enforce site grants, active ledger currency, historical activity and cost center filtering. Movement columns, P&L result and paginated Arabic-capable PDF.
- Portal statements separate currencies, omit voids, resolve translated names and use supplier document properties.
- Automation scopes BI events and delivery history, reuses validated transport and leases webhook retries.
- Fix `41f6496` resolves the multi-page Arabic PDF trailer loop. The WSL2 team reported 326/326 PostgreSQL tests passing across accounting, automation and public_identity, plus a successful frontend build.
- [Release checkpoint](docs/checkpoints/CHECKPOINT_V2_47_1.md)

## v2.47.0 Official Release — Scheduled Automation, HMAC Webhooks, Unified Self-Service Portal & Custom Financial Report Builder (2026-12-16)
- **Branch & Tag:** master | v2.47.0 | .erp-release: 2.47.0 | frontend/package.json: 2.47.0
- **Automation Scheduler & BI Real-Time Alerts (automation & bi_analytics):** Outbox event dispatcher bridge (erp_dispatch_outbox), ScheduledAutomationJob (hourly/daily/weekly/monthly) via /api/automation/schedules, and live threshold evaluation via /api/bi/thresholds/evaluate.
- **Signed Outbound Webhooks & Dead-Letter Queue (automation):** WebhookSubscription and WebhookDeliveryLog with HMAC-SHA256 X-ERPi-Signature headers, exponential retry backoff, dead-letter tracking, and manual retry via /api/automation/webhooks/deliveries/<pk>/retry.
- **Unified Self-Service Portal (public_identity & hr):** Expanded public token portal for customer statements, purchase orders, supplier invoices, and supplier prepayments, plus Employee Self-Service overview and leave request submission in HrPage.vue.
- **Custom Financial Report Builder & Multi-Format Export (accounting):** CustomReportTemplate (migration 0055_customreporttemplate) with live preview and native JSON, UTF-8-SIG CSV, OOXML XLSX, and PDF 1.4 exports in ReportsPage.vue.
- **Build & Audit Verification:** manage.py check (0 issues), manage.py audit_modules (34 contracts PASS), npm run check:i18n (2,581 keys x 14 locales), vue-tsc --noEmit (0 errors), and vite build (902 modules) PASS.
- **Canonical Docs:** docs/releases/RELEASE_NOTES_V2_47_0.md | docs/checkpoints/CHECKPOINT_V2_47_0.md | erp-backbone/ACCEPTANCE_V2_47_0_AR.md | docs/acceptance/ACCEPTANCE_V2_47_0_AR.md

---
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

# ERPi_Pro — Single Source of Truth (`AI_HANDOFF.md`)

> **AI Agent Rule:** This is the ONLY canonical handoff file in the repository. Do not look for duplicates in `docs/` or `erp-backbone/`.

## 1. Current Verified Release (`v2.35.0` — 2026-12-10)
- **Branch:** `master` (tagged `v2.35.0`, merged, committed & pushed to `origin/master`)
- **Official Release Tag:** `v2.35.0` (`https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.35.0`)
- **Previous Release Tags:** `v2.34.1` (`49ac42a` — canonical `L1 -> L2 -> L3` lock hierarchy & PostgreSQL concurrency gate), `v2.34.0` (`12bbca4` — systematic architectural conformance across all financial engines), `v2.33.4` (`0748d5f`), `v2.33.3` (`061a334`), and `v2.33.2` (`194c800`)
- **Latest Checkpoint:** `docs/checkpoints/CHECKPOINT_V2_34_1.md`
- **Acceptance Report (AR):** `erp-backbone/ACCEPTANCE_V2_35_0_AR.md` (and `docs/acceptance/ACCEPTANCE_V2_34_1_AR.md`)
- **Release Notes:** `docs/releases/RELEASE_NOTES_V2_34_1.md` (and `docs/releases/RELEASE_NOTES.md`)

## 2. Canonical Monorepo Structure
- **Backend (Django + DRF):** `erp-backbone/` (Python 3.11 venv: `.venv/bin/python`)
- **Frontend (Vue 3 + TypeScript + Vite):** `erp-backbone/frontend/` (`14` locales, `2,548` synchronized keys)
- **Canonical Handoff & Checkpoint Files:**
  - `AI_HANDOFF.md` (Root — Architecture, verified baseline, technical audit checklist, release timeline)
  - `SESSION_HANDOFF.md` (Root — Active session state & release completion status)
  - `docs/checkpoints/CHECKPOINT_V2_34_1.md` (Latest verified checkpoint)
  - `docs/acceptance/ACCEPTANCE_V2_34_1_AR.md` (Latest Arabic acceptance report)
  - `docs/releases/RELEASE_NOTES_V2_34_1.md` (Latest release notes)
  - `docs/guides/erpi_pro_master_handoff_roadmap.md` (Master feature roadmap)

## 3. Verified Quality Gates (`v2.35.0` — PostgreSQL `127.0.0.1:5432`)
- **Django System Check:** `python3 manage.py check` → `System check identified no issues (0 silenced).`
- **Accounting & Sales Regression Suite:** `147 / 147` tests passing on PostgreSQL (`python3 manage.py test accounting sales -v 1`, including `v2.34.1` systematic conformance & PostgreSQL concurrency stress gate `test_v234_systematic_conformance.py` `11/11` enforcing canonical `L1 -> L2 -> L3` lock hierarchy across all 21 `FinancialEngine` modules and `v2.33.1`–`v2.33.4` acceptance suite `23/23`: `test_v2334_dividend_asof_and_receivable_lock.py` `3/3`, `test_v2333_period_account_and_migration.py` `4/4`, `test_v2332_gl_integration_gaps.py` `6/6`, `test_v2331_gl_integration.py` `10/10`, and `test_v233_all_remaining_ifrs_ias.py` covering `IAS 28`, `IFRS 3`, `IFRS 8`, `IAS 19`, `IAS 24`, `IAS 10`, `IAS 41`, `IFRS 18`, and Close Gates #27–#31)
- **Module Contracts Audit:** `python3 manage.py audit_modules` → `32 contracts passed.`
- **Strict Orphan GL Audit Command:** `python3 manage.py audit_orphan_entries --strict` → `OK: 0 orphan POSTED financial records found.` (exit code `0`)
- **Migrations & Schema:** `makemigrations --check --dry-run` → `No changes detected` (latest accounting migration: `accounting.0047_v2334_declaration_receivable_account_and_constraint`)
- **Frontend & Localization:** `npm run check:i18n` (`2,548` keys across `14` locales), `vue-tsc --noEmit`, and `vite build` clean
- **Period-Close Governance Readiness Gates:** **32 automated gates** active in `modules/accounting/prepayment_audit.py`:
  - Gates #1–#26: Core GL, sequential lock, bank rec, GRNI, IAS 21 FX, IAS 16 depreciation, IAS 38 amortization, IAS 7/VAT/IFRS 10, IAS 19 EOSB, IFRS 9 ECL, IFRS 16 leases, IAS 12 deferred/corporate tax, IAS 2 NRV, IAS 37 provisions/warranties, IFRS 15 contracts, IAS 36 impairment, IAS 23 borrowing costs, IAS 20 grants, IAS 40 investment property, IFRS 5 held-for-sale, IFRS 9 hedge accounting, IFRS 2 SBP, IAS 33 EPS.
  - Gate #27: `unprocessed_associate_investments` (`IAS 28`)
  - Gate #28: `unposted_business_combinations` (`IFRS 3`)
  - Gate #29: `unvalued_employee_benefits` (`IAS 19` Actuarial Plans)
  - Gate #30: `unresolved_adjusting_events` (`IAS 10`)
  - Gate #31: `unvalued_biological_assets` (`IAS 41`)
  - Gate #32: `subledger_reconciliation_variances` (Subledger-to-GL Reconciliation Invariants across `ar`, `ap`, `inventory`, `fixed_assets`, `eosb`, `bank_cash`, `associate_investments`, `dividend_receivable` via `modules/accounting/subledger_reconciliation.py` & `manage.py audit_subledger_reconciliation`)

## 4. Architecture & Technical Review Notes (`v2.33.4`)
- **GL Posting Invariants:**
  - All IFRS/IAS valuation and period-run engines (`IFRS 3`, `IAS 19`, `IAS 41`, `IAS 28`) validate target GL accounts via `require_postable()` before creating journal entries or mutating asset carrying values; inactive/non-postable accounts fail fast with `HTTP 409` (`finance_missing_posting_account`) and explicit account purpose diagnostics.
  - Zero-impact `POSTED` runs require an explicit `audit_reason` (`finance_zero_impact_reason_required`); narrative `notes` are strictly decoupled and never substitute for `audit_reason`.
  - Batch runs with offsetting positive and negative line items (e.g., two associates with `+X` / `-X` P&L shares or two biological assets with `+X` / `-X` fair-value deltas) post full gross journal lines rather than skipping GL entry generation.
- **IAS 28 Dividend Lifecycle:**
  - Declared dividends post `Dr ASSOC-DIV-RECV / Cr INV-ASSOC` (`ASSOC-DIV-RECV` auto-seeded if absent); partial or full cash settlements post `Dr Bank/Cash / Cr ASSOC-DIV-RECV` via `POST /api/accounting/associate-investments/<pk>/receive-dividend` with `Idempotency-Key` enforcement and open-receivable tracking.
- **Next Recommended Focus for Technical & Functional Review:**
  1. End-to-end UI verification of partial dividend receipt and `audit_reason` prompts in `AccountingPage.vue` across LTR (`en`) and RTL (`ar`) locales.
  2. Live staging/production smoke check running `python3 manage.py migrate && python3 manage.py audit_orphan_entries --strict`.
