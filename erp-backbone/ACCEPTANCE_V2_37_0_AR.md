# تقرير القبول الفني والمحاسبي — الإصدار `v2.37.0` (ERPi_Pro)

## ١. الملخص التنفيذي
تم بناء وتشغيل حزمة اختبارات التكامل الصفرية (**Zero-Mock Integration Tests**) لوحدتي **نقاط البيع (POS)** و**الاشتراكات (Subscriptions)** في الملف `modules/accounting/test_v2370_pos_subscriptions.py`، مع الالتزام الكامل بالخط الأحمر المتمثل في عدم تعديل محرك مطابقة الدفاتر الفرعية (`modules/accounting/subledger_reconciliation.py`).

## ٢. نتائج الاختبارات والتحقق من الثوابت (18/18)
* **`test_01_pos_shift_sale_and_close_reconciliation`:** فتح وردية نقطة بيع، تنفيذ مبيعات مختلطة (نقدي + بطاقة) مع احتساب ضريبة القيمة المضافة وتكلفة البضاعة المباعة وخروج المخزون، ثم إغلاق الوردية بصفر انحراف نقدي واجتياز **١٨ / ١٨** ثابتاً محاسبياً (`CLEAN`).
* **`test_02_pos_void_refund_reverses_gl_and_keeps_18_invariants_clean`:** إلغاء/استرداد فاتورة POS وعكس قيود الإيراد والضريبة والنقدية واستعادة الطبقة المخزنية مع بقاء **١٨ / ١٨** ثابتاً محاسبياً بحالة `CLEAN`.
* **`test_03_subscription_billing_receipt_and_deferred_revenue_recognition`:** ضبط ربط حسابات الاشتراكات (`SubscriptionGLMapping`)، فوترة دورة اشتراك شاملة رسوم التأسيس والضريبة، تحصيل الفاتورة بالكامل، والاعتراف اليومي بالإيراد المؤجل عبر `subscriptions.gl.sync` مع تطابق تام (`0.00` فرق) بين القيود المرحّلة في `SubscriptionGLPosting` وحسابات الذمم المدينة والنقدية والإيراد المؤجل والإيراد والضريبة.
* **`test_04_combined_pos_and_subscriptions_zero_orphan_posted_records`:** تشغيل دورتي POS والاشتراكات معاً في نفس الفترة المحاسبية والتأكد من توازن جميع القيود المرحّلة (`0` قيد مرحّل غير متوازن أو يتيم).

## ٣. الحالة النهائية
* **نسبة نجاح الاختبارات الجديدة:** `4 / 4` (`100%`)
* **نسبة نجاح اختبارات POS والاشتراكات الكاملة:** `103 / 103` (`100%`)
* **تعديل `subledger_reconciliation.py`:** لم يتم أي تعديل (`0` أسطر معدّلة).

> **Scope Qualification (v2.38.0 Audit):** `18/18 CLEAN` in `v2.37.0` applied to sales, POS, and cross-module flows; subscription revenue/VAT (`SubscriptionGLPosting`) was subsequently merged into invariants `#9` and `#10` in `v2.38.0` (`RL73`).
