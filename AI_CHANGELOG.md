<!-- erpi-version --> **Working version | إصدار العمل**: `v2.48.1`

# ERPi Pro — AI engineering log

## v2.48.1 · مرشح الدمج | Review candidate

اعتمد أحمد المظهر بصرياً على WSL2. تظل تعديلات المظهر المحلية بانتظار التحقق من إدراجها في فرع الدمج. يشمل النطاق توحيد تحميل العقود وبيئة التطوير و[تنسيق الملفات ومزامنة الإصدار](Documentation/Guidance/FILE_FORMATTING.md).

### v2.48.0 · مراجعة التطبيقات والمظهر

الفرع `feature/v2.48.0-visual-experience` قيد المراجعة. المرجع المستقر `v2.47.1`. راجع [نقطة التسليم](docs/checkpoints/CHECKPOINT_V2_48_0.md) و[اختبارات القبول](docs/acceptance/ACCEPTANCE_V2_48_0_AR.md) قبل الدمج.

ChatGPT · 549c6496 (translations), 8a3778e8 (launcher and appearance). Gemini: verify in a separate WSL worktree and report results before owner approval.

## 2026-12-16 · ChatGPT · v2.47.1 candidate
Base 9d2146dbe. Technical commits cce6ce30d, 26a224340, 07f335efb, 329a95bad.
## v2.47.1 — Financial integrity and automation hardening (review candidate)

Base master 9d2146dbe. Branch fix/v2.47.1-financial-hardening. Pending WSL acceptance.
- Custom reports enforce site grants, active ledger currency, historical activity and cost center filtering. Movement columns, P&L result and paginated Arabic-capable PDF.
- Portal statements separate currencies, omit voids, resolve translated names and use supplier document properties.
- Automation scopes BI events and delivery history, reuses validated transport and leases webhook retries.
- 43 additional tests authored. See docs/checkpoints/CHECKPOINT_V2_47_1.md for evidence and outstanding checks.


Gemini local review: inspect the actual diff, preserve any uncommitted work and follow docs/acceptance/ACCEPTANCE_V2_47_1_AR.md. Record SHA, environment, exact checks, failures and counts before requesting human approval. No live external calls during acceptance. No merge, release tag or production upgrade until Ahmed approves.
