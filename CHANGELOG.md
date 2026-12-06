# Changelog

## [v2.21.1] - 2026-12-06
**Commit:** `d6dc782` (`93cea87`) | **Focus:** Automated Depreciation Engine Hardening & IAS 16 Period-Close Gate

### English
- **Supplementary Depreciation Runs & Period Completeness:** Replaced strict single-run uniqueness on `DepreciationRun` with `run_sequence` to support supplementary batches for late-added assets; `preview_period_depreciation` and `prepayment_audit.py` automatically downgrade `unposted_period_depreciation` to `WARN` until supplementary runs are posted.
- **Strict Account Kind Validation:** Enforced `Account.kind` checks (`expense` for depreciation expense, `asset` for accumulated depreciation) before journal creation, rejecting mismatches with HTTP `409` (`finance_depreciation_account_kind_mismatch`).
- **Final-Month Rounding Absorption:** Absorbed remaining depreciable carrying value in the final month so Net Book Value (NBV) closes accurately at `salvage_value`.
- **Available-for-Use Date (IAS 16.55):** Added `available_for_use_date` (`assets` migration `0006`) as the depreciation commencement baseline.
- **Prospective Estimate Recalculation (IAS 16.61):** Recalculated future monthly depreciation prospectively from remaining NBV over remaining useful life when `useful_life_months` or `salvage_value` changes, preserving historical journal entries.
- **Frontend, i18n & Quality Gate:** Updated `AssetDetailPage.vue` and `AccountingPage.vue` across 14 locales (`2,278` paired keys), verified with clean `vite build`, `84/84` tests passing, and `32` module contracts verified.

### العربية
- **الدفعات التكميلية واكتمال الفترة:** استبدال قيد التفرد الصارم بتسلسل `run_sequence` في `DepreciationRun` لدعم الدفعات التكميلية للأصول المضافة متأخراً، مع إعادة فحص `unposted_period_depreciation` تلقائياً إلى `WARN` حتى ترحيل الدفعة التكميلية.
- **التحقق الصارم من تصنيف الحسابات:** فرض مطابقة `Account.kind` (`expense` للمصروف و`asset` للمجمع) قبل إنشاء القيود ورفض المخالفات برمز `409` (`finance_depreciation_account_kind_mismatch`).
- **امتصاص باقي التقريب في الشهر الأخير:** إغلاق صافي القيمة الدفترية عند قيمة الخردة (`salvage_value`) بالضبط دون فروق سنتات.
- **تاريخ الجاهزية للاستخدام (IAS 16.55):** إضافة حقل `available_for_use_date` (`assets` migration `0006`) واعتماده أساساً لبدء الإهلاك.
- **التعديل المستقبلي للتقديرات (IAS 16.61):** إعادة احتساب الإهلاك مستقبلياً من صافي القيمة الدفترية المتبقية على العمر المتبقي عند تعديل العمر الإنتاجي أو الخردة دون المساس بالقيود التاريخية.
- **الواجهة والترجمة وضمان الجودة:** تحديث `AssetDetailPage.vue` و`AccountingPage.vue` عبر 14 لغة (`2,278` مفتاحاً متطابقاً)، وبناء `vite build` نظيف، واجتياز `84/84` اختباراً و`32` عقد وحدة.
