# Release Notes — `v2.33.0` (2026-12-08)

- **Branch:** `master`
- **Release Tag:** `v2.33.0`
- **Milestone:** Priority 21 — Complete Remaining IFRS/IAS Standards Suite (`IAS 28`, `IFRS 3`, `IFRS 8`, `IAS 19`, `IAS 24`, `IAS 10`, `IAS 41`, `IFRS 18`) and Period-Close Governance Gates #27–#31

## Highlights (English)
1. **Investments in Associates & Joint Ventures (`IAS 28` — `modules/accounting/equity_associates.py`, `accounting.0043`):**
   - Added `AssociateInvestment` and `AssociateEquityMethodRun` supporting equity-method profit/loss share recognition, dividend deductions, and carrying-amount roll-forwards, enforced by **Period-Close Gate #27** (`unprocessed_associate_investments`).
2. **Business Combinations & Goodwill (`IFRS 3` — `modules/accounting/business_combinations.py`, `accounting.0043`):**
   - Added `BusinessCombination` computing goodwill or bargain purchase gain (`consideration + NCI - identifiable net assets FV`) and posting balanced acquisition entries, enforced by **Period-Close Gate #28** (`unposted_business_combinations`).
3. **Operating Segments (`IFRS 8` — `modules/accounting/segment_reporting.py`, `accounting.0043`):**
   - Added `OperatingSegment` and `GET /api/accounting/periods/<pk>/segment-report` aggregating operating and geographical segment revenues, expenses, operating results, assets, and liabilities.
4. **Employee Benefits & Actuarial Plans (`IAS 19` — `modules/accounting/employee_benefits.py`, `accounting.0043`):**
   - Added `ActuarialBenefitPlan` and `EmployeeBenefitValuationRun` reconciling defined-benefit obligations, service/interest costs, and OCI actuarial gains/losses alongside HR EOSB liabilities, enforced by **Period-Close Gate #29** (`unvalued_employee_benefits`).
5. **Related Party Disclosures (`IAS 24` — `modules/accounting/related_parties.py`, `accounting.0043`):**
   - Added `RelatedParty`, `RelatedPartyTransaction`, and `GET /api/accounting/periods/<pk>/related-party-disclosures` tracking KMP compensation, parent/subsidiary/associate transactions, outstanding balances, and arm's-length flags.
6. **Events After the Reporting Period (`IAS 10` — `modules/accounting/subsequent_events.py`, `accounting.0043`):**
   - Added `SubsequentEvent` classifying `adjusting` vs. `non_adjusting` post-reporting events with formal resolution workflow (`POST /api/accounting/subsequent-events/<pk>/resolve`), enforced by **Period-Close Gate #30** (`unresolved_adjusting_events`).
7. **Agriculture & Biological Assets (`IAS 41` — `modules/accounting/agriculture.py`, `accounting.0043`):**
   - Added `BiologicalAsset` and `BiologicalAssetValuationRun` measuring livestock, consumable crops, and agricultural produce at fair value less costs to sell (`FVLCD`), enforced by **Period-Close Gate #31** (`unvalued_biological_assets`).
8. **Primary Financial Statements & MPMs (`IFRS 18` — `modules/accounting/ifrs18_presentation.py`, `accounting.0043`):**
   - Added `ManagementPerformanceMeasure` and `GET /api/accounting/periods/<pk>/ifrs18-statement` delivering Operating, Investing, and Financing category subtotals with Management Performance Measure (`MPM`) reconciliations.
9. **Frontend UI, 14-Locale Localization & Verification:**
   - Integrated all 8 standard tabs and workflows into `AccountingPage.vue`, synchronized **2,548** translation keys across **14** locales, and verified **99 / 99** accounting unit tests (`test_v233_all_remaining_ifrs_ias.py`), `vue-tsc --noEmit`, `vite build`, and `makemigrations --check --dry-run`.

## أبرز التحديثات (العربية)
1. **الاستثمارات في الشركات الزميلة والمشاريع المشتركة (`IAS 28`):** نماذج ومحرك طريقة حقوق الملكية لتسجيل حصة الأرباح/الخسائر والتوزيعات وتحديث القيمة الدفترية، مع بوابة الإغلاق **#27** (`unprocessed_associate_investments`).
2. **تجميع الأعمال والشهرة (`IFRS 3`):** احتساب الشهرة أو مكاسب الشراء بسعر منخفض وترحيل قيد الاستحواذ المتوازن، مع بوابة الإغلاق **#28** (`unposted_business_combinations`).
3. **القطاعات التشغيلية (`IFRS 8`):** إدارة القطاعات التشغيلية والجغرافية وإصدار تقرير القطاعات للإيرادات والمصروفات والأصول والالتزامات.
4. **منافع الموظفين والخطط الاكتوارية (`IAS 19`):** تقييم التزامات المنافع المحددة وتكلفة الخدمة والفائدة وأرباح/خسائر إعادة القياس في الدخل الشامل الآخر (`OCI`) مع مطابقة مخصص نهاية الخدمة، وبوابة الإغلاق **#29** (`unvalued_employee_benefits`).
5. **الإفصاح عن الأطراف ذات العلاقة (`IAS 24`):** سجل الأطراف ذات العلاقة وتعاملات كبار موظفي الإدارة والشركات الشقيقة والأرصدة القائمة وتقرير الإفصاح الدوري.
6. **الأحداث اللاحقة لتاريخ التقرير (`IAS 10`):** تصنيف الأحداث المعدِّلة وغير المعدِّلة مع سير عمل الاعتماد والتسوية، وبوابة الإغلاق **#30** (`unresolved_adjusting_events`).
7. **الزراعة والأصول البيولوجية (`IAS 41`):** قياس الثروة الحيوانية والمحاصيل بالقيمة العادلة ناقص تكاليف البيع وإثبات فروق التقييم، وبوابة الإغلاق **#31** (`unvalued_biological_assets`).
8. **عرض القوائم المالية ومقاييس أداء الإدارة (`IFRS 18`):** تبويب قائمة الدخل إلى الأنشطة التشغيلية والاستثمارية والتمويلية مع جدول تسوية مقاييس أداء الإدارة (`MPMs`).
9. **الواجهة واللغات والاختبارات:** إضافة 8 تبويبات متكاملة في `AccountingPage.vue` ومزامنة **2,548** مفتاح ترجمة عبر **14** لغة واجتياز **99 / 99** اختبار محاسبة بنجاح تام.
