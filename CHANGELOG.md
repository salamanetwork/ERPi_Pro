<!-- erpi-version --> **Working version | إصدار العمل**: `v2.48.1`

## v2.48.1 · مرشح الدمج | Review candidate

اعتمد أحمد المظهر بصرياً على WSL2. تظل تعديلات المظهر المحلية بانتظار التحقق من إدراجها في فرع الدمج. يشمل النطاق توحيد تحميل العقود وبيئة التطوير و[تنسيق الملفات ومزامنة الإصدار](Documentation/Guidance/FILE_FORMATTING.md).

### v2.48.0 · مراجعة التطبيقات والمظهر

الفرع `feature/v2.48.0-visual-experience` قيد المراجعة. المرجع المستقر `v2.47.1`. راجع [نقطة التسليم](docs/checkpoints/CHECKPOINT_V2_48_0.md) و[اختبارات القبول](docs/acceptance/ACCEPTANCE_V2_48_0_AR.md) قبل الدمج.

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

## v2.35.2 Official Release & Period Close State (2026-12-11 18:04:12 UTC)
- **Branch & Tag:** `master` | `v2.35.2` | `.erp-release`: `2.35.2`
- **Closed Periods (`Ledger ID: 1`):** `2026-09` (`Period ID: 6`, `Log ID: 1`), `2026-10` (`Period ID: 1`, `Log ID: 2`), `2026-11` (`Period ID: 2`, `Log ID: 3`) with posted **IAS 19 EOSB**, **UAE Corporate Tax**, and **IAS 2 Inventory NRV**.
- **Active Open Period:** `2026-12` (`Period ID: 8`, `can_close: True`, `blockers_count: 0`)
- **Gate 32 Subledger Reconciliation:** `CLEAN 8/8` (`Variance: 0.00`) across all historical cut-offs and live balances
- **Test Verification:** **193 / 193 PASS** (`151` accounting + `42` inventory & HR)
- **Canonical Docs:** `docs/releases/RELEASE_NOTES_V2_35_2.md` | `docs/checkpoints/CHECKPOINT_V2_35_2.md` | `docs/acceptance/ACCEPTANCE_V2_35_2_AR.md`

---

# Changelog

## `v2.35.0` — 2026-12-10
- **Subledger-to-GL Reconciliation Invariants Across 8 Financial Domains, `audit_subledger_reconciliation`, & Period-Close Gate #32:**
  - **8 Subledger-to-GL Reconciliation Invariants (`modules/accounting/subledger_reconciliation.py`):** Implemented deterministic base-currency reconciliation checks with `as_of` point-in-time cutoff, `site_id` scoping, and `0.01` tolerance across Accounts Receivable (`ar`), Accounts Payable (`ap`), Inventory Cost Layers (`inventory`), Fixed Assets Net Book Value (`fixed_assets`), IAS 19 Employee End-of-Service Benefits (`eosb`), Bank & Cash Reconciliation (`bank_cash`), IAS 28 Associate Investments (`associate_investments`), and IAS 28 Uncollected Dividend Declarations (`dividend_receivable`).
  - **Priority-Ordered Control Account Resolution (`_resolve_control_accounts`):** Enforced strict resolution precedence (`extra_accounts` → `AccountPurposeMapping` → `control=True` & domain name hints → conflict-filtered fallback codes) to prevent cross-domain account collisions in customized charts of accounts.
  - **Audit Management Command & Period-Close Gate #32 (`audit_subledger_reconciliation.py`, `prepayment_audit.py`):** Added `python3 manage.py audit_subledger_reconciliation` (`--domain`, `--site-id`, `--as-of`, `--tolerance`, `--json`) and wired Gate #32 (`subledger_reconciliation_variances`) into period-close readiness checks (bringing active period-close gates to **32**).
  - **AST Guard, Negative Drift Suite, & Full Regression (`test_v235_subledger_reconciliation.py`):** Added 9 acceptance/AST/negative-drift tests and updated legacy close-gate assertions, passing **142 / 142** `accounting` tests on PostgreSQL (`ACCEPTANCE_V2_35_0_AR.md`).

## `v2.34.0` — 2026-12-10
- **Systematic Architectural Conformance Across All 19 Financial Engines (`FinancialEngine` Base Contract):**
  - **Unified `FinancialEngine` Base Class (`modules/accounting/engine_base.py`):** Standardized `lock_ledger`, `lock_records`, `validate_period`, `derive_period`, `guard_postable`, `resolve_account`, `post_journal`, and `audit_event` across all 19 IFRS/IAS financial calculation and posting engines (`REGISTERED_FINANCIAL_ENGINES`).
  - **Eliminated Raw `Entry.objects.create` Bypasses:** Retrofitted `agriculture.py`, `business_combinations.py`, `employee_benefits.py`, `equity_associates.py`, and `subsequent_events.py` to route all journal entries through `FinancialEngine.post_journal` → `posted_entry` → `write_lines`, enforcing period boundary checks and `AccountPurposeMapping` validation.
  - **Universal Pessimistic Row-Level Locking (`select_for_update`):** Standardized row-level locking across all 18 posting engines (`borrowing_costs.py`, `corporate_tax.py`, `deferred_tax.py`, `hedge_accounting.py`, `ifrs15_contracts.py`, `impairment.py`, `leases.py`, and existing locked engines) on PostgreSQL.
  - **Conformance Gate & Verification (`test_v234_systematic_conformance.py`):** Added static AST + PostgreSQL runtime conformance gate (`3 / 3`), achieving **139 / 139** passing tests across `accounting` and `sales`, `32 / 32` passing module contracts, `0` orphan entries (`--strict`), and `No changes detected` on `makemigrations --check --dry-run`.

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
  - Hardened `IAS 28` declared vs. partial received dividend tracking (`ASSOC-DIV-RECV`), ensured gross GL journal entries for equal-and-opposite associate P&L and biological asset fair-value changes, enhanced `require_postable()` diagnostics, decoupled `notes` from `audit_reason`, and upgraded `audit_orphan_entries --strict` (**129 / 129** tests passing).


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

## `v2.32.0` — 2026-12-08
- **Priority 20 — Share-based Payment (`IFRS 2`), Basic & Diluted Earnings Per Share (`IAS 33`), and Period-Close Gates #25 & #26:**
  - Added `ShareBasedPaymentPlan` and `ShareBasedPaymentRun` (`accounting` migration `0042`, `modules/accounting/share_based_payment.py`) supporting `equity_settled` (`SBP-COMP-EXPENSE` / `SBP-EQUITY-RESERVE`) and `cash_settled` SARs (`SBP-COMP-EXPENSE` / `SBP-CASH-LIABILITY`) vesting amortization with forfeiture rate adjustments.
  - Added `EquityShareCapital` and `EarningsPerShareRun` (`accounting` migration `0042`, `modules/accounting/earnings_per_share.py`) computing weighted-average ordinary shares, preference dividend deductions, `basic_eps`, and `diluted_eps` with `IAS 33.41` anti-dilutive filtering.
  - Added **Period-Close Gate #25** (`unvested_share_based_payments`) and **Period-Close Gate #26** (`uncomputed_earnings_per_share`) in `prepayment_audit.py` (**26 total automated close gates**), plus idempotent MFA-protected REST APIs (`/api/accounting/share-based-payments`, `/api/accounting/periods/<pk>/sbp-preview`, `/api/accounting/periods/<pk>/sbp-run`, `/api/accounting/share-capital`, `/api/accounting/periods/<pk>/eps-preview`, `/api/accounting/periods/<pk>/eps-run`).
  - Verified with `test_v232_ifrs2_ias33.py`, full cross-release regression suite (**27 / 27** tests passing), and `32 / 32` module contracts verified.

## `v2.31.0` — 2026-12-08
- **Priority 19 — Non-current Assets Held for Sale (`IFRS 5`), Hedge Accounting (`IFRS 9`), and Period-Close Gates #23 & #24:**
  - Added `HeldForSaleAsset` and `HeldForSaleValuationRun` (`accounting` migration `0041`, `modules/accounting/held_for_sale.py`) enforcing lower of carrying amount or fair value less costs to sell (`HFS-ASSET`, `HFS-WRITEDOWN-LOSS`, `HFS-REVERSAL-GAIN`) and discontinued operation tagging.
  - Added `HedgingInstrument` and `HedgeEffectivenessRun` (`accounting` migration `0041`, `modules/accounting/hedge_accounting.py`) evaluating `80%–125%` effectiveness ratios and splitting cash flow hedge effective gains/losses (`OCI-CASH-FLOW-HEDGE`) from fair value hedge / ineffective P&L impacts (`HEDGE-FV-GAIN` / `HEDGE-FV-LOSS`).
  - Added **Period-Close Gate #23** (`unassessed_held_for_sale_assets`) and **Period-Close Gate #24** (`unassessed_hedge_instruments`) in `prepayment_audit.py` (**24 total automated close gates**).

## `v2.30.0` — 2026-12-08
- **Priority 18 — Government Grants (`IAS 20`), Investment Property (`IAS 40`), and Period-Close Gates #21 & #22:**
  - Added `GovernmentGrant` and `GovernmentGrantAmortizationRun` (`accounting` migration `0040`, `modules/accounting/grants.py`) supporting deferred-income asset grants (`DEFERRED-GRANT-INCOME` / `GRANT-OTHER-INCOME`) and immediate income-related grant recognition.
  - Added `InvestmentProperty` and `InvestmentPropertyValuationRun` (`accounting` migration `0040`, `modules/accounting/investment_property.py`) supporting Fair Value Model (`INV-PROPERTY` / `INV-PROP-FV-GAIN` / `INV-PROP-FV-LOSS`) and Cost Model (`INV-PROP-DEPR` / `INV-PROP-ACCUM-DEPR`).
  - Added **Period-Close Gate #21** (`unamortized_government_grants`) and **Period-Close Gate #22** (`unvalued_investment_properties`) in `prepayment_audit.py` (**22 total automated close gates**).

## `v2.29.0` — 2026-12-08
- **Priority 17 — Asset Impairment & Reversal (`IAS 36`), Borrowing Cost Capitalization (`IAS 23`), and Period-Close Gates #19 & #20:**
  - Added `CashGeneratingUnit`, `ImpairmentTestRun`, and `ImpairmentTestLine` (`accounting` migration `0039`, `modules/accounting/impairment.py`) implementing recoverable amount evaluation (`max(FVLCD, Value in Use)`), impairment loss recognition (`IMPAIRMENT-LOSS` / `ACCUM-IMPAIRMENT`), and historical depreciated ceiling enforcement (`IAS 36.114`) on impairment reversals (`ACCUM-IMPAIRMENT` / `IMPAIRMENT-REVERSAL`).
  - Added `QualifyingAssetProject` and `BorrowingCostCapitalizationRun` (`accounting` migration `0039`, `modules/accounting/borrowing_costs.py`) supporting `Specific Borrowing` (with `IAS 23.12` temporary investment income offset) and `General Weighted-Average Pool` (`IAS 23.14`) capitalization (`ASSET-UNDER-CONSTRUCTION` / `FINANCE-COST-CAPITALIZED`).
  - Added **Period-Close Gate #19** (`unassessed_asset_impairment`) and **Period-Close Gate #20** (`unposted_borrowing_capitalization`) in `prepayment_audit.py` (**20 total automated close gates**), plus REST endpoints (`/api/accounting/cgus`, `/api/accounting/periods/<pk>/impairment-run`, `/api/accounting/qualifying-assets`, `/api/accounting/periods/<pk>/borrowing-costs-preview`, `/api/accounting/periods/<pk>/borrowing-costs-run`).
  - Verified with `test_v229_ias36_ias23.py`, full cross-release regression suite (**18 / 18** targeted suite tests passing), and `32 / 32` module contracts verified.

## `v2.28.0` — 2026-12-08
- **Priority 16 — UAE Corporate Tax (`IAS 12` — 9% above 375,000 AED), Revenue from Contracts with Customers (`IFRS 15` — SSP & POC), and Period-Close Gates #17 & #18:**
  - Added `CorporateTaxAdjustment` and `CorporateTaxReturn` (`accounting` migration `0038`, `modules/accounting/corporate_tax.py`) computing UAE Corporate Tax (`0%` up to `375,000 AED`, `9%` above threshold) with permanent/temporary adjustments and automated journal posting (`CORP-TAX-EXPENSE` / `CORP-TAX-PAYABLE`).
  - Added `RevenueContract`, `PerformanceObligation`, and `ContractRevenueScheduleRun` (`accounting` migration `0038`, `modules/accounting/ifrs15_contracts.py`) implementing SSP allocation, `cost_to_cost` / `milestone_pct` / `point_in_time` POC recognition, and `CONTRACT-ASSET` / `CONTRACT-LIABILITY` tracking.
  - Added **Period-Close Gate #17** (`uncalculated_corporate_tax`) and **Period-Close Gate #18** (`unrecognized_contract_revenue`) in `prepayment_audit.py` (**18 total automated close gates**).
  - Verified with `test_v228_corporate_tax_ifrs15.py` (`3/3` passing), full `accounting` + `projects` + `inventory` + `hr` regression suite (**136 / 136** tests passing), and `32 / 32` module contracts verified.

## `v2.27.0` — 2026-12-08
- **Priority 15 — Inventory Valuation & NRV (`IAS 2`), Provisions & Contingent Liabilities (`IAS 37`), Automated Sales Warranties, and Period-Close Gates #15 & #16:**
  - Added `InventoryCostLayer`, `InventoryNRVValuationRun`, and `InventoryNRVValuationLine` (`inventory` migration `0010`, `modules/inventory/valuation.py`) supporting `FIFO` and `AVCO` cost layer tracking and Lower of Cost or NRV write-downs (`INV-NRV-LOSS` / `INV-NRV-ALLOWANCE`).
  - Added `ProvisionCase`, `ProvisionMovement`, `WarrantyProvisionPolicy`, and `WarrantyAccrualRecord` (`accounting` migration `0037`, `modules/accounting/provisions.py`, `sales/ledger.py`) supporting IAS 37 provision lifecycles, automated invoice warranty accruals during `process_sales`, and expired warranty releases.
  - Added **Period-Close Gate #15** (`unreconciled_inventory_nrv`) and **Period-Close Gate #16** (`unreviewed_period_provisions`) in `prepayment_audit.py` (**16 total automated close gates**).
  - Verified with `test_v227_ias2_ias37.py` (`4/4` passing), full `accounting` + `inventory` + `sales` regression suite (**107 / 107** tests passing), and `32 / 32` contracts verified.

## `v2.26.0` — 2026-12-07
- **Priority 14 — Leases (`IFRS 16`), Deferred Tax (`IAS 12`), and Period-Close Gates #13 & #14:**
  - Added `LeaseContract` and `LeaseScheduleLine` (`accounting` migration `0036`) with `modules/accounting/leases.py` implementing present-value discounting for `ROU-ASSET` and `LEASE-LIABILITY`, effective-interest & straight-line ROU depreciation schedules, batch period posting (`ifrs16_lease`), and REST APIs (`/api/accounting/leases`, `/api/accounting/leases/<pk>/schedule`, `/api/accounting/leases/period-run`).
  - Added `DeferredTaxConfig`, `DeferredTaxItem`, and `DeferredTaxRun` (`accounting` migration `0036`) with `modules/accounting/deferred_tax.py` computing deductible and taxable temporary differences (9% UAE Corporate Tax default) and posting net DTA/DTL movements to `DEFERRED-TAX-ASSET`, `DEFERRED-TAX-LIABILITY`, and `DEFERRED-TAX-EXPENSE` via `/api/accounting/deferred-tax/*`.
  - Added **Period-Close Gate #13** (`unposted_period_leases`) and **Period-Close Gate #14** (`unposted_period_deferred_tax`) in `prepayment_audit.py` (14 total automated close gates).
  - Verified with `test_v226_ifrs16_ias12.py` and full regression suite (**111 / 111** tests passing across `accounting` and `hr`).

## `v2.25.0` — 2026-12-07
- **Priority 13 — Employee End-of-Service Benefits (`IAS 19`), Expected Credit Loss (`IFRS 9`), and Period-Close Gates #11 & #12:**
  - Added `EOSBPolicy`, `EOSBAccrualRun`, and `EOSBAccrualLine` (`hr` migration `0011`, `modules/hr/eosb.py`, `payroll.py`) supporting UAE Labor Law gratuity rules (21 days/yr up to 5 years, 30 days/yr thereafter), monthly accrual runs, offboarding settlement reconciliation, and **Period-Close Gate #11** (`unposted_period_eosb`).
  - Added `ECLProvisionRule` and `ECLRun` (`accounting` migration `0035`, `modules/accounting/ecl.py`, `views.py`) implementing AR aging-bucket ECL provisioning (`0–30`, `31–60`, `61–90`, `90+` days) with automated allowance/reversal postings and **Period-Close Gate #12** (`unposted_period_ecl`).

## `v2.24.0` — 2026-12-06
- **Priority 12 — Cash Flow Statement (`IAS 7`), VAT Return & Tax Audit Pack (Period-Close Gate #10), and Multi-Entity Consolidation (`IFRS 10`):**
  - Added indirect-method `IAS 7` Cash Flow Statement (`GET /api/accounting/reports/cash-flow`) with non-cash adjustments, working-capital deltas, investing/financing breakdown, opening/closing cash reconciliation, prior-period comparison, and `UTF-8-SIG` CSV export.
  - Added `TaxReturnFiling` (`accounting` migration `0033`), 5-box UAE/GCC VAT Return report (`GET /api/accounting/reports/vat-return`), filing workflow (`GET/POST /api/accounting/vat-filings`, `POST .../submit`), and **Period-Close Gate #10** (`unfiled_period_vat_return`).
  - Added `IntercompanyEliminationRule` (`accounting` migration `0033`), rule management APIs (`GET/POST /api/accounting/intercompany-rules`, `DELETE .../<pk>`), and 3-column `IFRS 10` Consolidated Statements (`GET /api/accounting/reports/consolidation`) across Income Statement and Balance Sheet with reciprocal balance checks and CSV export.
  - Updated `AccountingPage.vue`, synchronized `2,409` paired translation keys across all `14` locales, refreshed bilingual screenshots, and passed **74/74** accounting tests (**91/91** cross-module + contract tests, `32/32` contracts).

## [v2.23.0] - 2026-12-06
### Added
- **Amortization Schedules (IAS 38 / IFRS 15):** `AmortizationSchedule`, `AmortizationScheduleLine`, `AmortizationRun`, and `AmortizationRunLine` (`accounting` migration `0032`), `straight_line` and `actual_days` allocation with final-month rounding absorption, idempotent `POST /api/accounting/amortization-run`, and `UTF-8-SIG` CSV export.
- **Period-Close Readiness Gate #9:** Added `unposted_period_amortization` check in `prepayment_audit.py` blocking close when due amortization lines remain unposted.
- **Comparative Financial Statements & Budget Variance (IAS 1):** Added `comparative-income-statement` and `comparative-balance-sheet` endpoints and UI reports with period-over-period variances, `budget_version_id` variance analysis, `site_id` scoping, and CSV export.
- **Localization:** Synchronized `2,370` paired translation keys across all `14` locales.

## [v2.22.0] - 2026-12-06
**Commit:** `dfcac28` (`90c6d6d`) | **Focus:** Fixed-Asset Disposal & Derecognition (`IAS 16.67–72`) and Register Roll-Forward (`IAS 16.73(e)`)

### English
- **Fixed-Asset Disposal & Derecognition (`IAS 16.67–72`, `assets.0007`):** Added disposal fields on `Asset` and idempotent `POST /api/assets/<pk>/dispose` posting composite `asset_disposal` journal entries clearing `ACCUM-DEPR` and `FIXED-ASSETS`, recording proceeds and `ASSET-DISPOSAL-GAIN` / `ASSET-DISPOSAL-LOSS`, retiring `AssetProfile`, and enforcing unposted-depreciation guardrails (`409 finance_asset_unposted_depreciation_before_disposal`).
- **Fixed-Asset Register & Roll-Forward Schedule (`IAS 16.73(e)`):** Added `GET /api/accounting/reports/asset-register` computing opening/closing cost and accumulated depreciation roll-forwards, closing NBV, automated GL reconciliation (`FIXED-ASSETS`, `ACCUM-DEPR`), and `UTF-8-SIG` CSV export.
- **Frontend, i18n & Quality Gate:** Updated `AssetDetailPage.vue` and `AccountingPage.vue` across 14 locales (`2,312` paired keys), verified with clean `vite build`, `86/86` tests passing, and `32` module contracts verified.

### العربية
- **استبعاد الأصول الثابتة وإلغاء الاعتراف المحاسبي (`IAS 16.67–72`):** إضافة حقول الاستبعاد ونقطة النهاية `POST /api/assets/<pk>/dispose` لترحيل قيود `asset_disposal` المركبة وتصفية `ACCUM-DEPR` و`FIXED-ASSETS` وإثبات الربح أو الخسارة (`ASSET-DISPOSAL-GAIN` / `ASSET-DISPOSAL-LOSS`) وتقاعد ملف الأصل مع فرض ضوابط منع الاستبعاد قبل ترحيل الإهلاك السابق.
- **سجل الأصول الثابتة وجدول الحركة (`IAS 16.73(e)`):** إضافة تقرير `GET /api/accounting/reports/asset-register` لحساب حركة التكلفة ومجمع الإهلاك وصافي القيمة الدفترية والمطابقة التلقائية مع الأستاذ العام وتصدير `CSV (UTF-8-SIG)`.
- **الواجهة والترجمة وضمان الجودة:** تحديث `AssetDetailPage.vue` و`AccountingPage.vue` عبر 14 لغة (`2,312` مفتاحاً متطابقاً)، واجتياز `86/86` اختباراً و`32` عقد وحدة.

## [v2.21.1] - 2026-12-06
**Commit:** `d6dc782` (`93cea87`) | **Focus:** Automated Depreciation Engine Hardening & IAS 16 Period-Close Gate

### English
- **Supplementary Depreciation Runs & Period Completeness:** Replaced strict single-run uniqueness on `DepreciationRun` with `run_sequence` to support supplementary batches for late-added assets; `preview_period_depreciation` and `prepayment_audit.py` automatically downgrade `unposted_period_depreciation` to `WARN` until supplementary runs are posted.
- **Strict Account Kind Validation:** Enforced `Account.kind` checks (`expense` for depreciation expense, `asset` for accumulated depreciation) before journal creation, rejecting mismatches with HTTP `409` (`finance_depreciation_account_kind_mismatch`).
- **Final-Month Rounding Absorption:** Absorbed remaining depreciable carrying value in the final month so Net Book Value (NBV) closes accurately at `salvage_value`.
- **Available-for-Use Date (IAS 16.55):** Added `available_for_use_date` (`assets` migration `0006`) as the depreciation commencement baseline.
- **Prospective Estimate Recalculation (IAS 16.61):** Recalculated future monthly depreciation prospectively from remaining NBV over remaining useful life when `useful_life_months` or `salvage_value` changes, preserving historical journal entries.
- **Frontend, i18n & Quality Gate:** Updated `AssetDetailPage.vue` and `AccountingPage.vue` across 14 locales (`2,278` paired keys), verified with clean `vite build`, `84/84` tests passing, and `32` module contracts verified.

### العربية
- **الدفعات التكميلية واكتمال الفترة:** استبدال قيد التفرد الصارم بتسلسل `run_sequence` في `DepreciationRun` لدعم الدفعات التكميلية للأصول المضافة متأخراً، مع إعادة فحص `unposted_period_depreciation` تلقائياً إلى `WARN` حتى ترحيل الدفعة التكميلية.
- **التحقق الصارم من تصنيف الحسابات:** فرض مطابقة `Account.kind` (`expense` للمصروف و`asset` للمجمع) قبل إنشاء القيود ورفض المخالفات برمز `409` (`finance_depreciation_account_kind_mismatch`).
- **امتصاص باقي التقريب في الشهر الأخير:** إغلاق صافي القيمة الدفترية عند قيمة الخردة (`salvage_value`) بالضبط دون فروق سنتات.
- **تاريخ الجاهزية للاستخدام (IAS 16.55):** إضافة حقل `available_for_use_date` (`assets` migration `0006`) واعتماده أساساً لبدء الإهلاك.
- **التعديل المستقبلي للتقديرات (IAS 16.61):** إعادة احتساب الإهلاك مستقبلياً من صافي القيمة الدفترية المتبقية على العمر المتبقي عند تعديل العمر الإنتاجي أو الخردة دون المساس بالقيود التاريخية.
- **الواجهة والترجمة وضمان الجودة:** تحديث `AssetDetailPage.vue` و`AccountingPage.vue` عبر 14 لغة (`2,278` مفتاحاً متطابقاً)، وبناء `vite build` نظيف، واجتياز `84/84` اختباراً و`32` عقد وحدة.
