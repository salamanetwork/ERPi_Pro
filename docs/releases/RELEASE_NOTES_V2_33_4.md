# Release Notes — `v2.33.4` (2026-12-09)

- **Branch:** `master`
- **Release Tag:** `v2.33.4`
- **Previous Release:** `v2.33.3` (`061a334`)
- **Milestone:** Declaration Receivable Account Lock, DB CheckConstraint Integrity & Point-in-Time Multi-Associate Migration Audit (`accounting.0047`)

## Highlights (English)
1. **Locked Declaration Receivable Account (`modules/accounting/models.py`, `equity_associates.py`, `accounting.0047`):**
   - Added `receivable_account` ForeignKey on `AssociateDividendDeclaration` so each declaration permanently records the exact receivable account debited at declaration time (resolved via `AccountPurposeMapping` or fallback `ASSOC-DIV-RECV`).
   - Updated `receive_associate_distribution` to strictly credit `decl.receivable_account` upon cash collection, preventing split receivable balances if purpose mappings change across periods.
2. **Database-Level CheckConstraint (`fin_assoc_div_decl_entry_or_opening_reason_chk`):**
   - Added a database `CheckConstraint` requiring every `AssociateDividendDeclaration` to have either a posted `declaration_entry` or a non-empty `audit_reason` for migrated opening balances.
3. **Point-in-Time (`--as-of`) & Explicit Multi-Associate (`--allocations`) Migration Audit (`modules/accounting/management/commands/audit_associate_dividend_migration.py`):**
   - Upgraded `audit_associate_dividend_migration` to compute subledger balances strictly as of `--as-of` (`declarations <= as_of` minus `receipts <= as_of`), preventing subsequent-period receipts from distorting prior-period cutoff audits.
   - Mandated explicit `--allocations` (`ASSOC_CODE:AMOUNT,...`) when multiple associates exist, enforced zero-tolerance post-reconciliation verification, and rejected negative diffs (`GL < Subledger`).
4. **Verification (`test_v2334_dividend_asof_and_receivable_lock.py`):**
   - Added 3 end-to-end tests (`test_01`–`test_03`), achieving **136 / 136** passing tests across `accounting` and `sales` (`23 / 23` across `v2.33.1`–`v2.33.4`), **32 / 32** passing module contracts, `0` orphan entries (`--strict`), and `No changes detected` on `makemigrations --check --dry-run`.

## أبرز التحديثات (العربية)
1. **قفل حساب ذمم توزيعات الشركات الزميلة عند الإعلان (`receivable_account` — `accounting.0047`):** حفظ الحساب المدين الفعلي لحظة إعلان التوزيعات وإلزام تسوية التحصيل النقدي على نفس الحساب حصرياً لمنع تشتت الأرصدة عند تغيير ربط الحسابات لاحقاً.
2. **قيد سلامة البيانات على مستوى قاعدة البيانات (`CheckConstraint`):** تطبيق قيد `fin_assoc_div_decl_entry_or_opening_reason_chk` لإلزام كل إعلان توزيعات بوجود قيد يومية مرحّل أو سبب تدقيق صريح وغير فارغ للأرصدة الافتتاحية المهاجرة.
3. **التدقيق المرحلي حسب التاريخ (`--as-of`) والتخصيص الصريح للشركات الزميلة (`--allocations`):** حساب الرصيد الفرعي حتى تاريخ القطع المحدد بدقة، وإلزام التخصيص الصريح عند تعدد الشركات الزميلة، والتحقق الصفري التام بعد التسوية، ورفض الفروق السالبة.
4. **نتائج التحقق الشاملة (`136 / 136 OK`):** اجتياز 136 اختباراً في وحدتي المحاسبة والمبيعات (منها 23/23 لاختبارات `v2.33.1`–`v2.33.4`) و32 عقد موديول مع صفر سجلات يتيمة.
