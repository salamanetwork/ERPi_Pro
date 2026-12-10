from __future__ import annotations

import ast
from datetime import date
from decimal import Decimal
from pathlib import Path
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from accounting.engine_base import REGISTERED_FINANCIAL_ENGINES
from accounting.models import Account, AccountPurposeMapping, Ledger, Period, SubsequentEvent
from accounting.services import Problem, ledger_lock
from accounting.subsequent_events import resolve_subsequent_event, upsert_subsequent_event

User = get_user_model()
ACCOUNTING_DIR = Path(__file__).resolve().parent


class ConformanceTestBase(TestCase):
    """Static AST & runtime architectural conformance gate for all IFRS/IAS engines."""

    def test_01_all_registered_engines_exist_and_avoid_raw_entry_creation(self):
        self.assertGreaterEqual(len(REGISTERED_FINANCIAL_ENGINES), 19)
        for filename in REGISTERED_FINANCIAL_ENGINES:
            path = ACCOUNTING_DIR / filename
            self.assertTrue(path.exists(), f"Missing registered engine: {filename}")
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=filename)

            raw_entry_creates = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if node.func.attr == "create":
                        val = node.func.value
                        if (
                            isinstance(val, ast.Attribute)
                            and val.attr == "objects"
                            and isinstance(val.value, ast.Name)
                            and val.value.id == "Entry"
                        ):
                            raw_entry_creates.append(node.lineno)

            self.assertEqual(
                raw_entry_creates,
                [],
                f"{filename} bypasses FinancialEngine.post_journal / posted_entry with raw Entry.objects.create at lines {raw_entry_creates}",
            )

    def test_02_all_posting_engines_enforce_pessimistic_locking_and_posting_guards(self):
        posting_engines = [e for e in REGISTERED_FINANCIAL_ENGINES if e != "earnings_per_share.py"]
        for filename in posting_engines:
            source = (ACCOUNTING_DIR / filename).read_text(encoding="utf-8")
            has_lock = ("select_for_update" in source) or ("FinancialEngine.lock_records" in source)
            has_post_pipeline = ("posted_entry(" in source) or ("FinancialEngine.post_journal(" in source)
            self.assertTrue(has_lock, f"{filename} lacks row-level locking (select_for_update / FinancialEngine.lock_records)")
            self.assertTrue(has_post_pipeline, f"{filename} lacks unified GL posting pipeline (posted_entry / FinancialEngine.post_journal)")


class SubsequentEventsConformanceRuntimeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="ias10_conf_user", password="pw")
        self.ledger = ledger_lock()
        self.period = Period.objects.create(
            ledger=self.ledger,
            start=date(2026, 6, 1),
            end=date(2026, 6, 30),
        )
        self.exp_acc = Account.objects.create(
            ledger=self.ledger, code="5100-IAS10", name="Legal Settlement Expense", kind="expense", detail=True, active=True
        )
        self.liab_acc = Account.objects.create(
            ledger=self.ledger, code="2100-IAS10", name="Legal Settlement Liability", kind="liability", detail=True, active=True
        )
        AccountPurposeMapping.objects.update_or_create(
            ledger=self.ledger,
            purpose="subsequent_event_adjusting_expense",
            defaults={"account": self.exp_acc},
        )

    def test_03_ias10_rejects_closed_period_and_inactive_accounts(self):
        ev = upsert_subsequent_event(
            ledger_id=self.ledger.id,
            period=self.period,
            code="IAS10-CONF-1",
            title="Court Ruling",
            event_date=date(2026, 7, 5),
            user=self.user,
            event_type=SubsequentEvent.TYPE_ADJUSTING,
            financial_impact_base=Decimal("12500.00"),
        )
        self.exp_acc.active = False
        self.exp_acc.save(update_fields=["active"])
        with self.assertRaises(Problem) as ctx_acc:
            resolve_subsequent_event(ev.id, self.user)
        self.assertEqual(ctx_acc.exception.status, 409)
        ev.refresh_from_db()
        self.assertEqual(ev.status, SubsequentEvent.STATUS_OPEN)

        self.exp_acc.active = True
        self.exp_acc.save(update_fields=["active"])
        self.period.closed_at = timezone.now()
        self.period.save(update_fields=["closed_at"])
        with self.assertRaises(Problem) as ctx_per:
            resolve_subsequent_event(ev.id, self.user)
        self.assertEqual(ctx_per.exception.status, 409)
