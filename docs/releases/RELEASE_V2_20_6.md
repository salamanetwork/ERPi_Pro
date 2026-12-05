# Release Notes — ERPi Pro `v2.20.6`

**Release Date:** 2026-12-04
**Commit:** `8fcc753`
**Tag:** `v2.20.6`

---

## What's New in `v2.20.6`

### 1. Site-Scoped Prepayment Audits (`--site`)
- Operators can now scope prepayment allocation audits and repairs to a single branch/site by passing either its **numeric ID** or **exact site name** (e.g., `--site 1` or `--site "Main Branch"`).
- Passing a non-existent site fails fast with a clear `CommandError` before touching any ledger records.

### 2. Domain Isolation (`--domain all|ap|ar`)
- Added `--domain` to `audit_and_repair_prepayments()` and `manage.py audit_prepayment_allocations` so AP (`SupplierPrepayment`) and AR (`CustomerPrepayment`) reconciliations can be executed independently or together (`all` by default).

### 3. Batched Row Locking (`--batch-size`)
- Replaced monolithic single-transaction locking with deterministic ID chunking (`--batch-size`, default `200`). Each batch runs inside its own short-lived `transaction.atomic()` block with `select_for_update()`, preventing lock contention in high-volume production ledgers.

### 4. Automated Test Coverage
- Added `PrepaymentAuditBatchAndSiteTests` in `erp-backbone/modules/accounting/tests.py` covering site-name filtering, numeric site ID filtering, `batch_size=1` chunk execution, domain isolation, and invalid-site error handling.

---

## Upgrade & Verification Commands

```bash
cd erp-backbone
python3 manage.py audit_prepayment_allocations --domain all --batch-size 200 --json
python3 manage.py test accounting sales --noinput
python3 manage.py audit_modules
```

---

## ملخص الإصدار بالعربية (`v2.20.6`)
- **تصفية التدقيق حسب الفرع (`--site`):** إمكانية حصر تدقيق وإصلاح تخصيصات الدفعات المقدمة في موقع أو فرع محدد بالاسم أو المعرّف الرقمي.
- **عزل النطاق (`--domain`):** إمكانية تشغيل التدقيق على حسابات الموردين (`ap`) أو العملاء (`ar`) بشكل مستقل أو شامل (`all`).
- **المعالجة المجزّأة الذرية (`--batch-size`):** تقسيم الأقفال (`select_for_update`) إلى دفعات صغيرة (افتراضياً `200` سجل لكل دفعة) لتفادي تعليق الجداول في قواعد البيانات الكبيرة.
- **التحقق الآلي:** اجتياز **57/57** اختباراً في `accounting` و`sales` و**32/32** عقداً من عقود الوحدات (`audit_modules`).
