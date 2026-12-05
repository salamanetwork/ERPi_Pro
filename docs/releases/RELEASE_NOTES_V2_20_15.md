## ERPi_Pro v2.20.15 — Sequential Period Lock & Period-End FX Revaluation Guardrails (Priority 4)

### What's New
- **Strict Sequential Period Close Enforcement (`409 finance_prior_period_open`):**
  - Blocks closing a financial period when any earlier period in the same ledger remains open (`closed_at IS NULL`), complementing reverse-order reopen enforcement (`finance_newer_period_closed`).
  - Adds the `prior_open_periods` blocking readiness check with detailed period samples (`id`, `start`, `end`) in `evaluate_period_close_readiness`.
- **Period-End FX Revaluation Guardrails:**
  - **Blocking check (`unposted_fx_revaluation`):** Prevents period close if any `FxRevaluationRun` in `draft` status exists for the period.
  - **Warning check (`missing_fx_revaluation`):** Surfaces an audit warning when posted foreign-currency lines (`transaction_amount IS NOT NULL`) exist in the period without a `posted` or `reversed` `FxRevaluationRun`.
- **Frontend & 14-Locale Localization:**
  - Updated `AccountingPage.vue` readiness check titles and `errors.json` messages.
  - Synchronized **2,203** paired i18n keys across all 14 supported locales (`en, ar, ur, fa, fr, es, de, tr, hi, ja, zh-Hans, zh-Hant, pl, ru`).

### Verification
- `npm run check:i18n && vue-tsc --noEmit && vite build` — Passed (`0` errors).
- `python3 manage.py test accounting` — **57 / 57** tests passing, including `test_sequential_period_lock_and_fx_revaluation_guardrails`.
