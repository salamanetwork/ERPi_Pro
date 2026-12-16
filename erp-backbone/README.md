# ERPi Pro (`erp-backbone`) — v2.46.0

منصة تخطيط موارد المؤسسات المتكاملة (**ERPi Pro**)، مبنية بـ **Python / Django** في الخلفية و**Vue 3 / TypeScript / Vite** في الواجهة الأمامية، مع دعم كامل لـ **14 لغة متزامنة** (`en`, `ar`, `ur`, `fa`, `fr`, `es`, `de`, `tr`, `hi`, `zh`, `ja`, `ko`, `ru`, `pt` — **2,569 مفتاح ترجمة**) وامتثال محاسبي لالمنظومة الكاملة لمعايير **IFRS / IAS** مع **32 بوابة إغلاق فترة آلية**.

## أبرز القدرات والموديولز حتى إصدار `v2.46.0`
- **ذكاء الأعمال التنفيذي والتنبؤ المالي (`bi_analytics`):** مؤشرات السيولة اللحظية، وتوقعات التدفق النقدي لـ 30/60/90 يوماً، ومقارنة أداء الفروع، وتنبيهات تجاوز الحدود وتصدير CSV.
- **أتمتة سير العمل والقواعد الذكية (`automation`):** محرك قواعد قائم على الأحداث مع تقييم شروط JSON آمن، ومنع التكرار والحلقات اللانهائية، ومحاكي التشغيل التجريبي والفعلي.

- **النواة والصلاحيات (`backbone`):** عزل الشركات والمواقع (`Site-Scoped RBAC`)، التفويض المؤقت، التحقق بخطوتين، سجل التدقيق، الحفظ المتزامن (`Idempotency`)، والنسخ الاحتياطي والاستعادة.
- **المحاسبة العامة ومتعددة العملات (`accounting`, `bank_reconciliation`):**
  - دليل الحسابات، القيود اليومية، الفترات المالية، التقارير المالية، ومراكز التكلفة.
  - **إعادة التقييم الدوري للعملات الأجنبية (`IAS 21.23(a)` — `v2.17.0` / `v2.17.1`):** إعادة تقييم الذمم المدينة والدائنة والحسابات البنكية الأجنبية وصافي الرواتب ومطالبات المصروفات بسعر الإقفال مع قيد عكسي تلقائي في بداية الفترة التالية.
  - **التسوية البنكية متعددة العملات (`v2.18.0`):** محلل ملفات البنوك `OFX 1.x / 2.x` و`QFX` مدمج بدون اعتماديات خارجية، مطابقة ذكية `1:1` و`1:N`، وتسوية فروق العملة المحققة.
  - **الدفعات المقدمة غير النقدية (`IAS 21.16` — `v2.34.1`):** إدارة الدفعات المقدمة للعملاء (`AR-PREPAY`) والموردين (`AP-PREPAY`) بسعر الصرف التاريخي، استبعادها من إعادة التقييم الدوري، وتطبيقها على الفواتير المفتوحة دون فروق عملة، إلى جانب تسوية فروق العملة لإشعارات الدائن.
- **سلسلة الإمداد والمبيعات والعمليات:** المبيعات (`sales`)، المشتريات والمدفوعات (`purchasing`, `payables`)، المخزون والتحويلات (`inventory`, `supply`)، الأصول الثابتة (`assets`)، التصنيع (`manufacturing`)، المشاريع (`projects`)، الموارد البشرية والرواتب (`hr`)، خدمة العملاء (`helpdesk`)، والتسويق (`marketing`).

## التوثيق المرجعي داخل المستودع

- `../AI_HANDOFF.md` — ملخص الحالة المعمارية والمحاسبية الكاملة للوكلاء الذكيين (`v2.34.1`).
- `../docs/checkpoints/CHECKPOINT_V2_34_1.md` — نقطة التحقق الرسمية لإصدار `v2.34.1`.
- `docs/FX_IAS21_COMPLETE_GUIDE.md` — الدليل الشامل للمحاسبة متعددة العملات (`IAS 21`).
- `../docs/acceptance/ACCEPTANCE_V2_34_1_AR.md` — دليل القبول والاختبار الوظيفي لإصدار `v2.34.1`.
- `docs/CREDIT_NOTES_FX_AUDIT.md` — التدقيق المحاسبي لإشعارات الدائن والدفعات المقدمة.
- `ACCEPTANCE_V2_35_0_AR.md` — شهادة القبول والاختبار الوظيفي لإصدار `v2.35.2` (ثوابت مطابقة الدفاتر الفرعية وبوابة الإقفال #32).
- `CHANGELOG.md` — سجل التغييرات التفصيلي لجميع الإصدارات.

## التشغيل والتطوير المحلي

~~~bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py setup_backbone
python manage.py runserver 127.0.0.1:8000
~~~

---

## v2.35.2 — Official Period Closes (2026-09, 2026-10, 2026-11), Gate 32 Parity & 193/193 Test Verification (2026-12-11)

### Key Accomplishments & Governance Milestones
- **Sequential Period Closes Executed (`Ledger ID: 1`):**
  - **`2026-09` (`Period ID: 6`):** Closed at `2026-12-11T17:07:35.108880+00:00` (`PeriodCloseAuditLog ID: 1`, `warnings_count: 3`, `ack: True`) after legacy bank opening tranche alignment (`V2351-OPEN`).
  - **`2026-10` (`Period ID: 1`):** Closed at `2026-12-11T17:16:29.536794+00:00` (`PeriodCloseAuditLog ID: 2`, `warnings_count: 1`, `ack: True`) with posted **IAS 19 EOSB** runs (`IDs: 2..5`, `330,528.98`) and **UAE Corporate Tax** return (`ID: 1`).
  - **`2026-11` (`Period ID: 2`):** Closed at `2026-12-11T17:28:11.577586+00:00` (`PeriodCloseAuditLog ID: 3`, `warnings_count: 1`, `ack: True`) with posted **IAS 19 EOSB** runs (`IDs: 6..9`, cumulative `340,241.73`), **UAE Corporate Tax** return (`ID: 2`), and **IAS 2 Inventory NRV** valuation run (`ID: 1`, net inventory `805,321.25`).
- **Active Open Period (`2026-12` / `Period ID: 8`):** Verified `can_close: True`, `blockers_count: 0`, and live **Gate 32** parity `CLEAN 8/8` (`bank_cash: 2,876,815.00`, `inventory: 838,373.75`, `eosb: 340,241.73`, `variance: 0.00`).
- **Gate 32 Subledger Reconciliation (`audit_subledger_reconciliation`):** Verified `CLEAN 8/8` (`Variance: 0.00`) across all cut-off dates (`2026-09-30`, `2026-10-31`, `2026-11-30`, and current open state).
- **Automated Regression & Conformance Suite:** **193 / 193 tests PASS (`OK`)** — `151` Accounting & Gate 32 unit tests (`283.42s`) + `42` Inventory NRV & HR EOSB tests (`95.17s`).
