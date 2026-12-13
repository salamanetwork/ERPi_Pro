# وثيقة القبول الرسمي — الإصدار `v2.35.5` (2026-12-12)

## نطاق الاعتماد (`Tasks A–D`)
1. **المهمة A (حماية حسابات الرقابة ومنع تجاوزات ORM):**
   - تفعيل حواجز `signals.py` لمنع الترحيل المباشر عبر `Entry.objects.create` و`Line.objects.create` على حسابات الرقابة (`HTTP 409`) إلا عبر المسارات المعتمدة (`posted_entry` أو `opening_balance` موثق المصدر).
   - إغلاق جميع استدعاءات `Entry.objects.bulk_create` و`Line.objects.bulk_create` في `modules/accounting/` وتثبيت حارس AST آلي (`test_v2355_seed_guard.py`).
2. **المهمة B (ضبط `CONTROL_ACCOUNT_CODES` وربط `AccountPurposeMapping`):**
   - الإبقاء على `2100` (`GRNI`) ضمن حسابات الرقابة واستبعاد `1400` (المصروفات المدفوعة مقدماً).
   - فرض ترقية `Account.control = True` تلقائياً عند الربط الدلالي عبر `AccountPurposeMapping` وتنفيذ `sync_control_account_mappings`.
3. **المهمة C (تهيئة حساب رأس المال `3900` وتحديث `seed_demo`):**
   - إنشاء الحساب `3900` (`Share Capital`) في جميع الدفاتر عبر التهجير `accounting.0050_v2355_share_capital`.
   - تحديث `seed_demo.py` لمزامنة ربط الحسابات الرقابية بعد إنشاء `extra_accounts` وترحيل قيود رأس المال الافتتاحي عبر `posted_entry` إلى الحساب `3900`.
4. **المهمة D (التحقق الحي والتوثيق):**
   - اجتياز الاختبارات المستهدفة والانحدارية بنجاح، وتحقيق مطابقة حيّة `CLEAN 8/8` (`variance_base: 0.00`) و`0` قيود يتيمة (`audit_orphan_entries --strict`).

## Note on Opening Capital (`3900`) — Fresh Install vs. Dev Environment

- **Fresh install** (post-`migrate` + `seed_demo`): `3900 = -1,700,000.00 AED`
  - Comprises: `Entry #131` equivalent (`1,250,000.00` AED) + `Entry #132` equivalent (`450,000.00` AED).

- **Dev DB** (with historical data): `3900 = -2,200,000.00 AED`
  - Comprises: current seed (`1,700,000.00` AED) + historical `Entry #1` (`500,000.00` AED, reclassified from `3990` in `v2.35.5` via `Entry #242`).

The `500,000.00` AED difference is a dev-only artifact from `Entry #1` created prior to `seed_demo.py` standardization. Fresh installs reflect the canonical `-1,700,000.00` AED paid-in share capital.
