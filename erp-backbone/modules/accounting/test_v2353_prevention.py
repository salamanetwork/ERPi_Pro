from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from accounting.models import Account, Entry, Ledger, Period
from accounting.services import Problem, posted_entry

User = get_user_model()


class PreventionGuardV2353Tests(TestCase):
    """v2.35.3 Expanded Control Account & Opening Balance Source Prevention Tests."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_superuser(
            username="v2353_guard_admin",
            email="v2353@example.com",
            password="StrongPassword!123",
        )
        cls.ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        cls.period, _ = Period.objects.get_or_create(
            ledger=cls.ledger,
            start=date(2026, 3, 1),
            end=date(2026, 3, 31),
        )
        cls.acc_ar, _ = Account.objects.update_or_create(
            ledger=cls.ledger,
            code="1300",
            defaults={"name": "AR Control", "kind": "asset", "detail": True, "control": True, "active": True},
        )
        cls.acc_inv, _ = Account.objects.update_or_create(
            ledger=cls.ledger,
            code="1200",
            defaults={"name": "Inventory Control", "kind": "asset", "detail": True, "control": True, "active": True},
        )
        cls.acc_grni, _ = Account.objects.update_or_create(
            ledger=cls.ledger,
            code="2100",
            defaults={"name": "GRNI Control", "kind": "liability", "detail": True, "control": False, "active": True},
        )
        cls.acc_eq, _ = Account.objects.update_or_create(
            ledger=cls.ledger,
            code="3990",
            defaults={"name": "Legacy GL Reconciliation Clearing", "kind": "equity", "detail": True, "control": False, "active": True},
        )
        cls.acc_exp, _ = Account.objects.update_or_create(
            ledger=cls.ledger,
            code="5199",
            defaults={"name": "General Operating Expense", "kind": "expense", "detail": True, "control": False, "active": True},
        )

    def test_manual_on_ar_control_blocked(self):
        before = Entry.objects.count()
        with self.assertRaises(Problem) as ctx:
            posted_entry(
                self.ledger,
                self.period,
                date(2026, 3, 5),
                self.user.username,
                "Blocked manual AR posting",
                "manual",
                [
                    (self.acc_ar, Decimal("1000.00"), None, None),
                    (self.acc_eq, Decimal("-1000.00"), None, None),
                ],
            )
        self.assertEqual(ctx.exception.code, "finance_control_account_manual_posting_forbidden")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(Entry.objects.count(), before)

    def test_manual_on_inventory_control_blocked(self):
        before = Entry.objects.count()
        with self.assertRaises(Problem) as ctx:
            posted_entry(
                self.ledger,
                self.period,
                date(2026, 3, 6),
                self.user.username,
                "Blocked manual Inventory posting",
                "manual",
                [
                    (self.acc_inv, Decimal("2500.00"), None, None),
                    (self.acc_eq, Decimal("-2500.00"), None, None),
                ],
            )
        self.assertEqual(ctx.exception.code, "finance_control_account_manual_posting_forbidden")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(Entry.objects.count(), before)

        # Also verify newly added v2.35.3 code (2100) is blocked when kind=manual
        with self.assertRaises(Problem) as ctx_grni:
            posted_entry(
                self.ledger,
                self.period,
                date(2026, 3, 6),
                self.user.username,
                "Blocked manual GRNI posting",
                "manual",
                [
                    (self.acc_grni, Decimal("-500.00"), None, None),
                    (self.acc_exp, Decimal("500.00"), None, None),
                ],
            )
        self.assertEqual(ctx_grni.exception.code, "finance_control_account_manual_posting_forbidden")

    def test_opening_balance_requires_source(self):
        before = Entry.objects.count()
        with self.assertRaises(Problem) as ctx:
            posted_entry(
                self.ledger,
                self.period,
                date(2026, 3, 1),
                self.user.username,
                "Opening balance without source",
                "opening_balance",
                [
                    (self.acc_ar, Decimal("4000.00"), None, None),
                    (self.acc_eq, Decimal("-4000.00"), None, None),
                ],
            )
        self.assertEqual(ctx.exception.code, "finance_opening_balance_source_required")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(Entry.objects.count(), before)

    def test_opening_balance_with_source_allowed(self):
        entry = posted_entry(
            self.ledger,
            self.period,
            date(2026, 3, 1),
            self.user.username,
            "Audited Cutover AR Opening Balance",
            "opening_balance",
            [
                (self.acc_ar, Decimal("4000.00"), None, None),
                (self.acc_eq, Decimal("-4000.00"), None, None),
            ],
            opening_balance_source="Signed Cutover Trial Balance TB-2026-03-01",
        )
        self.assertIsNotNone(entry.pk)
        self.assertEqual(entry.kind, "opening_balance")
        self.assertEqual(entry.opening_balance_source, "Signed Cutover Trial Balance TB-2026-03-01")
        self.assertEqual(entry.lines.count(), 2)

    def test_manual_on_expense_account_allowed(self):
        entry = posted_entry(
            self.ledger,
            self.period,
            date(2026, 3, 10),
            self.user.username,
            "Valid manual operating expense adjustment",
            "manual",
            [
                (self.acc_exp, Decimal("350.00"), None, None),
                (self.acc_eq, Decimal("-350.00"), None, None),
            ],
        )
        self.assertIsNotNone(entry.pk)
        self.assertEqual(entry.lines.count(), 2)
