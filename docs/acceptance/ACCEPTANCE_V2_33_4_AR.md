# تقرير القبول الفني والمحاسبي — الإصدار `v2.33.4`

- **التاريخ:** 2026-12-09
- **الفرع والوسم:** `master` (`v2.33.4` — مبني على `v2.33.3` / `061a334`)
- **النطاق المنجز والمعتمد:**
  1. **قفل حساب ذمم توزيعات الشركات الزميلة عند الإعلان (`receivable_account` — `accounting.0047`):**
     - إضافة الحقل المرجعي `receivable_account` إلى نموذج `AssociateDividendDeclaration` لتثبيت الحساب المحاسبي الدقيق الذي تم قيده مديناً لحظة الإعلان (سواء عبر `AccountPurposeMapping` أو الكود الافتراضي `ASSOC-DIV-RECV`).
     - إلزام `receive_associate_distribution` بتسوية التحصيل النقدي على `decl.receivable_account` حصرياً لمنع تشتت الأرصدة عند تغيير إعدادات ربط الحسابات في فترات لاحقة.
  2. **قيد سلامة البيانات على مستوى قاعدة البيانات (`CheckConstraint`):**
     - فرض قيد قاعدة البيانات `fin_assoc_div_decl_entry_or_opening_reason_chk` لضمان احتواء كل إعلان توزيعات إما على قيد يومية مرحّل (`declaration_entry`) أو على سبب تدقيق صريح وغير فارغ (`audit_reason`) للأرصدة الافتتاحية المهاجرة.
  3. **التدقيق المرحلي حسب التاريخ (`--as-of`) والتخصيص الصريح للشركات الزميلة (`--allocations`):**
     - ترقية `audit_associate_dividend_migration` لحساب الأرصدة المرحلية بدقة حتى تاريخ `--as-of` (`الإعلانات <= as_of` مطروحاً منها `التحصيلات <= as_of`).
     - إلزام تمرير `--allocations` بصيغة صريحة عند وجود أكثر من شركة زميلة، والتحقق الصفري التام بعد التسوية، ورفض أي فروق سالبة.
- **نتائج بوابات التحقق والاختبار:**
  - فحص سلامة النظام (`manage.py check`): `0 issues`
  - فحص ترحيلات قاعدة البيانات (`makemigrations --check --dry-run`): `No changes detected` (التهجير `accounting.0047`)
  - تدقيق عقود الموديولات (`manage.py audit_modules`): **32 / 32** عقداً سليماً (`32 contracts passed`)
  - التدقيق الصارم للسجلات اليتيمة (`manage.py audit_orphan_entries --strict`): `OK: 0 orphan POSTED financial records found.`
  - حزمة اختبارات المحاسبة والمبيعات (`manage.py test accounting sales -v 1`): اجتياز **136 / 136** اختباراً بنجاح تام (`OK`)، متضمّنةً جميع اختبارات القبول `v2.33.1`–`v2.33.4` (`23/23`).
