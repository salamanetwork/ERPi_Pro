## v2.47.1 — Financial integrity and automation hardening (review candidate)

Base master 9d2146dbe. Branch fix/v2.47.1-financial-hardening. Pending WSL acceptance.
- Custom reports enforce site grants, active ledger currency, historical activity and cost center filtering. Movement columns, P&L result and paginated Arabic-capable PDF.
- Portal statements separate currencies, omit voids, resolve translated names and use supplier document properties.
- Automation scopes BI events and delivery history, reuses validated transport and leases webhook retries.
- 43 additional tests authored. See docs/checkpoints/CHECKPOINT_V2_47_1.md for evidence and outstanding checks.

## v2.47.0 Official Release — Scheduled Automation, HMAC Webhooks, Unified Self-Service Portal & Custom Financial Report Builder (2026-12-16)
- **Branch, Tag & .erp-release:** master | v2.47.0 | .erp-release: 2.47.0
- **Key Deliverables:**
  - **Automation Scheduler & BI Real-Time Alerts (backbone, automation, bi_analytics):** Bridged erp_dispatch_outbox to the automation rule dispatcher, added ScheduledAutomationJob (hourly/daily/weekly/monthly) with /api/automation/schedules and /api/automation/schedules/run-due, and added live threshold evaluation at /api/bi/thresholds/evaluate.
  - **Signed Outbound Webhooks & Dead-Letter Queue (modules/automation):** Added WebhookSubscription and WebhookDeliveryLog with HMAC-SHA256 X-ERPi-Signature signing, SSRF-safe destination resolution, exponential backoff retries, and dead-letter recovery (/api/automation/webhooks, /api/automation/webhooks/deliveries).
  - **Unified Self-Service Portal (modules/public_identity, modules/hr, frontend/src/HrPage.vue):** Expanded external self-service records to cover customer statements, purchase orders, supplier invoices, and supplier prepayments, and introduced Employee Self-Service APIs and Vue UI for leave requests, balances, and payslips.
  - **Custom Financial Report Builder & Multi-Format Export (modules/accounting, frontend/src/ReportsPage.vue):** Added CustomReportTemplate (migration 0055_customreporttemplate) with account kind/prefix filtering and native JSON, UTF-8-SIG CSV, OOXML XLSX, and PDF 1.4 exporters.
  - **Verification & Build:** manage.py check clean, 34 module contracts verified, 2,581 paired i18n keys across 14 locales, vue-tsc --noEmit clean, and vite build (902 modules) passing.
- **Canonical Docs:** docs/releases/RELEASE_NOTES_V2_47_0.md | docs/checkpoints/CHECKPOINT_V2_47_0.md | erp-backbone/ACCEPTANCE_V2_47_0_AR.md | docs/acceptance/ACCEPTANCE_V2_47_0_AR.md

---
## v2.46.0 Official Release — Executive BI & Workflow Automation Modules (2026-12-16)
- **Branch, Tag & `.erp-release`:** `master` | `v2.46.0` | `.erp-release`: `2.46.0`
- **Key Deliverables:**
  - **Executive BI & Cash Flow Forecasting (`modules/bi_analytics`):** Real-time liquidity & MTD profitability KPIs, 30/60/90-day cash flow forecast across open AR invoices, AP supplier invoices, and IFRS 16 lease schedules, site-to-site benchmarking, threshold breach alerts (`OutboxEvent`), snapshot capture, CSV export, and Vue 3 dashboard (`modules/bi_analytics/ui/ModulePage.vue`).
  - **Workflow Automation & Smart Rules (`modules/automation`):** Safe JSON predicate evaluator (`evaluate_predicate`), idempotent event dispatcher (`dispatch_event`) with chain-depth loop prevention, permitted actions (`notice`, `task`, `emit_event`), dry-run/live rule trigger simulator, execution audit logs, and Vue 3 studio (`modules/automation/ui/ModulePage.vue`).
  - **Verification & Build:** `6/6` module tests passing (`bi_analytics` + `automation`), `2,569` paired i18n keys across `14` locales (`en.json` & `ar.json` updated), `vue-tsc --noEmit` clean, and `vite build` (`902` modules) passing.

---

## v2.45.0 Official Release — Complete 100% Frontend UI Standardization (`v2.39.0` – `v2.45.0`) (2026-12-15)
- **Branch, Tag & `.erp-release`:** `master` (`460f4c0`) | `v2.45.0` | `.erp-release`: `2.45.0`
- **Key Deliverables (`v2.39.0` → `v2.45.0`):**
  - **Unified `.section-tabs` Architecture:** Standardized top-level tab navigation across Accounting (`v2.39.0`), Payables & Budgeting (`v2.40.0`), Purchasing/Sales/Orders (`v2.41.0`), Inventory/Supply/HR/Maintenance/Assets (`v2.42.0`), Projects/Manufacturing/CRM/Helpdesk/Marketing (`v2.43.0`), Admin/Audit/Reports/Inbox/Notifications (`v2.44.0`), and Gateway/Platform/Detail views (`v2.45.0`).
  - **Unified Page Size (`10`) & Instant Fuzzy Search (`fuzzyMatches`):** Standardized default pagination to `10` rows and integrated instant client-side token/subsequence filtering across all `TableToolbar` and `DataTable` views.
  - **IFRS/IAS Financial UI Panels (`v2.39.0`):** Added frontend workflows for `IAS 34` Interim Reporting, `IFRS 7` Financial Instruments Disclosures, `IFRS 13` Fair Value Measurements, and `18`-invariant Subledger Reconciliation (`v2.38.1` — `261 / 261` tests passing).
- **Verification:** `npm run check:i18n` (`2,569` keys × `14` locales), `vue-tsc --noEmit`, and `vite build` (`896` modules) PASS.
- **Canonical Docs:** `erp-backbone/ACCEPTANCE_V2_45_0_AR.md` | `docs/checkpoints/CHECKPOINT_V2_45_0.md` | `docs/releases/RELEASE_NOTES_V2_45_0.md`

---

## v2.38.0 Official Release — Verified Accounting Closure (`RL73`–`RL81`), BS `3900` Share Capital & `IAS 34` / `IFRS 7` / `IFRS 13` (2026-12-15)
- **Branch, Tag & `.erp-release`:** `master` (`65c5ffa`) | `v2.38.0` | `.erp-release`: `2.38.0`
- **Key Deliverables (`RL73`–`RL81`):**
  - **Subscription Subledger Parity (`RL73`):** Merged `SubscriptionGLPosting` into subledger reconciliation invariants `#9` (`deferred_revenue`) and `#10` (`sales_vat_output`) (`modules/accounting/subledger_reconciliation.py`, `test_v2380_rl73_subscription_reconciliation.py`).
  - **`seed_demo.py` Sales & VAT Backing:** Backed seeded revenue and output VAT entries with canonical `sales.Document` records and audited posting events, achieving `CLEAN (18/18)` subledger parity on fresh installs (`backbone/management/commands/seed_demo.py`, `test_v2380_seed_demo_sales_backing.py`, `test_v2351_prevention_guard.py`).
  - **Balance Sheet `3900` Share Capital Disclosure (`IAS 1.79(a)`):** Added `disclosures.share_capital` linked to account `3900` in `build_comparative_balance_sheet` (`modules/accounting/comparative_statements.py`, `test_v2380_bs_share_capital.py`).
  - **Interim Reporting, Financial Instruments & Fair Value (`IAS 34`, `IFRS 7`, `IFRS 13`):** Added `interim_reporting.py`, `financial_instruments_disclosure.py`, `fair_value.py` (`FairValueMeasurement`, migration `0054_v2380_task_c_ifrs13_fair_value`), and REST endpoints `/api/accounting/ias34-interim-report`, `/api/accounting/ifrs7-disclosures`, and `/api/accounting/ifrs13-fair-value` (`test_v2380_task_c_ias34_ifrs7_ifrs13.py`).
- **Verification:** **249 / 249 PASS** (`modules/accounting`), `CLEAN (18/18)` (`Variance: 0.00`) on fresh `seed_demo`, and `No changes detected` on `makemigrations --check --dry-run`.
- **Canonical Docs:** `erp-backbone/ACCEPTANCE_V2_38_0_AR.md`

---

## v2.35.5 Official Release — Control-Account Guard Hardening, `AccountPurposeMapping` Auto-Promotion & Share Capital `3900` (2026-12-12)
- **Version & `.erp-release`:** `2.35.5`
- **Key Deliverables (`Tasks A–D`):**
  - Enforced `RL32`–`RL41` control-account and `opening_balance_source` guards (`signals.py`, `services.py`) and eliminated all `Entry`/`Line` `.bulk_create()` calls in `modules/accounting/` with AST enforcement (`test_v2355_seed_guard.py`).
  - Hardened `AccountPurposeMapping` validation with automatic `Account.control = True` promotion (`sync_control_account_mappings`, `test_v2355_task_b_purpose_mappings.py`) and retained `2100` (`GRNI`) in `CONTROL_ACCOUNT_CODES` while excluding `1400`.
  - Provisioned `3900` (`Share Capital`) via `accounting.0050_v2355_share_capital` and migrated `seed_demo.py` initial capital postings to `posted_entry(..., kind="opening_balance", opening_balance_source="seed_demo_initial_capital")`.
- **Live Verification (`Ledger ID: 1`):** `CLEAN 8/8` (`Variance: 0.00`), `0` orphan entries (`--strict`), `No changes detected` on `makemigrations --check --dry-run`.
- **Canonical Docs:** `docs/releases/RELEASE_NOTES_V2_35_5.md` | `docs/checkpoints/CHECKPOINT_V2_35_5.md` | `docs/acceptance/ACCEPTANCE_V2_35_5_AR.md`

---

## v2.35.2 — Official Period Closes (2026-09, 2026-10, 2026-11), Gate 32 Parity & 193/193 Test Verification (2026-12-11)

### Key Accomplishments & Governance Milestones
- **Sequential Period Closes Executed (`Ledger ID: 1`):**
  - **`2026-09` (`Period ID: 6`):** Closed at `2026-12-11T17:07:35.108880+00:00` (`PeriodCloseAuditLog ID: 1`, `warnings_count: 3`, `ack: True`) after legacy bank opening tranche alignment (`V2351-OPEN`).
  - **`2026-10` (`Period ID: 1`):** Closed at `2026-12-11T17:16:29.536794+00:00` (`PeriodCloseAuditLog ID: 2`, `warnings_count: 1`, `ack: True`) with posted **IAS 19 EOSB** runs (`IDs: 2..5`, `330,528.98`) and **UAE Corporate Tax** return (`ID: 1`).
  - **`2026-11` (`Period ID: 2`):** Closed at `2026-12-11T17:28:11.577586+00:00` (`PeriodCloseAuditLog ID: 3`, `warnings_count: 1`, `ack: True`) with posted **IAS 19 EOSB** runs (`IDs: 6..9`, cumulative `340,241.73`), **UAE Corporate Tax** return (`ID: 2`), and **IAS 2 Inventory NRV** valuation run (`ID: 1`, net inventory `805,321.25`).
- **Active Open Period (`2026-12` / `Period ID: 8`):** Verified `can_close: True`, `blockers_count: 0`, and live **Gate 32** parity `CLEAN 8/8` (`bank_cash: 2,876,815.00`, `inventory: 838,373.75`, `eosb: 340,241.73`, `variance: 0.00`).
- **Gate 32 Subledger Reconciliation (`audit_subledger_reconciliation`):** Verified `CLEAN 8/8` (`Variance: 0.00`) across all cut-off dates (`2026-09-30`, `2026-10-31`, `2026-11-30`, and current open state).
- **Automated Regression & Conformance Suite:** **193 / 193 tests PASS (`OK`)** — `151` Accounting & Gate 32 unit tests (`283.42s`) + `42` Inventory NRV & HR EOSB tests (`95.17s`).

---

# Changelog

## `v2.35.0` — 2026-12-10
- **Subledger-to-GL Reconciliation Invariants Across 8 Financial Domains, `audit_subledger_reconciliation`, & Period-Close Gate #32:**
  - **8 Subledger-to-GL Reconciliation Invariants (`modules/accounting/subledger_reconciliation.py`):** Implemented deterministic base-currency reconciliation checks with `as_of` point-in-time cutoff, `site_id` scoping, and `0.01` tolerance across Accounts Receivable (`ar`), Accounts Payable (`ap`), Inventory Cost Layers (`inventory`), Fixed Assets Net Book Value (`fixed_assets`), IAS 19 Employee End-of-Service Benefits (`eosb`), Bank & Cash Reconciliation (`bank_cash`), IAS 28 Associate Investments (`associate_investments`), and IAS 28 Uncollected Dividend Declarations (`dividend_receivable`).
  - **Priority-Ordered Control Account Resolution (`_resolve_control_accounts`):** Enforced strict resolution precedence (`extra_accounts` → `AccountPurposeMapping` → `control=True` & domain name hints → conflict-filtered fallback codes) to prevent cross-domain account collisions in customized charts of accounts.
  - **Audit Management Command & Period-Close Gate #32 (`audit_subledger_reconciliation.py`, `prepayment_audit.py`):** Added `python3 manage.py audit_subledger_reconciliation` (`--domain`, `--site-id`, `--as-of`, `--tolerance`, `--json`) and wired Gate #32 (`subledger_reconciliation_variances`) into period-close readiness checks (bringing active period-close gates to **32**).
  - **AST Guard, Negative Drift Suite, & Full Regression (`test_v235_subledger_reconciliation.py`):** Added 9 acceptance/AST/negative-drift tests and updated legacy close-gate assertions, passing **142 / 142** `accounting` tests on PostgreSQL (`ACCEPTANCE_V2_35_0_AR.md`).

## `v2.34.1` — 2026-12-10
- **Conformance Verification Hardening, Canonical `L1 → L2 → L3` Lock Hierarchy (`AB-BA` Fix) & Multi-Threaded PostgreSQL Concurrency Stress Gate:**
  - **Canonical Lock Hierarchy & `provisions.py` Fix (`engine_base.py`, `provisions.py`):** Formalized deterministic `L1` (`Ledger`) → `L2` (domain records) → `L3` (`Account` by `id` + `Entry`/`EntryLine`) lock acquisition order and resolved an `AB-BA` lock inversion in `provisions.record_provision_movement` by acquiring `ledger_lock` prior to `ProvisionCase.objects.select_for_update()`.
  - **AST Lock-Order Gate & 21-Engine Registry Parity (`test_v234_systematic_conformance.py`):** Added static AST enforcement verifying that every posting engine acquires `L1` before `L2` and routes all GL creation through `FinancialEngine.post_journal` with zero raw `Entry.objects.create` calls.
  - **Expanded Runtime & PostgreSQL Concurrency Suite (`test_01`–`test_11`):** Added 3-way `AccountPurposeMapping` resolution tests, runtime conformance tests for `IAS 10`, `IAS 41`, `IFRS 3`, `IAS 19`, and `IAS 28`, legacy backward-compatibility smoke checks (`v2.21`–`v2.32`), and a 3-thread concurrent PostgreSQL transaction stress test (`IFRS 3` + `IAS 28` + `IFRS 16`), passing **11 / 11** conformance tests and **147 / 147** `accounting` + `sales` regression tests with `0` orphan entries and `32 / 32` module contracts.

## `v2.34.0` — 2026-12-10
- **Systematic Architectural Conformance Across All Financial Engines (`engine_base.py`):**
  - Unified all IFRS/IAS financial calculation and posting engines under `FinancialEngine`, eliminated raw `Entry.objects.create` bypasses in `agriculture.py`, `business_combinations.py`, `employee_benefits.py`, `equity_associates.py`, and `subsequent_events.py`, standardized pessimistic row-level locking (`select_for_update`) across all posting engines, hardened `audit_associate_dividend_migration --as-of`, and verified **139 / 139** tests on PostgreSQL.

## `v2.33.4` — 2026-12-09
- **Declaration Receivable Account Lock, DB CheckConstraint Integrity & Point-in-Time Multi-Associate Migration Audit (`accounting.0047`):**
  - **Locked Declaration Receivable Account (`models.py`, `equity_associates.py`, `accounting.0047`):** Added `receivable_account` ForeignKey on `AssociateDividendDeclaration` so each declaration persists the exact receivable account debited at declaration time (`AccountPurposeMapping` or fallback `ASSOC-DIV-RECV`), and enforced `receive_associate_distribution` to credit `decl.receivable_account` exclusively upon cash receipt.
  - **Database-Level CheckConstraint (`fin_assoc_div_decl_entry_or_opening_reason_chk`):** Enforced at the schema level that every `AssociateDividendDeclaration` carries either a posted `declaration_entry` or a non-empty `audit_reason` for migrated opening balances.
  - **Point-in-Time (`--as-of`) & Explicit Multi-Associate (`--allocations`) Migration Audit (`audit_associate_dividend_migration.py`):** Calculated subledger balances strictly as of `--as-of` (`declarations <= as_of` minus `receipts <= as_of`), mandated explicit `--allocations` when multiple associates exist, enforced zero-tolerance post-reconciliation verification, and rejected negative diffs (`GL < Subledger`).
  - **Verification (`test_v2334_dividend_asof_and_receivable_lock.py`):** Verified **136 / 136** passing tests across `accounting` and `sales` (`23 / 23` across `v2.33.1`–`v2.33.4`), `32 / 32` passing module contracts, `0` orphan entries (`--strict`), and `No changes detected` on `makemigrations --check --dry-run`.

## `v2.33.3` — 2026-12-09
- **Strict Period Guards, `AccountPurposeMapping`, Account Kind Validation & Associate Dividend Migration Audit (`accounting.0046`):**
  - **Period Boundary & Chronological Receipt Guards (`equity_associates.py`):** Enforced open accounting period validation for dividend declarations and cash receipts, and rejected receipts dated earlier than `declared_date`.
  - **Account Purpose Mapping & Account Kind Checks (`models.py`, `services.py`, `accounting.0046`):** Added `AccountPurposeMapping` to bind custom postable accounts to standard purposes (`associate_dividend_receivable`) with strict account `kind` and active status checks.
  - **Dividend Migration Audit Command (`audit_associate_dividend_migration.py`, `test_v2333_period_account_and_migration.py`):** Added opening-balance reconciliation command and 4 acceptance tests; verified **133 / 133** tests passing across `accounting` and `sales`.

## `v2.33.2` — 2026-12-09
- **Dividend Lifecycle Hardening & GL Integration Gap Closure (`accounting.0045`):**
  - **IAS 28 Dividend Lifecycle & Partial Receipt Tracking (`equity_associates.py`, `models.py`, `views.py`, `accounting.0045`):** Hardened declared vs. received associate dividend accounting (`ASSOC-DIV-RECV`), tracking partial cash collections, remaining receivable balances, and idempotent dividend receipt entries (`POST /api/accounting/associate-investments/<pk>/receive-dividend`).
  - **Multi-Entity / Multi-Asset Opposite-Sign GL Posting (`equity_associates.py`, `agriculture.py`):** Prevented netting/suppression of GL journal entries when multiple associates or biological assets record offsetting positive and negative period changes (`+X` and `-X`), guaranteeing full gross journal line creation.
  - **Strict Postable Account & Audit Reason Hardening (`services.py`, `business_combinations.py`, `employee_benefits.py`, `agriculture.py`, `audit_orphan_entries.py`):** Rejected inactive or non-postable accounts with explicit account purpose diagnostics (`require_postable()`), decoupled `notes` from `audit_reason` so narrative notes never bypass zero-impact audit justification, and upgraded `audit_orphan_entries --strict` to detect both non-zero orphan runs and zero-impact runs lacking `audit_reason`.
  - **Acceptance & Regression Verification (`test_v2332_gl_integration_gaps.py`):** Added 6 targeted HTTP/GL gap tests (`test_01`–`test_06`); verified **129 / 129** tests passing across `accounting` and `sales`, `audit_orphan_entries --strict` (`0` orphans), `audit_modules` (`32/32` contracts), and `makemigrations --check --dry-run` (`No changes detected`).

## `v2.33.1` — 2026-12-08
- **Hotfix & Audit Hardening — IFRS 18 Revenue Completeness, Mandatory GL Posting Guard (`require_postable`), IAS 28 Equity Method Entry Separation & Loss Cap (`IAS 28.38`), and `audit_orphan_entries`:**
  - **IFRS 18 Income Statement Revenue Completeness (`ifrs18_presentation.py`):** Unified account kind filtering to include both `kind="revenue"` (used by `sales` invoicing and `IFRS 15`) and legacy `kind="income"` alongside `kind="expense"`, preventing operational sales revenue from being omitted from Operating Profit and Net Profit.
  - **Eliminated Silent `POSTED` State Without GL Entries (`services.py`, `business_combinations.py`, `employee_benefits.py`, `agriculture.py`, `accounting.0044`):** Enforced `require_postable()` across `IFRS 3`, `IAS 19`, and `IAS 41` engines (`HTTP 409` on missing/non-postable accounts), required explicit `audit_reason` for zero-impact `POSTED` runs, and preserved `BiologicalAsset.carrying_amount` on failed postings.
  - **IAS 28 Equity Method Separation, Loss Floor (`IAS 28.38`), & Dividend Lifecycle (`equity_associates.py`, `views.py`, `accounting.0044`):** Split profit/loss share (`entry`) from distributions (`distribution_entry`) even when equal (`+40k / -40k`), clamped `carrying_amount` at zero with `unrecognized_losses_base` carryforward/recovery, and separated `declared` dividends (`ASSOC-DIV-RECV`) from cash receipt (`POST /api/accounting/associate-investments/<pk>/receive-dividend`).
  - **Post-Hoc Audit Command & Verification (`audit_orphan_entries.py`, `test_v2331_gl_integration.py`):** Added `python3 manage.py audit_orphan_entries` and 10 acceptance/static-guard tests; verified **123 / 123** tests passing across `accounting` and `sales`, `0` orphan entries, and `makemigrations --check --dry-run` clean.

## `v2.33.0` — 2026-12-08
- **Priority 21 — Complete Remaining IFRS/IAS Suite (`IAS 28`, `IFRS 3`, `IFRS 8`, `IAS 19`, `IAS 24`, `IAS 10`, `IAS 41`, `IFRS 18`) and Period-Close Gates #27–#31:**
  - **Investments in Associates & Joint Ventures (`IAS 28`):** Added `AssociateInvestment` and `AssociateEquityMethodRun` (`accounting.0043`, `modules/accounting/equity_associates.py`) for equity-method share of profit/loss and dividend carrying-amount roll-forwards, wired to **Period-Close Gate #27** (`unprocessed_associate_investments`).
  - **Business Combinations & Goodwill (`IFRS 3`):** Added `BusinessCombination` (`accounting.0043`, `modules/accounting/business_combinations.py`) computing goodwill or bargain purchase gain on acquisition and posting opening acquisition entries, wired to **Period-Close Gate #28** (`unposted_business_combinations`).
  - **Operating Segments (`IFRS 8`):** Added `OperatingSegment` (`accounting.0043`, `modules/accounting/segment_reporting.py`) with segment revenue, expense, operating profit/loss, assets, and liabilities reporting (`GET /api/accounting/periods/<pk>/segment-report`).
  - **Employee Benefits & Actuarial Plans (`IAS 19`):** Added `ActuarialBenefitPlan` and `EmployeeBenefitValuationRun` (`accounting.0043`, `modules/accounting/employee_benefits.py`) reconciling defined-benefit obligations, service/interest costs, and OCI actuarial gains/losses with HR EOSB accruals, wired to **Period-Close Gate #29** (`unvalued_employee_benefits`).
  - **Related Party Disclosures (`IAS 24`):** Added `RelatedParty` and `RelatedPartyTransaction` (`accounting.0043`, `modules/accounting/related_parties.py`) tracking KMP, parent, subsidiary, and associate transactions, balances, and arm's-length disclosures (`GET /api/accounting/periods/<pk>/related-party-disclosures`).
  - **Events After the Reporting Period (`IAS 10`):** Added `SubsequentEvent` (`accounting.0043`, `modules/accounting/subsequent_events.py`) classifying adjusting vs. non-adjusting post-period events with resolution workflow (`POST /api/accounting/subsequent-events/<pk>/resolve`), wired to **Period-Close Gate #30** (`unresolved_adjusting_events`).
  - **Agriculture & Biological Assets (`IAS 41`):** Added `BiologicalAsset` and `BiologicalAssetValuationRun` (`accounting.0043`, `modules/accounting/agriculture.py`) measuring livestock and crops at fair value less costs to sell (`FVLCD`), wired to **Period-Close Gate #31** (`unvalued_biological_assets`).
  - **Primary Financial Statements & MPMs (`IFRS 18`):** Added `ManagementPerformanceMeasure` (`accounting.0043`, `modules/accounting/ifrs18_presentation.py`) presenting Operating, Investing, and Financing categories with Management Performance Measure (`MPM`) reconciliations (`GET /api/accounting/periods/<pk>/ifrs18-statement`).
  - **Frontend UI, 14-Locale i18n & Full Verification:** Added 8 dedicated standard tabs and workflows in `AccountingPage.vue`, synchronized `2,548` keys across all `14` locales (`+139` keys), and passed **99 / 99** accounting unit tests (`test_v233_all_remaining_ifrs_ias.py`), `vue-tsc --noEmit`, `vite build`, and `makemigrations --check --dry-run`.

## `v2.24.0` — 2026-12-06
- **Priority 12 — Cash Flow Statement (`IAS 7`), VAT Return & Tax Audit Pack (Period-Close Gate #10), and Multi-Entity Consolidation (`IFRS 10`):**
  - Added indirect-method `IAS 7` Cash Flow Statement (`GET /api/accounting/reports/cash-flow`) with non-cash adjustments, working-capital deltas, investing/financing breakdown, opening/closing cash reconciliation, prior-period comparison, and `UTF-8-SIG` CSV export.
  - Added `TaxReturnFiling` (`accounting` migration `0033`), 5-box UAE/GCC VAT Return report (`GET /api/accounting/reports/vat-return`), filing workflow (`GET/POST /api/accounting/vat-filings`, `POST .../submit`), and **Period-Close Gate #10** (`unfiled_period_vat_return`).
  - Added `IntercompanyEliminationRule` (`accounting` migration `0033`), rule management APIs (`GET/POST /api/accounting/intercompany-rules`, `DELETE .../<pk>`), and 3-column `IFRS 10` Consolidated Statements (`GET /api/accounting/reports/consolidation`) across Income Statement and Balance Sheet with reciprocal balance checks and CSV export.
  - Updated `AccountingPage.vue`, synchronized `2,409` paired translation keys across all `14` locales, refreshed bilingual screenshots, and passed **74/74** accounting tests (**91/91** cross-module + contract tests, `32/32` contracts).

## [2.34.0] - 2026-12-10
### Added
- Unified `FinancialEngine` base architecture (`modules/accounting/engine_base.py`) governing all 19 IFRS/IAS financial calculation and posting engines.
- Static AST and PostgreSQL runtime conformance gate (`modules/accounting/test_v234_systematic_conformance.py`) enforcing zero raw `Entry.objects.create` calls, pessimistic row-level locking (`select_for_update`), and period/account posting guards.
- Arabic engineering acceptance certificate (`ACCEPTANCE_V2_34_0_AR.md`).

### Changed
- Retrofitted `agriculture.py`, `business_combinations.py`, `employee_benefits.py`, `equity_associates.py`, and `subsequent_events.py` to route all GL entries through `FinancialEngine.post_journal` -> `posted_entry` -> `write_lines`.
- Standardized pessimistic row-level locking across all posting financial engines (`borrowing_costs.py`, `corporate_tax.py`, `deferred_tax.py`, `hedge_accounting.py`, `ifrs15_contracts.py`, `impairment.py`, `leases.py`).
- Hardened `audit_associate_dividend_migration` with `--as-of` support.

## [v2.23.0] - 2026-12-06
- Added `accounting` migration `0032` for IAS 38 / IFRS 15 Amortization Schedules (`amortization.py`), 9th period-close gate (`unposted_period_amortization`), and IAS 1 Comparative Financial Statements with Budget Variance (`comparative_statements.py`).

## [v2.22.0] - 2026-12-06

### Added
- **Fixed-Asset Disposal & Derecognition (`IAS 16.67–72`, `assets.0007`, `POST /api/assets/<pk>/dispose`):** Added disposal tracking fields (`disposal_date`, `disposal_type`, `disposal_proceeds`, `disposal_gain_loss`, `disposal_entry_id`, `disposal_notes`), idempotent composite `asset_disposal` journal posting (`ACCUM-DEPR`, `FIXED-ASSETS`, `ASSET-DISPOSAL-GAIN` / `ASSET-DISPOSAL-LOSS`), `AssetProfile.state = "retired"` transition, and pre-disposal unposted depreciation guardrails (`409 finance_asset_unposted_depreciation_before_disposal`).
- **Fixed-Asset Register & Roll-Forward Schedule (`IAS 16.73(e)`, `GET /api/accounting/reports/asset-register`):** Added per-asset and grouped (`site` / `category`) cost and accumulated depreciation roll-forward schedule, automated General Ledger reconciliation against `FIXED-ASSETS` and `ACCUM-DEPR`, and `UTF-8-SIG` CSV export (`86/86` tests and `32/32` contracts passing).

## [v2.21.1] - 2026-12-06

### Added
- **Supplementary Delta Depreciation Runs & IAS 16.55 Available-for-Use Date (`accounting.0031`, `assets.0006`):** Replaced single-run uniqueness on `DepreciationRun` with `run_sequence` to support supplementary depreciation runs for late-added assets, and added `available_for_use_date` on `Asset` as the depreciation commencement baseline per IAS 16.55.
- **Strict Account Kind Validation & Prospective Estimate Recalculation (`depreciation.py`, `assets/views.py`):** Validated `Account.kind` (`expense` / `asset`) with HTTP `409` (`finance_depreciation_account_kind_mismatch`), absorbed final-month rounding residuals into `salvage_value`, and recalculated future depreciation prospectively on `useful_life_months` or `salvage_value` updates without altering historical journal entries per IAS 16.61 (`84/84` tests and `32/32` contracts passing).

## [v2.21.0] - 2026-12-06

### Added
- **Automated Fixed-Asset Straight-Line Depreciation Engine (`assets`, `accounting`):** Extended `Asset` with `depreciation_method`, `useful_life_months`, `salvage_value`, `depreciation_start_date`, `accumulated_depreciation`, and `last_depreciated_on` (`0005_asset_depreciation_fields`), plus `DepreciationRun` and `DepreciationRunLine` (`0030_depreciationrun_depreciationrunline_and_more`) with unique `(ledger, period)` enforcement and idempotent `once()` posting (`DEPR-EXP` / `ACCUM-DEPR` grouped by site).
- **Period-Close Readiness Gate & Depreciation Endpoints (`accounting`):** Added `unposted_period_depreciation` check to `evaluate_period_close_readiness`, along with `GET /api/accounting/periods/<pk>/depreciation-preview`, `POST /api/accounting/periods/<pk>/depreciation-run`, and `GET /api/accounting/periods/<pk>/depreciation-runs`.
- **Asset Depreciation UI, 14-Locale i18n & Integration Tests (`AssetDetailPage.vue`, `AccountingPage.vue`):** Added depreciation configuration and Net Book Value summary on `AssetDetailPage.vue`, batch preview/posting controls on `AccountingPage.vue`, synchronized all 14 locale JSON files and `errors.json`, and added end-to-end integration tests (`test_asset_depreciation_close.py`).

## [v2.20.22] - 2026-12-06

### Added
- **Period Close Governance Policies (`accounting`):** Added ledger-scoped governance settings (`require_override_reason`, `min_governance_reason_length`, `enforce_reopen_sod`, `emit_governance_outbox_alerts`) via migration `0029_period_governance_policies` and `GET/POST /api/accounting/periods/governance-policy`.
- **Reopen Segregation of Duties (SoD) & Outbox Alerts (`accounting`):** Blocked period closers from reopening their own closed periods when `enforce_reopen_sod=True` (`403 finance_reopen_sod_violation`), enforced minimum justification lengths (`400 finance_override_reason_required`), and emitted `OutboxEvent` alerts (`period.warning_override`, `period.reopened`).
- **Governance Policy UI & 14-Locale i18n (`AccountingPage.vue`, `errors.json`, `locales/*.json`):** Added the **Period close governance policies** configuration panel in `AccountingPage.vue` and synchronized `2,250` paired translation keys across all 14 locales (**62/62** accounting tests passing).

## [v2.20.20] - 2026-12-06

### Fixed
- **Historical Rate Prepayment Consumption in `prepay_apply` (`sales`):** Consumed `CustomerPrepaymentAllocation` reserved tranches strictly at their historical prepayment exchange rates instead of falling back to proportional invoice carrying-base allocation (eliminating the `7.80 AED` multi-rate residual discrepancy and ensuring `0.00 AED` `FX-REALIZED` during `prepay_apply`).
- **Control Account Naming Consistency (`docs`):** Updated remaining `AR-PREPAY` reference in `docs/guides/FX_IAS21_COMPLETE_GUIDE.md` to canonical `SALES-PREPAY`.
- **Period-Close Warning Acknowledgment (`supply`):** Passed `acknowledge_warnings: True` in `SupplyTests.test_split_shipment_and_posting_queue` to satisfy period-close readiness governance checks.

### Added
- **Apply Order-Reversal Invariance Test (`sales`):** Added `test_ifric22_multi_prepayment_apply_order_reversal_invariance` confirming identical `1,110.00 AED` open AR and zero apply-time FX regardless of prepayment application order (`$300@3.68` then `$400@3.65` vs `$400@3.65` then `$300@3.68`), with **487/487** cross-module tests passing.

## [v2.20.7] - 2026-12-04

### Fixed
- **Prepayment Carrying Amount Isolation (`accounting`):** Added `prepayment_carrying_amount` on `SupplierPrepaymentApplication` (`0026_supplierprepaymentapplication_carrying_amount`) with proportional multi-invoice backfill so remaining `AP-PREPAY` carrying balances debit actual prepayment outflows rather than invoice liability base amounts across differing FX rates (resolving the 367 vs 370 AED partial-application + full-refund drift).
- **Strict Multi-Site Scoping in Prepayment Audit CLI (`accounting`):** Separated `--site-id` and `--site-name` in `prepayment_audit.py` and `audit_prepayment_allocations`, rejected empty/whitespace site filters, and required explicit `--all-sites` authorization before cross-site `--repair` execution.

### Added
- **Three-Way Orphan FX Reconciliation (`audit_orphan_fx`):** Upgraded `audit_orphan_fx` to cross-verify GL `AP-PREPAY` net balances, sub-ledger prepayment carrying balances, and application/refund counterpart FX parity (`three_way_gl_drift`, `counterpart_fx_drift`).
- **Acceptance & Regression Coverage (`accounting`):** Added `test_partial_application_different_rates_then_full_refund_clears_ap_prepay`, `test_audit_orphan_fx_three_way_prepayment_reconciliation`, and strict site-scoping CLI tests.

## [v2.19.2] - 2026-12-02

### Added
- **Partial & Full Supplier Prepayment Refunds (`accounting`, `PayablesPage.vue`):** Added `SupplierPrepaymentRefund` model (`0021_supplierprepaymentrefund`) and `POST /api/ap/prepayments/<int:pk>/refund` supporting partial or full foreign-currency refunds, selectable bank/cash asset accounts (`bank_account_id`), and automatic IAS 21 realized FX gain/loss posting (`FX-REALIZED`) when refund exchange rates differ from historical prepayment rates.
- **Prepayment Metadata Editing & Void Reversal (`accounting`, `PayablesPage.vue`):** Added `PATCH /api/ap/prepayments/<int:pk>` (`edit_prepayment`), `POST /api/ap/prepayments/<int:pk>/reverse` (`reverse_prepayment`), and optional `purchase_order_id` linkage (`0020_supplierprepayment_po_and_reversal`).
- **Prepayment Validation Error Messages & i18n (`errors.json`, `locales/*.json`):** Added explicit localized error translations across all 9 locales (2075 synchronized keys) for prepayment date, lock, duplicate reference, and balance validations.

### Fixed
- **Zero-Orphan Base Residual on Fully Settled/Refunded Prepayments:** Clamped `remaining_amount` in `serialize_prepayment` to `0.00` once `remaining_transaction_amount <= 0` so multi-rate applications and refunds leave zero residual base balance.

## [v2.19.1] - 2026-12-02

### Fixed
- **IFRIC 22 Non-Monetary Prepayment Measurement (`sales`, `accounting`):** Measure covered portions of foreign-currency customer and supplier invoices at the historical prepayment exchange rate (FIFO) per IFRIC 22 para 8–9, eliminating orphaned base-currency residuals (e.g., 30.00 AED) upon full settlement.
- **Zero-Orphan Settlement Invariant (`FC == 0` ⇔ `AED == 0`):** Clamp final base-currency allocation in `prepay_apply`, `receipt`, `credit`, and AP `apply_prepayment` to the exact remaining carrying base amount of the invoice.

### Added
- **Lifecycle Invariant Tests:** Added `test_ifric22_full_lifecycle_zero_orphan_invariant` verifying 100% prepayment coverage across differing spot/historical rates closes `SALES-AR` and `SALES-PREPAY` to `0.00` in both transaction and base currency.
- **Canonical Account Reference:** Added `erp-backbone/docs/ACCOUNT_CODES.md` mapping canonical control accounts (`SALES-AR`, `SALES-PREPAY`, `AP-CONTROL`, `AP-PREPAY`, `FX-REALIZED`) and documentation aliases.

All notable changes to **ERPi Pro (`erp-backbone`)** are documented in this file.

## [2.19.0] - 2026-12-02

### Added
- **IAS 21.16 Non-Monetary Prepayments & Netting (`sales`, `accounting`):** Added full lifecycle support for customer prepayments (`prepayment` / `prepay_apply` via `/api/sales/documents`) and supplier prepayments (`SupplierPrepayment` / `SupplierPrepaymentApplication` via `GET/POST /api/ap/prepayments` and `POST /api/ap/prepayments/<id>/apply`). Prepayments are recorded at historical transaction exchange rates, excluded from period-end unrealized FX revaluation, and applied to open invoices at the original prepayment exchange rate without generating realized FX gains or losses.
- **Credit Note Realized FX Settlement (`sales`, `accounting`):** Standardized realized FX gain/loss accounting when netting foreign-currency credit notes against open invoices across differing exchange rates.
- **Payables & Sales Prepayment UI (`SalesPage.vue`, `PayablesPage.vue`):** Added customer prepayment creation/application workflows in `SalesPage.vue`, a dedicated **Supplier prepayments** tab in `PayablesPage.vue`, and unified prepayment settlement display on supplier invoice detail views.
- **9-Locale Internationalization (`i18n`):** Added synchronized translations across all 9 supported locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`), bringing total paired keys to 2,047.

### Database & Migrations
- Added `accounting` migration `0019_prepayments_ias21` introducing `SupplierPrepayment` and `SupplierPrepaymentApplication` models and `AP-PREPAY` / `AR-PREPAY` control accounts.

## [2.18.0] - 2026-12-02

### Added
- **Multi-Currency Bank Reconciliation (`bank_reconciliation`):** Support for foreign-currency bank statements with per-line exchange rates (`exchange_rate`), base-currency amount conversion (`base_amount`), and realized FX gain/loss settlement adjustments (`realized_fx`) routed through the standard realized FX account (`_fx_realized_account`).
- **Zero-Dependency OFX / QFX Parser (`ofx_parser.py`):** Native parser supporting both OFX 1.x (SGML) and OFX 2.x (XML) statement files with automatic character encoding detection (`UTF-8`, `CP1256`, `ISO-8859-1`), currency extraction, and statement ledger balance verification via `POST /api/bank_reconciliation/statements/<id>/preview_ofx` and `import_ofx`.
- **Smart Auto-Match Suggestions (`auto_suggest`):** Automated `1:1` and `1:N` reconciliation candidate matching (`GET /api/bank_reconciliation/statements/<id>/auto_suggest`) with one-click selection and confirmation in `ModulePage.vue`.
- **FX Revaluation Run History (`accounting`):** Historical audit tab in `AccountingPage.vue` powered by `GET /api/accounting/fx-revaluation-runs`, displaying `FxRevaluationRun` summaries, linked journal entries, and expandable `FxRevaluationLine` breakdowns with automatic refresh upon posting.
- **9-Locale Internationalization (`i18n`):** Complete UI translations across all 9 supported locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`) covering 2,035 synchronized keys.

### Database & Migrations
- Added `bank_reconciliation` migration `0003_bank_fx_reconciliation` for multi-currency statement tracking and realized FX reconciliation support.

## [2.17.1] - 2026-12-01

### Added
- **IAS 21.23(a) FX Revaluation for Payroll Liabilities & Expense Claims:** Extended `modules/accounting/revaluation.py` to evaluate open foreign-currency `PayrollRun` liabilities (`PAY-NET`) and out-of-pocket `ExpenseClaim` liabilities (`EMP-PAY`) as of `as_of_date`, accounting for partial payments and reimbursements settled on or before the closing date.
- **Audit Trail Persistence:** Added `PAYROLL_LIABILITY` (`payroll_liability`) and `EXPENSE_CLAIM` (`expense_claim`) to `FxRevaluationLine.SourceKind` via migration `0018_fx_revaluation_payroll_expenses.py`.
- **Acceptance Testing:** Added `test_period_end_fx_revaluation_payroll_and_expenses` in `modules/accounting/tests.py` verifying unrealized FX gains/losses, partial settlements, and `FxRevaluationLine` audit records.
- **9-Locale UI & i18n Support:** Updated `AccountingPage.vue` preview/post grid and added paired translations (`Payroll liabilities`, `Expense claims`) across all 9 supported locales (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`).

## [2.17.0] - 2026-12-01

### Added
- **Core Period-End Unrealized FX Revaluation Engine (`IAS 21.23(a)`):** Introduced closing-rate revaluation for open foreign-currency Accounts Receivable (`AR`), Accounts Payable (`AP`), and Foreign-Currency Bank Accounts.
- **Revaluation Controls & Auto-Reversal:** Added preview vs. post modes, period-lock validation, duplicate-run guards per period/site, and automated reversal journal entries on the first day of the next accounting period (`auto_reverse_next_period=True`).
- **Audit Models & Accounting Workspace:** Introduced `FxRevaluationRun` and `FxRevaluationLine` models alongside the **FX Revaluation (IAS 21.23)** tab in `AccountingPage.vue`.
