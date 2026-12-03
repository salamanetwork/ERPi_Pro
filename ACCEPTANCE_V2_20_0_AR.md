# دليل القبول والاختبار الوظيفي والمحاسبي — إصدار `v2.20.0`
# Acceptance & QA Verification Guide — `v2.20.0`

- **الإصدار المستهدف:** `v2.20.0` (IFRIC 22 Permanent Prepayment Allocations & Orphan FX Audit Hardening)
- **الالتزام المرجعي:** `16ab3cd`
- **حالة الاختبارات الآلية:** **94 / 94 اختبار كامل النظام ناجح** (منها **42 / 42 اختبار محاسبة ومبيعات**) + **32 / 32 عقد موديول (`audit_modules`)** + **2,143 مفتاح ترجمة مقترن عبر 14 لغة** (`npm run build`) + عدم وجود أي ترحيلات قاعدة بيانات معلّقة (`makemigrations --check --dry-run`).

## 1. سيناريوهات القبول المحاسبي والتقني

1. **التخصيص الدائم لشرائح الدفعات المقدمة للعملاء والموردين (`IFRIC 22` — `CustomerPrepaymentAllocation` & `SupplierPrepaymentAllocation`):**
   - عند ترحيل فاتورتين (أو أكثر) بعملة أجنبية قبل تطبيق دفعة مقدمة واحدة، تُستهلك شرائح الدفعات المقدمة بترتيب الأقدم أولاً (**FIFO**) وتُسجَّل في جداول التخصيص الدائمة (`sales.0007` و `accounting.0022`) مع قفل الصفوف (`select_for_update()`) لمنع الاستهلاك المزدوج بغض النظر عن ترتيب تطبيق الفواتير.
2. **دورة حياة العملات الأجنبية متعددة الفترات (`Multi-Period FX Lifecycle`):**
   - تنفيذ السيناريو المركب: دفعة مقدمة + فاتورة جزئية $\leftarrow$ إعادة تقييم نهاية الفترة (`IAS 21.23(a)`) $\leftarrow$ إشعار دائن جزئي (`Credit Note`) $\leftarrow$ سداد نهائي في الفترة التالية، سواء مع تفعيل عكس إعادة التقييم في اليوم الأول (`with_reversal`) أو بدونه (`without_reversal`)، مع تطابق تام في فروق العملة المحققة وغير المحققة.
3. **تحصين أداة تدقيق فروق العملة اليتيمة (`audit_orphan_fx.py`):**
   - فحص أسطر إعادة التقييم (`FxRevaluationLine`) عبر `source_kind` و `source_id`، ودعم القطع التاريخي `--as-of`.
   - تصنيف الفروقات إلى مستويات خطورة (`high` للانحرافات الفعلية مقابل `info` للمستندات المغلقة المتقاصة التي يبلغ صافي رصيد حسابها `0.00`).
4. **دقة العملات ذات الثلاث خانات العشرية (`3-Decimal Currency Precision — KWD`):**
   - التحقق من حسابات التقريب والفروقات في المستندات وإعادة التقييم والتدقيق للعملات ذات الخانات العشرية الثلاث مثل الدينار الكويتي (`KWD`) دون أي انحراف تقريب.

## 2. أوامر التحقق السريع

~~~bash
cd /mnt/c/Users/SNW5578/Coding/ERPi_Pro/erp-backbone
python manage.py makemigrations --check --dry-run
python manage.py test accounting sales --verbosity=2
python manage.py test --verbosity=1 --noinput
python manage.py audit_orphan_fx
~~~
