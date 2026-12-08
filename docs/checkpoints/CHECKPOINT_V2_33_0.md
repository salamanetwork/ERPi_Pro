# Checkpoint `v2.33.0` — 2026-12-08

- **Scope:** Priority 21 — Complete Remaining IFRS/IAS Standards Suite (`v2.33.0`)
- **Commit & Tag:** `312a6b5` / `v2.33.0` on `master`
- **Standards Covered (8 Standards):**
  1. `IAS 28` — Investments in Associates & Joint Ventures (`modules/accounting/equity_associates.py`)
  2. `IFRS 3` — Business Combinations & Goodwill (`modules/accounting/business_combinations.py`)
  3. `IFRS 8` — Operating Segments (`modules/accounting/segment_reporting.py`)
  4. `IAS 19` — Employee Benefits & Actuarial Plans (`modules/accounting/employee_benefits.py`)
  5. `IAS 24` — Related Party Disclosures (`modules/accounting/related_parties.py`)
  6. `IAS 10` — Events After the Reporting Period (`modules/accounting/subsequent_events.py`)
  7. `IAS 41` — Agriculture & Biological Assets (`modules/accounting/agriculture.py`)
  8. `IFRS 18` — Presentation & Disclosure in Financial Statements / MPMs (`modules/accounting/ifrs18_presentation.py`)
- **Database Migration:** `accounting.0043` (12 new models, 11 uniqueness constraints; `makemigrations --check --dry-run` → `No changes detected`)
- **Governance Gates:** **31 automated period-close readiness checks** active in `modules/accounting/prepayment_audit.py` (Gates #27–#31 added)
- **Frontend & i18n:** `AccountingPage.vue` updated with 8 standard tabs & workflows; `2,548` synchronized keys across `14` locales (`npm run check:i18n`, `vue-tsc --noEmit`, `vite build` passing)
- **Verification:** `99 / 99` accounting unit tests passing (`Ran 99 tests in 239.408s ... OK`).
