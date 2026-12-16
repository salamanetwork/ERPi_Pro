# 🏛️ ERPi_Pro — Enterprise Resource Planning & IFRS/IAS Financial Engine

**نظام تخطيط موارد المؤسسات المتكامل ومحرك المحاسبة المالية وفق المعايير الدولية (IFRS / IAS)**

[![Release](https://img.shields.io/github/v/release/salamanetwork/ERPi_Pro?style=for-the-badge&color=0ea5e9&label=Release)](https://github.com/salamanetwork/ERPi_Pro/releases/tag/v2.46.0)
[![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django_&_DRF-Enterprise_Core-092E20?style=for-the-badge&logo=django&logoColor=white)](https://www.djangoproject.com/)
[![Vue 3](https://img.shields.io/badge/Vue_3_+_TypeScript-Vite-4FC08D?style=for-the-badge&logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-ACID_&_Row_Locks-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![i18n](https://img.shields.io/badge/Locales-14_Languages_(2,569_Keys)-f59e0b?style=for-the-badge)](#-global-localization--rtl-14-languages)
[![Contracts](https://img.shields.io/badge/Enterprise_Modules-34_Verified-10b981?style=for-the-badge)](#-modular-architecture-34-verified-modules)

[English Overview](#-executive-overview) • [النظرة العامة بالعربية](#-النظرة-العامة-بالعربية) • [IFRS/IAS Engine](#-ifrs--ias-accounting-compliance-matrix) • [Live UI Preview](#-live-bilingual-interface-english--العربية) • [Quick Start](#-quick-start-local-development) • [Architecture](#-system-architecture)

---

## 🎯 Executive Overview

**ERPi_Pro** is a modular, multi-entity, multi-currency **Enterprise Resource Planning (ERP)** platform engineered for organizations requiring **audit-grade accounting**, **strict period-close governance**, and **end-to-end operational integration** across finance, supply chain, manufacturing, HR/payroll, projects, POS, and CRM.

Unlike lightweight invoicing tools, **ERPi_Pro** enforces **true double-entry accounting invariants at the database level**, implements **32 automated period-close readiness gates**, and supports **full bilingual RTL/LTR operations** across **14 languages** out of the box.

## 🌟 النظرة العامة بالعربية

**ERPi_Pro** هو نظام تخطيط موارد مؤسسات (**ERP**) متكامل، متعدد الفروع والكيانات، ومتعدد العملات، مصمّم للمؤسسات التي تتطلب **محاسبة مالية بمستوى التدقيق الخارجي (Audit-Grade)**، وحوكمة صارمة لإقفال الفترات المالية، وربطاً تشغيلياً شاملاً بين المحاسبة، والمبيعات، والمشتريات، والمخزون، والتصنيع، والأصول الثابتة، والموارد البشرية، ونقاط البيع، وإدارة المشاريع.

يفرض النظام قيود القيد المزدوج وتوازن العملات على مستوى قاعدة البيانات، ويضم **32 بوابة تحقق آلية لجاهزية إقفال الفترة المحاسبية**، مع دعم أصيل كامل للواجهات العربية (RTL) واللغات العالمية عبر **14 لغة متزامنة**.

---

## 🖥️ Live Bilingual Interface (English & العربية)

> All documentation screenshots are automatically generated and verified against live backend workflows via `manage.py capture_module_docs`.

| 🇬🇧 English Workspace (LTR) | 🇦🇪 الواجهة العربية (RTL) |
| :---: | :---: |
| ![Accounting English UI](erp-backbone/backbone/static/docs/screenshots/accounting/workflow.en.png)<br>**General Ledger, Financial Statements & Period Governance** | ![Accounting Arabic UI](erp-backbone/backbone/static/docs/screenshots/accounting/workflow.ar.png)<br>**دفتر الأستاذ العام، القوائم المالية، وحوكمة إقفال الفترات** |
| ![Sales & AR English UI](erp-backbone/backbone/static/docs/screenshots/sales/workflow.en.png)<br>**Order-to-Cash, Multi-Currency AR & IFRIC 22 Prepayments** | ![Sales & AR Arabic UI](erp-backbone/backbone/static/docs/screenshots/sales/workflow.ar.png)<br>**دورة المبيعات والتحصيل متعدد العملات والدفعات المقدمة** |
| ![Manufacturing English UI](erp-backbone/backbone/static/docs/screenshots/manufacturing/workflow.en.png)<br>**Bill of Materials (BOM), Production Orders & Costing** | ![Manufacturing Arabic UI](erp-backbone/backbone/static/docs/screenshots/manufacturing/workflow.ar.png)<br>**قوائم المواد (BOM) وأوامر التصنيع واحتساب التكاليف** |

---

## 📊 IFRS & IAS Accounting Compliance Matrix

Every financial engine in `erp-backbone/modules/accounting/` is built against explicit international accounting standards and verified by automated regression suites (**261/261 accounting tests passing**):

| Standard | Capability | Technical Implementation & Key Endpoints |
| :--- | :--- | :--- |
| **IAS 1** | **Financial Statements & Budget Variance** | Trial Balance, Income Statement, Balance Sheet, plus **Comparative Statements** (`variance_amount`, `variance_pct`, `budget_version_id`) with `UTF-8-SIG` CSV export (`/api/accounting/reports/comparative-*`). |
| **IAS 7** | **Cash Flow Statement (Indirect Method)** | Reconciles net income to operating cash flow via non-cash adjustments (depreciation, amortization, unrealized FX) and working-capital deltas, plus investing/financing flows & cash reconciliation (`GET /api/accounting/reports/cash-flow`). |
| **IAS 16** | **Fixed Assets, Depreciation & Disposal** | Automated monthly & supplementary delta depreciation (`straight_line`, `available_for_use_date`, prospective estimate changes), composite **Asset Disposal** (`ASSET-DISPOSAL-GAIN` / `LOSS`), and **Roll-Forward Asset Register** (`IAS 16.73(e)`). |
| **IAS 21** | **Multi-Currency & Unrealized FX Revaluation** | Dual-currency ledger postings, historical rate preservation, period-end unrealized FX revaluation runs with next-period auto-reversal, and FX exposure reporting. |
| **IAS 38 / IFRS 15** | **Prepaid Expenses & Deferred Revenue Amortization** | `AmortizationSchedule` & batch runs (`straight_line` & `actual_days`) with final-period rounding absorption (`POST /api/accounting/amortization-run`). |
| **IFRIC 22** | **Foreign Currency Prepayment Tranches** | Tranche-level historical exchange rate isolation for AP & AR prepayments, partial applications, sequential refunds, and carrying-amount provenance auditing (`audit_carrying_amount_sources`). |
| **IFRS 10** | **Multi-Entity Consolidation & Eliminations** | Reciprocal `IntercompanyEliminationRule` engine producing 3-column statements (**Combined / Eliminations / Consolidated**) with reciprocal balance checks (`GET /api/accounting/reports/consolidation`). |
| **UAE / GCC VAT** | **VAT Return & Tax Audit Pack** | 5-box VAT Return report (`GET /api/accounting/reports/vat-return`), filing lifecycle (`draft` -> `filed`), and tax audit trail. |
| **IFRS 9** | **Expected Credit Loss (ECL)** | Configurable AR aging-bucket ECL matrix (`0–30`, `31–60`, `61–90`, `90+` days) with automated net impairment/reversal postings (`POST /api/accounting/ecl/run`). |
| **IFRS 16** | **Leases & Right-of-Use Assets** | Present-value discounting for `ROU-ASSET` & `LEASE-LIABILITY`, effective-interest & straight-line ROU depreciation schedules, and period batch runs (`POST /api/accounting/leases/period-run`). |
| **IAS 12** | **Deferred Tax Assets & Liabilities** | Deductible & taxable temporary difference tracking (9% UAE Corporate Tax default) with automated `DTA` / `DTL` movement postings (`POST /api/accounting/deferred-tax/run`). |
| **IAS 19** | **Employee End-of-Service Benefits (EOSB)** | UAE Labor Law gratuity tiers (`21` days/yr first 5 yrs, `30` days/yr thereafter), monthly accrual runs, and offboarding settlement reconciliation. |

### 🛡️ 32 Automated Period-Close Readiness Gates & 18/18 Subledger Parity

Before any accounting period can be locked (`evaluate_period_close_readiness`), **ERPi_Pro** executes **14 automated governance checks** with Segregation of Duties (SoD), override audit trails, and async `OutboxEvent` alerts:

1. Unbalanced or unposted draft journal entries
2. Sequential prior-period lock enforcement
3. Open bank reconciliation statements
4. Unreconciled GRNI / clearing variances
5. Orphan FX carrying-amount residuals (`audit_orphan_fx`)
6. Period-end unrealized FX revaluation verification
7. Subledger-to-GL control account reconciliation (AR / AP / Inventory)
8. `unposted_period_depreciation` (**IAS 16** depreciation completeness gate)
9. `unposted_period_amortization` (**IAS 38 / IFRS 15** amortization completeness gate)
10. `unfiled_period_vat_return` (**VAT** filing completeness gate)
11. `unposted_period_eosb` (**IAS 19** End-of-Service Benefits accrual gate)
12. `unposted_period_ecl` (**IFRS 9** Expected Credit Loss provisioning gate)
13. `unposted_period_leases` (**IFRS 16** Right-of-Use depreciation & lease interest gate)
14. `unposted_period_deferred_tax` (**IAS 12** Deferred Tax movement gate)

---

## 🧩 Modular Architecture (34 Verified Modules)

The platform backbone enforces strict module boundary contracts (`python3 manage.py audit_modules` -> **32/32 contracts passed**):

| Domain | Modules | Core Capabilities |
| :--- | :--- | :--- |
| **Executive BI & Automation** | `bi_analytics`, `automation` | Real-time liquidity/profitability KPIs, 30/60/90-day cash flow forecasting, site benchmarking, threshold alerts, CSV export, and event-driven JSON workflow automation. |
| **Core Finance** | `accounting`, `bank_reconciliation`, `billing_core`, `expenses` | Double-entry GL, multi-currency FX, IFRS/IAS reports, budgeting, bank statement import & FX matching, recurring billing, employee expense claims. |
| **Revenue & CRM** | `sales`, `crm`, `pos`, `subscriptions`, `marketing` | Quotes -> Orders -> Deliveries -> Invoices -> Credit Notes, IFRIC 22 customer prepayments, multi-terminal POS with shift/refunds, subscription billing cycles, CRM pipeline & campaign governance. |
| **Supply Chain & Ops** | `purchasing`, `inventory`, `supply`, `manufacturing`, `assets`, `workorders` | Requisitions -> POs -> GRNs -> 3-way invoice match, multi-warehouse stock & transfers, inter-site transit, BOM & production orders, fixed asset lifecycle & preventive maintenance. |
| **People & Projects** | `hr`, `payroll`, `projects`, `scheduling`, `helpdesk` | Employee directory, attendance & overtime, leave/offboarding approvals, multi-currency payroll posting, project timesheets & job costing, SLA helpdesk & bookings. |
| **Platform & Portal** | `backbone`, `parties`, `planner`, `internal_messaging`, `work_groups`, `media_service`, `publication`, `public_identity` | RBAC & delegation, SoD governance, transactional `OutboxEvent` & webhooks, unified party master, Kanban boards, internal messaging, DAM media library, public portal & CMS. |

---

## 🌍 Global Localization & RTL (14 Languages)

`ERPi_Pro` maintains **100% translation key parity (`2,569` paired keys)** verified in CI via `npm run check:i18n`:

`ar` (العربية - RTL) • `en` (English) • `fa` (فارسی - RTL) • `ur` (اردو - RTL) • `fr` (Français) • `de` (Deutsch) • `es` (Español) • `tr` (Türkçe) • `ru` (Русский) • `pl` (Polski) • `hi` (हिन्दी) • `ja` (日本語) • `zh-Hans` (简体中文) • `zh-Hant` (繁體中文)

---

## 🏗️ System Architecture

```text
ERPi_Pro/
├── erp-backbone/
│   ├── backbone/                  # Core kernel: RBAC, AuditEvent, OutboxEvent, Sites, SOP Docs
│   ├── modules/                   # 34 pluggable domain apps with enforced module contracts
│   ├── frontend/                  # Vue 3 + TypeScript + Vite SPA (14 locales, RTL/LTR)
│   └── deploy/                    # Production Docker Compose, Nginx, Gunicorn & Postgres configs
├── docs/
│   ├── checkpoints/               # Verified milestone checkpoints (through CHECKPOINT_V2_46_0.md)
│   ├── acceptance/                # Arabic technical & accounting acceptance reports
│   ├── releases/                  # Bilingual release notes (through RELEASE_NOTES_V2_46_0.md)
│   └── guides/                    # Architecture, Deployment, FX/IAS 21, Manufacturing & Roadmap guides
├── AI_HANDOFF.md                  # Canonical single-source-of-truth engineering handoff
├── SESSION_HANDOFF.md             # Active session baseline & next milestone state
└── CHANGELOG.md                   # Full chronological release history
```

### Engineering & Security Guarantees

- **Concurrency & ACID Safety:** Uses PostgreSQL `SELECT FOR UPDATE` row-level locking, atomic transactions, and `Idempotency-Key` (`once()`) middleware to prevent double-posting or stock race conditions under parallel requests.
- **Immutable Audit Trail:** Every sensitive mutation (period close/reopen, governance override, manual journal entry, asset disposal, VAT filing) writes structured `AuditEvent` records with actor, timestamp, and reason enforcement.
- **CSV / Excel Export Readiness:** All financial reports export cleanly with `UTF-8-SIG` BOM encoding so Arabic and multilingual headers open natively in Microsoft Excel without character corruption.

---

## ⚡ Quick Start (Local Development)

### 1. Prerequisites
- **Python 3.11+** & **PostgreSQL 14+**
- **Node.js 20+** & **npm**

### 2. Backend Setup (Django + DRF)

```bash
git clone [https://github.com/salamanetwork/ERPi_Pro.git](https://github.com/salamanetwork/ERPi_Pro.git)
cd ERPi_Pro

python3 -m venv .venv
source .venv/bin/activate
pip install -r erp-backbone/requirements.txt

cd erp-backbone
cp .env.example .env   # Configure DB_NAME, DB_USER, DB_PASSWORD, SECRET_KEY
set -a && source .env && set +a

python3 manage.py migrate
python3 manage.py collectstatic --noinput
python3 manage.py runserver 127.0.0.1:8000
```

### 3. Frontend Setup (Vue 3 + TypeScript + Vite)

```bash
cd /path/to/ERPi_Pro/erp-backbone/frontend
npm install
npm run dev
```

### 4. Verification & Quality Gates

```bash
# 1. Verify all 32 module boundary contracts
cd /path/to/ERPi_Pro/erp-backbone && set -a && source .env && set +a
python3 manage.py audit_modules

# 2. Run core financial & cross-module regression suite (91 tests)
python3 manage.py test accounting assets sales backbone.test_module_contract -v 2

# 3. Verify 14-locale i18n parity, TypeScript types & production bundle
cd /path/to/ERPi_Pro/erp-backbone/frontend
npm run check:i18n && npx vue-tsc --noEmit && npm run build
```

---

## 🚀 Production Deployment

Production-ready orchestration templates are located under `erp-backbone/deploy/` (Nginx reverse proxy, Gunicorn workers, PostgreSQL initialization, and automated backup scripts):

- **Deployment Guide (AR):** [`docs/guides/DEPLOYMENT_GUIDE_AR.md`](docs/guides/DEPLOYMENT_GUIDE_AR.md)
- **Architecture Guide:** [`docs/guides/ARCHITECTURE_GUIDE.md`](docs/guides/ARCHITECTURE_GUIDE.md)
- **FX & IAS 21 Complete Guide:** [`docs/guides/FX_IAS21_COMPLETE_GUIDE.md`](docs/guides/FX_IAS21_COMPLETE_GUIDE.md)

---

## 📚 Documentation & Release History

- **Current Release (`v2.46.0`):** [`docs/releases/RELEASE_NOTES_V2_46_0.md`](docs/releases/RELEASE_NOTES_V2_46_0.md)
- **Previous Release (`v2.45.0`):** [`docs/releases/RELEASE_NOTES_V2_45_0.md`](docs/releases/RELEASE_NOTES_V2_45_0.md)
- **Latest Technical Checkpoint:** [`docs/checkpoints/CHECKPOINT_V2_46_0.md`](docs/checkpoints/CHECKPOINT_V2_46_0.md)
- **Arabic Acceptance Report:** [`docs/acceptance/ACCEPTANCE_V2_46_0_AR.md`](docs/acceptance/ACCEPTANCE_V2_46_0_AR.md)
- **AI Engineering Handoff:** [`AI_HANDOFF.md`](AI_HANDOFF.md)
- **Master Feature Roadmap:** [`docs/guides/erpi_pro_master_handoff_roadmap.md`](docs/guides/erpi_pro_master_handoff_roadmap.md)
- **Full Changelog:** [`CHANGELOG.md`](CHANGELOG.md)

---

Engineered & Maintained by **Ahmed Salama** ([@salamanetwork](https://github.com/salamanetwork))
