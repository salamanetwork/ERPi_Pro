# Release Notes — ERPi_Pro v2.47.0 (2026-12-16)

**Branch:** master | **Tag:** v2.47.0 | **Status:** Production Ready (BUILD PASSED | 34 Module Contracts Verified)

## Highlights
- **Event-Driven Automation Dispatcher, Cron-Like Scheduler & BI Real-Time Alerts (automation & bi_analytics):**
  - Outbox dispatcher bridge (erp_dispatch_outbox) routing domain events and BI threshold breaches directly into the automation rule engine.
  - ScheduledAutomationJob model (hourly, daily, weekly, monthly) with idempotent execution locks and API endpoints (/api/automation/schedules, /api/automation/schedules/run-due).
  - Live BI threshold evaluation endpoint (/api/bi/thresholds/evaluate) integrated into the Executive BI dashboard.
- **External Outbound Webhooks with HMAC-SHA256 & Dead-Letter Queue (automation):**
  - WebhookSubscription and WebhookDeliveryLog models signing payloads with X-ERPi-Signature (HMAC-SHA256) and SSRF-safe destination resolution.
  - Exponential retry backoff, dead-letter status tracking, and manual retry endpoints (/api/automation/webhooks, /api/automation/webhooks/deliveries, /api/automation/webhooks/deliveries/<pk>/retry).
- **Unified Customer, Supplier & Employee Self-Service Portal (public_identity & hr):**
  - Expanded public token portal (/api/public/v1/records/<kind>) supporting customer statements, purchase orders, supplier invoices, and supplier prepayments.
  - Added Employee Self-Service APIs (/api/employee/v1/self-service/overview, /api/employee/v1/self-service/leave-request) and interactive leave/payslip/compensation panel in HrPage.vue.
- **Custom Financial Report Builder & Multi-Format Export (accounting):**
  - CustomReportTemplate model (migration 0055_customreporttemplate) with account kind and account code prefix filtering.
  - Instant report generation and download in JSON, UTF-8-SIG CSV, native OOXML XLSX, and PDF 1.4 (/api/accounting/reports/custom-templates, /api/accounting/reports/custom-templates/<pk>/run) plus interactive builder in ReportsPage.vue.
- **Localization & Frontend Build (v2.47.0):**
  - Synchronized 2,581 paired translation keys across 14 languages, verified vue-tsc --noEmit (0 errors), and compiled 902 modules cleanly via vite build.

## Verification
- **System & Module Contract Audit:** manage.py check (0 issues) and manage.py audit_modules (34 contracts passed).
- **Database Migrations:** accounting.0055_customreporttemplate and automation.0002_scheduledautomationjob_webhooksubscription_and_more applied cleanly.
- **i18n & Frontend Production Build:** 2,581 paired keys across 14 locales, vue-tsc clean, vite build (902 modules) PASS.
- **Canonical Docs:** docs/releases/RELEASE_NOTES_V2_47_0.md | docs/checkpoints/CHECKPOINT_V2_47_0.md | docs/acceptance/ACCEPTANCE_V2_47_0_AR.md | erp-backbone/ACCEPTANCE_V2_47_0_AR.md
