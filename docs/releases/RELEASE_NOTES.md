# Release Notes — `v2.33.2` (2026-12-09)

- **Branch:** `master`
- **Release Tag:** `v2.33.2`
- **Previous Release:** `v2.33.1` (`921ae3b`)
- **Milestone:** Dividend Lifecycle Hardening, Offsetting-Sign GL Completeness & Strict Orphan Entry Audit (`accounting.0045`)

## Highlights (English)
1. **IAS 28 Dividend Lifecycle & Partial Cash Receipt Tracking (`modules/accounting/equity_associates.py`, `models.py`, `views.py`, `backbone/urls.py`, `accounting.0045`):**
   - Hardened declared vs. received dividend tracking (`ASSOC-DIV-RECV`), supporting partial cash collections across multiple receipts, accurate remaining receivable balances, and idempotent GL posting via `POST /api/accounting/associate-investments/<pk>/receive-dividend`.
2. **Gross GL Journal Entry Generation for Offsetting Movements (`modules/accounting/equity_associates.py`, `agriculture.py`):**
   - Fixed edge cases where two associates with equal-and-opposite P&L shares or two biological assets with equal-and-opposite fair-value changes netted to zero at batch level and skipped GL journal creation. Both now post complete balanced `Entry` and `Line` records.
3. **Strict Postable Account Diagnostics & Audit Reason Separation (`modules/accounting/services.py`, `business_combinations.py`, `employee_benefits.py`, `agriculture.py`):**
   - Enhanced `require_postable()` to reject inactive or summary accounts with explicit account purpose diagnostics.
   - Separated general `notes` from `audit_reason` so free-text notes are never accepted as a substitute for a zero-impact posting audit justification.
4. **Strict Orphan GL Entry Detection (`modules/accounting/management/commands/audit_orphan_entries.py`):**
   - Upgraded `audit_orphan_entries --strict` to flag non-zero `POSTED` records missing GL entries (regardless of `audit_reason`) alongside zero-impact `POSTED` records lacking `audit_reason`.
5. **Verification (`test_v2332_gl_integration_gaps.py`):**
   - Added 6 end-to-end API and GL integration gap tests (`test_01`–`test_06`), achieving **129 / 129** passing tests across `accounting` and `sales`, **32 / 32** passing module contracts, `0` orphan entries (`--strict`), and `No changes detected` on `makemigrations --check --dry-run`.

## أبرز التحديثات (العربية)
1. **إحكام دورة حياة التوزيعات والتحصيل الجزئي (`IAS 28` — `accounting.0045`):** تتبع التوزيعات المعلنة (`ASSOC-DIV-RECV`) والمحصّلة جزئياً على دفعات مع حماية عدم التكرار (`Idempotency-Key`) وتحديث الرصيد المتبقي بدقة.
2. **ضمان ترحيل القيود عند تساوي الحركات المتعاكسة (`IAS 28` و`IAS 41`):** توليد قيود يومية وأسطر تفصيلية متوازنة عند وجود شركتين زميلتين أو أصلين بيولوجيين بتغيرات متعاكسة متساوية دون إسقاطها.
3. **تشديد التحقق من الحسابات وفصل `notes` عن `audit_reason`:** رفض الحسابات غير النشطة مع بيان غرض الحساب (`purpose`)، ومنع اعتبار الملاحظات العامة بديلاً عن مبرر التدقيق للقيود الصفرية.
4. **ترقية الفحص الصارم (`audit_orphan_entries --strict`) والاختبارات (`129 / 129 OK`):** اجتياز 129 اختباراً في وحدتي المحاسبة والمبيعات و32 عقد موديول مع صفر سجلات يتيمة.
