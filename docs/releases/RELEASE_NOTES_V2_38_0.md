# Release Notes — `v2.38.0` (2026-12-15)

- **Branch:** `master` (`87af423`)
- **Release Tag:** `v2.38.0`
- **`.erp-release`:** `2.38.0`
- **Milestone:** Verified Accounting Closure (`RL73`–`RL81`), BS `3900` Share Capital Disclosure & `IAS 34` / `IFRS 7` / `IFRS 13` Engines

---

## Executive Summary (English)

### Release Overview
**ERPi_Pro `v2.38.0`** marks the verified closure of the core accounting module (`modules/accounting`) under governance rules `RL73`–`RL81`. The release eliminates remaining subledger-to-GL reconciliation gaps, strengthens balance sheet equity disclosures, and delivers full REST-backed engines for interim reporting, financial instrument risk disclosures, and fair value measurement.

### Key Deliverables
1. **Subscription Subledger Reconciliation Parity (`RL73`):** Integrated `SubscriptionGLPosting` records directly into subledger reconciliation invariants `#9` (`deferred_revenue`) and `#10` (`sales_vat_output`) within `modules/accounting/subledger_reconciliation.py`, ensuring deterministic parity between subscription billing/deferral schedules and the general ledger.
2. **Canonical `sales.Document` Backing in `seed_demo.py`:** Updated `backbone/management/commands/seed_demo.py` so seeded revenue and output VAT entries are backed by canonical `sales.Document` records and audited posting events, achieving **`CLEAN (18/18)`** subledger reconciliation (`0.00` variance) on fresh installations.
3. **Balance Sheet `3900` Share Capital Disclosure (`IAS 1.79(a)`):** Extended `build_comparative_balance_sheet` (`modules/accounting/comparative_statements.py`) with `disclosures.share_capital` linked to account `3900`, exposing comparative carrying amounts, issued share counts, and share-class breakdowns from `EquityShareCapital`.
4. **IFRS Reporting & Valuation Engines (`IAS 34`, `IFRS 7`, `IFRS 13`):**
   - **`IAS 34` Condensed Interim Reporting:** Added `modules/accounting/interim_reporting.py` and `GET /api/accounting/ias34-interim-report`.
   - **`IFRS 7` Financial Instruments & Risk Disclosures:** Added `modules/accounting/financial_instruments_disclosure.py` and `GET /api/accounting/ifrs7-disclosures` covering classification, expected credit loss (`ECL`) exposure, liquidity maturity buckets, and `±5%` FX sensitivity.
   - **`IFRS 13` Fair Value Hierarchy:** Added `modules/accounting/fair_value.py`, the `FairValueMeasurement` model (`0054_v2380_task_c_ifrs13_fair_value`), and `GET/POST /api/accounting/ifrs13-fair-value` supporting `Level 1/2/3` classification and Level 3 roll-forward schedules.
5. **Governance & Acceptance Documentation:** Published `erp-backbone/ACCEPTANCE_V2_38_0_AR.md` and updated `CHANGELOG.md` and `.erp-release` (`2.38.0`).

### Verification & Release Metrics
| Metric | Verified Status |
|---|---|
| **Release Branch & Tag** | `master` (`87af423`) \| `tag: v2.38.0` \| `.erp-release`: `2.38.0` |
| **Accounting Regression Suite** | **249 / 249 PASS** (`100%`) |
| **Subledger Reconciliation (Fresh Seed)** | `CLEAN (18/18)` (`Variance: 0.00`) |
| **Schema & Migration State** | `No changes detected` (`0054_v2380_task_c_ifrs13_fair_value`) |

---

## الملخص التنفيذي (العربية)

### ١. أبرز الإنجازات الفنية والمحاسبية
- **توحيد مطابقة الاشتراكات (`RL73`):** دمج قيود الاشتراكات المرحّلة (`SubscriptionGLPosting`) داخل ثوابت مطابقة الدفاتر الفرعية `#9` (`deferred_revenue`) و`#10` (`sales_vat_output`) لضمان عدم وجود أي انفصال بين دورة الفوترة والاعتراف بالإيراد المؤجل وبين الأستاذ العام.
- **إغلاق فجوة البيانات التجريبية (`seed_demo.py`):** دعم جميع قيود الإيراد وضريبة القيمة المضافة الدفعية في أمر التهيئة بسجلات `sales.Document` موثّقة وأحداث ترحيل رسمية، مما حقّق مطابقة كاملة **`CLEAN (18/18)`** بانحراف صفري (`0.00`) عند البذر الجديد.
- **إفصاح رأس المال في الميزانية العمومية (`IAS 1.79(a)`):** إضافة كائن الإفصاح `disclosures.share_capital` وربطه بحساب `3900` داخل `build_comparative_balance_sheet` لعرض القيمة الدفترية وعدد الأسهم المُصدرة وتفاصيل فئات رأس المال (`EquityShareCapital`) للمقارنة بين الفترتين.
- **التقارير المرحلية والأدوات المالية والقيمة العادلة (`IAS 34`، `IFRS 7`، `IFRS 13`):**
  - **التقارير المرحلية (`IAS 34`):** إطلاق وحدة `interim_reporting.py` ونقطة النهاية `GET /api/accounting/ias34-interim-report` لتوليد القوائم المالية المرحلية المختصرة (قائمة الدخل، المركز المالي، التدفقات النقدية، التغير في حقوق الملكية، والإيضاحات التفسيرية).
  - **إفصاحات الأدوات المالية والمخاطر (`IFRS 7`):** إطلاق وحدة `financial_instruments_disclosure.py` ونقطة النهاية `GET /api/accounting/ifrs7-disclosures` لتصنيف الأصول والالتزامات المالية وتحليل مخاطر الائتمان (`ECL`) والسيولة وحساسية أسعار الصرف (`±5%`).
  - **تسلسل القيمة العادلة (`IFRS 13`):** إطلاق وحدة `fair_value.py` والنموذج `FairValueMeasurement` (`0054_v2380_task_c_ifrs13_fair_value.py`) ونقطة النهاية `GET/POST /api/accounting/ifrs13-fair-value` لتصنيف المستويات الثلاثة (`Level 1/2/3`) وتسوية حركات المستوى الثالث.
- **توثيق الحراسة الثلاثية (`Triple Guard Accuracy`):** اعتماد تقرير القبول `ACCEPTANCE_V2_38_0_AR.md` وتحديث سجلات التغيير (`CHANGELOG.md`).

### ٢. مؤشرات الجودة والتحقق
| المؤشر | النتيجة المعتمدة |
|---|---|
| **اختبارات وحدة المحاسبة (`modules/accounting`)** | **٢٤٩ / ٢٤٩** ناجح (`100%`) |
| **مطابقة الدفاتر الفرعية (`seed_demo` الجديد)** | `CLEAN (18/18)` — الانحراف: `0.00` |
| **فحص ترحيلات قاعدة البيانات (`makemigrations --check --dry-run`)** | `No changes detected` (الترحيل الأخير: `0054`) |
| **المستودع البعيد (`origin/master` & `origin/v2.38.0`)** | منشور ومطابق عند الالتزام `87af423` |
