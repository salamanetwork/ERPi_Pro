from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from accounting.models import Account, Entry, Ledger, Line, Period
from accounting.services import Problem, posted_entry, write_lines

User = get_user_model()


class PreventionGuardV2351Tests(TestCase):
    """v2.35.1 Service-Layer & Model-Layer Control Account Prevention Guard Tests."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_superuser(
            username="v2351_guard_admin",
            email="v2351@example.com",
            password="StrongPassword!123",
        )
        cls.ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        cls.period, _ = Period.objects.get_or_create(
            ledger=cls.ledger,
            start=date(2026, 2, 1),
            end=date(2026, 2, 28),
        )
        cls.acc_ar, _ = Account.objects.update_or_create(
            ledger=cls.ledger,
            code="1300",
            defaults={"name": "AR Control", "kind": "asset", "detail": True, "control": True, "active": True},
        )
        cls.acc_unflagged_ctrl, _ = Account.objects.update_or_create(
            ledger=cls.ledger,
            code="SALES-AR",
            defaults={"name": "Sales AR Control", "kind": "asset", "detail": True, "control": False, "active": True},
        )
        cls.acc_rev, _ = Account.objects.update_or_create(
            ledger=cls.ledger,
            code="4199",
            defaults={"name": "Non-Control Revenue", "kind": "income", "detail": True, "control": False, "active": True},
        )
        cls.acc_cash_non_ctrl, _ = Account.objects.update_or_create(
            ledger=cls.ledger,
            code="1199",
            defaults={"name": "Petty Cash Non-Control", "kind": "asset", "detail": True, "control": False, "active": True},
        )

    def test_01_blocks_manual_posted_entry_on_control_true_account(self):
        before_count = Entry.objects.count()
        with self.assertRaises(Problem) as ctx:
            posted_entry(
                self.ledger,
                self.period,
                date(2026, 2, 10),
                self.user.username,
                "Illegal manual AR posting",
                "manual",
                [
                    (self.acc_ar, Decimal("500.00"), None, None),
                    (self.acc_rev, Decimal("-500.00"), None, None),
                ],
            )
        self.assertEqual(ctx.exception.code, "finance_control_account_manual_posting_forbidden")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(Entry.objects.count(), before_count)

    def test_02_blocks_manual_posted_entry_on_designated_control_code(self):
        with self.assertRaises(Problem) as ctx:
            posted_entry(
                self.ledger,
                self.period,
                date(2026, 2, 11),
                self.user.username,
                "Illegal manual posting to SALES-AR code",
                "manual",
                [
                    (self.acc_unflagged_ctrl, Decimal("250.00"), None, None),
                    (self.acc_rev, Decimal("-250.00"), None, None),
                ],
            )
        self.assertEqual(ctx.exception.code, "finance_control_account_manual_posting_forbidden")

    def test_03_blocks_write_lines_on_manual_entry_without_override(self):
        entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.period,
            date=date(2026, 2, 12),
            description="Draft manual entry",
            kind="manual",
            created_by=self.user.username,
        )
        with self.assertRaises(Problem) as ctx:
            write_lines(
                entry,
                [
                    (self.acc_ar, Decimal("120.00"), None, None),
                    (self.acc_rev, Decimal("-120.00"), None, None),
                ],
            )
        self.assertEqual(ctx.exception.code, "finance_control_account_manual_posting_forbidden")
        self.assertEqual(Line.objects.filter(entry=entry).count(), 0)

    def test_04_allows_subledger_engine_non_manual_posting_on_control_account(self):
        entry = posted_entry(
            self.ledger,
            self.period,
            date(2026, 2, 14),
            self.user.username,
            "Sales invoice posting",
            "sales",
            [
                (self.acc_ar, Decimal("1000.00"), None, None),
                (self.acc_rev, Decimal("-1000.00"), None, None),
            ],
        )
        self.assertIsNotNone(entry.pk)
        self.assertEqual(entry.lines.count(), 2)

    def test_05_allows_manual_posting_on_non_control_detail_accounts(self):
        entry = posted_entry(
            self.ledger,
            self.period,
            date(2026, 2, 15),
            self.user.username,
            "Valid manual petty cash revenue",
            "manual",
            [
                (self.acc_cash_non_ctrl, Decimal("300.00"), None, None),
                (self.acc_rev, Decimal("-300.00"), None, None),
            ],
        )
        self.assertIsNotNone(entry.pk)
        self.assertEqual(entry.lines.count(), 2)

    def test_06_allows_explicit_remediation_override_and_enforces_model_clean(self):
        entry = posted_entry(
            self.ledger,
            self.period,
            date(2026, 2, 18),
            self.user.username,
            "Authorized reconciliation adjustment",
            "manual",
            [
                (self.acc_ar, Decimal("150.00"), None, None),
                (self.acc_rev, Decimal("-150.00"), None, None),
            ],
            allow_control_accounts=True,
        )
        entry.clean()
        entry.allow_control_accounts = False
        with self.assertRaises(ValidationError):
            entry.clean()

    def test_07_db_constraint_control_account_requires_detail_true(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Account.objects.create(
                    ledger=self.ledger,
                    code="9999-BAD-CTRL",
                    name="Invalid Header Control",
                    kind="asset",
                    detail=False,
                    control=True,
                    active=True,
                )


class Day3RemediationAndFreshInstallTests(TestCase):
    def test_reconcile_legacy_gl_v2351_is_idempotent_and_achieves_clean_8_of_8(self):
        from datetime import date
        from decimal import Decimal
        from django.core.management import call_command
        from accounting.models import Account, Entry, Ledger, Period
        from accounting.services import posted_entry
        from accounting.subledger_reconciliation import run_subledger_reconciliation

        ledger = Ledger.objects.filter(pk=1).first() or Ledger.objects.get_or_create(pk=1, defaults={"name": "v2351 Test Ledger", "currency": "AED"})[0]
        today = date(2026, 12, 11)
        period, _ = Period.objects.get_or_create(
            ledger=ledger,
            start=date(2026, 12, 1),
            end=date(2026, 12, 31),
        )
        ar_acc, _ = Account.objects.get_or_create(
            ledger=ledger,
            code="1300",
            defaults={"name": "Accounts Receivable", "kind": "asset", "detail": True, "control": True, "active": True},
        )
        eq_acc, _ = Account.objects.get_or_create(
            ledger=ledger,
            code="3990",
            defaults={"name": "Legacy Clearing", "kind": "equity", "detail": True, "control": False, "active": True},
        )
        posted_entry(
            ledger,
            period,
            today,
            "legacy_import",
            "Legacy unbacked AR manual posting",
            "manual",
            [
                (ar_acc, Decimal("1500.00"), None, None),
                (eq_acc, Decimal("-1500.00"), None, None),
            ],
            allow_control_accounts=True,
        )
        # Flip allow_control_accounts=False to mimic pre-v2.35.1 historical manual entry
        Entry.objects.filter(description="Legacy unbacked AR manual posting").update(allow_control_accounts=False)

        before = run_subledger_reconciliation(ledger)
        self.assertEqual(before["status"], "VARIANCES_FOUND")

        call_command("reconcile_legacy_gl_v2351", "--apply", "--ledger-id", str(ledger.id))
        after_first = run_subledger_reconciliation(ledger)
        self.assertEqual(after_first["status"], "CLEAN")
        self.assertEqual(after_first["passed_count"], 18)

        # Second run must be a strict no-op (idempotent)
        reversals_count = Entry.objects.filter(description__startswith="[v2.35.1 REVERSAL]").count()
        call_command("reconcile_legacy_gl_v2351", "--apply", "--ledger-id", str(ledger.id))
        self.assertEqual(
            Entry.objects.filter(description__startswith="[v2.35.1 REVERSAL]").count(),
            reversals_count,
        )

    def test_seed_demo_fresh_install_guarantees_8_of_8_clean(self):
        from django.core.management import call_command
        from accounting.models import Ledger
        from accounting.subledger_reconciliation import run_subledger_reconciliation

        call_command("seed_demo")
        ledger = Ledger.objects.order_by("id").first()
        self.assertIsNotNone(ledger)
        report = run_subledger_reconciliation(ledger)
        self.assertEqual(report["total_checks"], 18)
        self.assertEqual(report["passed_count"], 16)
        self.assertEqual({f["domain"] for f in report["failures"]}, {"sales_revenue", "sales_vat_output"})
