<!-- erpi-version --> **Working version | إصدار العمل**: `v2.48.1`

# ERPi Pro — AI engineering log

## v2.48.1 · إصدار رسمي | Official Release

اعتمد أحمد المظهر على WSL2 ودمج الفريق [PR #2](https://github.com/salamanetwork/ERPi_Pro/pull/2) في `master` عند `11776ed`. يشمل الإصدار شاشة التطبيقات وتفضيلات المستخدم وتوحيد المظهر وتحميل العقود وبيئة التطوير و[مزامنة الإصدار وتنسيق الملفات](Documentation/Guidance/FILE_FORMATTING.md).

راجع [نقطة الاستعادة ونتائج القبول](docs/checkpoints/CHECKPOINT_V2_48_1.md) قبل بدء أي عمل جديد. الأقسام التالية سجل تاريخي.

## v2.47.1 — Financial integrity and automation hardening (review candidate)

Base master 9d2146dbe. Branch fix/v2.47.1-financial-hardening. Pending WSL acceptance.
- Custom reports enforce site grants, active ledger currency, historical activity and cost center filtering. Movement columns, P&L result and paginated Arabic-capable PDF.
- Portal statements separate currencies, omit voids, resolve translated names and use supplier document properties.
- Automation scopes BI events and delivery history, reuses validated transport and leases webhook retries.
- 43 additional tests authored. See docs/checkpoints/CHECKPOINT_V2_47_1.md for evidence and outstanding checks.


Gemini local review: inspect the actual diff, preserve any uncommitted work and follow docs/acceptance/ACCEPTANCE_V2_47_1_AR.md. Record SHA, environment, exact checks, failures and counts before requesting human approval. No live external calls during acceptance. No merge, release tag or production upgrade until Ahmed approves.
