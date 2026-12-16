# v2.47.1 Official Release — Financial integrity and automation hardening

Use tag `v2.47.1` at `9e79e4f` as the verified baseline. PR #1 merged into `master` after WSL2 acceptance.

- Custom reports enforce site grants, active ledger currency, historical activity and cost center filtering. Movement columns, P&L result and paginated Arabic-capable PDF.
- Portal statements separate currencies, omit voids, resolve translated names and use supplier document properties.
- Automation scopes BI events and delivery history, reuses validated transport and leases webhook retries.
- Fix `41f6496` resolves the multi-page Arabic PDF trailer loop. The WSL2 team reported 326/326 PostgreSQL tests passing across accounting, automation and public_identity, plus a successful frontend build.

## WSL2 acceptance evidence reported by the release team

- `python manage.py test accounting automation public_identity --verbosity=1` passed 326 tests in 438.564 seconds on an isolated PostgreSQL test database.
- All 18 subledgers reconciled with 0.00 variance. The orphan posted GL record count was zero.
- `manage.py check` reported zero issues. `makemigrations --check --dry-run` found no changes. The team verified 195 applied migrations on `erp_backbone` and zero residual test databases.
- `npm run check:i18n` covered 2,581 keys across 14 locales. Type checking and Vite build passed with 902 modules. `collectstatic --noinput --clear` collected 396 files.
- `render_pdf_bytes` now saves all pages in one operation using `save_all=True` and `append_images`, closing images in `finally`. Preserve `test_multipage_arabic_pdf_renders_without_trailer_loop` in `accounting/test_custom_reports.py`.

## Handoff

The team deleted the merged fix branch. For reproduction, check out tag `v2.47.1` in an isolated worktree. Use the [Arabic acceptance scenarios](../acceptance/ACCEPTANCE_V2_47_1_AR.md) with that tag in place of the retired branch. Confirm the test process imports the worktree code. Verify site ownership before replaying legacy deliveries and isolate outbound traffic during rollback.

Review [architecture decisions](../../ARCHITECTURE_DECISIONS.md) alongside accounting/custom_reports.py, public_identity/business.py, automation/{events,services,views}.py, bi_analytics/{services,views}.py, backbone/services/connector_client.py and ReportsPage.vue.
