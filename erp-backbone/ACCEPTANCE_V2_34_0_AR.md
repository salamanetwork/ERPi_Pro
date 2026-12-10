# شهادة القبول الهندسي والمحاسبي — الإصدار `v2.34.0`

- **التاريخ:** ١٠ ديسمبر ٢٠٢٦ م
- **الفرع:** `feat/v2.34.0-systematic-conformance`
- **قاعدة البيانات المختبرة:** PostgreSQL (`127.0.0.1:5432` — `erp_backbone`)
- **حالة البوابات والاختبارات:** ناجحة بالكامل (`١٣٩/١٣٩` اختبار انحدار + `٣٢` عقد تكامل + `٠` قيود يتيمة)

---

## ١. الملخص التنفيذي للمطابقة المعمارية المنهجية

تم توحيد جميع المحركات المحاسبية والمالية في النظام (١٩ محركاً عبر معايير IFRS/IAS) تحت طبقة الأساس الموحدة `FinancialEngine` (`modules/accounting/engine_base.py`) لضمان:

1. **إلغاء الإنشاء المباشر للقيود (`Entry.objects.create`):** تحويل جميع محركات الترحيل (بما فيها `agriculture.py`، و`business_combinations.py`، و`employee_benefits.py`، و`equity_associates.py`، و`subsequent_events.py`) للمرور الإلزامي عبر `FinancialEngine.post_journal(...)` -> `posted_entry(...)` -> `write_lines(...)`.
2. **توحيد حراسة الفترات والحسابات (`Period & Account Guards`):** فرض التحقق الصارم من حالة الفترة المحاسبية (`validate_entry_period`) ونشاط وتفصيل الحسابات المرتبطة (`resolve_active_account` و`AccountPurposeMapping`) قبل أي ترحيل.
3. **القفل المتشائم على مستوى الصفوف (`Pessimistic Row-Level Locking`):** تطبيق `select_for_update` / `FinancialEngine.lock_records` على كافة المحركات المُرحِّلة (١٨ محرك ترحيل + محرك ربحية السهم `earnings_per_share.py`) لمنع التعارض التزامني على PostgreSQL.
4. **تصلب أمر التدقيق التاريخي (`audit_associate_dividend_migration`):** دعم التصفية الزمنية `--as-of` وفق سجل التدقيق التاريخي.

---

## ٢. نتائج بوابات التحقق على PostgreSQL (`127.0.0.1:5432`)

| البوابة / الحزمة | الأمر المنفذ | النتيجة |
|---|---|---|
| مطابقة المخطط والترحيلات | `python3 manage.py makemigrations --check --dry-run` | `No changes detected` |
| عقود تكامل الوحدات | `python3 manage.py audit_modules` | `32 contracts passed.` |
| التدقيق الصارم للقيود اليتيمة | `python3 manage.py audit_orphan_entries --strict` | `OK: 0 orphan POSTED financial records found.` |
| بوابة المطابقة الثابتة والتشغيلية | `python3 manage.py test accounting.test_v234_systematic_conformance -v 2` | `Ran 3 tests — OK` |
| حزمة الانحدار الكاملة (`accounting` + `sales`) | `python3 manage.py test accounting sales -v 1` | `Ran 139 tests — OK` |

---

## ٣. الاعتماد

يُعتمد الإصدار `v2.34.0` جاهزاً للدمج في الفرع الرئيسي `master` والإصدار الإنتاجي.
