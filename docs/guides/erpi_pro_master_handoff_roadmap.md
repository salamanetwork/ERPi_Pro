<!-- erpi-version --> **Working version | إصدار العمل**: `v2.48.1`

> **Latest verified release:** [v2.48.1](../checkpoints/CHECKPOINT_V2_48_1.md) — master, PR #2, 11776ed.

> **Next scope:** [خطة مساحة العمل v2.49.0](../../Documentation/Roadmap/WORKSPACE_V2_49_0.md)

> **Release history:** v2.47.0 (2026-12-16) — Scheduled Automation, Signed HMAC-SHA256 Webhooks, Unified Customer/Supplier/Employee Self-Service Portal, and Multi-Format Custom Financial Report Builder (JSON/CSV/XLSX/PDF). See AI_HANDOFF.md and docs/releases/RELEASE_NOTES_V2_47_0.md.
## Certified Release — `v2.46.0` (2026-12-16)
- **Executive BI & Workflow Automation Delivered:** Added `bi_analytics` (liquidity KPIs, 30/60/90-day cash flow forecasting across AR/AP/IFRS 16 leases, site benchmarking, threshold alerts, CSV export) and `automation` (safe JSON predicate rule engine, idempotent event dispatcher with loop guard, dry-run/live simulator, execution audit logs) with full Vue 3 UI pages (`902` Vite modules, `2,569` synchronized keys across `14` locales, `6/6` module unit tests passing).

---

## Latest Certified Release — `v2.45.0` (2026-12-15)
- **100% Unified Frontend UI Standardization & Verified IFRS/IAS Closure Completed:** Completed `.section-tabs`, default page size `10`, `TableToolbar`, and instant `fuzzyMatches` search across all modules and detail views (`v2.39.0`–`v2.45.0`, `896` Vite modules, `2,569` synchronized keys across `14` locales), building on the `v2.38.1` accounting closure (`261 / 261` tests passing, `18 / 18 CLEAN` subledger reconciliation invariants, `IAS 34` / `IFRS 7` / `IFRS 13`).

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

## Latest Certified Release — `v2.33.4` (2026-12-09)
- **Dividend Receivable Lock & As-Of Migration Audit Completed:** Locked `receivable_account` ForeignKey on `AssociateDividendDeclaration` (`accounting.0047`), enforced DB `CheckConstraint` (`fin_assoc_div_decl_entry_or_opening_reason_chk`), and upgraded `audit_associate_dividend_migration` with point-in-time `--as-of` cutoff balances, explicit multi-associate `--allocations`, zero-tolerance reconciliation checks, and negative diff rejection (**136 / 136** accounting & sales tests passing, `32 / 32` module contracts, `0` orphan entries).

---

## Latest Certified Release — `v2.33.2` (2026-12-08)
- **Hotfix & Audit Hardening Completed:** Unified `IFRS 18` revenue account filtering (`revenue` + `income`), enforced `require_postable()` and audited `audit_reason` across `IFRS 3` / `IAS 19` / `IAS 41` (`accounting.0044`), split `IAS 28` profit/loss `entry` from `distribution_entry`, implemented `IAS 28.38` zero carrying-amount floor (`unrecognized_losses_base`) and `ASSOC-DIV-RECV` declared-vs-received dividend lifecycle, and added `audit_orphan_entries` (**123 / 123** accounting & sales tests passing, `0` orphans).

---

## Latest Certified Release — `v2.33.0` (2026-12-08)
- **Priority 21 Completed (Full IFRS/IAS Suite):** Completed `IAS 28`, `IFRS 3`, `IFRS 8`, `IAS 19` Actuarial Plans, `IAS 24`, `IAS 10`, `IAS 41`, and `IFRS 18` (`accounting.0043`), **31 automated Period-Close Readiness Gates**, **20 new REST endpoints**, and **14-locale UI** (`2,548` keys) with **99 / 99** accounting unit tests passing.

---

## Latest Certified Release — `v2.27.0` (2026-12-08)
- **Priority 15 Completed:** `IAS 2` Inventory Cost Layers (`FIFO`/`AVCO`) & Lower of Cost or NRV (`inventory.0010`), `IAS 37` Provisions, Contingent Liabilities & Automated Sales Warranties (`accounting.0037`), and **16 automated Period-Close Readiness Gates** (`107/107` regression tests, `32/32` contracts).

---

# ERPi Pro — Master handoff and approved release roadmap


## 0. Current Baseline — `v2.11.0` (2026-11-28)
- **Certified Tag:** `v2.11.0` (`29 contracts passed`, `RELEASE_VERSION = "2.11.0"`).
- **Delivered in `v2.11.0`:** 9-locale `RTL`/`LTR` print engine (`backbone/print_i18n.py`), `CompanyProfile` legal identity fields (TRN, CR, default currency, address) in UI and print templates, and unified toast notice rendering fix.
- **Active Handoff Pack:** See `ERPi_Pro_Handoff_Docs/` and `CHECKPOINT_V2_11_0.md`.

---

## 1. Current baseline — v2.8.1 Subscription revenue recognition

Subscriptions map six posting accounts per site. Billing Core owns documents and receipts. PostgreSQL Outbox delivery requests idempotent subscription journals. Cumulative daily recognition uses completed service days in the contract timezone, checkpoints a cycle schedule and resolves rounding at period end. Finance administrators review mapping and pending cycles. Historical replay uses backfill_subscription_gl. This release extends the existing module (28 contracts). Workspace billing KPIs continue to measure operational documents.

### Previous baseline — v2.8.0 Subscriptions

The owner accepted v2.7.2 on WSL2 with Dubai Islamic Bank #1 reconciled and both differences zero. v2.8.0 follows that release directly. Subscriptions own site-scoped plans, historical price versions, contracts, cycle reservations, prorations, credit allocations, dunning stages and cancellation requests. Billing Core owns invoice numbering, totals, issuance and payment receipts. In v2.8.0 operational billing did not post revenue or tax to the GL. No marketing consent is inferred from a service contract.

The baseline migration rehearsal enabled the previous modules and upgraded a disposable PostgreSQL 16.2 database with a reconciled statement. Refer to ACCEPTANCE_AR.md for operator checks on the installed instance.

The owner verified the v2.7.1 Employee Expenses directory and multi-line form on WSL2. The v2.7.2 Finance module adds site/account-scoped bank statements, mapped CSV previews, private source attachments, posted-GL candidate ranking, grouped clearing, explicit adjustment journals, audited unmatching and locked statement closure. Statements carry forward the last reconciled balance. Expense settlement references are searchable. Only transactions that produced a bank GL line are eligible. Dashboard variance is the sum of absolute open-statement differences for the selected period and site.

Internal record discussions remain on the roadmap; release numbering is open.

The platform integrates purchasing, inventory, sales, accounting, budgets, HR/payroll, attendance, maintenance, CRM, supply chain, manufacturing, projects, helpdesk, marketing, publication, external accounts, private media, parties, scheduling and billing. v2.6.4 linked parties to operational records; v2.6.5 added training, security health and customer folders; v2.6.6 introduced signed webhooks, connector registry, privacy operations and module audits.

### v2.7.0 changes

Personal menu preferences are scoped to the authenticated staff account. The server stores group order, child order and hidden IDs under optimistic concurrency. The sidebar filters the permitted catalog before applying preferences. Browser-local storage handles expansion, cached preferences and per-user, per-guide checklist progress. Settings → Navigation continues to control global visibility. Reset UI and checklist resets are independent.

Help uses bilingual guide and step identifiers. Gateway fields have contextual explanations; the security dashboard explains environment-specific warnings. Outbound logging uses explicitly declared route templates. WSL keeps a distinct MFA key and transactionally rewraps enrolled secrets at upgrade. Preserve the key files with protected backups; existing verified sessions may request a fresh MFA login. Existing 0.1 manifests remain readable. New scaffolded modules use contract 1.0. Compatibility ranges on the shipped apps were extended for the 2.7 release line.

Release gates: 250 Django tests on PostgreSQL 16.2 (228 inherited, six bank CSV boundaries, one delegation test, fifteen subscription tests), 28/28 contracts, no migration drift, preflight passed and Vue production bundle built. Acceptance includes simultaneous PostgreSQL workers issuing exactly one invoice, the unsent-final-notice suspension guard, broker unavailability/redelivery, public customer ownership checks and generation of both PDF locales. The automated outage checks inject broker unavailability; physical WSL2/Redis 8/Mailpit and browser review remain local acceptance steps.

## 2. Non-Negotiable Architectural & Packaging Rules

1. **Modular Monolith Boundaries:** All business modules live as modular Django apps inside `erp-backbone/` and register via **Module Contract v1.0** for new modules (legacy v0.1 supported) (`manifest.json` + `erpi_module.marker`).
2. **Database Integrity:**
   - Use **integer Primary Keys** (`BigAutoField` / `AutoField`).
   - Use **`on_delete=models.PROTECT`** on all cross-module foreign keys (`Site`, `PublicationSpace`, `Party`, `User`, etc.).
   - Use optimistic concurrency (`revision` integer field) and idempotency keys where applicable.
3. **Strict Security Isolation (`backbone/production.py`):**
   - Never merge internal employee session auth (`SECRET_KEY`) with external customer JWTs (`ERP_CUSTOMER_JWT_KEY`) or MFA encryption (`ERP_MFA_KEY`).
   - External customer tokens (`Authorization: Bearer ...`) must remain strictly blocked from internal/admin endpoints.
4. **Full Standalone Release Packaging (MANDATORY):**
   - **Never** deliver incremental patch ZIPs that clutter existing folders.
   - Always deliver a **complete, self-contained standalone archive** (`ERPi_Pro_vX_Y_Z_Full.zip`) extracting to a clean root folder (`ERPi_Pro_vX_Y_Z/`) with `frontend/dist` pre-built and `start_erp_wsl.sh` ready for `--upgrade`.
5. **Bilingual & Self-Documenting Standard:**
   - Every screen, permission, error message, and workflow guide must support **English (LTR)** and **Arabic (RTL)**.

---

## 3. Unified Entity & Access Map (System Mental Model)

| Entity | Model / App | Purpose | Login Access | Relationship Rules |
| :--- | :--- | :--- | :--- | :--- |
| **Internal User** | `auth.User` + `backbone.Profile` | Staff/Admin operating the ERP | `/login` → `/workspace` (Session + MFA) | Scoped to `Site` via `Role`. |
| **Employee** | `hr.Employee` | HR, attendance, payroll record | None directly (unless linked to `User`) | Optional `OneToOne` link to `auth.User`. |
| **Public Site** | `publication.PublicationSpace` | External public website (e.g., `Main Store`) | Publicly viewable at `/p/<site_code>/` | Belongs to an internal `backbone.Site` (`PROTECT`). |
| **Customer Account** | `public_identity.ExternalIdentity` | External customer login on a Public Site | `/public/account` (Isolated JWT) | Scoped to `PublicationSpace`; zero access to internal ERP. |
| **Commercial Party** | `parties.Party` | Unified commercial contact (Customer/Supplier) | None directly | Domain-agnostic anchor for `Appointment` and `Invoice`. |
| **Legacy Customer / Supplier** | `sales.Customer`, `purchasing.Supplier` | Legacy v0.1 sales/purchasing records | Internal records only | Nullable bridge to parties.Party since v2.6.4. |

---

## 4. Approved core delivery sequence

| Release | Scope | Acceptance gate |
|---|---|---|
| v2.7.1 | Employee Expenses: receipts, manager approval, accounting and reimbursement | Paying a posted claim reduces employee liability exactly once |
| v2.7.2 | Bank Reconciliation: statement import, manual match, audited undo | Repeat import creates no duplicate; matching a settled payment adds no duplicate GL posting |
| v2.8.0 | Subscriptions: parties, recurring billing, renewal reminders | One invoice per contract period, including retries |
| v2.8.1 | Subscription GL integration and recognition | Requires billing_core and accounting |
| Planned | Internal record discussions and mentions | Every read respects the source document scope; mentions grant no access |
| v2.9.0 | Retail POS: cashier shift, cash/card recording, stock and settlement | Concurrent sale of the last unit, shift totals and GL agree |
| v2.9.1 | Recruitment: applicant pipeline and hiring | Repeating conversion creates one employee |
| v2.9.2 | Appraisals: employee and reviewer workflow | Confidential review access and audited final grades |
| v2.9.3 | Quality Control: inbound and production inspections | Quarantined stock excluded from available stock until released |

Review and approve each business release independently. Industry verticals follow the shared core program. Employee Expenses and Bank Reconciliation are accepted baselines. The next acceptance is the v2.8.1 financial integration.

## Security and event contracts

**Delegation.** One direct role assignment authorizes one grantor-to-beneficiary hop. Authorization checks the source assignment owner, role, live permission set, site and validity window. A beneficiary's delegated rights cannot be used as a source assignment. An extension preserves the beneficiary, role, site and permission list and requires approval. Deleting the source assignment invalidates the grants and marks current/pending delegations revoked. See backbone/access.py, delegations.py and test_delegations.py.

**Webhook ingress.** POST /api/webhooks/v1/{slug}/ with a body of at most 512 KiB. By default send X-Webhook-Timestamp (ASCII Unix seconds) and X-Webhook-Signature (lowercase HMAC-SHA256 hex, optional literal sha256= prefix). Sign the exact timestamp bytes, a literal dot and the unmodified request-body bytes using the endpoint signing secret. Header names are endpoint settings. The receiver compares in constant time and applies an absolute time window (default 300 seconds). With no configured timestamp header it signs the raw bytes only and has no time-based replay cutoff. Duplicate protection is scoped to endpoint and X-Webhook-Id, then X-Event-Id, then SHA-256 of raw bytes. Resends should reuse the same delivery ID. Rotating an endpoint signing secret in Integrations & Webhooks returns the new secret once. Coordinate cutover with the sending service.

**Key maintenance.** Stop application traffic, dispatcher and workers, take a DB backup, retain the old protected key material with the backup, and verify a separate restore. Set four independent high-entropy values in the deployment secret store. Avoid literal keys in the shell history, logs, tickets or release archive.

| Key | Change procedure | Verification |
|---|---|---|
| ERP_SECRET_KEY (Django SECRET_KEY) | Revoke staff sessions via Security Health, update the application environment and WSL django.key if applicable, restart all processes. Check dependencies using Django signing before scheduling cutover. | Fresh staff login and MFA work. Existing signed sessions and outstanding signed links may need renewal. |
| ERP_CUSTOMER_JWT_KEY | Configure an explicit key across web and worker environments. Revoke external sessions via Security Health, replace signing key and restart services. WSL development otherwise derives its fallback from Django's secret. | An old bearer/refresh fails and a fresh customer login works. |
| ERP_MFA_KEY | Set the new key, retain the old key privately, and run rotate_security_keys with --old-mfa-key in a restricted maintenance shell. Match the persisted WSL mfa.key to the new value. | Existing enrolled authenticator completes an MFA challenge. |
| ERP_CONNECTOR_KEY | Set the new key and pass --old-connector-key to the same command. The command rewraps connector credentials and endpoint signing secrets. Match WSL connector.key. | Test Connection and a signed test delivery both succeed with existing provider credentials. |

From the configured Django environment run `python manage.py rotate_security_keys --old-mfa-key "$PREVIOUS_MFA_KEY" --old-connector-key "$PREVIOUS_CONNECTOR_KEY"`. Only supply flags for keys being replaced. Restrict OS process inspection during maintenance because the command accepts old keys via argv. Both rewrap operations share a database transaction. On error restore the original service environment before reopening traffic; on success run audit_modules and verify the checks above. The command does not rotate Django sessions or customer JWTs. A rollback after successful re-encryption requires matched DB and key material.

**Event boundaries.** Cross-module writes that must commit together call the owner's service synchronously. The subscriptions worker locks the contract, reserves the unique cycle, applies credit, calls billing_core.services, and commits the invoice and domain events together. OutboxEvent is the PostgreSQL record of asynchronous intent. Dispatcher delivery and invoice-triggered contract wakeups tolerate redelivery. SMTP acknowledgement and database commit are separate operations; a crash in between can repeat an email, with a stable Message-ID per notice. Mailpit is the local SMTP destination. Collection notices use the party's service email and do not subscribe the party to Marketing.

### Subscription operators and integration points

Staff reads and writes are under /api/subscriptions. Collections are plans, versions, contracts, cycles, policy, notices and requests. Requests carry site_id and optional space_id. Plan and contract mutations require an Idempotency-Key; updates also carry revision. The trial anchors the first chargeable date. Months follow the original day of month, clamped to month end, preserving an original end-of-month anchor. Suspended periods are skipped when the service resumes. Recurring cycles and receipts use the active ledger currency snapshot. Calendar-cycle and tax-rate changes take effect at renewal. Proration entries retain their source tax rate. Downgrade credit includes the source-rate tax rounded on that adjustment. Apply its monetary value after current-cycle tax; billing_core invoices expose applied_credit and total = subtotal + tax − applied_credit. Existing invoices migrate with zero credit. Use billing-preview to inspect the next period and applied credit. The four dashboard cards report current operational contract counts and issued document balances.

Customer GET /api/customer/v1/subscriptions requires a verified external bearer and current membership. POST /api/customer/v1/subscriptions/{id}/cancellation-requests additionally requires CSRF, a UUID idempotency key, reason and contract revision. PDF downloads use /api/customer/v1/business/{invoices|receipts}/{id}/download?lang=ar or en. The existing HTML /print route remains available. PDFs consist of paginated rendered pages using the bundled DejaVu Sans font and Pillow with Arabic shaping; the HTML route is available for selectable text and assistive technology.

In development the scheduler and Celery worker use the existing notifications queue. PostgreSQL retains the contract, cycle and notice state throughout outages. The dispatcher leases work in bounded batches; duplicate tasks recheck the contract revision and unique billing period. A successful SMTP submission means acceptance by the local relay, not confirmed delivery to a customer's inbox. billing_core payment and void events wake subscription checks through module_events. A suspended contract requires staff review to resume.

---

## Current Release Status Addendum — v2.19.0 (Updated 2026-12-02)

- **Active Release Tag:** `v2.19.0` (pushed to `origin/master` and `origin/v2.19.0`).
- **Completed Milestones (`v2.17.0` – `v2.19.0`):**
  - **`v2.17.0` & `v2.17.1`:** Period-end unrealized FX revaluation (`IAS 21.23(a)`) across AR, AP, foreign bank accounts, net payroll (`PAY-NET`), and employee expense claims (`EMP-PAY`) with next-period Day-1 auto-reversal.
  - **`v2.18.0`:** Multi-currency bank reconciliation with native `OFX/QFX` parser, `1:1` / `1:N` auto-match suggestions, and `realized_fx` settlement adjustments.
  - **`v2.19.0`:** `IAS 21.16` non-monetary customer & supplier prepayments (`AR-PREPAY`, `AP-PREPAY`, migration `accounting.0019_prepayments_ias21`), historical-rate invoice application with zero FX gain/loss, credit note realized FX netting (`IAS 21.28`), and partial-receipt base clamping.
- **Quality & Verification Gates:** **444 / 444** backend tests passing, **29 / 29** module contracts passing, and **2,047** synchronized i18n keys across 9 locales.
- **Canonical Reference Docs:** `AI_HANDOFF.md`, `CHECKPOINT_V2_19_0.md`, `FX_IAS21_COMPLETE_GUIDE.md`, and `ACCEPTANCE_V2_19_0_AR.md`.

## `v2.20.18` — Priority 7: Period Close Governance & Override KPI Dashboard (2026-12-05)
- **Release Tag:** `v2.20.18` (`e9bed36`) | **Head Commit:** `5328943`
- **Status:** Verified & Released (`295/295` Django tests, `32/32` module contracts, `2,233` i18n keys across 14 locales, `vue-tsc` + `vite build` clean).
- **Delivered:** `GET /api/accounting/periods/governance-summary` (KPIs, top actors, filters, `UTF-8-SIG` CSV export) + `AccountingPage.vue` governance dashboard (6 KPI cards, filter bar, actors breakdown, audit table).
- **Artifacts:**
  - `docs/checkpoints/CHECKPOINT_V2_20_18.md`
  - `docs/acceptance/ACCEPTANCE_V2_20_18_AR.md`
  - `docs/releases/RELEASE_NOTES_V2_20_18.md`

- **[Completed — `v2.20.22` (2026-12-06)] Priority 8 — Period Close Governance Policies, Reopen SoD & Outbox Escalation Alerts:** Ledger-level governance policy settings (`0029_period_governance_policies`), `GET/POST /api/accounting/periods/governance-policy`, SoD enforcement (`403 finance_reopen_sod_violation`), `OutboxEvent` escalation alerts, UI policy controls, and `62/62` accounting tests.

- **[Completed — `v2.21.0` (2026-12-06)] Priority 9 — Automated Fixed-Asset Straight-Line Depreciation Engine & Period-Close Readiness Gate:** Asset straight-line depreciation fields (`assets` `0005`), `DepreciationRun` & `DepreciationRunLine` (`accounting` `0030`), `depreciation-preview` / idempotent `depreciation-run` / `depreciation-runs` endpoints, `unposted_period_depreciation` 8th period-close readiness gate, `AssetDetailPage.vue` & `AccountingPage.vue` UI across 14 locales, and `66/66` accounting/assets/contract tests passing.

- **[Completed — `v2.22.0` (2026-12-06)] Priority 10 — Fixed-Asset Disposal & Derecognition (IAS 16.67–72) and Register Roll-Forward (IAS 16.73(e)):** Disposal fields (`assets` `0007`), idempotent `POST /api/assets/<pk>/dispose` (`asset_disposal` composite entries, `ASSET-DISPOSAL-GAIN`/`LOSS`, `retired` state, unposted-depreciation guardrail), `GET /api/accounting/reports/asset-register` roll-forward with GL reconciliation and `UTF-8-SIG` CSV export, `AssetDetailPage.vue` & `AccountingPage.vue` UI across 14 locales (`2,312` keys), `86/86` tests and `32/32` module contracts passing.

- **`v2.23.0` (Completed 2026-12-06):** Priority 11 — Amortization Schedules (`IAS 38` / `IFRS 15`), 9th Close Gate (`unposted_period_amortization`), and Comparative Financial Statements with Budget Variance (`IAS 1`).

---

## 🌐 Multi-Jurisdiction IFRS / IAS & GCC Compliance Roadmap (`v2.25.0` – `v2.28.0`)

To ensure **ERPi_Pro** serves UAE, GCC, and international enterprises with zero architectural roadblocks, the accounting core extends along four structured priorities:

| Version | Priority | Accounting Standards | Scope & Operational Deliverables (UAE / GCC / IFRS) | Close Readiness Gates |
| :--- | :--- | :--- | :--- | :--- |
| **`v2.25.0`** | **Priority 13** | **IAS 19 (Employee Benefits / EOSB)** & **IFRS 9 (Expected Credit Loss / ECL)** | • **EOSB Engine:** Configurable gratuity rules (UAE Labor Law: 21 days/yr for first 5 years, 30 days/yr thereafter; KSA & custom GCC profiles), monthly accrual runs, and settlement/offboarding reconciliation.<br>• **IFRS 9 ECL Engine:** Configurable `ECLProvisionMatrix` mapped to AR aging buckets (`0-30`, `31-60`, `61-90`, `90+` days) with automated period-end loss-allowance accrual/reversal postings. | • Gate #11: `unposted_period_eosb`<br>• Gate #12: `unposted_period_ecl` |
| **`v2.26.0`** | **Priority 14** | **IAS 2 (Inventories: AVCO / FIFO & NRV Write-Down)** | • Formal inventory cost layer tracking (`AVCO` weighted average & `FIFO` layers).<br>• Period-end `Lower of Cost or Net Realizable Value (NRV)` valuation run with automated write-down journal postings. | • Gate #13: `unreconciled_inventory_nrv` |
| **`v2.27.0`** | **Priority 15** | **IFRS 16 (Leases & Right-of-Use Assets)** | • Present-value discounting engine recognizing `Right-of-Use (ROU) Asset` and `Lease Liability`.<br>• Automated monthly lease schedule splitting cash payments into **Interest Expense**, **Liability Reduction**, and **ROU Depreciation**. | • Gate #14: `unposted_period_lease_schedule` |
| **`v2.28.0`** | **Priority 16** | **IAS 12 (UAE Corporate Tax 9% & Deferred Tax)** & **IFRS 15 (Performance Obligations / POC)** | • **UAE Corporate Tax Engine:** Taxable income computation (`0%` up to `375,000 AED` threshold, `9%` statutory rate), non-deductible expense add-backs, and Deferred Tax (`DTA / DTL`) tracking.<br>• **IFRS 15 Contract Engine:** Multi-obligation contracts, Percentage-of-Completion (`POC`) revenue recognition, unbilled revenue (`Contract Asset`), and contract liabilities. | • Gate #15: `uncalculated_corporate_tax` |


---

## Completed Milestones Update — `v2.25.0` & `v2.26.0` (Verified 2026-12-07)

- **`v2.25.0` (Completed & Tagged — `b1735cb`):** Priority 13 — `IAS 19` End-of-Service Benefits (`EOSBPolicy`, `EOSBAccrualRun`, Gate #11 `unposted_period_eosb`) and `IFRS 9` Expected Credit Loss (`ECLProvisionRule`, `ECLRun`, Gate #12 `unposted_period_ecl`).
- **`v2.26.0` (Completed & Tagged — `b120491`):** Priority 14 — `IFRS 16` Leases & Right-of-Use Assets (`LeaseContract`, `LeaseScheduleLine`, Gate #13 `unposted_period_leases`) and `IAS 12` Deferred Tax (`DeferredTaxConfig`, `DeferredTaxItem`, `DeferredTaxRun`, Gate #14 `unposted_period_deferred_tax`). Verified with **111 / 111** tests passing across `accounting` and `hr`.
- **Next Scheduled Milestone (`v2.27.0` — Priority 15):** `IAS 2` Inventories (AVCO / FIFO cost layers & Lower of Cost or NRV write-down) + `IAS 37` Provisions & Contingent Liabilities with Period-Close Gates #15 & #16.

- **`v2.27.0` (Completed & Tagged — `cc8500c`):** Priority 15 — `IAS 2` Inventory Valuation (`FIFO`/`AVCO` & NRV write-downs, Gate #15 `unreconciled_inventory_nrv`) and `IAS 37` Provisions & Warranties (Gate #16 `unreviewed_period_provisions`).
- **`v2.28.0` (Completed & Tagged):** Priority 16 — `IAS 12` UAE Corporate Tax (`0%` up to `375,000 AED`, `9%` above threshold, Gate #17 `uncalculated_corporate_tax`) and `IFRS 15` Revenue Contracts & POC Recognition (`CONTRACT-ASSET` / `CONTRACT-LIABILITY`, Gate #18 `unrecognized_contract_revenue`). Verified with **136 / 136** tests passing across `accounting`, `projects`, `inventory`, and `hr`, and **32 / 32** contracts verified.
- **`v2.33.0` (Completed & Tagged — `312a6b5`):** Priority 21 — Complete Remaining IFRS/IAS Standards Suite (`IAS 28`, `IFRS 3`, `IFRS 8`, `IAS 19`, `IAS 24`, `IAS 10`, `IAS 41`, `IFRS 18`, `accounting.0043`, Gates #27–#31).
- **`v2.33.2` (Completed & Tagged — 2026-12-08):** Hotfix & Audit Hardening — `IFRS 18` revenue completeness, `require_postable()` GL guard & `audit_reason` (`accounting.0044`), `IAS 28` entry separation, `IAS 28.38` loss floor, `ASSOC-DIV-RECV` dividend lifecycle, and `audit_orphan_entries` (**123 / 123** accounting & sales tests passing).

- **`v2.34.0` (Completed & Tagged on `master` — 2026-12-10):** Systematic Architectural Conformance Across All 19 Financial Engines — unified `FinancialEngine` base class (`modules/accounting/engine_base.py`), routed all 19 IFRS/IAS engines through `posted_entry` + `write_lines` with period/account guards (`AccountPurposeMapping`), standardized pessimistic row-level locking (`select_for_update`) across all 18 posting engines, hardened `audit_associate_dividend_migration --as-of`, and verified **139 / 139** tests passing on PostgreSQL (`127.0.0.1:5432`), **32 / 32** module contracts, and `0` orphan entries.
