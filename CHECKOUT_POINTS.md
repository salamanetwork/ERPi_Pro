# ERPi_Pro — Checkout & Restore Points

Last updated: 2026-12-05 12:17 UTC

| Tag | Commit | Date | Summary | Restore Command |
|---|---|---|---|---|
| `v2.20.15` | `e6ceec5` | `2026-12-05T16:17:32+04:00` | v2.20.15: Priority 4 sequential period lock and FX revaluation guardrails | `git checkout v2.20.15` |
| `v2.20.12` | `d750c5a` | `2026-12-05T13:47:24+04:00` | Release v2.20.12: CSV and PDF export for prepayment provenance and FX adjustment links | `git checkout v2.20.12` |
| `v2.20.11` | `20bbef1` | `2026-12-05T13:26:40+04:00` | Release v2.20.11: Period & date-range filtering for prepayment provenance and FX adjustment links | `git checkout v2.20.11` |
| `v2.20.10` | `0f20cf7` | `2026-12-05T12:56:31+04:00` | ERPi Pro v2.20.10 - Direct Provenance Navigation from FX Revaluation | `git checkout v2.20.10` |
| `v2.20.9` | `8420105` | `2026-12-05T12:52:26+04:00` | ERPi Pro v2.20.9 - Accounting Audit Observability & Provenance UI | `git checkout v2.20.9` |
| `v2.20.8` | `d70a28f` | `2026-12-05T06:35:59+04:00` | ERPi Pro v2.20.8 — Audit Precision, Explicit FX Adjustment Linking & Carrying Provenance | `git checkout v2.20.8` |
| `v2.20.7` | `cb30da5` | `2026-12-04T23:33:10+04:00` | Release v2.20.7 | `git checkout v2.20.7` |
| `v2.20.6` | `1e55b09` | `2026-12-04T20:07:19+04:00` | Release v2.20.6: site-scoped and batched prepayment audit tooling | `git checkout v2.20.6` |
| `v2.20.5` | `a8bbe18` | `2026-12-04T19:32:48+04:00` | Release v2.20.5: prepayment refund carrying amount & unified available balance | `git checkout v2.20.5` |
| `v2.20.4` | `1437b74` | `2026-12-04T18:39:26+04:00` | docs(checkpoint): record v2.20.4 frontend, i18n, and API parity verification | `git checkout v2.20.4` |
| `v2.20.3` | `e638402` | `2026-12-04T15:51:56+04:00` | Release v2.20.3: Historical prepayment migration repair, rounding parity & PostgreSQL concurrency race tests | `git checkout v2.20.3` |
| `v2.20.2` | `26ca4f7` | `2026-12-04T14:29:57+04:00` | Release v2.20.2: Partial prepayment reservation hardening, N+1 subquery optimization, and IFRIC 22 refund protection | `git checkout v2.20.2` |
| `v2.20.1` | `6e2a36d` | `2026-12-04T13:13:42+04:00` | Release v2.20.1: AP prepayment refund reservation consistency & list subquery aggregation | `git checkout v2.20.1` |
| `v2.20.0` | `570c458` | `2026-12-03T23:39:43+04:00` | Release v2.20.0: IFRIC 22 prepayment allocations, FX audit hardening, 32/32 module contracts & 2,143 14-locale keys | `git checkout v2.20.0` |
| `v2.19.2` | `4d33b99` | `2026-12-02T23:06:49+04:00` | Release v2.19.2: Supplier prepayment refunds, edit/void, IAS 21 FX & i18n | `git checkout v2.19.2` |
| `v2.19.1` | `cb56b02` | `2026-12-02T16:14:30+04:00` | Release v2.19.1 - IFRIC 22 & Zero-Orphan FX Settlement Invariant | `git checkout v2.19.1` |
| `v2.19.0` | `dca77ed` | `2026-12-02T13:06:11+04:00` | Release v2.19.0: IAS 21.16 Non-Monetary Prepayments & Credit Note FX Netting | `git checkout v2.19.0` |
| `v2.18.0` | `c630f53` | `2026-12-02T06:48:57+04:00` | ERPi Pro v2.18.0 - Multi-Currency Bank Reconciliation & FX Revaluation Run History | `git checkout v2.18.0` |
| `v2.17.1` | `a7562d0` | `2026-12-01T22:03:55+04:00` | v2.17.1: Period-end unrealized FX revaluation for payroll liabilities and expense claims | `git checkout v2.17.1` |
| `v2.17.0` | `e01eeaf` | `2026-12-01T21:41:41+04:00` | Release v2.17.0: IAS 21.23(a) Period-End Unrealized FX Revaluation | `git checkout v2.17.0` |
| `v2.16.1` | `8590dc5` | `2026-12-01T21:11:56+04:00` | ERPi Pro v2.16.1 — Partial Payroll FX Test Coverage (429/429) & Release Checkpoint | `git checkout v2.16.1` |
| `v2.16.0` | `7bc8931` | `2026-11-30T23:54:28+04:00` | ERPi Pro v2.16.0 — Cross-Module Multi-Currency Roadmap (Supply, IAS 21 Fixed Assets, Multi-Currency Payroll & Realized FX) | `git checkout v2.16.0` |
| `v2.15.0` | `e15ea86` | `2026-11-30T23:08:49+04:00` | ERPi Pro v2.15.0 GA | `git checkout v2.15.0` |
| `v2.14.0` | `65045b4` | `2026-11-30T22:19:30+04:00` | ERPi Pro v2.14.0 GA: Multi-currency subscriptions, bank reconciliation, FX revaluation & exposure reporting | `git checkout v2.14.0` |
| `v2.14.0-beta.2` | `5921244` | `2026-11-30T20:01:03+04:00` | ERPi Pro v2.14.0-beta.2: Multi-currency subscriptions billing, deferred revenue schedule, and FX settlement | `git checkout v2.14.0-beta.2` |

- **`v2.20.16` (2026-12-05):** Priority 5 — Period-End FX Revaluation Wizard integrated into Period Close Readiness drawer with inline preview/post, auto-refresh of readiness status, 14-locale i18n sync (`2,212` keys), and `test_period_readiness_fx_revaluation_wizard_flow` (`58` accounting tests, `94` backbone tests, `32` contracts passing).

## v2.20.17 — Priority 6: Period Close Roll-Forward & Provenance Drill-Down (2026-12-05)
- **Branch:** `master` | **Tag:** `v2.20.17`
- **Frontend (`AccountingPage.vue`):** Auto-advance readiness audit to next open period on close, inline `Open next period` CTA when closed with no subsequent open period, inline `Open` journal drill-down & period-scoped `Export exceptions CSV` in `provenance_exceptions` table, and clean FX wizard reset on period switch.
- **i18n:** `2,216` paired keys across all 14 locales.
- **Tests:** `153` tests passing (`accounting` + `backbone`), including `test_period_close_roll_forward_and_provenance_drilldown`.

- **Architecture Checkout Map:** Saved in `PROJECT_ARCHITECTURE_CHECKOUT.md` (verified at `v2.20.17` on `master`).
