# شهادة قبول واعتماد إصدار ERPi_Pro (v2.35.1)

**تاريخ الاعتماد:** ١١ ديسمبر ٢٠٢٦ م  
**رقم الإصدار:** `v2.35.1`  
**الحالة النهائية:** معتمد وجاهز للإنتاج (`ACCEPTED — CLEAN 8/8`)

---

## ١. ملخص نطاق العمل والضوابط المطبّقة

تم استكمال وتفعيل منظومة الوقاية والتسوية المحاسبية لمنع انحراف أرصدة حسابات الرقابة في الأستاذ العام عن الدفاتر الفرعية:

1. **الدرع الوقائي لحسابات الرقابة (`Prevention Guard`):**
   - حظر الترحيل اليدوي المباشر (`source_type="manual"`) على أي حساب رقابة (`control=True`) أو أي من أكواد الرقابة المحجوزة (`1000`, `1100`, `1200`, `1300`, `1350`, `1500`, `1600`, `1610`) عبر `validate_control_account_posting` و`write_lines`.
   - السماح الحصري لمحركات الدفاتر الفرعية الآلية أو عمليات التصحيح المصرّح بها صراحةً (`allow_control_accounts=True`).
2. **قيد قاعدة البيانات (`Migration 0048`):**
   - فرض القيد `fin_account_control_requires_detail` لضمان عدم تحويل أي حساب رقابة إلى حساب تجميعي (`detail=False`).
3. **محرك تسوية القيود التاريخية (`reconcile_legacy_gl_v2351`):**
   - معالجة الفروقات التاريخية بأمان وتكرارية منضبطة (`Idempotent`) عبر قيود عكسية نظامية، وتحديث طبقات تكلفة المخزون، ومواءمة بنود كشوف البنوك.
4. **ضمان نظافة التثبيت الجديد (`seed_demo`):**
   - دمج التحقق والتسوية التلقائية ضمن أمر تهيئة البيانات التجريبية والتثبيت الجديد لضمان مطابقة فورية بنسبة ١٠٠٪.

---

## ٢. نتائج التدقيق والاختبارات الموثقة

| معيار الفحص والتدقيق | النتيجة | التفاصيل الموثقة |
| :--- | :---: | :--- |
| **مطابقة الدفاتر الفرعية مع الأستاذ العام** | **CLEAN (8/8)** | صفر فروقات (`Variance = 0.00`) عبر جميع المجالات المحاسبية الثمانية (`AR`, `AP`, `Inventory`, `Fixed Assets`, `EOSB`, `Bank/Cash`, `Associate Investments`, `Dividend Receivable`). |
| **مجموعة اختبارات v2.35.1 الجديدة** | **9 / 9 PASS** | اجتياز جميع اختبارات الدرع الوقائي وقيد قاعدة البيانات والتسوية والتكرار الآمن (`4.225s`). |
| **حزمة اختبارات وحدة المحاسبة الكاملة** | **151 / 151 PASS** | توافق كامل بنسبة ١٠٠٪ عبر كافة الاختبارات التاريخية والحديثة (`IFRS` / `IAS`). |
| **فحص سلامة نظام Django (`check`)** | **0 Issues** | لا توجد أي تحذيرات أو أخطاء بنيوية. |

---

## ٣. الملفات المعتمدة في الإصدار

- `modules/accounting/models.py`
- `modules/accounting/services.py`
- `modules/accounting/migrations/0048_v2351_control_account_prevention_guard.py`
- `modules/accounting/management/commands/reconcile_legacy_gl_v2351.py`
- `backbone/management/commands/seed_demo.py`
- `modules/accounting/test_v2351_prevention_guard.py`
- `modules/accounting/test_v235_subledger_reconciliation.py`
- `modules/accounting/test_v2331_gl_integration.py`
- `modules/accounting/tests.py`
