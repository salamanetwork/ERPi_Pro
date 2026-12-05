# وثيقة القبول والتسليم — الإصدار v2.20.15 (Priority 4)

- **الإصدار:** `v2.20.15`
- **تاريخ الاعتماد:** 2026-12-05 12:16 UTC
- **النطاق:** إقفال الفترات المالية المتسلسل وضوابط إعادة تقييم العملات الأجنبية في نهاية الفترة (`Sequential Period Lock & Period-End FX Revaluation Guardrails`)

---

## 1. المتطلبات المنفّذة والمعايير الهندسية

### أ. التسلسل الزمني الصارم لإقفال الفترات (`Sequential Period Lock`)
- **حماية نقطة الإقفال (`views.py` — `close`):** منع إقفال أي فترة مالية إذا وُجدت فترة مالية سابقة لنفس الدفتر (`start < period.start`) ما زالت مفتوحة (`closed_at IS NULL`)، مع إرجاع استجابة `409 Conflict` برمز الخطأ `finance_prior_period_open`.
- **فحص الجاهزية (`prepayment_audit.py` — `evaluate_period_close_readiness`):** إضافة فحص العائق `prior_open_periods` (`severity: blocking`) مع إرجاع قائمة تفصيلية بالفترات السابقة المفتوحة في `details.prior_open_periods`.
- **اتساق دورة الحياة:** التكامل التام مع قاعدة إعادة الفتح العكسي `finance_newer_period_closed` لضمان تسلسل زمني محكم في الإقفال وإعادة الفتح.

### ب. ضوابط إعادة تقييم العملات الأجنبية (`Period-End FX Revaluation Guardrails`)
- **عائق التشغيلات غير المرحّلة (`unposted_fx_revaluation` — `blocking`):** حظر إقفال الفترة عند وجود تشغيلات `FxRevaluationRun` بحالة `draft` غير مرحّلة ضمن الفترة.
- **تنبيه التغطية في نهاية الفترة (`missing_fx_revaluation` — `warning`):** إصدار تحذير غير مانع عند وجود سطور قيود مرحّلة بعملة أجنبية (`transaction_amount IS NOT NULL`) داخل الفترة دون وجود أي `FxRevaluationRun` مرحّل (`posted` أو `reversed`).

### ج. الواجهة الأمامية والترجمة متعددة اللغات (`AccountingPage.vue` + 14 لغة)
- تحديث بطاقة جاهزية الإقفال في `AccountingPage.vue` لعرض الفحوصات السبعة (`Sequential period order`, `Unposted FX revaluation runs`, `Period-end FX revaluation coverage`).
- إضافة رسائل الأخطاء إلى `errors.json` ومزامنة **2,203** مفتاح ترجمة عبر جميع اللغات الـ 14 المعتمدة (`en, ar, ur, fa, fr, es, de, tr, hi, ja, zh-Hans, zh-Hant, pl, ru`).

---

## 2. نتائج الاختبار والتحقق
| مسار التحقق | الأمر المنفّذ | النتيجة |
|---|---|---|
| فحص تزامن الترجمات (14 لغة) | `npm run check:i18n` | ✅ `2,203` مفتاح متزامن، `77` موضوع مساعدة، `259` شرح حقل |
| فحص الأنواع وبناء الإنتاج | `vue-tsc --noEmit && vite build` | ✅ نجاح البناء دون أخطاء (`dist/` جاهز) |
| اختبار التسلسل وضوابط FX | `test_sequential_period_lock_and_fx_revaluation_guardrails` | ✅ `OK` |
| حزمة اختبارات المحاسبة الكاملة | `python3 manage.py test accounting` | ✅ **57 / 57** اختباراً ناجحاً (`OK`) |

---

## 3. قرار القبول النهائي
تم استيفاء جميع معايير القبول الوظيفية والمحاسبية واللغوية للإصدار **`v2.20.15`** واعتماده للنشر.
