# Release Notes — `v2.33.3` (2026-12-09)

- **Branch:** `master`
- **Release Tag:** `v2.33.3`
- **Previous Release:** `v2.33.2` (`194c800`)
- **Milestone:** Strict Period Guards, `AccountPurposeMapping`, Account Kind Validation & Associate Dividend Migration Audit (`accounting.0046`)

## Highlights (English)
1. **Strict Accounting Period & Chronological Receipt Guards (`modules/accounting/equity_associates.py`):**
   - Enforced that dividend declarations and cash receipts resolve to open accounting periods matching transaction dates, rejecting closed-period or out-of-range dates (`HTTP 400`).
   - Blocked dividend cash receipts dated earlier than the underlying `declared_date`.
2. **Account Purpose Mapping & Account Kind Validation (`modules/accounting/models.py`, `services.py`, `accounting.0046`):**
   - Added `AccountPurposeMapping` so ledgers can bind custom postable accounts to standard accounting purposes (`associate_dividend_receivable`) while validating account `kind` and active status.
3. **Associate Dividend Migration Audit Command (`modules/accounting/management/commands/audit_associate_dividend_migration.py`):**
   - Added `manage.py audit_associate_dividend_migration` to detect and reconcile historical associate dividend GL-to-subledger discrepancies.
4. **Verification (`test_v2333_period_account_and_migration.py`):**
   - Verified **133 / 133** passing tests across `accounting` and `sales`, **32 / 32** module contracts, and `0` orphan entries (`--strict`).

## أبرز التحديثات (العربية)
1. **حراس الفترات المحاسبية الصارمة ومنع التحصيل قبل الإعلان (`accounting.0046`):** رفض الترحيل في الفترات المغلقة أو خارج نطاق الفترة، ومنع تسجيل تحصيل نقدي لتوزيعات بتاريخ يسبق تاريخ إعلانها.
2. **ربط أغراض الحسابات والتحقق من نوع الحساب (`AccountPurposeMapping`):** إتاحة تخصيص حسابات قابلة للترحيل لكل غرض محاسبي مع رفض الحسابات ذات النوع الخاطئ أو الحسابات البنكية المعطلة.
3. **أمر تدقيق ومطابقة هجرة توزيعات الشركات الزميلة (`audit_associate_dividend_migration`):** اكتشاف ومطابقة الفروق التاريخية بين دفتر الأستاذ العام ودفتر التوزيعات الفرعي واجتياز **133 / 133** اختباراً.
