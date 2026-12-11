# Day 1 Investigation Report — Legacy GL Cleanup & Prevention Guard (v2.35.1)

- **Work Order:** v2.35.1 — Legacy GL cleanup + Prevention guard + Fresh install guarantee
- **Baseline Commit (`v2.35.0`):** `ccf1d48` (`HEAD` / `master`: `f3acfe6`)
- **Investigation Date:** 2026-12-11
- **Audit Command:** `python3 manage.py audit_subledger_reconciliation --fail-on-variance --json`
- **Baseline Result (Dev DB `erp_backbone`):** `VARIANCES_FOUND` (`passed_count=5`, `failed_count=3`, `total_checks=8`)

---

## Executive Summary

All three subledger-to-GL variances detected by Gate #32 (`audit_subledger_reconciliation`) on the development database (`erp_backbone`) have been traced to exact database records, timestamps, and code paths:

1. **Accounts Receivable (`ar` — Variance `-686,752.50` AED):** 14 journal entries (`kind='manual'`) posted directly to control account `1300` (`control=True`) on `2026-11-22` with zero corresponding `sales.Document` records (`sales.Document.objects.count() = 69`, none linked to these manual entries). Thirteen entries (`655,252.50` AED) originate from `backbone/management/commands/seed_demo.py`, and one (`entry_id=3`, `31,500.00` AED) was seeded/posted manually.
2. **Inventory (`inventory` — Variance `-838,373.75` AED):** 7 legitimate stock movement entries (`4` `kind='opening'` totaling `708,000.00` AED + `3` `kind='receipt'` totaling `130,373.75` AED) posted to control account `1200` between `2026-11-23` and `2026-12-02` before `inventory.InventoryCostLayer` tracking was populated (`InventoryCostLayer.objects.count() = 0`).
3. **Bank & Cash (`bank_cash` — Variance `-2,876,815.00` AED):** Direct `kind='manual'` entries posted to bank accounts `1110` (`24` lines = `2,509,485.00` AED) and `1120` (`8` lines = `367,330.00` AED) — including `2,293,965.00` AED seeded by `seed_demo.py` — combined with `7` unmatched `BankStatementLine` rows (`match__isnull=True`) across two unclosed November 2026 statements (`status='draft'` and `status='in_progress'`).

---

## Section A1 — Accounts Receivable (`ar`) Discrepancy (`-686,752.50` AED)

- **GL Control Accounts Checked:** `1300` (`Accounts Receivable — الذمم المدينة`, `control=True`), `SALES-AR` (`0` lines)
- **GL Balance:** `686,752.50` AED (`14` lines) | **Subledger Balance:** `0.00` AED | **Variance:** `-686,752.50` AED
- **Classification:** **Category A — Legacy Manual Test/Seed Entries on Control Account (No Subledger Source Document)**

| Entry ID | Kind | Date | Posted At (UTC) | Account | Amount (AED) | Description | Source Origin |
|---:|---|---|---|---|---:|---|---|
| 3 | `manual` | 2026-11-07 | 2026-11-22 10:14:48 | `1300` | 31,500.00 | Monthly Cloud ERP & Maintenance Subscription Revenue Recognition | Initial Dev Seed |
| 133 | `manual` | 2026-09-03 | 2026-11-22 10:35:40 | `1300` | 14,542.50 | Northwind-Gulf Batch Revenue #001 — Abu Dhabi Branch | `seed_demo` |
| 137 | `manual` | 2026-09-11 | 2026-11-22 10:35:40 | `1300` | 22,312.50 | Northwind-Gulf Batch Revenue #005 — Abu Dhabi Branch | `seed_demo` |
| 139 | `manual` | 2026-09-15 | 2026-11-22 10:35:40 | `1300` | 26,197.50 | Northwind-Gulf Batch Revenue #007 — Ras Al Khaimah Depot | `seed_demo` |
| 143 | `manual` | 2026-09-23 | 2026-11-22 10:35:40 | `1300` | 33,967.50 | Northwind-Gulf Batch Revenue #011 — Ras Al Khaimah Depot | `seed_demo` |
| 145 | `manual` | 2026-10-27 | 2026-11-22 10:35:40 | `1300` | 37,852.50 | Northwind-Gulf Batch Revenue #013 — Abu Dhabi Branch | `seed_demo` |
| 149 | `manual` | 2026-10-08 | 2026-11-22 10:35:40 | `1300` | 45,622.50 | Northwind-Gulf Batch Revenue #017 — Abu Dhabi Branch | `seed_demo` |
| 151 | `manual` | 2026-10-12 | 2026-11-22 10:35:40 | `1300` | 49,507.50 | Northwind-Gulf Batch Revenue #019 — Ras Al Khaimah Depot | `seed_demo` |
| 155 | `manual` | 2026-10-20 | 2026-11-22 10:35:40 | `1300` | 57,277.50 | Northwind-Gulf Batch Revenue #023 — Ras Al Khaimah Depot | `seed_demo` |
| 157 | `manual` | 2026-10-24 | 2026-11-22 10:35:40 | `1300` | 61,162.50 | Northwind-Gulf Batch Revenue #025 — Abu Dhabi Branch | `seed_demo` |
| 161 | `manual` | 2026-11-04 | 2026-11-22 10:35:40 | `1300` | 68,932.50 | Northwind-Gulf Batch Revenue #029 — Abu Dhabi Branch | `seed_demo` |
| 163 | `manual` | 2026-11-06 | 2026-11-22 10:35:40 | `1300` | 72,817.50 | Northwind-Gulf Batch Revenue #031 — Ras Al Khaimah Depot | `seed_demo` |
| 167 | `manual` | 2026-11-10 | 2026-11-22 10:35:40 | `1300` | 80,587.50 | Northwind-Gulf Batch Revenue #035 — Ras Al Khaimah Depot | `seed_demo` |
| 169 | `manual` | 2026-11-12 | 2026-11-22 10:35:40 | `1300` | 84,472.50 | Northwind-Gulf Batch Revenue #037 — Abu Dhabi Branch | `seed_demo` |
| **Total** | | | | | **686,752.50** | | |

---

## Section A2 — Inventory (`inventory`) Discrepancy (`-838,373.75` AED)

- **GL Control Accounts Checked:** `1200` (`Inventory`, `control=True`), `INV-TRANSIT` (`0` lines)
- **GL Balance:** `838,373.75` AED (`7` lines) | **Subledger Balance (`InventoryCostLayer`):** `0.00` AED (`0` layers) | **Variance:** `-838,373.75` AED
- **Classification:** **Category B — Legitimate Subledger Stock Movements Missing Retroactive `InventoryCostLayer` Records**

| Entry ID | Kind | Date | Posted At (UTC) | Account | Amount (AED) | Description |
|---:|---|---|---|---|---:|---|
| 173 | `opening` | 2026-11-23 | 2026-11-23 15:53:21 | `1200` | 500,000.00 | `opening / stock movement #96` |
| 174 | `opening` | 2026-11-23 | 2026-11-23 15:53:21 | `1200` | 100,000.00 | `opening / stock movement #97` |
| 175 | `opening` | 2026-11-23 | 2026-11-23 15:54:26 | `1200` | 48,000.00 | `opening / stock movement #98` |
| 176 | `opening` | 2026-11-23 | 2026-11-23 15:55:39 | `1200` | 60,000.00 | `opening / stock movement #99` |
| 179 | `receipt` | 2026-11-29 | 2026-11-29 11:25:14 | `1200` | 51,415.00 | `receipt / stock movement #119` |
| 180 | `receipt` | 2026-11-29 | 2026-11-29 11:25:14 | `1200` | 45,906.25 | `receipt / stock movement #120` |
| 187 | `receipt` | 2026-12-02 | 2026-12-02 15:08:13 | `1200` | 33,052.50 | `receipt / stock movement #121` |
| **Total** | | | | | **838,373.75** | |

---

## Section A3 — Bank & Cash (`bank_cash`) Discrepancy (`-2,876,815.00` AED)

- **GL Accounts Checked:** `1110` (`Emirates NBD Corporate Bank (AED)`, `24` lines = `2,509,485.00` AED), `1120` (`Abu Dhabi Commercial Bank ADCB (AED)`, `8` lines = `367,330.00` AED)
- **GL Balance:** `2,876,815.00` AED | **Cleared/Matched Subledger Balance:** `0.00` AED (`7` unmatched lines) | **Variance:** `-2,876,815.00` AED
- **Classification:** **Category C — Direct `kind='manual'` GL Postings Bypassing Bank Reconciliation + Unmatched Draft/In-Progress Statement Lines**

### A3.1 Unmatched Bank Statement Lines (`match__isnull=True`, Count = 7)

| Line ID | Statement ID (Status) | Date | Amount (AED) | Reference | Description |
|---:|---|---|---:|---|---|
| 8 | 3 (`in_progress` — ADCB) | 2026-11-03 | 89,250.00 | `FT263110094821` | FTS INWARD — AL FUTTAIM INDUSTRIAL LOGISTICS |
| 1 | 1 (`draft` — Emirates NBD) | 2026-11-04 | 89,250.00 | `FT263110094821` | SWIFT / FTS INWARD — AL FUTTAIM INDUSTRIAL LOGISTICS |
| 9 | 3 (`in_progress` — ADCB) | 2026-11-06 | 31,500.00 | `FT263110095104` | SWEEP TRANSFER — SCADA SUBSCRIPTION SETTLEMENT |
| 10 | 3 (`in_progress` — ADCB) | 2026-11-08 | -31,000.00 | `FT263110095889` | OUTWARD WIRE — SIEMENS MIDDLE EAST AUTOMATION |
| 11 | 3 (`in_progress` — ADCB) | 2026-11-11 | -4,850.00 | `DD263110096210` | DEWA / UTILITY AUTOPAY SETTLEMENT |
| 12 | 3 (`in_progress` — ADCB) | 2026-11-13 | 47,040.00 | `FT263110096992` | FTS INWARD — EMIRATES ENERGY & WATER SYSTEMS |
| 13 | 3 (`in_progress` — ADCB) | 2026-11-15 | -125.00 | `CHG263110097100` | MONTHLY CORPORATE ACCOUNT SERVICE FEE |

### A3.2 GL Entries on `1110` & `1120`

- **Account `1110` (`2,509,485.00` AED across 24 `kind='manual'` lines):**
  - `entry_id=131`: `+1,250,000.00` (`Capital & Working Liquidity Injection — Emirates NBD`, `seed_demo`)
  - `entry_id=1`: `+500,000.00` (`Capital injection into Emirates NBD Corporate Bank (AED)`, dev seed)
  - `entry_id=2`: `+89,250.00` (`Industrial PLC & Automation Sales Invoice Settlement — Al Futtaim Logistics`, dev seed)
  - `entry_id=4`: `-6,400.00` (`Abu Dhabi Branch Field Calibration & Operational Expense`, dev seed)
  - `14` `Northwind-Gulf Batch Revenue` entries (`+732,900.00`, `seed_demo`) and `6` `Northwind-Gulf Operational Expenditure` entries (`-56,265.00`, `seed_demo`)
- **Account `1120` (`367,330.00` AED across 8 `kind='manual'` lines):**
  - `entry_id=132`: `+450,000.00` (`ADCB Regional Operating Account Funding`, `seed_demo`)
  - `7` `Northwind-Gulf Operational Expenditure` entries (`-82,670.00`, `seed_demo`)

---

## Section A4 — Manual Posting Prevention Inspection

1. **HTTP API Layer (`accounting/views.py`):**
   - `manual_values()` queries `find(Account, ledger, ..., active=True, detail=True, control=False)` and `manual_post()` checks `row.lines.filter(Q(account__active=False) | Q(account__detail=False) | Q(account__control=True)).exists()` raising `Problem("finance_account_unavailable", 409)`.
2. **Service Layer (`accounting/services.py`):**
   - `posted_entry(ledger, period, day, user, description, kind, values, **extra)` and `write_lines(entry, values)` check only `account.active`, `account.detail`, and `account.ledger_id`. They **do not block `kind="manual"` postings to `account.control=True` or designated control account codes (`1300`, `SALES-AR`, `2200`, `AP-CONTROL`, `1200`, `INV-TRANSIT`, etc.)**.
   - Confirmed via live shell test (`TEST-A4-PREVENTION-CHECK`): `svc.posted_entry(..., kind='manual', values=[(Account('1300'), Decimal('100.00'), None, None), ...])` succeeded and created an entry (subsequently cleaned up).
   - Furthermore, `backbone/management/commands/seed_demo.py` calls `posted_entry(..., kind="manual", ...)` directly on control account `1300`, causing every seeded environment to immediately fail Gate #32.

---

## Section A5 — Fresh Install Verification (`test_fresh_audit`)

Tested on a brand-new PostgreSQL database (`ERP_DB_NAME=test_fresh_audit`):

1. **After `python3 manage.py migrate --noinput` (`EXIT_CODE=0`):**
   - `audit_subledger_reconciliation --fail-on-variance --json`: **`status="CLEAN"`**, **`passed_count=8`**, **`failed_count=0`**, **`EXIT_CODE=0`**.
2. **After `python3 manage.py seed_demo` (`EXIT_CODE=0`):**
   - `audit_subledger_reconciliation --fail-on-variance --json`: **`status="VARIANCES_FOUND"`**, **`passed_count=6`**, **`failed_count=2`**, **`EXIT_CODE=1`**:
     - `ar`: GL `655,252.50` vs Subledger `0.00` (13 `Northwind-Gulf` `kind='manual'` entries on `1300`)
     - `bank_cash`: GL `2,293,965.00` vs Subledger `0.00` (unmatched demo statement lines + direct `kind='manual'` entries on `1110`/`1120`)
   - Temporary database `test_fresh_audit` was dropped immediately after verification.

---

## Section A6 — Git & Scope Verification

- `v2.35.0` tag commit: `30bae65eead81fa731db5ad4b9ae9bcc792b2bbf`
- `master` / `HEAD` commit: `f3acfe65f58131bfa8be686e31d806584e2b7895`
- Working tree status: Zero Python/application code changes made during Day 1 (RL1 respected).

---

## Final Day 1 Declaration

`INVESTIGATION COMPLETE — All 3 discrepancies classified. Awaiting sign-off before Day 2.`
