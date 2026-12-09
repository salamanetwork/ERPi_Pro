import inspect
import io
import json
import re
from datetime import date
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.test import TestCase

from accounting import equity_associates, services, views
from accounting.equity_associates import upsert_associate_investment
from accounting.models import (
    Account,
    AccountPurposeMapping,
    AssociateDividendDeclaration,
    AssociateDividendReceipt,
    Entry,
    Ledger,
    Line,
    Period,
)
from backbone.http import Problem
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState
from backbone.registry import MANIFESTS

User = get_user_model()


class V2333PeriodAccountAndMigrationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("auditor_v2333", "v2333@example.com", "StrongPass!2333")
        for mod_name in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=mod_name, defaults={"enabled": True})

        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0004_sales_rules").seed_sales(apps, editor)

        self.ledger = Ledger.objects.get(pk=1)
        self.ledger.currency = "AED"
        self.ledger.save(update_fields=["currency"])

        self.dec_period, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 12, 1),
            defaults={"end": date(2026, 12, 31), "closed_at": None},
        )
        self.jan_period, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2027, 1, 1),
            defaults={"end": date(2027, 1, 31), "closed_at": None},
        )

        self.cash_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1110",
            defaults={"name": "Bank Operating", "kind": "asset", "detail": True, "active": True},
        )
        self.inv_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="INV-ASSOC",
            defaults={"name": "Investment in Associates", "kind": "asset", "detail": True, "active": True},
        )
        self.assoc_inc_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="ASSOC-PROFIT-SHARE",
            defaults={"name": "Share of Associate Profit", "kind": "revenue", "detail": True, "active": True},
        )

        self.assoc = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-V2333",
            associate_name="Emirates Industrial Associate LLC",
            ownership_pct="30.0000",
            acquisition_date=date(2026, 1, 15),
            initial_cost_base="300000.00",
            user=self.user,
        )

    def _login_verified(self):
        device, _ = Authenticator.objects.get_or_create(
            user=self.user,
            defaults={"encrypted_key": "test-mfa-encrypted-key-placeholder"},
        )
        self.client.force_login(self.user)
        session = self.client.session
        session[VERIFIED] = stamp(device)
        session.save()

    def _post_json(self, url, payload, idem_key):
        return self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=idem_key,
        )

    # 1. Period Mismatch, Closed Period, and Receipt-Before-Declaration Guards (HTTP Level)
    def test_01_rejects_closed_period_outside_period_and_receipt_before_declaration(self):
        self._login_verified()

        # Declare 50,000 in open December 2026 period (without passing period_id -> auto-derived!)
        r_decl = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc.id}/declare-dividend",
            {"amount": "50000.00", "declared_date": "2026-12-15"},
            idem_key="v2333-decl-50k",
        )
        self.assertIn(r_decl.status_code, (200, 201), r_decl.content)
        decl_id = r_decl.json()["declaration_id"]
        self.assertEqual(r_decl.json()["period_id"], self.dec_period.id)

        entries_before = Entry.objects.count()
        receipts_before = AssociateDividendReceipt.objects.count()

        # Case A: Receipt date BEFORE declaration date (2026-12-10 < 2026-12-15) -> 409
        r_early = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc.id}/receive-dividend",
            {
                "declaration_id": decl_id,
                "amount": "10000.00",
                "receipt_date": "2026-12-10",
                "period_id": self.dec_period.id,
            },
            idem_key="v2333-recv-early",
        )
        self.assertEqual(r_early.status_code, 409)
        self.assertEqual(r_early.json()["error"], "assoc_receipt_before_declaration")

        # Case B: Entry date in January 2027 paired with December 2026 period_id -> 409
        r_mismatch = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc.id}/receive-dividend",
            {
                "declaration_id": decl_id,
                "amount": "10000.00",
                "receipt_date": "2027-01-02",
                "period_id": self.dec_period.id,
            },
            idem_key="v2333-recv-mismatch",
        )
        self.assertEqual(r_mismatch.status_code, 409)
        self.assertEqual(r_mismatch.json()["error"], "finance_entry_outside_period")

        # Case C: Close December 2026, then attempt receipt in December 2026 -> 409
        from django.utils import timezone
        self.dec_period.closed_at = timezone.now()
        self.dec_period.save(update_fields=["closed_at"])

        r_closed = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc.id}/receive-dividend",
            {
                "declaration_id": decl_id,
                "amount": "10000.00",
                "receipt_date": "2026-12-20",
            },
            idem_key="v2333-recv-closed",
        )
        self.assertEqual(r_closed.status_code, 409)
        self.assertEqual(r_closed.json()["error"], "finance_period_closed")

        # Verify zero side effects across all 3 rejected attempts
        decl = AssociateDividendDeclaration.objects.get(pk=decl_id)
        self.assertEqual(decl.open_receivable_base, Decimal("50000.00"))
        self.assertEqual(Entry.objects.count(), entries_before)
        self.assertEqual(AssociateDividendReceipt.objects.count(), receipts_before)

        # Case D: Valid receipt in open January 2027 period succeeds cleanly
        r_ok = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc.id}/receive-dividend",
            {
                "declaration_id": decl_id,
                "amount": "20000.00",
                "receipt_date": "2027-01-05",
            },
            idem_key="v2333-recv-jan-ok",
        )
        self.assertIn(r_ok.status_code, (200, 201), r_ok.content)
        self.assertEqual(Decimal(r_ok.json()["remaining"]), Decimal("30000.00"))

    # 2. Account Kind Enforcement & Explicit AccountPurposeMapping
    def test_02_rejects_code_match_with_wrong_kind_and_disabled_bank_account(self):
        self._login_verified()

        # Code 5000 exists with kind="expense", must NOT match when kinds=("asset",) is requested
        Account.objects.get_or_create(
            ledger=self.ledger,
            code="5999",
            defaults={"name": "Software Expense", "kind": "expense", "detail": True, "active": True},
        )
        with self.assertRaises(Problem) as ctx_kind:
            services.resolve_active_account(
                self.ledger,
                purpose="associate_dividend_cash",
                code="5999",
                kinds=("asset",),
            )
        self.assertEqual(ctx_kind.exception.code, "finance_account_kind_mismatch")

        # Declare dividend, then disable bank account 1110 while other asset accounts (INV-ASSOC) stay active
        r_decl = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc.id}/declare-dividend",
            {"amount": "30000.00", "declared_date": "2026-12-15"},
            idem_key="v2333-decl-bank-test",
        )
        decl_id = r_decl.json()["declaration_id"]

        Account.objects.filter(
            ledger=self.ledger,
            code__in=("1110", "1100", "1010", "1000", "1020"),
        ).update(active=False)

        r_fail = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc.id}/receive-dividend",
            {"declaration_id": decl_id, "amount": "10000.00", "receipt_date": "2026-12-20"},
            idem_key="v2333-recv-no-bank",
        )
        self.assertEqual(r_fail.status_code, 409)
        self.assertEqual(r_fail.json()["error"], "finance_missing_required_account")
        self.assertIn("associate_dividend_cash", r_fail.json().get("field_errors", {}))

        # Configure explicit AccountPurposeMapping to a dedicated bank account 1120 -> receipt succeeds
        bank_usd, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1120",
            defaults={"name": "Bank Corporate Call Account", "kind": "asset", "detail": True, "active": True},
        )
        AccountPurposeMapping.objects.create(
            ledger=self.ledger,
            purpose="associate_dividend_cash",
            account=bank_usd,
            notes="Primary treasury bank for associate dividends",
        )
        r_mapped = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc.id}/receive-dividend",
            {"declaration_id": decl_id, "amount": "10000.00", "receipt_date": "2026-12-20"},
            idem_key="v2333-recv-mapped-bank",
        )
        self.assertIn(r_mapped.status_code, (200, 201), r_mapped.content)
        self.assertTrue(
            Line.objects.filter(entry_id=r_mapped.json()["entry_id"], account=bank_usd, amount=Decimal("10000.00")).exists()
        )

    # 3. Migration Audit Command: detects unmigrated GL balance and reconciles with --allow-opening
    def test_03_audit_associate_dividend_migration_detects_and_reconciles_opening_balance(self):
        recv_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="ASSOC-DIV-RECV",
            defaults={"name": "Dividends Receivable from Associates", "kind": "asset", "detail": True, "active": True},
        )
        # Simulate pre-v2.33.2 GL entry without AssociateDividendDeclaration row
        legacy_entry = services.posted_entry(
            self.ledger,
            self.dec_period,
            date(2026, 12, 10),
            "legacy_user",
            "Legacy pre-v2.33.2 dividend declaration",
            "adjustment",
            [(recv_acc, Decimal("12500.00"), None, None), (self.inv_acc, Decimal("-12500.00"), None, None)],
        )
        self.assertIsNotNone(legacy_entry.id)

        with self.assertRaises(CommandError):
            call_command("audit_associate_dividend_migration", "--as-of", "2026-12-31", stderr=io.StringIO())

        # --allow-opening without --reason must fail
        with self.assertRaises(CommandError):
            call_command(
                "audit_associate_dividend_migration",
                "--as-of", "2026-12-31",
                "--allow-opening",
                stderr=io.StringIO(),
            )

        # --allow-opening with explicit --reason reconciles cleanly
        out = io.StringIO()
        call_command(
            "audit_associate_dividend_migration",
            "--as-of", "2026-12-31",
            "--allow-opening",
            "--reason", "Pre-v2.33.2 opening dividend receivable reconciliation",
            stdout=out,
            stderr=io.StringIO(),
        )
        self.assertIn("RECONCILED", out.getvalue())

        # Subsequent audit check passes with 0 mismatches
        out_clean = io.StringIO()
        call_command("audit_associate_dividend_migration", "--as-of", "2026-12-31", stdout=out_clean)
        self.assertIn("OK:", out_clean.getvalue())

    # 4. Static Conformance Gates (L4-L5 Architectural Guards)
    def test_04_static_conformance_period_and_account_kind_guards(self):
        import ast

        # Central posted_entry must invoke validate_entry_period
        posted_src = inspect.getsource(services.posted_entry)
        self.assertIn("validate_entry_period", posted_src)

        # Dividend HTTP endpoints must invoke validate_entry_period & derive_period_for_date
        for view_fn in (views.associate_declare_dividend, views.associate_receive_dividend):
            v_src = inspect.getsource(view_fn)
            self.assertIn("validate_entry_period", v_src)
            self.assertIn("derive_period_for_date", v_src)

        # Every resolve_active_account(...) call in accounting services must declare kinds=
        for mod in (services, equity_associates):
            tree = ast.parse(inspect.getsource(mod))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn_name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                    if fn_name == "resolve_active_account":
                        kw_names = {kw.arg for kw in node.keywords}
                        self.assertIn(
                            "kinds",
                            kw_names,
                            f"resolve_active_account call at line {node.lineno} missing explicit kinds= in {mod.__name__}",
                        )
