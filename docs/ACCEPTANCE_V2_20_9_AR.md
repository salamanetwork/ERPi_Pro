# شهادة قبول الإصدار — ERPi Pro v2.20.9
**عنوان الإصدار:** واجهة مراقبة التدقيق المحاسبي وتتبع مصدر القيم الدفترية (`Accounting Audit Observability & Provenance UI`)  
**تاريخ الاعتماد:** 2026-12-05  
**الحالة:** معتمد وجاهز للإنتاج (`147/147 OK` + `CLEAN`)

---

## 1. ملخص الإنجازات المعمارية
1. **واجهات برمجة تطبيقات التدقيق (`REST APIs`):**
   - `GET /api/accounting/prepayment-provenance`: إرجاع تحليل مصدر القيم الدفترية (`direct_gl_line`, `proportional_allocation`, `ambiguous_gl_lines`, `recomputed_fallback`) مع دعم التصفية حسب الموقع (`site_id`)، المصدر (`source`)، والاستثناءات فقط (`exceptions_only`).
   - `GET /api/accounting/fx-adjustment-links`: استعراض سجل روابط تسوية فروق العملة الصريحة (`FxAdjustmentLink`) مع حساب الأثر بالعملة الأساسية وربطه بالدفعة المقدمة أو الردّ أو التخصيص.
   - حماية المسارين بصلاحيات الدور المالي (`403 Forbidden` لغير المصرح لهم و`200 OK` للمدقق المالي).

2. **واجهة التدقيق البصرية في `AccountingPage.vue`:**
   - إضافة تقرير **`Prepayment provenance & FX links`** ضمن تبويب **التقارير (`Reports`)**.
   - عرض 4 بطاقات ملخص بصري (KPI Cards) ملوّنة حسب تصنيف المصدر، وجدول تفصيلي مع أزرار فتح قيود اليومية (`JE-XXXXXX`) مباشرة بنقرة واحدة، بالإضافة إلى جدول روابط تسوية فروق العملة.

3. **التوطين الشامل وبناء الإنتاج:**
   - إضافة 18 مفتاح ترجمة متزامن عبر جميع ملفات اللغات الـ 14 (`2,161` مفتاح مترجم متطابق 100%).
   - بناء حزمة الواجهة (`npm run build`) وتجميع الملفات الثابتة (`collectstatic`).

---

## 2. نتائج بوابة التحقق والاختبارات
| الفحص / الاختبار | النتيجة | التفاصيل |
| :--- | :---: | :--- |
| `python3 manage.py check` | **PASS** | `0 issues` |
| `python3 manage.py test accounting backbone` | **147 / 147 OK** | تغطية شاملة لوحدة المحاسبة وعقود الوحدات الـ 32 |
| `npm run check:i18n && vue-tsc --noEmit && vite build` | **PASS** | `2,161` ترجمة متطابقة عبر 14 لغة بدون أي أخطاء |
| `audit_orphan_fx` | **CLEAN** | `Critical Errors: 0`, `Review Warnings: 0` |
| `audit_carrying_amount_sources` | **CLEAN** | `Exceptions Count: 0` |
| `audit_prepayment_allocations` | **CLEAN** | `[AP] discrepancies=0`, `[AR] discrepancies=0` |
