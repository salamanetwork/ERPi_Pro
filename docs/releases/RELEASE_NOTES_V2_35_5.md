# Release Notes — `v2.35.5` (2026-12-12)

## Summary
Hardened control-account posting guards (`RL32`–`RL41`), closed ORM `bulk_create` bypass vectors on `Entry` and `Line`, enforced semantic `AccountPurposeMapping` auto-promotion (`Account.control=True`), provisioned canonical `3900` (`Share Capital`), and migrated `seed_demo` opening capital postings to `posted_entry(..., kind="opening_balance", opening_balance_source="seed_demo_initial_capital")`.

## Key Changes
- **Task A — Control Account & ORM Bulk-Create Guards (`signals.py`, `services.py`, `reverse_phantom_revenue_v2354.py`):**
  - Enforced `pre_save` / `pre_delete` guards blocking direct `Entry.objects.create()` / `Line.objects.create()` on control accounts outside authorized `posted_entry(..., allow_control_accounts=True)` or sourced `opening_balance` flows (`HTTP 409`).
  - Eliminated all `Entry.objects.bulk_create` and `Line.objects.bulk_create` calls in `modules/accounting/` and enforced an AST guard in `test_v2355_seed_guard.py`.
- **Task B — `CONTROL_ACCOUNT_CODES` & `AccountPurposeMapping` Hardening (`models.py`, `services.py`):**
  - Retained `GRNI` (`2100`) in `CONTROL_ACCOUNT_CODES` while excluding non-control prepaid accounts (`1400`).
  - Added model validation and automatic `Account.control = True` promotion upon `AccountPurposeMapping` linkage (`sync_control_account_mappings`).
- **Task C — Share Capital `3900` Provisioning & `seed_demo` Remediation (`0050_v2355_share_capital.py`, `seed_demo.py`):**
  - Provisioned `3900` (`Share Capital`) across all ledgers via migration `accounting.0050_v2355_share_capital`.
  - Updated `seed_demo.py` to synchronize `AccountPurposeMapping` after creating `extra_accounts` and route initial capital injections (`1,250,000.00` + `450,000.00` AED) through `posted_entry` into `3900`.
- **Task D — Verification & Release Governance:**
  - Verified live `Ledger ID: 1` subledger-to-GL reconciliation (`CLEAN 8/8`, `variance_base: 0.00`), `0` orphan entries (`--strict`), and `No changes detected` on `makemigrations --check --dry-run`.
