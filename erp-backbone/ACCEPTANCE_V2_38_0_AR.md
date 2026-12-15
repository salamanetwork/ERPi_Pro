# تقرير القبول الفني والمحاسبي — الإصدار `v2.38.0` (ERPi_Pro)

## ١. الملخص التنفيذي وتصحيحات الدقة (Triple Guard Accuracy & Scope Clarifications)
يُوثّق هذا الإصدار (`v2.38.0`) الإغلاق المحاسبي المُتحقَّق منه لوحدة المحاسبة (`modules/accounting`) وفق التسلسل المعتمد من ٥ التزامات (`RL73`–`RL81`):

1. **توضيح دقة الحراسة الثلاثية (`Triple Guard Accuracy`):**
   - **الحارس الأول (منع الإدراج الجماعي المباشر):** حظر `Entry.objects.bulk_create` و`Line.objects.bulk_create` عبر فحص AST (`test_v2355_seed_guard.py`).
   - **الحارس الثاني (حراسة الحسابات الرقابية و`opening_balance_source`):** حظر الترحيل المباشر إلى الحسابات الرقابية عبر إشارات `pre_save` وإلزام تحديد `opening_balance_source` لقيود الأرصدة الافتتاحية (`RL32`–`RL41`).
   - **الحارس الثالث (حراسة مطابقة الدفاتر الفرعية — ١٨ ثابتاً محاسبياً `CLEAN 18/18`):** توحيد مصدر حقيقة الاشتراكات (`SubscriptionGLPosting`) داخل الثابتين `#9` (`deferred_revenue`) و`#10` (`sales_vat`) مع إغلاق فجوة `seed_demo.py` عبر دعم قيود الإيراد والضريبة الدفعية بسجلات `SalesDocument` وأحداث ترحيل موثّقة.

2. **توضيحات النطاق المحاسبي (`Scope Clarifications`):**
   - **إفصاح رأس المال `3900` في الميزانية العمومية (`IAS 1.79(a)`):** إضافة كائن الإفصاح `disclosures.share_capital` وربطه بصف حساب `3900` في `build_comparative_balance_sheet` لعرض القيمة الدفترية وعدد الأسهم المُصدرة وتفاصيل الفئات من `EquityShareCapital` للمقارنة بين الفترتين.
   - **التقارير المرحلية (`IAS 34`):** إضافة `modules/accounting/interim_reporting.py` ونقطة النهاية `GET /api/accounting/ias34-interim-report` لإصدار القوائم المالية المرحلية المختصرة (قائمة الدخل، المركز المالي، التدفقات النقدية، التغير في حقوق الملكية، والإيضاحات التفسيرية).
   - **إفصاحات الأدوات المالية والمخاطر (`IFRS 7`):** إضافة `modules/accounting/financial_instruments_disclosure.py` ونقطة النهاية `GET /api/accounting/ifrs7-disclosures` لتصنيف الأصول والالتزامات المالية وتحليل مخاطر الائتمان (`ECL`) والسيولة وحساسية العملات الأجنبية (`±5%`).
   - **قياس القيمة العادلة (`IFRS 13`):** إضافة `modules/accounting/fair_value.py` والنموذج `FairValueMeasurement` (`0054_v2380_task_c_ifrs13_fair_value.py`) ونقطة النهاية `GET/POST /api/accounting/ifrs13-fair-value` لتسلسل المستويات الثلاثة (`Level 1/2/3`) وتسوية حركات المستوى الثالث.

## ٢. نتائج التحقق والاختبارات
- **حزمة اختبارات `v2.38.0` الكاملة:** نجاح تام لجميع الاختبارات (`RL73`، `seed_demo`، `BS 3900 share_capital`، `IAS 34 / IFRS 7 / IFRS 13`).
- **فحص الترحيلات (`makemigrations --check --dry-run`):** `No changes detected`.
- **مطابقة الدفاتر الفرعية (`audit_subledger_reconciliation`):** `CLEAN (18/18)` بانحراف `0.00`.
