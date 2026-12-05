# وثيقة القبول والتسليم — الإصدار v2.20.15 (Priority 4)

## 1. نطاق التطوير المنفذ
- **التسلسل الزمني الصارم لإقفال الفترات المالية (`Sequential Period Lock`):**
  - منع إقفال أي فترة مالية في `views.py` (`close`) إذا وُجدت فترة مالية سابقة لنفس الدفتر ما زالت مفتوحة، مع إرجاع رمز الخطأ `409 finance_prior_period_open`.
  - إضافة فحص العائق `prior_open_periods` في `evaluate_period_close_readiness` داخل `prepayment_audit.py` مع إرجاع عينة تفصيلية بالفترات السابقة المفتوحة.
- **ضوابط إعادة تقييم العملات الأجنبية في نهاية الفترة (`Period-End FX Revaluation Guardrails`):**
  - **عائق إقفال (`blocking`):** حظر إقفال الفترة عند وجود تشغيلات إعادة تقييم عملات (`FxRevaluationRun`) بحالة `draft` غير مرحّلة (`unposted_fx_revaluation`).
  - **تنبيه إقفال (`warning`):** إصدار تحذير `missing_fx_revaluation` عند وجود قيود مرحّلة بعملة أجنبية (`transaction_amount__isnull=False`) داخل الفترة دون وجود أي `FxRevaluationRun` مرحّل (`posted` أو `reversed`).
- **الواجهة الأمامية والترجمة (`AccountingPage.vue` + 14 لغة):**
  - تحديث عرض بطاقة جاهزية الإقفال لتشمل الفحوصات السبعة (`Sequential period order`, `Unposted FX revaluation runs`, `Period-end FX revaluation coverage`).
  - مزامنة مفاتيح الترجمة ورسائل الأخطاء عبر جميع اللغات الـ 14 المعتمدة (`2,203` مفتاح متزامن).

## 2. نتائج التحقق والاختبار
- **بناء الواجهة الأمامية (`npm run build`):** اجتياز `check:i18n` (`2,203` مفتاح عبر 14 لغة) و`vue-tsc --noEmit` و`vite build` بنجاح.
- **اختبارات وحدة المحاسبة (`python3 manage.py test accounting`):** اجتياز **57/57** اختباراً بما في ذلك `test_sequential_period_lock_and_fx_revaluation_guardrails`.
