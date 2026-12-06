# Release Notes — `v2.21.1` (2026-12-06)

- **Branch:** `master`
- **Release Tag:** `v2.21.1` (`d6dc782`)
- **Milestone:** Automated Depreciation Engine Hardening & IAS 16 Period-Close Gate (`A+B+C+D+E+F`)

## Highlights (English)
1. **Supplementary Delta Depreciation Runs & Period Completeness (`accounting.0031`, `depreciation.py`, `prepayment_audit.py`):**
   - Replaced strict single-run uniqueness on `DepreciationRun` with `run_sequence` to support supplementary batches for late-added assets without double-posting previously depreciated assets.
   - Downgraded `unposted_period_depreciation` back to `WARN` automatically whenever late-added assets remain unposted in the period.
2. **Strict Account Kind Validation (`depreciation.py`, `accounting/views.py`):**
   - Validated `Account.kind` (`"expense"` for depreciation expense and `"asset"` for accumulated depreciation) prior to posting, rejecting mismatches with HTTP `409` (`finance_depreciation_account_kind_mismatch`).
3. **Final-Month Rounding Absorption (`depreciation.py`):**
   - Absorbed remaining depreciable carrying value in the final month so Net Book Value (NBV) closes squarely at `salvage_value`.
4. **IAS 16.55 Available-for-Use Date & IAS 16.61 Prospective Estimate Recalculation (`assets.0006`, `assets/views.py`, `depreciation.py`):**
   - Added `available_for_use_date` as the depreciation commencement baseline per IAS 16.55.
   - Recalculated future monthly depreciation prospectively from remaining NBV over remaining useful life when `useful_life_months` or `salvage_value` changes post-depreciation, preserving historical journal entries per IAS 16.61.
5. **Frontend UI, 14-Locale Parity & Verification (`AssetDetailPage.vue`, `AccountingPage.vue`, `test_asset_depreciation_close.py`):**
   - Updated `AssetDetailPage.vue` and `AccountingPage.vue` across all 14 locales (`2,278` paired keys) with clean `vite build`.

## أبرز التحسينات (العربية)
1. **الدفعات التكميلية للإهلاك واكتمال الفترة (`accounting.0031`):** استبدال قيد التفرد الصارم بتسلسل `run_sequence` لدعم ترحيل دفعات تكميلية للأصول المضافة متأخراً، مع إعادة حالة فحص `unposted_period_depreciation` إلى `WARN` حتى اكتمال الترحيل.
2. **التحقق الصارم من تصنيف الحسابات:** فرض مطابقة `Account.kind` (`expense` للمصروف و`asset` للمجمع) قبل إنشاء أي قيد ورفض الحسابات المخالفة برمز `409` (`finance_depreciation_account_kind_mismatch`).
3. **امتصاص باقي التقريب في الشهر الأخير:** إغلاق صافي القيمة الدفترية عند قيمة الخردة (`salvage_value`) بالضبط دون تراكم فروق سنتات.
4. **الامتثال لمعيار IAS 16.55 و IAS 16.61 (`assets.0006`):** اعتماد تاريخ الجاهزية للاستخدام (`available_for_use_date`) لبدء الإهلاك، وإعادة احتساب قسط الإهلاك مستقبلياً عند تعديل العمر الإنتاجي أو قيمة الخردة دون المساس بالقيود التاريخية.
5. **الواجهة الأمامية والتعريب والاختبارات:** تحديث `AssetDetailPage.vue` و`AccountingPage.vue` عبر 14 لغة (`2,278` مفتاحاً متطابقاً) وبناء إنتاجي نظيف.

## Verification Summary
- Accounting, Assets, Sales & Contract Tests (`manage.py test accounting assets sales backbone.test_module_contract -v 2`): **84/84 tests passed (`OK`)**
- Module Contracts Audit (`manage.py audit_modules`): **32 contracts passed**
- Frontend Production Build (`npm run check:i18n && npm run build`): **2,278 paired keys across 14 locales**, clean production bundle
