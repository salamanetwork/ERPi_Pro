# دليل القبول والاختبار الوظيفي والمحاسبي — إصدار `v2.20.1`
# Acceptance & QA Verification Guide — `v2.20.1`

- **الإصدار المستهدف:** `v2.20.1` (AP Prepayment Refund Reservation Consistency & List Subquery Aggregation Hotfix)
- **الالتزام المرجعي:** `1d464c5` (دمج الإصدار `ddc3bef` على `master` بوسم `v2.20.1`)
- **حالة الاختبارات الآلية:** **456 / 456 اختبار كامل النظام ناجح** (منها **33 / 33 اختبار محاسبة** و**3 / 3 اختبارات مخطط المهام**) + **32 / 32 عقد موديول (`audit_modules`)** + **2,143 مفتاح ترجمة مقترن عبر 14 لغة** (`npm run build`) + عدم وجود أي ترحيلات قاعدة بيانات معلّقة (`makemigrations --check --dry-run`).

## 1. سيناريوهات القبول المحاسبي والتقني

1. **اتساق حجز الدفعات المقدمة للموردين عند الاسترداد (`AP Prepayment Refund Reservation Consistency` — `SupplierPrepaymentRefundCreateView`):**
   - عند وجود دفعة مقدمة لمورد تم حجز جزء منها (أو كلها) عبر تخصيصات غير مطبّقة بعد (`SupplierPrepaymentAllocation` المرتبطة بفواتير موردين مرحّلة وفق معيار `IFRIC 22`)، يُحتسب الرصيد القابل للاسترداد (`available_for_refund`) بخصم **كلٍّ من** المبالغ المطبّقة (`applied_amount`) والمبالغ المحجوزة غير المطبّقة (`reserved_unapplied`) والمستردة سابقاً (`refunded_amount`) مع قفل صف الدفعة المقدمة (`select_for_update()`).
   - **معيار القبول:** يُرفض طلب استرداد أي مبلغ يتجاوز الرصيد الحر غير المحجوز برمز خطأ `HTTP 400`، بينما يُقبل الاسترداد ضمن حدود الرصيد الحر المتاح برمز `HTTP 201` دون المساس بالمبالغ المحجوزة للفواتير المرحّلة.

2. **منع التضاعف الديكارتي في قائمة الدفعات المقدمة للموردين (`Subquery Aggregation` — `SupplierPrepaymentListView`):**
   - استبدال تجميعات `Sum(...)` المتسلسلة عبر الجداول المرتبطة (`applications` و`allocations` و`refunds`) بتجميعات `Subquery` معزولة لكل جدول فرعي (`applied_amount`، `allocated_amount`، `refunded_amount`) مع توحيد معادلة الرصيد المتبقي (`remaining_amount = amount - applied_amount - reserved_unapplied - refunded_amount`).
   - **معيار القبول:** عند وجود عدة عمليات تطبيق (`applications`) وعدة عمليات استرداد (`refunds`) على نفس الدفعة المقدمة، تُعرض المبالغ المطبّقة والمستردة والمتبقية بدقة حسابية مطلقة دون أي تضاعف ناتج عن الضرب الديكارتي للصفوف (`Cartesian product`).

3. **تغطية الاختبارات الانحدارية الآلية (`erp-backbone/modules/accounting/tests.py`):**
   - التحقق الآلي عبر الاختبارين:
     - `test_v2201_ap_prepayment_refund_blocks_reserved_and_allows_free`
     - `test_v2201_ap_prepayment_list_multi_apps_and_refunds_consistency`

## 2. أوامر التحقق السريع

~~~bash
cd /mnt/c/Users/SNW5578/Coding/ERPi_Pro/erp-backbone
python3 manage.py makemigrations --check --dry-run
python3 manage.py audit_modules
python3 manage.py test --noinput accounting
python3 manage.py test --noinput accounting.tests.AccountingModuleTests.test_v2201_ap_prepayment_refund_blocks_reserved_and_allows_free accounting.tests.AccountingModuleTests.test_v2201_ap_prepayment_list_multi_apps_and_refunds_consistency
~~~
