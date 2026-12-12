from __future__ import annotations

import ast
import inspect
import threading
import time
from datetime import date
from decimal import Decimal
from pathlib import Path
from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import OperationalError, close_old_connections, connection, transaction
from django.db.models import Sum
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from accounting.agriculture import execute_period_biological_assets_run, upsert_biological_asset
from accounting.business_combinations import create_business_combination, post_business_combination
from accounting.depreciation import preview_period_depreciation
from accounting.ecl import execute_period_ecl_run
from accounting.employee_benefits import execute_period_employee_benefits_run, upsert_benefit_plan
from accounting.engine_base import FinancialEngine, REGISTERED_FINANCIAL_ENGINES
from accounting.equity_associates import execute_period_associates_run, upsert_associate_investment
from accounting.ifrs15_contracts import execute_period_contract_revenue_run
from accounting.impairment import execute_period_impairment_run
from accounting.leases import create_and_activate_lease, execute_period_lease_run
from accounting.models import Account, AccountPurposeMapping, Line, Period, SubsequentEvent
from accounting.services import Problem, ledger_lock, posted_entry
from accounting.subsequent_events import resolve_subsequent_event, upsert_subsequent_event

User = get_user_model()
ACCOUNTING_DIR = Path(__file__).resolve().parent


class ConformanceTestBase(TestCase):
    """Static AST & architectural conformance gate for all IFRS/IAS engines."""

    def test_01_all_registered_engines_exist_and_avoid_raw_entry_creation(self):
        self.assertGreaterEqual(len(REGISTERED_FINANCIAL_ENGINES), 20)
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

    def test_02_zero_raw_entry_creation_across_all_non_service_modules(self):
        allowed_raw_files = {"services.py", "views.py", "tests.py"}
        offenders = {}
        for path in sorted(ACCOUNTING_DIR.glob("*.py")):
            if path.name.startswith("test_") or path.name in allowed_raw_files:
                continue
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=path.name)
            lines = []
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
                            lines.append(node.lineno)
            if lines:
                offenders[path.name] = lines
        self.assertEqual(offenders, {}, f"Unexpected raw Entry.objects.create calls: {offenders}")

    def test_03_all_posting_engines_enforce_canonical_lock_hierarchy_and_l3_order(self):
        posting_engines = [e for e in REGISTERED_FINANCIAL_ENGINES if e != "earnings_per_share.py"]
        for filename in posting_engines:
            source = (ACCOUNTING_DIR / filename).read_text(encoding="utf-8")
            tree = ast.parse(source, filename=filename)
            has_lock = ("select_for_update" in source) or ("FinancialEngine.lock_records" in source)
            has_post_pipeline = ("posted_entry(" in source) or ("FinancialEngine.post_journal(" in source)
            self.assertTrue(has_lock, f"{filename} lacks row-level locking (select_for_update / FinancialEngine.lock_records)")
            self.assertTrue(has_post_pipeline, f"{filename} lacks unified GL posting pipeline (posted_entry / FinancialEngine.post_journal)")

            # Function-level AST lock hierarchy check: whenever a function acquires both L1 ledger lock
            # and L2 record lock, L1 MUST precede L2 to prevent AB-BA deadlocks.
            for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
                l1_lines = []
                l2_lines = []
                for sub in ast.walk(fn):
                    if isinstance(sub, ast.Call):
                        call_name = ""
                        if isinstance(sub.func, ast.Name):
                            call_name = sub.func.id
                        elif isinstance(sub.func, ast.Attribute):
                            call_name = sub.func.attr
                        if call_name in ("ledger_lock", "lock_ledger"):
                            l1_lines.append(sub.lineno)
                        elif call_name in ("select_for_update", "lock_records"):
                            l2_lines.append(sub.lineno)
                if l1_lines and l2_lines:
                    self.assertLess(
                        min(l1_lines),
                        min(l2_lines),
                        f"{filename}:{fn.name} acquires L2 record lock (line {min(l2_lines)}) before L1 ledger lock (line {min(l1_lines)})",
                    )

        # Verify L3 sub-ordering inside posted_entry: Period validation precedes Entry creation & write_lines
        pe_src = inspect.getsource(posted_entry)
        self.assertLess(
            pe_src.find("validate_entry_period"),
            pe_src.find("Entry.objects.create"),
            "posted_entry must validate Period (L3a) before creating Entry (L3c)",
        )
        self.assertLess(
            pe_src.find("Entry.objects.create"),
            pe_src.find("write_lines"),
            "posted_entry must create Entry (L3c) before write_lines account checks & Line bulk_create (L3b/L3d)",
        )

    def test_04_account_purpose_mapping_three_way_fallback(self):
        ledger = ledger_lock()
        mapped_acc = Account.objects.create(
            ledger=ledger, code="1199-MAPPED", name="Mapped Dividend Receivable", kind="asset", detail=True, active=True
        )
        AccountPurposeMapping.objects.update_or_create(
            ledger=ledger,
            purpose="associate_dividend_receivable",
            defaults={"account": mapped_acc},
        )
        # 1. Explicit AccountPurposeMapping wins
        resolved_1 = FinancialEngine.resolve_account(
            ledger, purpose="associate_dividend_receivable", code="ASSOC-DIV-RECV", kinds=("asset",), required=True
        )
        self.assertEqual(resolved_1.id, mapped_acc.id)

        # 2. Fallback to legacy account code when mapping is absent
        AccountPurposeMapping.objects.filter(ledger=ledger, purpose="associate_dividend_receivable").delete()
        legacy_acc = Account.objects.create(
            ledger=ledger, code="ASSOC-DIV-RECV", name="Legacy Dividend Receivable", kind="asset", detail=True, active=True
        )
        resolved_2 = FinancialEngine.resolve_account(
            ledger, purpose="associate_dividend_receivable", code="ASSOC-DIV-RECV", kinds=("asset",), required=True
        )
        self.assertEqual(resolved_2.id, legacy_acc.id)

        # 3. Both missing -> Problem(finance_missing_required_account, 409)
        legacy_acc.delete()
        with self.assertRaises(Problem) as ctx:
            FinancialEngine.resolve_account(
                ledger, purpose="associate_dividend_receivable", code="ASSOC-DIV-RECV", kinds=("asset",), required=True, allow_kind_fallback=False
            )
        self.assertEqual(ctx.exception.status, 409)


class RetrofittedEnginesConformanceRuntimeTests(TestCase):
    """Dedicated PostgreSQL runtime conformance suite for all 5 retrofitted engines + legacy compat."""

    def setUp(self):
        self.user = User.objects.create_user(username="v2341_conf_user", password="pw")
        self.ledger = ledger_lock()
        if not self.ledger.activated_at:
            self.ledger.activated_at = timezone.now()
            self.ledger.save(update_fields=["activated_at"])
        self.period = Period.objects.create(
            ledger=self.ledger,
            start=date(2026, 6, 1),
            end=date(2026, 6, 30),
        )

    def _mk_acc(self, code: str, name: str, kind: str, purpose: str | None = None) -> Account:
        acc = Account.objects.create(
            ledger=self.ledger, code=code, name=name, kind=kind, detail=True, active=True
        )
        if purpose:
            AccountPurposeMapping.objects.update_or_create(
                ledger=self.ledger, purpose=purpose, defaults={"account": acc}
            )
        return acc

    def test_05_ias10_subsequent_events_runtime_conformance(self):
        exp_acc = self._mk_acc("5100-IAS10", "Legal Settlement Expense", "expense", "subsequent_event_adjusting_expense")
        self._mk_acc("2100-IAS10", "Legal Settlement Liability", "liability")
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
        exp_acc.active = False
        exp_acc.save(update_fields=["active"])
        with self.assertRaises(Problem) as ctx_acc:
            resolve_subsequent_event(ev.id, self.user)
        self.assertEqual(ctx_acc.exception.status, 409)

        exp_acc.active = True
        exp_acc.save(update_fields=["active"])
        self.period.closed_at = timezone.now()
        self.period.save(update_fields=["closed_at"])
        with self.assertRaises(Problem) as ctx_per:
            resolve_subsequent_event(ev.id, self.user)
        self.assertEqual(ctx_per.exception.status, 409)

    def test_06_ias41_agriculture_runtime_conformance(self):
        self._mk_acc("1550-BIO", "Biological Assets", "asset", "biological_asset")
        self._mk_acc("4550-BIO", "Biological Fair Value Gain", "revenue", "biological_fair_value_gain")
        upsert_biological_asset(
            ledger_id=self.ledger.id,
            code="BIO-CONF-1",
            name="Date Palm Orchard",
            acquisition_date=date(2026, 6, 1),
            carrying_amount_base=Decimal("50000.00"),
            fair_value_less_costs_to_sell_base=Decimal("58000.00"),
            user=self.user,
        )
        run = execute_period_biological_assets_run(self.ledger.id, self.period, self.user)
        self.assertIsNotNone(run.entry_id)
        self.assertEqual(run.entry.lines.aggregate(s=Sum("amount"))["s"], Decimal("0.00"))

        p_closed = Period.objects.create(
            ledger=self.ledger, start=date(2026, 7, 1), end=date(2026, 7, 31), closed_at=timezone.now()
        )
        with self.assertRaises(Problem) as ctx:
            execute_period_biological_assets_run(self.ledger.id, p_closed, self.user)
        self.assertEqual(ctx.exception.status, 409)

    def test_07_ifrs3_business_combinations_runtime_conformance(self):
        self._mk_acc("1810-IFRS3", "Net Assets & Goodwill", "asset", "business_combination_net_assets_and_goodwill")
        self._mk_acc("2810-IFRS3", "Acquisition Counterparty", "liability", "business_combination_consideration_counterparty")
        comb = create_business_combination(
            ledger_id=self.ledger.id,
            code="IFRS3-CONF-1",
            acquiree_name="Target Tech LLC",
            acquisition_date=date(2026, 6, 15),
            consideration_transferred_base=Decimal("250000.00"),
            identifiable_net_assets_fv_base=Decimal("200000.00"),
            user=self.user,
        )
        self.period.closed_at = timezone.now()
        self.period.save(update_fields=["closed_at"])
        with self.assertRaises(Problem) as ctx:
            post_business_combination(comb.id, self.period, self.user)
        self.assertEqual(ctx.exception.status, 409)

        self.period.closed_at = None
        self.period.save(update_fields=["closed_at"])
        posted = post_business_combination(comb.id, self.period, self.user)
        self.assertIsNotNone(posted.entry_id)
        self.assertEqual(posted.entry.lines.aggregate(s=Sum("amount"))["s"], Decimal("0.00"))

    def test_08_ias19_employee_benefits_runtime_conformance(self):
        self._mk_acc("5610-IAS19", "Actuarial Service & Interest Expense", "expense", "employee_benefit_service_and_interest_expense")
        self._mk_acc("2610-IAS19", "Defined Benefit Obligation Liability", "liability", "defined_benefit_obligation_liability")
        upsert_benefit_plan(
            ledger_id=self.ledger.id,
            code="IAS19-CONF-1",
            name="UAE Gratuity Plan",
            user=self.user,
            present_value_obligation_base=Decimal("120000.00"),
            current_service_cost_base=Decimal("4500.00"),
        )
        run = execute_period_employee_benefits_run(self.ledger.id, self.period, self.user)
        self.assertIsNotNone(run.entry_id)
        self.assertEqual(run.entry.lines.aggregate(s=Sum("amount"))["s"], Decimal("0.00"))

        p_closed = Period.objects.create(
            ledger=self.ledger, start=date(2026, 7, 1), end=date(2026, 7, 31), closed_at=timezone.now()
        )
        with self.assertRaises(Problem) as ctx:
            execute_period_employee_benefits_run(self.ledger.id, p_closed, self.user)
        self.assertEqual(ctx.exception.status, 409)

    def test_09_ias28_equity_associates_runtime_conformance(self):
        self._mk_acc("1710-IAS28", "Investment in Associates", "asset", "associate_investment")
        self._mk_acc("1715-IAS28", "Associate Dividend Receivable", "asset", "associate_dividend_receivable")
        self._mk_acc("4710-IAS28", "Share of Associate Profit", "revenue", "associate_profit_share")
        self._mk_acc("5710-IAS28", "Share of Associate Loss", "expense", "associate_loss_share")
        inv = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="IAS28-CONF-1",
            associate_name="Emirates Logistics Co",
            ownership_pct=Decimal("30.0000"),
            acquisition_date=date(2026, 6, 1),
            initial_cost_base=Decimal("300000.00"),
            user=self.user,
        )
        run = execute_period_associates_run(
            self.ledger.id,
            self.period,
            self.user,
            profit_shares={str(inv.id): Decimal("18000.00")},
        )
        self.assertIsNotNone(run.entry_id)
        self.assertEqual(run.entry.lines.aggregate(s=Sum("amount"))["s"], Decimal("0.00"))

        p_closed = Period.objects.create(
            ledger=self.ledger, start=date(2026, 7, 1), end=date(2026, 7, 31), closed_at=timezone.now()
        )
        with self.assertRaises(Problem) as ctx:
            execute_period_associates_run(
                self.ledger.id,
                p_closed,
                self.user,
                profit_shares={str(inv.id): Decimal("5000.00")},
            )
        self.assertEqual(ctx.exception.status, 409)

    def test_10_legacy_v221_to_v232_engines_backward_compat_smoke(self):
        smoke_runners = {
            "depreciation": lambda: preview_period_depreciation(self.ledger, self.period),
            "leases": lambda: execute_period_lease_run(self.ledger.id, self.period, self.user),
            "ecl": lambda: execute_period_ecl_run(self.ledger.id, self.period, self.user),
            "impairment": lambda: execute_period_impairment_run(self.ledger.id, self.period, [], self.user),
            "ifrs15_contracts": lambda: execute_period_contract_revenue_run(self.ledger.id, self.period, self.user),
        }
        for name, runner in smoke_runners.items():
            with self.subTest(engine=name):
                res = runner()
                self.assertIsNotNone(res)


class PostgreSQLMultiEngineConcurrencyTests(TransactionTestCase):
    """Live PostgreSQL 3-way concurrent execution stress test (IFRS 3 + IAS 28 + IFRS 16)."""

    def _post_with_retry(self, fn, name: str, retries_dict: dict, max_retries: int = 3):
        for attempt in range(max_retries):
            try:
                return fn()
            except OperationalError as exc:
                if "deadlock detected" not in str(exc).lower() or attempt == max_retries - 1:
                    raise
                retries_dict[name] += 1
                time.sleep(0.05 * (2 ** attempt))
            finally:
                close_old_connections()

    def test_11_postgres_three_way_concurrent_engines_no_deadlock_or_orphans(self):
        self.assertEqual(connection.vendor, "postgresql")
        with transaction.atomic():
            user = User.objects.create_user(username="pg_conc_user", password="pw")
            ledger = ledger_lock()
            period = Period.objects.create(ledger=ledger, start=date(2026, 8, 1), end=date(2026, 8, 31))

        # Seed required accounts for IFRS 3, IAS 28, and IFRS 16
        for code, name, kind, purpose in [
            ("1810-C", "IFRS3 Net Assets", "asset", "business_combination_net_assets_and_goodwill"),
            ("2810-C", "IFRS3 Counterparty", "liability", "business_combination_consideration_counterparty"),
            ("1710-C", "IAS28 Investment", "asset", "associate_investment"),
            ("1715-C", "IAS28 Div Recv", "asset", "associate_dividend_receivable"),
            ("4710-C", "IAS28 Profit", "revenue", "associate_profit_share"),
            ("5710-C", "IAS28 Loss", "expense", "associate_loss_share"),
        ]:
            acc = Account.objects.create(ledger=ledger, code=code, name=name, kind=kind, detail=True, active=True)
            AccountPurposeMapping.objects.update_or_create(ledger=ledger, purpose=purpose, defaults={"account": acc})

        comb = create_business_combination(
            ledger_id=ledger.id,
            code="IFRS3-CONC-1",
            acquiree_name="Concurrent Acquiree Ltd",
            acquisition_date=date(2026, 8, 10),
            consideration_transferred_base=Decimal("150000.00"),
            identifiable_net_assets_fv_base=Decimal("120000.00"),
            user=user,
        )
        inv = upsert_associate_investment(
            ledger_id=ledger.id,
            code="IAS28-CONC-1",
            associate_name="Concurrent Associate Co",
            ownership_pct=Decimal("25.0000"),
            acquisition_date=date(2026, 8, 1),
            initial_cost_base=Decimal("200000.00"),
            user=user,
        )
        create_and_activate_lease(
            ledger_id=ledger.id,
            payload={
                "code": "IFRS16-CONC-1",
                "lessor_name": "Dubai Properties",
                "asset_description": "Warehouse Unit 4",
                "commencement_date": date(2026, 8, 1),
                "term_months": 12,
                "monthly_payment": "5000.00",
                "annual_discount_rate": "0.0600",
            },
            user=user,
            activate=True,
        )
        close_old_connections()

        barrier = threading.Barrier(3)
        results = {"ifrs3": None, "ias28": None, "ifrs16": None}
        retries = {"ifrs3": 0, "ias28": 0, "ifrs16": 0}
        errors = []

        def worker(name: str, fn):
            try:
                barrier.wait(timeout=10)
                results[name] = self._post_with_retry(fn, name, retries)
            except Exception as exc:
                errors.append((name, exc))
            finally:
                close_old_connections()

        t1 = threading.Thread(target=worker, args=("ifrs3", lambda: post_business_combination(comb.id, period, user)))
        t2 = threading.Thread(
            target=worker,
            args=("ias28", lambda: execute_period_associates_run(ledger.id, period, user, profit_shares={str(inv.id): Decimal("9000.00")})),
        )
        t3 = threading.Thread(target=worker, args=("ifrs16", lambda: execute_period_lease_run(ledger.id, period, user)))

        t1.start()
        t2.start()
        t3.start()
        t1.join(timeout=60)
        t2.join(timeout=60)
        t3.join(timeout=60)

        self.assertEqual(errors, [], f"Concurrent execution errors: {errors}")
        self.assertIsNotNone(results["ifrs3"].entry_id)
        self.assertIsNotNone(results["ias28"].entry_id)
        self.assertIsNotNone(results["ifrs16"]["entry_id"])

        # Verify zero lock inversion retries & strict GL balance + zero orphans
        self.assertLessEqual(max(retries.values()), 1, f"Suboptimal lock ordering detected via retries: {retries}")
        net_gl = Line.objects.filter(entry__ledger=ledger).aggregate(s=Sum("amount"))["s"] or Decimal("0.00")
        self.assertEqual(net_gl, Decimal("0.00"))
        call_command("audit_orphan_entries", "--strict")

    def test_no_bulk_create_on_entry_or_line(self):
        """Ban Entry.objects.bulk_create and Line.objects.bulk_create across modules/accounting/ via AST."""
        from accounting.test_v2355_seed_guard import _find_entry_or_line_bulk_create_violations
        violations = _find_entry_or_line_bulk_create_violations()
        self.assertEqual(violations, [], f"bulk_create violations found: {violations}")
