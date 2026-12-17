<!-- erpi-version --> **Working version | إصدار العمل**: `v2.48.1`

## v2.48.1 · مرشح الدمج | Review candidate

اعتمد أحمد المظهر بصرياً على WSL2. تظل تعديلات المظهر المحلية بانتظار التحقق من إدراجها في فرع الدمج. يشمل النطاق توحيد تحميل العقود وبيئة التطوير و[تنسيق الملفات ومزامنة الإصدار](Documentation/Guidance/FILE_FORMATTING.md).

### v2.48.0 · مراجعة التطبيقات والمظهر

الفرع `feature/v2.48.0-visual-experience` قيد المراجعة. المرجع المستقر `v2.47.1`. راجع [نقطة التسليم](docs/checkpoints/CHECKPOINT_V2_48_0.md) و[اختبارات القبول](docs/acceptance/ACCEPTANCE_V2_48_0_AR.md) قبل الدمج.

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

# ERPi_Pro — Active Session Handoff (`SESSION_HANDOFF.md`)

- **Baseline Version:** `v2.35.0` (Verified on PostgreSQL, Tagged & Pushed on `master`, 2026-12-10)
- **Primary Reference:** `AI_HANDOFF.md`
- **Latest Checkpoint:** `docs/checkpoints/CHECKPOINT_V2_34_1.md`
- **Latest Acceptance Report:** `erp-backbone/ACCEPTANCE_V2_35_0_AR.md`
- **Latest Release Notes:** `docs/releases/RELEASE_NOTES_V2_34_1.md`

## Completed Milestones (`v2.30.0` → `v2.35.0`)
- **`v2.30.0` (Priority 18 — `ac6b8c9`):** `IAS 20` Government Grants (`modules/accounting/grants.py`), `IAS 40` Investment Property (`modules/accounting/investment_property.py`), migration `accounting.0040`, and Period-Close Gates #21 (`unamortized_government_grants`) & #22 (`unvalued_investment_properties`).
- **`v2.31.0` (Priority 19 — `9d824c7`):** `IFRS 5` Non-current Assets Held for Sale (`modules/accounting/held_for_sale.py`), `IFRS 9` Hedge Accounting (`modules/accounting/hedge_accounting.py`), migration `accounting.0041`, and Period-Close Gates #23 (`unassessed_held_for_sale_assets`) & #24 (`unassessed_hedge_instruments`).
- **`v2.32.0` (Priority 20 — `0ab1b3f`):** `IFRS 2` Share-based Payment (`modules/accounting/share_based_payment.py`), `IAS 33` Basic & Diluted Earnings Per Share (`modules/accounting/earnings_per_share.py`), migration `accounting.0042`, and Period-Close Gates #25 (`unvested_share_based_payments`) & #26 (`uncomputed_earnings_per_share`).
- **`v2.33.0` (Priority 21 — `312a6b5`):** Full completion of all remaining IFRS/IAS standards (`IAS 28`, `IFRS 3`, `IFRS 8`, `IAS 19` Actuarial Plans, `IAS 24`, `IAS 10`, `IAS 41`, `IFRS 18`), 12 new models (`accounting.0043`), 20 new MFA/idempotent REST APIs, Period-Close Gates #27–#31 (`31` total gates), and full Vue 3 UI (`AccountingPage.vue`) across `14` locales (`2,548` keys).
- **`v2.33.1` (Hotfix & Audit Hardening — `921ae3b`):** Unified `IFRS 18` revenue account filtering (`revenue` + `income`), enforced `require_postable()` across `IFRS 3`, `IAS 19`, and `IAS 41` with mandatory `audit_reason` for zero-impact `POSTED` runs (`accounting.0044`), hardened `IAS 28` equity method (`entry` vs. `distribution_entry`, `IAS 28.38` zero carrying-amount floor & `unrecognized_losses_base`, `ASSOC-DIV-RECV` declared vs. received dividend lifecycle), and added `audit_orphan_entries`.
- **`v2.33.2` (Dividend Lifecycle & GL Integration Gap Hardening — 2026-12-09):** Hardened `IAS 28` declared vs. partial received dividend tracking (`accounting.0045`), ensured gross GL entry creation for offsetting positive/negative associate P&L and biological asset fair-value changes, added explicit account purpose diagnostics to `require_postable()`, decoupled `notes` from `audit_reason`, and upgraded `audit_orphan_entries --strict`.
- **`v2.33.3` (Period Guards, Purpose Mapping & Migration Audit — `061a334`, 2026-12-09):** Enforced open-period date boundaries and blocked dividend cash receipts prior to `declared_date` (`accounting.0046`), introduced `AccountPurposeMapping` with strict account kind/active validation, and added `manage.py audit_associate_dividend_migration` (`133 / 133` tests passing).
- **`v2.33.4` (Receivable Account Lock, DB CheckConstraint & As-Of Multi-Associate Migration Audit — `0748d5f`, 2026-12-09):** Locked `receivable_account` ForeignKey on `AssociateDividendDeclaration` (`accounting.0047`) so cash settlements credit the exact receivable account debited at declaration, added DB `CheckConstraint` (`fin_assoc_div_decl_entry_or_opening_reason_chk`), upgraded `audit_associate_dividend_migration` with point-in-time `--as-of` cutoff balances, mandatory multi-associate `--allocations`, zero-tolerance post-reconciliation checks, and negative diff rejection.
- **`v2.34.0` (Systematic Architectural Conformance Across All 19 Financial Engines — `12bbca4`, 2026-12-10):** Unified all 19 IFRS/IAS financial calculation and posting engines under `FinancialEngine` (`modules/accounting/engine_base.py`), eliminated all raw `Entry.objects.create` bypasses (`agriculture.py`, `business_combinations.py`, `employee_benefits.py`, `equity_associates.py`, `subsequent_events.py`) in favor of `FinancialEngine.post_journal` → `posted_entry` → `write_lines`, standardized pessimistic row-level locking (`select_for_update`) across all 18 posting engines, hardened `audit_associate_dividend_migration --as-of`, and added static AST + PostgreSQL runtime conformance gate (`modules/accounting/test_v234_systematic_conformance.py`).
- **`v2.35.0` (Subledger-to-GL Reconciliation Invariants, `audit_subledger_reconciliation`, & Period-Close Gate #32 — `ccf1d48` / `0d8809f`, 2026-12-10):** Implemented `modules/accounting/subledger_reconciliation.py` covering all 8 financial domains (`ar`, `ap`, `inventory`, `fixed_assets`, `eosb`, `bank_cash`, `associate_investments`, `dividend_receivable`) with base-currency cutoff (`as_of`), `site_id` scoping, `0.01` tolerance, and priority-ordered `_resolve_control_accounts` (`AccountPurposeMapping` → `control=True` & name hints → conflict-filtered fallback codes). Added management command `manage.py audit_subledger_reconciliation` (`--domain`, `--site-id`, `--as-of`, `--tolerance`, `--json`), wired **Period-Close Gate #32** (`subledger_reconciliation_variances`) into `prepayment_audit.py` (**32** total gates), added AST & negative-drift suite `modules/accounting/test_v235_subledger_reconciliation.py` (`9 / 9` passing), and verified **142 / 142** `accounting` tests on PostgreSQL (`erp-backbone/ACCEPTANCE_V2_35_0_AR.md`).
- **`v2.34.1` (Conformance Verification Hardening, Canonical L1–L3 Lock Hierarchy & PostgreSQL Concurrency Stress Gate — 2026-12-10):** Formalized canonical `L1` (`Ledger`) → `L2` (domain records) → `L3` (`Account` by `id` + `Entry`/`EntryLine`) lock ordering in `engine_base.py`, resolved an `AB-BA` lock inversion in `provisions.record_provision_movement`, enforced AST lock-order checks across all 21 `FinancialEngine` modules, added runtime conformance tests for all 5 retrofitted engines (`IAS 10`, `IAS 41`, `IFRS 3`, `IAS 19`, `IAS 28`) plus legacy backward-compatibility smoke tests, and verified a 3-thread concurrent PostgreSQL transaction stress test (`IFRS 3` + `IAS 28` + `IFRS 16`) with zero deadlocks and zero orphans.
- **Verification Status:** `147 / 147` accounting & sales tests passing on PostgreSQL `127.0.0.1:5432` (`Ran 147 tests ... OK`, including `v2.34.1` conformance & concurrency gate `11 / 11` and `v2.33.1`–`v2.33.4` acceptance suite `23 / 23`), `32 / 32` module contracts passing (`audit_modules`), `audit_orphan_entries --strict` clean (`0` orphans), `makemigrations --check --dry-run` clean (`No changes detected`), `check:i18n` (`2,548` keys × `14` locales), `vue-tsc --noEmit`, and `vite build` verified.
