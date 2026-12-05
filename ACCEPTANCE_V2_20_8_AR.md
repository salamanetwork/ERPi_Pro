# شهادة قبول الإصدار v2.20.8 — ERPi Pro
**عنوان الإصدار:** `Audit Precision, Explicit FX Adjustment Linking & Carrying Provenance`  
**تاريخ الاعتماد:** 2026-12-05  
**حالة الاختبارات والتدقيق:** معتمد (`52/52` اختباراً في حزمة `accounting` + `CLEAN` عبر جميع أوامر التدقيق)

---

## 1. نطاق التحديثات المعتمدة
1. **تجميع فروق العملة المحققة (`FX-REALIZED`) حسب القيد (`entry_id`):**
   - تحديث `audit_orphan_fx` لمقارنة إجمالي الأثر المتوقع لكل قيد محاسبي مرة واحدة مع إجمالي أسطر `FX-REALIZED` في القيد نفسه، لمنع الإنذارات الكاذبة عند تطبيق دفعة مقدمة واحدة على عدة فواتير في قيد واحد.
2. **منع إلغاء الانحرافات المتعاكسة عبر القيود:**
   - استبدال التجميع الجبري البسيط بقائمة تفصيلية للقيود المنحرفة (`counterpart_drift_entries`) وحساب مجموع القيم المطلقة (`counterpart_abs_fx_drift`)، بحيث يكشف التدقيق أي انحرافين متعاكسين (مثل `+2.50` و`-2.50`) في قيدين مختلفين.
3. **الربط الصريح لقيود تسوية فروق العملة (`FxAdjustmentLink` + `Migration 0027`):**
   - استحداث جدول `FxAdjustmentLink` لربط قيد التسوية صراحةً بدفعة مقدمة أو بردّ محدد دون الاعتماد على مطابقة النصوص في وصف القيد، مع ترحيل تلقائي للبيانات التاريخية (بما فيها `Entry#194`).
4. **تدقيق مصدر القيم الدفترية الموروثة (`audit_carrying_amount_sources`):**
   - إضافة أمر إدارة منخفض الذاكرة يعالج القيود بالتدفق (`entry_id`) ويصنّف مصدر `prepayment_carrying_amount` إلى: `direct_gl_line`، و`proportional_allocation`، و`ambiguous_gl_lines`، و`recomputed_fallback`.
5. **توحيد محلل المواقع (`_resolve_site_filter`):**
   - توحيد منطق التحقق من `--site` غير الرقمي مع `--site-name` لرفض الأسماء الملتبسة بنفس الصرامة.

---

## 2. نتائج بوابة القبول والتحقق
* **حزمة اختبارات المحاسبة (`python3 manage.py test accounting --noinput`):** `Ran 52 tests — OK`
  * `test_multi_invoice_single_entry_fx_parity_passes_clean`
  * `test_opposing_fx_drifts_across_two_entries_do_not_cancel_out`
  * `test_multi_refund_targeted_fx_adjustment_isolated_from_description`
  * `test_unified_site_filter_rejects_ambiguous_site_name`
  * `test_audit_carrying_amount_sources_provenance_classification`
* **أوامر التدقيق الحية:**
  * `audit_orphan_fx --strict --fail-on-orphan` → `CLEAN` (`Critical Errors: 0`, `Review Warnings: 0`)
  * `audit_carrying_amount_sources --fail-on-exceptions` → `CLEAN` (`Exceptions Count: 0`)
  * `audit_prepayment_allocations --all-sites` → `discrepancies=0`, `manual_review=0`
