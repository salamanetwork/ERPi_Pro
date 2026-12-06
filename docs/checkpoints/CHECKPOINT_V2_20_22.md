# Checkpoint `v2.20.22` — Period Close Governance Policies, Reopen SoD & Outbox Escalation Alerts

- **Date:** 2026-12-06
- **Branch:** `master`
- **Merge Commit:** `a7355b5` (feature commit `4493421`)
- **Previous Tag:** `v2.20.21`
- **Release Tag:** `v2.20.22`
- **Architecture Reference:** `PROJECT_ARCHITECTURE_CHECKOUT.md`

## Delivered Scope (`v2.20.22` — Priority 8)
1. **Ledger Governance Policy Configuration (`erp-backbone/modules/accounting/models.py` & `migrations/0029_period_governance_policies.py`):**
   - Added `require_override_reason`, `min_governance_reason_length`, `enforce_reopen_sod`, and `emit_governance_outbox_alerts` on `Ledger`.
2. **Governance Policy API & Enforcement (`erp-backbone/modules/accounting/views.py` & `backbone/urls.py`):**
   - Registered `GET/POST /api/accounting/periods/governance-policy` (`period_governance_policy`).
   - Enforced minimum reason length (`finance_override_reason_required`) on warning-acknowledged closes and period reopens.
   - Enforced Segregation of Duties (`403 finance_reopen_sod_violation`) when `enforce_reopen_sod=True` so the user who closed a period cannot reopen it.
   - Emitted `OutboxEvent` records (`period.warning_override` and `period.reopened`) for governance exception escalation.
3. **Frontend Governance Policy UI & i18n (`erp-backbone/frontend/src/AccountingPage.vue`, `errors.json`, `locales/*.json`):**
   - Added the **Period close governance policies** configuration panel and client-side justification checks in `AccountingPage.vue`.
   - Synchronized `errors.json` and all 14 locale files (`2,250` paired keys).

## Full Verification Suite Results (2026-12-06)
1. **Django System Check:** `manage.py check` -> **0 issues (0 silenced)**.
2. **Accounting Test Suite:** `manage.py test accounting` -> **62/62 tests passed (`OK`)**, including `test_period_governance_policies_sod_and_outbox_alerts`.
3. **Frontend i18n & Production Build:** `npm run check:i18n` (**2,250 paired keys across 14 locales**, `77` help topics, `259` field explanations) + `vue-tsc --noEmit` + `vite build` (**896 modules transformed**, `AccountingPage-B1HBfnMC.js`, built in `29.57s`).
