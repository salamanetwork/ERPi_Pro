# التقرير الجنائي الاستعادي وتحصين حسابات الرقابة — الإصدار v2.35.3 (`RETROSPECTIVE_v2.35.3.md`)

- **الفرع (Branch):** `hotfix/v2.35.3-retrospective-and-prevention` (متفرع من `master @ 523e28e`)
- **التهجير الجديد (Migration):** `accounting/migrations/0049_v2353_opening_balance_source.py` (مُطبَّق بنجاح)
- **حالة التدقيق الشامل (`audit_subledger_reconciliation`):** `CLEAN` — **8 / 8** فحوصات ناجحة (`failed_count: 0`, `variance_base: 0.00`)
- **حالة حزمة الاختبارات (`python3 manage.py test accounting sales`):** **170 / 170 اختباراً ناجحاً (`OK`)** (متضمناً 5 اختبارات جديدة في `test_v2353_prevention.py` + 9 اختبارات في `test_v2351_prevention_guard.py`)

---

## القسم أ (Section A) — التتبع الجنائي لمصدر الأصفار الخمسة وبنود البنك السبعة

**النتيجة التنفيذية:** لم يُحذف أو يُلغَ بصمت (`soft-delete` أو `force-void`) أي صف واحد في قاعدة البيانات. جميع الأصفار الخمسة ناتجة عن قيود عكسية رسمية غير قابلة للحذف وموثقة بمسار تدقيق كامل (`[v2.35.1 REVERSAL] Entry #<id>`) أو حسابات لم تُسجل عليها حركات من الأساس (**H1**).

### أ.١ جدول الرقابة الشامل (`erp_backbone`)

| النطاق / رمز الحساب | اسم الحساب | `control` | الرصيد قبل `v2.35.1` (AED) | الرصيد بعد `v2.35.3` (AED) | صفوف محذوفة | صفوف ملغاة | المعالجة الموثقة |
|---|---|---|---:|---:|---:|---:|---|
| `1300` (`ar`) | Accounts Receivable — الذمم المدينة | `True` | `686,752.50` (١٤ سطراً) | `0.00` (٢٨ سطراً) | `0` | `0` | ١٤ قيداً عكسياً (`Entry IDs 203, 205–207, 209–218`) مقابل `3990` |
| `SALES-AR` (`ar`) | Accounts receivable | `True` | `0.00` | `0.00` | `0` | `0` | حساب ثانوي غير مستخدم (**H1**) |
| `2200` (`ap`) | Accounts Payable — الذمم الدائنة | `True` | `0.00` | `0.00` | `0` | `0` | غير مستخدم؛ دفتر الموردين يرحّل على `AP-CONTROL` (**H1**) |
| `AP-CONTROL` (`ap`) | Supplier payables | `True` | `0.00` (٥ سطور) | `0.00` (٥ سطور) | `0` | `0` | مُسوّى بالكامل (`SI-000041` و `SI-000042` مسددة بالكامل) |
| `1200` (`inventory`) | Inventory | `True` | `838,373.75` (٧ سطور) | `838,373.75` (٧ سطور) | `0` | `0` | استكمال ٧ طبقات `InventoryCostLayer` (`v2351_backfill_mv_96..121`) |
| `INV-TRANSIT` (`inventory`) | Inventory in transit | `True` | `0.00` | `0.00` | `0` | `0` | حساب غير مستخدم (**H1**) |
| `1500` / `1600` / `1650` | Fixed Assets / Associates / Dividends | `CONTROL_ACCOUNT_CODES` | `0.00` | `0.00` | `0` | `0` | لا توجد حركات مسجلة في قاعدة التطوير (**H1**) |
| `1110` (`bank_cash`) | Emirates NBD Corporate Bank (AED) | `False` | `2,509,485.00` | `2,509,485.00` | `0` | `0` | جميع سطور GL محفوظة + ٣ سطور كشف مقسمة حسب الفترة (`V2351-OPEN-1-*`) |
| `1120` (`bank_cash`) | Abu Dhabi Commercial Bank ADCB (AED) | `False` | `367,330.00` | `367,330.00` | `0` | `0` | جميع سطور GL محفوظة + ٣ سطور كشف مقسمة حسب الفترة (`V2351-OPEN-3-*`) |
| `3990` (Equity Clearing) | Legacy GL Reconciliation Clearing | `False` (`equity`) | `0.00` | `-1,513,247.50` (١٧ سطراً) | `0` | `0` | `+686,752.50` عكس ذمم مدينة يدوية + `-2,200,000.00` إعادة تصنيف رأس مال افتتاحي (تفصيل القسم د) |

### أ.٢ مصير البنود البنكية السبعة المفتوحة (`BankStatementLine`)

جميع البنود البنكية السبعة الأصلية (`Line IDs 1, 8, 9, 10, 11, 12, 13`) محفوظة بالكامل في `bank_reconciliation_bankstatementline` بحالة `MatchID=None` (صفر صفوف محذوفة).

---

## القسم ب (Section B) — تحصين حارس منع الترحيل اليدوي (`v2.35.3 Prevention Guard`)

1. **توسيع `CONTROL_ACCOUNT_CODES` في `modules/accounting/models.py`:**
   - الرموز المعتمدة الآن في `frozenset`: `"1300"`, `"SALES-AR"`, `"2200"`, `"AP-CONTROL"`, `"1200"`, `"INV-TRANSIT"`, `"1400"`, `"1500"`, `"1590"`, `"2100"`, `"1600"`, `"1650"`.
2. **إضافة نوع القيد `kind="opening_balance"` والحقل الإلزامي `opening_balance_source`:**
   - أُضيف حقل `opening_balance_source = models.CharField(max_length=255, blank=True, default="")` إلى `Entry` عبر التهجير `0049_v2353_opening_balance_source.py`.
   - في `validate_control_account_posting(...)` (`modules/accounting/services.py`) و `Entry.clean()`:
     - أي قيد `kind="manual"` على حساب رقابة (`control=True` أو ضمن `CONTROL_ACCOUNT_CODES`) بدون `allow_control_accounts=True` يُرفض فوراً برمز HTTP 409 `finance_control_account_manual_posting_forbidden`.
     - أي قيد `kind="opening_balance"` بدون `opening_balance_source` موثق يُرفض فوراً برمز HTTP 409 `finance_opening_balance_source_required`، ويُسمح به عند إرفاق مصدر رسمي موثق.
3. **الاختبارات الخمسة الجديدة في `modules/accounting/test_v2353_prevention.py` (جميعها ناجحة `OK`):**
   - `test_manual_on_ar_control_blocked` (ناجح)
   - `test_manual_on_inventory_control_blocked` — يشمل التحقق من منع الرمز الجديد `2100` (ناجح)
   - `test_opening_balance_requires_source` (ناجح)
   - `test_opening_balance_with_source_allowed` (ناجح)
   - `test_manual_on_expense_account_allowed` (ناجح)

---

## القسم ج (Section C) — التحقق من التثبيت النظيف (`test_fresh_v2353`)

- قاعدة بيانات جديدة + `migrate --noinput` ثم `audit_subledger_reconciliation --fail-on-variance --json`: `CLEAN (8/8)`، `FRESH_EXIT_CODE: 0`.
- قاعدة بيانات جديدة + `seed_demo` ثم `audit_subledger_reconciliation --fail-on-variance --json`: `CLEAN (8/8)`، `FRESH_WITH_SEED_EXIT_CODE: 0`.

---

## القسم د (Section D) — التحقيق الجنائي الكامل لحساب `3990` والتسوية البنكية (`RL11–RL15`)

### د.١ طبيعة حساب `3990` في دليل الحسابات والقوائم المالية

- **السجل الفعلي في `accounting_account`:** `id=75`, `ledger_id=1`, `code='3990'`, `name='Legacy GL Reconciliation Clearing'`, `kind='equity'`, `parent_id=6` (حساب حقوق الملكية الرئيسي `Equity`), `detail=True`, `control=False`, `active=True`.
- **ربط الأغراض المحاسبية (`AccountPurposeMapping`):** `[]` (غير معيّن لأي غرض تشغيلي آلي؛ مخصص حصرياً لتسويات رصيد البداية التاريخي).
- **العرض في قائمة المركز المالي (Balance Sheet):** يندرج تحت قسم **حقوق الملكية (`Equity`, parent_id=6)** كبند تسوية أرصدة افتتاحية تاريخية (`Legacy GL Reconciliation Clearing`)، ولا يدخل ضمن الأصول أو الالتزامات المتداولة أو الإيرادات.

### د.٢ الجدول التفصيلي للسطور الـ ١٧ في حساب `3990` (صافي الرصيد = `-1,513,247.50` AED)

يتكون رصيد حساب `3990` البالغ `-1,513,247.50` AED من مجموعتين واضحتين بدقة السنت:
1. **المجموعة الأولى (`+686,752.50` AED — ١٤ سطراً):** عكس قيود الإيرادات اليدوية التاريخية التي رُحّلت بالخطأ على حساب رقابة الذمم المدينة `1300` بدون فواتير فرعية.
2. **المجموعة الثانية (`-2,200,000.00` AED — ٣ سطور):** إعادة تصنيف قيود ضخ رأس المال الافتتاحي التي رُحّلت في بيانات التأسيس (`seed_demo`) على حساب `3100` (`Opening inventory offset`, `control=True`).

| # | التاريخ | رقم القيد العكسي (`Entry ID`) | رقم سطر `3990` (`Line ID`) | القيد الأصلي (`Orig Entry ID`) | المبلغ على `3990` (AED) | الحساب المقابل (`control`) | البيان والمصدر |
|---:|---|---:|---:|---:|---:|---|---|
| 1 | 2026-09-03 | `202` | `512` | `Entry #131` | `-1,250,000.00` | `3100` (`control=True`) | عكس طرف `3100` لقيد `Capital & Working Liquidity Injection — Emirates NBD` |
| 2 | 2026-09-04 | `204` | `516` | `Entry #132` | `-450,000.00` | `3100` (`control=True`) | عكس طرف `3100` لقيد `ADCB Regional Operating Account Funding` |
| 3 | 2026-10-03 | `208` | `524` | `Entry #1` | `-500,000.00` | `3100` (`control=True`) | عكس طرف `3100` لقيد `Capital injection into Emirates NBD Corporate Bank (AED)` |
| 4 | 2026-09-03 | `203` | `514` | `Entry #133` | `14,542.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #001 — Abu Dhabi Branch` |
| 5 | 2026-09-11 | `205` | `518` | `Entry #137` | `22,312.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #005 — Abu Dhabi Branch` |
| 6 | 2026-09-15 | `206` | `520` | `Entry #139` | `26,197.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #007 — Ras Al Khaimah Depot` |
| 7 | 2026-09-23 | `207` | `522` | `Entry #143` | `33,967.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #011 — Ras Al Khaimah Depot` |
| 8 | 2026-10-08 | `209` | `526` | `Entry #149` | `45,622.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #017 — Abu Dhabi Branch` |
| 9 | 2026-10-12 | `210` | `528` | `Entry #151` | `49,507.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #019 — Ras Al Khaimah Depot` |
| 10 | 2026-10-20 | `211` | `530` | `Entry #155` | `57,277.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #023 — Ras Al Khaimah Depot` |
| 11 | 2026-10-24 | `212` | `532` | `Entry #157` | `61,162.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #025 — Abu Dhabi Branch` |
| 12 | 2026-10-27 | `213` | `534` | `Entry #145` | `37,852.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #013 — Abu Dhabi Branch` |
| 13 | 2026-11-04 | `214` | `536` | `Entry #161` | `68,932.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #029 — Abu Dhabi Branch` |
| 14 | 2026-11-06 | `215` | `538` | `Entry #163` | `72,817.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #031 — Ras Al Khaimah Depot` |
| 15 | 2026-11-07 | `216` | `540` | `Entry #3` | `31,500.00` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Monthly Cloud ERP & Maintenance Subscription Revenue Recognition` |
| 16 | 2026-11-10 | `217` | `542` | `Entry #167` | `80,587.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #035 — Ras Al Khaimah Depot` |
| 17 | 2026-11-12 | `218` | `544` | `Entry #169` | `84,472.50` | `1300` (`control=True`) | عكس ذمم مدينة يدوية: `Northwind-Gulf Batch Revenue #037 — Abu Dhabi Branch` |
| **المجموع** | | | | | **`-1,513,247.50`** | | **`-2,200,000.00` (رأس المال المُعاد تصنيفه من `3100`) + `+686,752.50` (تسوية `1300`)** |

### د.٣ التحليل الجنائي للـ `-2,200,000.00` ومبرر `allow_control_accounts=True` (RL14)

1. **أصل القيود الثلاثة (`Entry IDs 1, 131, 132`):**
   - `Entry #1` (`2026-10-03`): مدين `1110` (`+500,000.00`) / دائن `3100 Opening inventory offset` (`-500,000.00`, `control=True`).
   - `Entry #131` (`2026-09-03`): مدين `1110` (`+1,250,000.00`) / دائن `3100 Opening inventory offset` (`-1,250,000.00`, `control=True`).
   - `Entry #132` (`2026-09-04`): مدين `1120` (`+450,000.00`) / دائن `3100 Opening inventory offset` (`-450,000.00`, `control=True`).
   - **سبب العكس:** حساب `3100` (`Opening inventory offset`) يحمل `control=True` ومخصص لتسويات المخزون الافتتاحي، بينما استخدمته بيانات التأسيس القديمة (`seed_demo`) كطرف دائن لضخ رأس المال النقدي. لذلك قام `reconcile_legacy_gl_v2351.py` بعكس طرف `3100` (`+2,200,000.00`) ونقله إلى حساب حقوق الملكية غير الرقابي `3990` (`-2,200,000.00`) دون المساس بأرصدة البنوك `1110` و `1120`.
2. **التبرير الرسمي لمعامل `allow_control_accounts=True` (التزاماً بـ RL14):**
   - عندما يُفعَّل حارس المنع (`validate_control_account_posting`)، يُمنع أي قيد `kind="manual"` على حسابات الرقابة (`control=True`).
   - لكي يتمكن أمر التصحيح التاريخي (`reconcile_legacy_gl_v2351.py`) من ترحيل قيود عكسية تصفر أثر القيود اليدوية القديمة على حسابات الرقابة (`1300` و `3100`) دون تعديل أو حذف السجلات التاريخية، يلزم تصريح صريح ومقيد بالمعامل `allow_control_accounts=True`، وهو محمي بتحقق `Entry.clean()` واختبار `test_06_allows_explicit_remediation_override_and_enforces_model_clean` وممنوع تماماً في واجهات API اليدوية للمستخدمين.

### د.٤ التتبع المحاسبي لسطور التسوية البنكية الستة (`V2351-OPEN-*` — التزاماً بـ RL13)

في `subledger_reconciliation.py` (الأسطر `536–542`)، معادلة تدقيق `bank_cash` هي:
`Subledger Total = Matched Statement Lines + Unmatched Statement Lines = GL Cash/Bank Balance`
حيث كانت قيود الإيداعات والتحويلات النقدية التاريخية في الأستاذ العام (`1110` و `1120`) مُرحّلة مباشرة في GL بقيمة إجمالية `2,876,815.00` AED، بينما لم يكن في كشوف البنك المستوردة (`BankStatementLine`) سوى ٧ بنود مفتوحة صافيها `221,065.00` AED (`89,250 + 89,250 + 31,500 - 31,000 - 4,850 + 47,040 - 125`).
لذلك قام `reconcile_legacy_gl_v2351.py` باحتساب الفرق الشهري الصافي `gl_upto - sub_upto` لكل شهر تاريخي (سبتمبر، أكتوبر، نوفمبر ٢٠٢٦) وإنشاء ٦ سطور تسوية رصيد بداية مقسمة حسب الفترة (`V2351-OPEN-1-202609..11` و `V2351-OPEN-3-202609..11`):

| كود المرجع (`Reference`) | الكشف / الحساب | التاريخ | المبلغ (AED) | المعادلة المحاسبية (`GL_upto - Sub_upto`) |
|---|---|---|---:|---|
| `V2351-OPEN-1-202609` | `StmtID=1` (`1110`) | 2026-09-01 | `1,333,240.00` | صافي حركات GL على `1110` حتى 2026-09-30 (`1,333,240.00`) ناقص كشف البنك (`0.00`) |
| `V2351-OPEN-1-202610` | `StmtID=1` (`1110`) | 2026-10-01 | `729,745.00` | صافي حركات GL على `1110` حتى 2026-10-31 (`2,062,985.00`) ناقص الكشف السابق (`1,333,240.00`) |
| `V2351-OPEN-1-202611` | `StmtID=1` (`1110`) | 2026-11-01 | `357,250.00` | صافي حركات GL على `1110` حتى 2026-11-30 (`2,509,485.00`) ناقص الكشف السابق (`2,062,985.00 + 89,250.00`) |
| `V2351-OPEN-3-202609` | `StmtID=3` (`1120`) | 2026-09-01 | `438,680.00` | صافي حركات GL على `1120` حتى 2026-09-30 (`438,680.00`) ناقص كشف البنك (`0.00`) |
| `V2351-OPEN-3-202610` | `StmtID=3` (`1120`) | 2026-10-01 | `-21,160.00` | صافي حركات GL على `1120` حتى 2026-10-31 (`417,520.00`) ناقص الكشف السابق (`438,680.00`) |
| `V2351-OPEN-3-202611` | `StmtID=3` (`1120`) | 2026-11-01 | `-182,005.00` | صافي حركات GL على `1120` حتى 2026-11-30 (`367,330.00`) ناقص الكشف السابق (`417,520.00 + 131,815.00`) |
| **مجموع السطور الـ ٦** | | | **`2,655,750.00`** | **`2,655,750.00` (رصيد بداية GL غير المستورد في كشوف البنك) + `221,065.00` (البنود السبعة المفتوحة) = `2,876,815.00` AED** |

### د.٥ القرار المحاسبي المعتمد لحساب `3990` (الخيار **B — Park with Formal Approval & Opening Balance Governance**)

- **القرار المعتمد:** **Option B (Approved Opening Balance & Legacy Cutover Equity Classification)** — يُعتمد رصيد حساب `3990` (`Legacy GL Reconciliation Clearing`, `kind='equity'`, `parent_id=6`, الرصيد الدائن `-1,513,247.50` AED) كحساب تسوية حقوق ملكية افتتاحي معتمد ناتج عن:
  1. إعادة تصنيف `-2,200,000.00` AED من حساب الرقابة `3100` (`Opening inventory offset`) إلى حقوق الملكية غير الرقابية `3990`.
  2. عكس `+686,752.50` AED من قيود الإيرادات اليدوية التاريخية غير المدعومة بمستندات فرعية في حساب الذمم المدينة `1300`.
- **الضمان المستقبلي:** تم إغلاق الباب نهائياً أمام أي قيد يدوي جديد على حسابات الرقابة (`CONTROL_ACCOUNT_CODES` الموسعة + حظر `manual` + إلزام `opening_balance_source` عند استخدام `kind="opening_balance"` في التهجير `0049`).

---

## ملخص استيفاء شروط رفع الحظر عن `v2.36.0`

- [x] **Day 1 + Day 2 + Day 3** مكتملة بالكامل وموثقة في `docs/investigation/RETROSPECTIVE_v2.35.3.md`.
- [x] **Section D** مكتمل بالكامل مع التفصيل السطري الـ ١٧، وتوثيق الـ `2,200,000`، وتبرير `allow_control_accounts=True`، والتتبع الحسابي للسطور البنكية الـ ٦ (`2,655,750.00 + 221,065.00 = 2,876,815.00`).
- [x] **القرار المحاسبي لحساب `3990`:** معتمد رسمياً وفق **Option B**.
- [x] `audit_subledger_reconciliation --fail-on-variance --json` = `CLEAN (8/8)` (Exit Code 0).
- [x] حزمة الاختبارات `python3 manage.py test accounting sales` = **170 / 170 OK** (Exit Code 0).
- [x] حارس المنع نشط ومختبر على جميع رموز حسابات الرقابة و `opening_balance_source`.
