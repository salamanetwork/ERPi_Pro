# ERPi_Pro — Official Verification Checkpoint (v2.47.0)

- **Release Tag:** v2.47.0 (HEAD on master)
- **Date:** 2026-12-16
- **Repository:** salamanetwork/ERPi_Pro
- **.erp-release / package.json:** 2.47.0

## 1. Executive Summary
Milestone v2.47.0 delivers full enterprise automation scheduling, signed outbound webhooks, a unified customer/supplier/employee self-service portal, and a multi-format custom financial report builder on master:
1. **Event-Driven Automation Dispatcher, Scheduler & BI Alerts (automation, bi_analytics, backbone):**
   - Outbox dispatcher integration routing domain events and BI threshold breaches into automation rules, periodic ScheduledAutomationJob execution (hourly/daily/weekly/monthly), and live threshold evaluation.
2. **Signed Outbound Webhooks & Dead-Letter Retry (automation):**
   - WebhookSubscription and WebhookDeliveryLog with HMAC-SHA256 signatures (X-ERPi-Signature), exponential retry backoff, dead-letter tracking, and manual retry controls.
3. **Unified Self-Service Portal (public_identity, hr):**
   - Expanded external portal for customer statements, purchase orders, supplier invoices, and supplier prepayments, alongside employee self-service overview and leave request submission in HrPage.vue.
4. **Custom Financial Report Builder & Multi-Format Exporters (accounting):**
   - CustomReportTemplate (migration 0055_customreporttemplate) with live preview and native export in JSON, UTF-8-SIG CSV, OOXML XLSX, and PDF 1.4 in ReportsPage.vue.

## 2. Verified Build & Quality Gates
- python3 manage.py check: System check identified no issues (0 silenced).
- python3 manage.py audit_modules: 34 contracts passed.
- npm run check:i18n: 2,581 paired translations across 14 locales, 77 help topics, 259 field explanations — 0 missing keys.
- vue-tsc --noEmit: 0 type errors.
- vite build: 902 modules transformed cleanly into frontend/dist/.
- Custom Report & Webhook Verification: Native OOXML XLSX archive structure, PDF 1.4 header/EOF, and 64-hex HMAC-SHA256 signatures verified.
