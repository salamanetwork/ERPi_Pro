import ast
from datetime import date
from decimal import Decimal
from pathlib import Path

from django.test import TestCase
from django.utils import timezone

from accounting.models import Account, Entry, Ledger, Line, Period
from accounting.services import posted_entry
from backbone.http import Problem


def _find_entry_or_line_bulk_create_violations():
    violations = []
    root = Path("modules/accounting")
    for py_file in root.rglob("*.py"):
        if "migrations" in py_file.parts or "__pycache__" in py_file.parts:
            continue
        if py_file.name.startswith("test_") or py_file.name == "tests.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "bulk_create":
                val = node.func.value
                if isinstance(val, ast.Attribute) and val.attr == "objects" and isinstance(val.value, ast.Name):
                    if val.value.id in {"Entry", "Line"}:
                        violations.append(f"{py_file}:{node.lineno}:{val.value.id}.objects.bulk_create")
    return violations


class V2355SeedAndControlGuardTests(TestCase):
    def setUp(self):
        self.ledger, _ = Ledger.objects.get_or_create(
            pk=1,
            defaults={
                "currency": "AED",
                "cutoff": date(2026, 1, 1),
                "activated_at": timezone.now(),
                "activated_by": "admin",
            },
        )
        self.period, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 1, 1),
            defaults={"end": date(2026, 1, 31)},
        )
        self.bank, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1110",
            defaults={"name": "Bank", "kind": "asset", "detail": True, "control": False, "active": True},
        )
        self.ctrl_3100, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="3100",
            defaults={"name": "Opening inventory offset", "kind": "equity", "detail": True, "control": True, "active": True},
        )
        self.share_3900, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="3900",
            defaults={"name": "Share Capital", "kind": "equity", "detail": True, "control": False, "active": True},
        )

    def test_seed_demo_cannot_bypass_control_account_guard(self):
        """RL32: Direct Entry.objects.create() + Line.objects.create() on control accounts must be blocked."""
        entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.period,
            date=date(2026, 1, 5),
            description="Bypass attempt",
            kind="manual",
            created_by="seed_demo",
            posted_by="seed_demo",
            posted_at=timezone.now(),
        )
        with self.assertRaises(Problem) as ctx:
            Line.objects.create(entry=entry, account=self.ctrl_3100, amount=Decimal("-1000.00"))
        self.assertEqual(ctx.exception.status, 409)

    def test_line_create_on_control_account_raises_problem(self):
        """Line.objects.create(account=3100, entry=manual_entry) -> 409."""
        entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.period,
            date=date(2026, 1, 6),
            description="Manual entry",
            kind="manual",
            created_by="admin",
            posted_by="admin",
            posted_at=timezone.now(),
        )
        with self.assertRaises(Problem) as ctx:
            Line.objects.create(entry=entry, account=self.ctrl_3100, amount=Decimal("-500.00"))
        self.assertEqual(ctx.exception.status, 409)

    def test_line_create_on_control_account_allowed_for_opening_balance(self):
        """Line.objects.create(account=3100, entry=opening_balance) -> allowed (with source)."""
        entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.period,
            date=date(2026, 1, 1),
            description="Opening balance entry",
            kind="opening_balance",
            opening_balance_source="initial_cutover_2026",
            created_by="admin",
            posted_by="admin",
            posted_at=timezone.now(),
        )
        ln = Line.objects.create(entry=entry, account=self.ctrl_3100, amount=Decimal("-2500.00"))
        self.assertIsNotNone(ln.pk)

    def test_opening_balance_without_source_rejected(self):
        """Entry.objects.create(kind='opening_balance') without source -> 409."""
        with self.assertRaises(Problem) as ctx:
            Entry.objects.create(
                ledger=self.ledger,
                period=self.period,
                date=date(2026, 1, 1),
                description="Missing source opening balance",
                kind="opening_balance",
                opening_balance_source="",
                created_by="admin",
            )
        self.assertEqual(ctx.exception.status, 409)

    def test_posted_entry_with_allow_control_still_works(self):
        """posted_entry(..., allow_control_accounts=True) -> bypasses signal via thread-local context."""
        entry = posted_entry(
            ledger=self.ledger,
            period=self.period,
            day=date(2026, 1, 10),
            user="system",
            description="Authorized system posting",
            kind="system",
            values=[
                (self.bank, Decimal("1000.00"), None, None),
                (self.ctrl_3100, Decimal("-1000.00"), None, None),
            ],
            allow_control_accounts=True,
        )
        self.assertEqual(entry.lines.count(), 2)

    def test_entry_clean_on_create_validates_kind(self):
        """Entry.objects.create() with empty kind is blocked by pre_save signal."""
        with self.assertRaises(Problem) as ctx:
            Entry.objects.create(
                ledger=self.ledger,
                period=self.period,
                date=date(2026, 1, 10),
                description="Empty kind",
                kind="",
                created_by="admin",
            )
        self.assertEqual(ctx.exception.status, 400)

    def test_bulk_create_bypass_is_closed(self):
        """AST guard ensures zero Entry.objects.bulk_create or Line.objects.bulk_create in modules/accounting/."""
        self.assertEqual(_find_entry_or_line_bulk_create_violations(), [])
