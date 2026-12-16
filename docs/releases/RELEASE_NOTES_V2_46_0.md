# Release Notes — ERPi_Pro `v2.46.0` (2026-12-16)

**Branch:** `master` | **Tag:** `v2.46.0` | **Status:** Production Ready (`BUILD PASSED` | `6/6 Module Tests OK`)

## Highlights
- **Executive BI & Cash Flow Forecasting Module (`bi_analytics`):**
  - Site-scoped executive analytics models (`ExecutiveSnapshot`, `KpiThreshold`) governed by `bi.view`, `bi.configure`, and `bi.export` RBAC permissions.
  - Real-time liquidity and profitability KPI calculation (`cash_balance`, `ar_balance`, `ap_balance`, `working_capital`, `quick_ratio`, `revenue_mtd`, `operating_profit_mtd`, `operating_margin_pct`).
  - 30/60/90-day cash flow forecasting engine (`forecast_cashflow`) aggregating open AR sales invoices, open AP supplier invoices, and IFRS 16 lease payment schedules.
  - Multi-site benchmarking (`site-comparison`), threshold breach detection with `OutboxEvent` escalation, historical snapshot capture, and CSV export (`/api/bi/export.csv`).
  - Full Vue 3 Executive BI dashboard (`modules/bi_analytics/ui/ModulePage.vue`) auto-registered via `workspaceExtensions`.
- **Workflow Automation & Smart Rules Module (`automation`):**
  - Site-scoped automation rule engine (`AutomationRule`, `RuleExecutionLog`) governed by `automation.view`, `automation.manage`, and `automation.execute` permissions.
  - Safe AST/eval-free JSON predicate evaluator (`evaluate_predicate`) supporting `eq`, `ne`, `gt`, `gte`, `lt`, `lte`, and `contains` operators.
  - Event dispatcher (`dispatch_event`) with strict idempotency keys (`idempotency_key`), chain-depth loop guard (`max_chain_depth`), dry-run simulator, and safe permitted actions (`notice`, `task`, `emit_event`) strictly prohibiting direct GL journal entry mutations.
  - Full Vue 3 Workflow Automation studio (`modules/automation/ui/ModulePage.vue`) with rule builder, live dry-run/execution simulator, and audit log viewer.
- **Localization & Frontend Build (`v2.46.0`):**
  - Added 38 new bilingual UI keys (`en.json` & `ar.json`), verified `npm run check:i18n` (`2,569` paired keys across `14` locales), `vue-tsc --noEmit` (`0` errors), and `vite build` (`902` modules compiled cleanly).

## Verification
- **Backend Unit Tests:** `python manage.py test bi_analytics automation` -> **6 / 6 PASS (`OK`)**
- **i18n Audit (`npm run check:i18n`):** `2,569` paired keys synchronized across `14` languages (`0` missing).
- **TypeScript (`vue-tsc --noEmit`):** Passed with zero errors.
- **Production Bundle (`vite build`):** `902` modules compiled cleanly (`erp-backbone/frontend/dist/`).
- **Canonical Docs:** `erp-backbone/ACCEPTANCE_V2_46_0_AR.md` | `docs/acceptance/ACCEPTANCE_V2_46_0_AR.md` | `docs/checkpoints/CHECKPOINT_V2_46_0.md`
