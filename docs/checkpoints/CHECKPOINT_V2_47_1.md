# Review checkpoint · v2.47.1

## v2.47.1 — Financial integrity and automation hardening (review candidate)

Base master 9d2146dbe. Branch fix/v2.47.1-financial-hardening. Pending WSL acceptance.
- Custom reports enforce site grants, active ledger currency, historical activity and cost center filtering. Movement columns, P&L result and paginated Arabic-capable PDF.
- Portal statements separate currencies, omit voids, resolve translated names and use supplier document properties.
- Automation scopes BI events and delivery history, reuses validated transport and leases webhook retries.
- 43 additional tests authored. See docs/checkpoints/CHECKPOINT_V2_47_1.md for evidence and outstanding checks.


No schema change planned. Runtime metadata remains at accepted version 2.47.0 until sign-off.
Python syntax checked for changed Python sources. Isolated execution of ten portal helper tests passed without Django. Extracted PDF/XLSX functions tested on 250 Arabic-named rows (9 PDF pages per pdfinfo, 255 XLSX rows including headings and total). No live Postgres, Redis or browser acceptance here. No full Django suite or frontend build here. Never interpret authored tests as passing tests.
Review changed accounting/custom_reports.py, public_identity/business.py, automation/{events,services,views}.py, bi_analytics/{services,views}.py, backbone/services/connector_client.py and ReportsPage.vue. See ARCHITECTURE_DECISIONS.md for contract changes.
Acceptance entry point: docs/acceptance/ACCEPTANCE_V2_47_1_AR.md. Check that local settings load the worktree code, not the deployed WSL copy. Avoid replaying prior queued deliveries until site ownership is verified. Rollback by returning to the original checkout and rebuilding its bundle, with workers stopped and outbound traffic isolated.
