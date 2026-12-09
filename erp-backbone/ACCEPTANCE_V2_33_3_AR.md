# شهادة القبول الفني والمحاسبي — الإصدار `v2.33.3`
**النظام:** ERPi_Pro (`erp-backbone`)  
**التاريخ:** 2026-12-09  
**النطاق:** إغلاق الفجوات الزمنية والمحاسبية (`L4–L6`) في ترحيل القيود وتعيين الحسابات وتدقيق أرصدة الترقية

---

## ١. التحصينات المنفّذة

1. **حراسة الفترات المحاسبية ومنع التلاعب الزمني (`L4`):**
   - إضافة `validate_entry_period()` و`derive_period_for_date()` في `modules/accounting/services.py` وربطهما مباشرة بالدالة المركزية `posted_entry()`.
   - فرض احتواء تاريخ القيد (`start <= date <= end`)، وانفتاح الفترة (`closed_at is None`)، وتطابق دفتر الأستاذ (`period.ledger_id == ledger.id`).
   - رفض أي تحصيل توزيعات أرباح (`receive-dividend`) بتاريخ يسبق تاريخ الإعلان (`assoc_receipt_before_declaration`) أو في فترة مغلقة دون أي آثار جانبية.

2. **الربط الدلالي الصارم للحسابات (`L5`):**
   - ترقية `resolve_active_account()` للتحقق المركب من `(code + kind)` معاً، ورفض مطابقة الكود إذا اختلف نوع الحساب (`finance_account_kind_mismatch`).
   - إضافة نموذج `AccountPurposeMapping` (تهجير `accounting.0046`) لربط كل غرض محاسبي بحساب تفصيلي نشط ومعتمد على مستوى دفتر الأستاذ.
   - تعطيل السقوط العشوائي لحسابات الأصول غير النقدية في `receive_associate_distribution()` مع استبعاد حسابي الاستثمار (`INV-ASSOC`) والذمم (`ASSOC-DIV-RECV`).

3. **أمر تدقيق ومطابقة أرصدة الترقية (`L6`):**
   - استحداث أمر الإدارة `audit_associate_dividend_migration` لمطابقة رصيد الأستاذ العام (`ASSOC-DIV-RECV`) مع سجلات `AssociateDividendDeclaration`.
   - دعم التسوية المحكومة للأرصدة الافتتاحية التاريخية عبر `--allow-opening` بشرط تقديم سبب تدقيقي إلزامي (`--reason`).

---

## ٢. نتيجة الاختبارات وبوابات الجودة

- **بوابة القيود اليتيمة (`audit_orphan_entries --strict`):** `OK: 0 orphan POSTED financial records found.`
- **بوابة مطابقة الترقية (`audit_associate_dividend_migration`):** `OK: associate dividend migration audit clean.`
- **حزمة اختبارات `accounting` و`sales` الكاملة:** اجتياز **١٣٣ من ١٣٣ اختباراً (`133/133 OK`)** بما يشمل حزمة `test_v2333_period_account_and_migration.py` وبوابات التوافق الساكن (`AST`).
