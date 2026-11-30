# ERPi Pro v2.14.0 — Audit & Release Checkpoint (GA)

- **Date:** 2026-11-30
- **Branch / Tag:** `master` (`tag: v2.14.0`, commit `b6f6e17`, synced with `origin/master`)
- **Test Suite Status:** `426 / 426 Passing` (`94` core `backbone` tests + `332` module tests across all modules, including `21` in `accounting` and `44` in `subscriptions`)
- **Localization & Build Gate:** `npm run build` passed (`check:i18n`: `2,002 paired translations across [en, ar, ur, fa, fr, es, de, tr, hi], 77 help topics and 259 field explanations checked`, `vue-tsc --noEmit`, and `vite build`)
- **Bilingual Documentation Media:** `242` refreshed `en`/`ar` module screenshots (`manage.py capture_module_docs`)

## 1. Key Deliverables in `v2.14.0` GA

1. **Automated FX Account Seeding & Bank CSV Exchange Rate Mapping (`923f2a5`):**
   - Automatically provisions `FX-GAIN` and `FX-LOSS` general ledger accounts during accounting chart setup (`ensure_fx_accounts`).
   - Added CSV `exchange_rate` column mapping support in `bank_reconciliation` statement imports.
2. **Dynamic Ledger Currency & Foreign PO Conversion (`6131f83`, `v2.14.0-beta.1`):**
   - Removed hardcoded functional currency assumptions in `projects` and `manufacturing`, resolving active ledger currency dynamically.
   - Added foreign-currency Purchase Order conversion into base functional currency (`AED`) for project cost tracking and manufacturing batch valuation.
3. **Multi-Currency Subscriptions, Revenue Recognition & Realized FX (`8378f7d`, `v2.14.0-beta.2`):**
   - Enabled foreign-currency subscription plans, billing cycles, and deferred/recognized revenue schedules in base currency.
   - Computed and posted realized FX gains/losses upon foreign subscription invoice settlement.
4. **FX Exposure & Realized FX Summary Report (`55fd7f2`, `v2.14.0`):**
   - Wired `GET /api/accounting/reports/fx_exposure` (`accounting.services.fx_exposure_report`) summarizing open foreign AR/AP balances, revalued carrying bases, unrealized FX gain/loss, and realized FX summaries.
   - Excluded `FX-GAIN` from operating revenue account queries so FX gain postings do not distort revenue reports or period-closing regression tests.
5. **Bilingual Documentation Refresh (`b6f6e17`):**
   - Regenerated all `242` English and Arabic workflow/operation screenshots across all 24 documented UI modules (`backbone/static/docs/screenshots/`).

## 2. Commit History (`v2.13.0` -> `v2.14.0` GA)

| Commit | Tag / Milestone | Summary |
| :--- | :--- | :--- |
| `b6f6e17` | `v2.14.0` (GA) | Refresh all 242 bilingual (`en`/`ar`) module screenshots for `v2.14.0` GA |
| `55fd7f2` | `v2.14.0` | Add multi-currency FX exposure & realized FX summary report (`GET /api/accounting/reports/fx_exposure`) |
| `8378f7d` | `v2.14.0-beta.2` | Support multi-currency billing, revenue recognition, and realized FX in `subscriptions` |
| `6131f83` | `v2.14.0-beta.1` | Support dynamic ledger currency and foreign PO conversion in `projects` and `manufacturing` |
| `923f2a5` | `v2.14.0` prep | Auto-seed `FX-GAIN`/`FX-LOSS` accounts and support CSV `exchange_rate` mapping |
