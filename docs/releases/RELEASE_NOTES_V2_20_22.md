# Release Notes — `v2.20.22` (2026-12-06)

- **Branch:** `master`
- **Release Tag:** `v2.20.22`
- **Milestone:** Priority 8 — Period Close Governance Policies, Reopen Segregation of Duties (SoD) & Outbox Escalation Alerts

## Highlights
1. **Ledger-Scoped Period Close Governance Policies (`modules/accounting/models.py`, `0029_period_governance_policies`):**
   - Added configurable governance controls on `Ledger`: `require_override_reason`, `min_governance_reason_length`, `enforce_reopen_sod`, and `emit_governance_outbox_alerts`.
2. **Governance Policy API, SoD & Outbox Escalation (`modules/accounting/views.py`, `backbone/urls.py`):**
   - Added `GET/POST /api/accounting/periods/governance-policy` (`period_governance_policy`).
   - Enforced minimum reason length (`400 finance_override_reason_required`) when closing periods with acknowledged warnings or reopening closed periods.
   - Enforced Segregation of Duties (`403 finance_reopen_sod_violation`) when `enforce_reopen_sod=True` so the closer cannot reopen the same period.
   - Emitted `OutboxEvent` records (`period.warning_override` and `period.reopened`) for governance exception escalation.
3. **Frontend Governance Policy Controls & 14-Locale Parity (`AccountingPage.vue`, `errors.json`, `locales/*.json`):**
   - Added the **Period close governance policies** configuration card and client-side reason validation in `AccountingPage.vue`.
   - Synchronized `errors.json` and all 14 locales (`2,250` paired keys).

## Verification Summary
- `manage.py check`: `0 issues (0 silenced)`
- Accounting Test Suite (`manage.py test accounting`): **62/62 tests passed (`OK`)**
- Frontend Build (`npm run check:i18n && vue-tsc --noEmit && vite build`): **2,250 paired keys across 14 locales**, **896 modules transformed**
