# Release Notes — `v2.33.1` (2026-12-08)

- **Branch:** `master`
- **Release Tag:** `v2.33.1`
- **Previous Release:** `v2.33.0` (`312a6b5`)
- **Milestone:** Hotfix & Audit Hardening — IFRS 18 Revenue Completeness, Mandatory GL Posting Guard (`require_postable`), IAS 28 Equity Method Entry Separation & Loss Cap (`IAS 28.38`), and `audit_orphan_entries`

## Highlights (English)
1. **IFRS 18 Income Statement Revenue Completeness (`modules/accounting/ifrs18_presentation.py`):**
  - Unified account kind filtering in `build_ifrs18_statement()` to include both `kind="revenue"` (used by `sales` invoicing and `IFRS 15` revenue accounts) and legacy `kind="income"` alongside `kind="expense"`.
  - Prevents real operational sales revenue from being silently omitted from Operating Revenue, Operating Profit/Loss, and Net Profit/Loss.
2. **Elimination of Silent `POSTED` State Without GL Journal Entries (`modules/accounting/services.py`, `business_combinations.py`, `employee_benefits.py`, `agriculture.py`, `models.py`, `views.py`, `accounting.0044`):**
  - Introduced `require_postable()` across `BusinessCombination` (`IFRS 3`), `EmployeeBenefitValuationRun` (`IAS 19`), and `BiologicalAssetValuationRun` (`IAS 41`) so non-zero financial runs with missing or non-postable GL accounts raise `HTTP 409` (`finance_missing_posting_account`) instead of marking records `POSTED` with `entry=None`.
  - Added `audit_reason` to `BusinessCombination`, `EmployeeBenefitValuationRun`, `BiologicalAssetValuationRun`, and `AssociateEquityMethodRun` (`accounting.0044`), requiring an explicit audited justification (`finance_zero_impact_reason_required`) whenever a zero-impact run intentionally posts without journal lines.
  - Preserved `BiologicalAsset.carrying_amount` on failed valuation postings so unposted runs never mutate asset carrying balances prematurely.
3. **IAS 28 Equity Method Separation, Loss Floor (`IAS 28.38`), and Dividend Lifecycle (`modules/accounting/equity_associates.py`, `models.py`, `views.py`, `accounting.0044`):**
  - **Separate Economic Events:** Decoupled associate profit/loss share (`entry`) from distributions/dividends (`distribution_entry`) in `AssociateEquityMethodRun`. Even when profit share equals distribution (e.g., `+40,000` profit and `-40,000` dividend -> `0` net carrying change), both journal entries post independently.
  - **Zero-Carrying Floor & Unrecognized Loss Carryforward (`IAS 28.38`):** Clamped `AssociateInvestment.carrying_amount` at `0.00`, tracked excess unabsorbed losses in `unrecognized_losses_base`, posted only the absorbed portion (`min(loss, opening_carrying)`), and automatically absorbed unrecognized losses against subsequent associate profits before resuming carrying-amount increases.
  - **Declared vs. Received Dividends:** Added `dividend_stage` (`received` vs. `declared`) and `ASSOC-DIV-RECV` (`Associate Dividends Receivable`) support plus `POST /api/accounting/associate-investments/<pk>/receive-dividend` (`Dr Cash / Cr ASSOC-DIV-RECV`), preventing double reduction of `INV-ASSOC` on cash collection.
4. **Post-Hoc Orphan Entry Audit Command (`modules/accounting/management/commands/audit_orphan_entries.py`):**
  - Added `python3 manage.py audit_orphan_entries` (`--json`, `--strict`) to inspect all `POSTED` records across `BusinessCombination`, `EmployeeBenefitValuationRun`, `BiologicalAssetValuationRun`, and `AssociateEquityMethodRun` and flag any record lacking required GL entries or a valid `audit_reason`.
5. **Verification (`test_v2331_gl_integration.py`):**
  - Added 10 comprehensive end-to-end acceptance and static-guard tests (`accounting.test_v2331_gl_integration`), passing **123 / 123** tests across `accounting` and `sales`, `audit_orphan_entries` (`0` orphans), and `makemigrations --check --dry-run` (`No changes detected`).

## أبرز التحديثات (العربية)
1. **اكتمال إيرادات المبيعات في قائمة الدخل (`IFRS 18`):** توحيد تصفية أنواع الحسابات في `build_ifrs18_statement()` لتشمل كلاً من `kind="revenue"` (المستخدم في فواتير المبيعات وعقود `IFRS 15`) وحسابات الإيراد القديمة `kind="income"` جنباً إلى جنب مع `kind="expense"`، لمنع استبعاد إيرادات المبيعات الفعلية من صافي الربح.
2. **منع الترحيل الصامت (`POSTED` بدون قيد يومية):** تطبيق دالة التحقق الإلزامية `require_postable()` على محركات تجميع الأعمال (`IFRS 3`) ومنافع الموظفين الاكتوارية (`IAS 19`) والأصول البيولوجية (`IAS 41`) بحيث تُرفض أي عملية غير صفرية تفتقر إلى حسابات صالحة برمز `HTTP 409` بدلاً من تحويل حالتها إلى `POSTED` دون قيد، مع إلزام إدخال سبب تدقيق صريح (`audit_reason`) للحركات الصفرية وحماية القيمة الدفترية للأصول البيولوجية عند فشل الترحيل.
3. **تطوير محاسبة الشركات الزميلة (`IAS 28`):**
   - فصل قيد حصة الربح/الخسارة (`entry`) عن قيد التوزيعات (`distribution_entry`) بحيث يُرحَّل كلا القيدين بشكل مستقل حتى عند تساوي القيمة (`+40,000` ربح و`-40,000` توزيعات).
   - تطبيق سقف الخسائر عند الصفر وفق الفقرة `IAS 28.38` وتتبع الخسائر غير المعترف بها في `unrecognized_losses_base` واستيعابها تلقائياً من الأرباح المستقبلية.
   - الفصل المحاسبي بين إعلان التوزيعات المستحقة (`Dr ASSOC-DIV-RECV / Cr INV-ASSOC`) وتحصيلها النقدي (`Dr Cash / Cr ASSOC-DIV-RECV`) عبر نقطة النهاية `receive-dividend` لمنع التخفيض المزدوج للاستثمار.
4. **أداة التدقيق اللاحق (`audit_orphan_entries`):** إضافة أمر الإدارة `python3 manage.py audit_orphan_entries` لاكتشاف أي سجل مرحّل (`POSTED`) يفتقر إلى قيد يومية أو سبب تدقيق موثق.
5. **الاختبارات والتحقق:** اجتياز **123 / 123** اختباراً عبر وحدتي `accounting` و`sales` بنجاح تام (`OK`)، وتأكيد خلو قاعدة البيانات من أي سجلات يتيمة (`0 orphan POSTED financial records found`).
