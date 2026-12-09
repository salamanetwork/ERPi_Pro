import io
import json
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import Client, TestCase

from accounting import services
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState
from backbone.registry import MANIFESTS
from accounting.models import (
    Account,
    AccountPurposeMapping,
    AssociateDividendDeclaration,
    AssociateInvestment,
    Ledger,
    Line,
    Period,
)

User = get_user_model()


class V2334DividendAsOfAndReceivableLockTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("v2334_admin", "v2334@example.com", "Pass12345!")
        for mod_name in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=mod_name, defaults={"enabled": True})
        self.client = Client()
        device, _ = Authenticator.objects.get_or_create(
            user=self.user,
            defaults={"encrypted_key": "test-mfa-encrypted-key-placeholder"},
        )
        self.client.force_login(self.user)
        session = self.client.session
        session[VERIFIED] = stamp(device)
        session.save()

        self.ledger = Ledger.objects.get(pk=1)
        self.dec_period, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 12, 1),
            end=date(2026, 12, 31),
        )
        self.jan_period, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2027, 1, 1),
            end=date(2027, 1, 31),
        )

        self.inv_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="INV-ASSOC",
            defaults={"name": "Investment in Associates", "kind": "asset", "detail": True, "active": True},
        )
        self.inc_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="ASSOC-PL",
            defaults={"name": "Share of Profit of Associates", "kind": "revenue", "detail": True, "active": True},
        )
        self.bank_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1110",
            defaults={"name": "Main Operating Bank", "kind": "asset", "detail": True, "active": True},
        )

        self.assoc_alpha = AssociateInvestment.objects.create(
            ledger=self.ledger,
            code="ASSOC-ALPHA",
            associate_name="Alpha Logistics LLC",
            ownership_pct=Decimal("30.0000"),
            acquisition_date=date(2026, 1, 1),
            initial_cost_base=Decimal("500000.00"),
            carrying_amount_base=Decimal("500000.00"),
        )
        self.assoc_beta = AssociateInvestment.objects.create(
            ledger=self.ledger,
            code="ASSOC-BETA",
            associate_name="Beta Maritime Co",
            ownership_pct=Decimal("25.0000"),
            acquisition_date=date(2026, 1, 1),
            initial_cost_base=Decimal("600000.00"),
            carrying_amount_base=Decimal("600000.00"),
        )

    def _post_json(self, url: str, payload: dict, idem_key: str):
        return self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=idem_key,
        )

    def test_01_unified_two_associates_dec_declaration_jan_partial_receipt_custom_recv(self):
        # 1. Configure custom local receivable account (1245) for associate dividends
        custom_recv_dec, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1245",
            defaults={"name": "Associate Dividends Receivable - Local", "kind": "asset", "detail": True, "active": True},
        )
        mapping = AccountPurposeMapping.objects.create(
            ledger=self.ledger,
            purpose="associate_dividend_receivable",
            account=custom_recv_dec,
            notes="Custom local dividend receivable account",
        )

        # 2. Declare dividends in December 2026 for both associates (40k Alpha, 60k Beta)
        r_alpha = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc_alpha.id}/declare-dividend",
            {"amount": "40000.00", "declared_date": "2026-12-20"},
            idem_key="v2334-dec-alpha",
        )
        self.assertIn(r_alpha.status_code, (200, 201), r_alpha.content)
        decl_alpha_id = r_alpha.json()["declaration_id"]

        r_beta = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc_beta.id}/declare-dividend",
            {"amount": "60000.00", "declared_date": "2026-12-22"},
            idem_key="v2334-dec-beta",
        )
        self.assertIn(r_beta.status_code, (200, 201), r_beta.content)
        decl_beta_id = r_beta.json()["declaration_id"]

        decl_alpha = AssociateDividendDeclaration.objects.get(pk=decl_alpha_id)
        decl_beta = AssociateDividendDeclaration.objects.get(pk=decl_beta_id)
        self.assertEqual(decl_alpha.receivable_account_id, custom_recv_dec.id)
        self.assertEqual(decl_beta.receivable_account_id, custom_recv_dec.id)

        # Audit as of 2026-12-31 must be clean (100,000 GL == 100,000 Subledger)
        out_dec_before = io.StringIO()
        call_command("audit_associate_dividend_migration", "--as-of", "2026-12-31", stdout=out_dec_before)
        self.assertIn("OK:", out_dec_before.getvalue())

        # 3. Change mapping in January 2027 to a new receivable account (1246), then collect 25,000 from Alpha on 2027-01-05
        custom_recv_jan, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1246",
            defaults={"name": "Associate Dividends Receivable - 2027", "kind": "asset", "detail": True, "active": True},
        )
        mapping.account = custom_recv_jan
        mapping.save(update_fields=["account"])

        r_recv = self._post_json(
            f"/api/accounting/associate-investments/{self.assoc_alpha.id}/receive-dividend",
            {"declaration_id": decl_alpha_id, "amount": "25000.00", "receipt_date": "2027-01-05"},
            idem_key="v2334-jan-recv-alpha",
        )
        self.assertIn(r_recv.status_code, (200, 201), r_recv.content)
        recv_entry_id = r_recv.json()["entry_id"]

        # Settlement MUST credit the declaration's original receivable account (1245), NOT 1246
        self.assertTrue(
            Line.objects.filter(entry_id=recv_entry_id, account=custom_recv_dec, amount=Decimal("-25000.00")).exists()
        )
        self.assertFalse(
            Line.objects.filter(entry_id=recv_entry_id, account=custom_recv_jan).exists()
        )

        # Verify per-associate balances
        decl_alpha.refresh_from_db()
        decl_beta.refresh_from_db()
        self.assertEqual(decl_alpha.open_receivable_base, Decimal("15000.00"))
        self.assertEqual(decl_beta.open_receivable_base, Decimal("60000.00"))

        # 4. Re-running 2026-12-31 audit AFTER January receipt MUST remain clean and create 0 opening declarations
        out_dec_after = io.StringIO()
        call_command("audit_associate_dividend_migration", "--as-of", "2026-12-31", stdout=out_dec_after)
        self.assertIn("OK:", out_dec_after.getvalue())
        self.assertFalse(AssociateDividendDeclaration.objects.filter(is_opening_balance=True).exists())

        # Audit as of 2027-01-31 must also pass cleanly (75,000 GL == 75,000 Subledger)
        out_jan = io.StringIO()
        call_command("audit_associate_dividend_migration", "--as-of", "2027-01-31", stdout=out_jan)
        self.assertIn("OK:", out_jan.getvalue())

    def test_02_multi_associate_requires_explicit_allocations_and_verifies_sum(self):
        recv_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="ASSOC-DIV-RECV",
            defaults={"name": "Dividends Receivable from Associates", "kind": "asset", "detail": True, "active": True},
        )
        services.posted_entry(
            self.ledger,
            self.dec_period,
            date(2026, 12, 15),
            "legacy_user",
            "Legacy pre-migration dividend receivable for two associates",
            "adjustment",
            [(recv_acc, Decimal("60000.00"), None, None), (self.inv_acc, Decimal("-60000.00"), None, None)],
        )

        # Multiple associates without --allocations MUST fail
        with self.assertRaises(CommandError):
            call_command(
                "audit_associate_dividend_migration",
                "--as-of", "2026-12-31",
                "--allow-opening",
                "--reason", "Opening balance reconciliation",
                stderr=io.StringIO(),
            )

        # Mismatched allocation sum MUST fail
        with self.assertRaises(CommandError):
            call_command(
                "audit_associate_dividend_migration",
                "--as-of", "2026-12-31",
                "--allow-opening",
                "--allocations", "ASSOC-ALPHA:10000.00,ASSOC-BETA:45000.00",
                "--reason", "Opening balance reconciliation",
                stderr=io.StringIO(),
            )

        # Exact explicit allocations MUST succeed and reconcile each associate accurately
        out = io.StringIO()
        call_command(
            "audit_associate_dividend_migration",
            "--as-of", "2026-12-31",
            "--allow-opening",
            "--allocations", "ASSOC-ALPHA:10000.00,ASSOC-BETA:50000.00",
            "--reason", "Verified historical associate split",
            stdout=out,
        )
        self.assertIn("RECONCILED", out.getvalue())

        alpha_open = AssociateDividendDeclaration.objects.get(associate=self.assoc_alpha, is_opening_balance=True)
        beta_open = AssociateDividendDeclaration.objects.get(associate=self.assoc_beta, is_opening_balance=True)
        self.assertEqual(alpha_open.declared_amount_base, Decimal("10000.00"))
        self.assertEqual(beta_open.declared_amount_base, Decimal("50000.00"))

        out_clean = io.StringIO()
        call_command("audit_associate_dividend_migration", "--as-of", "2026-12-31", stdout=out_clean)
        self.assertIn("OK:", out_clean.getvalue())

    def test_03_negative_diff_rejected_and_db_constraint_enforced(self):
        # DB CheckConstraint prevents saving normal declaration with null declaration_entry
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                AssociateDividendDeclaration.objects.create(
                    ledger=self.ledger,
                    associate=self.assoc_alpha,
                    period=self.dec_period,
                    declared_date=date(2026, 12, 10),
                    declared_amount_base=Decimal("5000.00"),
                    declaration_entry=None,
                    is_opening_balance=False,
                    audit_reason="",
                )

        # Opening declaration without GL entry succeeds and creates negative diff (GL=0 < Subledger=5000)
        AssociateDividendDeclaration.objects.create(
            ledger=self.ledger,
            associate=self.assoc_alpha,
            period=self.dec_period,
            declared_date=date(2026, 12, 10),
            declared_amount_base=Decimal("5000.00"),
            declaration_entry=None,
            is_opening_balance=True,
            audit_reason="Manual opening test",
        )

        # Negative diff MUST raise CommandError even with --allow-opening
        with self.assertRaises(CommandError):
            call_command(
                "audit_associate_dividend_migration",
                "--as-of", "2026-12-31",
                "--allow-opening",
                "--reason", "Attempt reconcile on negative diff",
                stderr=io.StringIO(),
            )
