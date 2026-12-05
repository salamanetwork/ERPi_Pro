# شهادة القبول والإغلاق الفني — الإصدار `v2.20.7` (ERPi Pro)

- **الإصدار المستهدف:** `v2.20.7`
- **الالتزامات المرجعية (Git Commits):** `6eb2aea` (حزمة المعالجة الأساسية) + `2f93add` (تضمين قيود `fx_adjustment` في المطابقة الثلاثية)
- **تاريخ الاعتماد:** 2026-12-04
- **الحالة النهائية:** معتمد ومغلق بالكامل (`CLEAN` / `47/47 Tests Passed`)

---

## 1. ملخص النطاق الفني المنفذ

1. **عزل القيمة الدفترية لتطبيقات الدفعات المقدمة (`Migration 0026`):**
   - إضافة الحقل `prepayment_carrying_amount` إلى نموذج `SupplierPrepaymentApplication` عبر الترحيل `accounting.0026_supplierprepaymentapplication_carrying_amount` مع تعبئة نسبية للبيانات التاريخية متعددة الفواتير.
   - تحديث `payable_views.py` (`_prepayment_balances` والاستعلامات الفرعية وعمليات `apply`) لخصم التدفق الدفتري الفعلي من `AP-PREPAY` بدلاً من القيمة الأساسية لالتزام الفاتورة، مما يمنع نشوء أرصدة يتيمة عند اختلاف أسعار الصرف بين الدفعة والفاتورة والرد.
   - التحقق عبر الاختبار التكاملي: `test_partial_application_different_rates_then_full_refund_clears_ap_prepay`.

2. **المطابقة الثلاثية لأرصدة العملات الأجنبية (`audit_orphan_fx.py`):**
   - ترقية أداة `audit_orphan_fx` للتحقق الثلاثي المتزامن بين:
     1. رصيد دفتر الأستاذ العام لحساب `AP-PREPAY` (شاملاً قيود `fx_adjustment` المرجعية).
     2. صافي القيمة الدفترية المفتوحة في الدفتر المساعد للدفعات المقدمة (`open_base_amount`).
     3. تطابق أطراف التسوية والرد مع فروق الصرف المحققة (`three_way_gl_drift` و `counterpart_fx_drift`).
   - تغطية الاختبار: `test_audit_orphan_fx_three_way_prepayment_reconciliation`.

3. **تشديد نطاق فلترة المواقع (`prepayment_audit.py` و `audit_prepayment_allocations.py`):**
   - فصل معاملات `--site-id` و `--site-name`، ورفض المدخلات الفارغة للموقع، وإلزام تمرير `--all-sites` صراحةً عند تشغيل أوامر الإصلاح (`--repair`) عبر جميع المواقع.

---

## 2. التسوية المحاسبية التاريخية ونتائج التدقيق النهائي

- **معالجة الدفعة التاريخية `VP-000001` (Yokogawa Gulf Process Control):**
  - رصدت أداة التدقيق فرقاً تاريخياً بقيمة `-2.50 AED` ناتجاً عن قيد الرد `Entry#193` المسجل قبل التحديث.
  - تم ترحيل قيد التسوية `Entry#194` (`kind="fx_adjustment"`, `+2.50 AED` على `AP-PREPAY` مقابل `-2.50 AED` على `FX-REALIZED`) وتصحيح `prepayment_carrying_amount` لسجل الرد `Refund#1` إلى `3670.00 AED`.

- **نتائج الفحوصات الصارمة على بيئة التشغيل:**
  - `python3 manage.py check` ← `System check identified no issues (0 silenced).`
  - `python3 manage.py showmigrations accounting` ← جميع الترحيلات مطبقة `[X]` حتى `0026_supplierprepaymentapplication_carrying_amount`.
  - `python3 manage.py audit_orphan_fx --strict --fail-on-orphan` ← `CLEAN` (`Critical Errors: 0`, `Account Orphans: 0`, `Document Orphans: 0`, `Unbalanced Entry: 0`, `Review Warnings: 0`).
  - `python3 manage.py audit_prepayment_allocations --all-sites` ← `[AP] discrepancies=0`, `[AR] discrepancies=0`.
  - `python3 manage.py test accounting --keepdb` ← `Ran 47 tests — OK`.
