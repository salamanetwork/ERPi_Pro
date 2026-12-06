# تقرير القبول النهائي — الإصدار `v2.21.0` (الأولوية التاسعة: محرك الإهلاك الآلي للأصول الثابتة وبوابة جاهزية الإقفال)

- **التاريخ:** 2026-12-06
- **الوسم الرسمي:** `v2.21.0`
- **الفرع المعتمد:** `master`
- **نقطة التحقق المرجعية:** `docs/checkpoints/CHECKPOINT_V2_21_0.md`

## البنود المعتمدة والمُختبرة
1. **إعدادات إهلاك الأصول الثابتة (`assets` — الهجرة `0005_asset_accumulated_depreciation_and_more`):**
   - توسيع نموذج `Asset` بحقول طريقة الإهلاك (`depreciation_method`)، العمر الإنتاجي بالأشهر (`useful_life_months`)، القيمة التخريدية (`salvage_value`)، تاريخ بدء الإهلاك (`depreciation_start_date`)، مجمع الإهلاك (`accumulated_depreciation`)، وتاريخ آخر إهلاك (`last_depreciated_on`)، مع حساب صافي القيمة الدفترية (`net_book_value`).
2. **محرك التشغيل الدفعي للإهلاك الشهري (`accounting` — الهجرة `0030_depreciationrun_depreciationrunline_and_more`):**
   - إنشاء نموذجي `DepreciationRun` و`DepreciationRunLine` مع قيد تفرد على مستوى `(ledger, period)` لمنع تكرار ترحيل الإهلاك لنفس الفترة.
   - إضافة نقاط النهاية `GET /api/accounting/periods/<pk>/depreciation-preview` و`POST /api/accounting/periods/<pk>/depreciation-run` و`GET /api/accounting/periods/<pk>/depreciation-runs` المحمية بمفتاح `Idempotency-Key` (`once()`) والمُرحّلة آلياً على حسابي `DEPR-EXP` و`ACCUM-DEPR` مجمّعة حسب الموقع (`site`) مع سقف الشهر الأخير لحماية القيمة التخريدية.
3. **بوابة جاهزية إقفال الفترة المالية (`evaluate_period_close_readiness`):**
   - إضافة فحص `unposted_period_depreciation` كفحص ثامن في قائمة جاهزية الإقفال لتنبيه المراجع المالي بوجود أصول مستحقة للإهلاك لم تُرحّل بعد في الفترة.
4. **واجهة المستخدم والتعريب والاختبارات (`AssetDetailPage.vue`, `AccountingPage.vue`, `test_asset_depreciation_close.py`):**
   - إضافة إعدادات الإهلاك وبطاقة صافي القيمة الدفترية في صفحة تفاصيل الأصل، ولوحة المعاينة والترحيل الجماعي وسجل التشغيلات في صفحة المحاسبة.
   - مزامنة ملفات الترجمة الـ 14 و`errors.json`، وإضافة اختبارات التكامل الشاملة `test_asset_depreciation_close.py`.

## نتائج التحقق والاختبار
- **اختبارات المحاسبة والأصول وعقود الوحدات (`manage.py test accounting assets backbone.test_module_contract`):** **66/66 اختبار ناجح (`OK`)**
- **تدقيق عقود الوحدات (`manage.py audit_modules`):** **32/32 عقد سليم (`32 contracts passed`)**
- **بناء الواجهة والترجمة (`npm run build`):** ناجح بالكامل عبر جميع اللغات الـ 14.
