from __future__ import annotations

import ast
import json
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from accounting.equity_associates import (
    declare_associate_distribution,
    execute_period_associates_run,
    receive_associate_distribution,
    upsert_associate_investment,
)
from accounting.models import Account, AccountPurposeMapping, Ledger, Period, SupplierInvoice
from accounting.prepayment_audit import evaluate_period_close_readiness
from accounting.services import posted_entry
from accounting.subledger_reconciliation import (
    reconcile_ap,
    reconcile_ar,
    reconcile_associate_investments,
    reconcile_bank_cash,
    reconcile_dividend_receivable,
    reconcile_eosb,
    reconcile_fixed_assets,
    reconcile_inventory,
)
from assets.models import Asset
from bank_reconciliation.models import BankMatch, BankProfile, BankStatement, BankStatementLine
from hr.models import EOSBAccrualLine, EOSBAccrualRun, Employee
from inventory.models import InventoryCostLayer, Item, Unit
from purchasing.models import PurchaseOrder, Requisition, Supplier
from sales.models import Customer, Document

User = get_user_model()
ACCOUNTING_DIR = Path(__file__).resolve().parent


class SubledgerReconciliationV235Tests(TestCase):
    """v2.35.0 Subledger-to-GL Reconciliation Invariants across all 8 domains on PostgreSQL."""

    @classmethod
    def setUpTestData(cls):
        Site = apps.get_model("backbone", "Site")
        cls.user = User.objects.create_superuser(
            username="v235_auditor",
            email="v235@example.com",
            password="StrongPassword!123",
        )
        cls.site_a = Site.objects.create(name="Dubai HQ", active=True)
        cls.site_b = Site.objects.create(name="Abu Dhabi Branch", active=True)

        cls.ledger = Ledger.objects.filter(pk=1).first() or Ledger.objects.order_by("id").first()
        if cls.ledger is None:
            cls.ledger = Ledger.objects.create(
                currency="AED",
                cutoff=date(2026, 1, 1),
                activated_at=timezone.now(),
                activated_by="v235_auditor",
            )
        else:
            cls.ledger.currency = "AED"
            cls.ledger.cutoff = date(2026, 1, 1)
            cls.ledger.activated_at = timezone.now()
            cls.ledger.activated_by = "v235_auditor"
            cls.ledger.save(update_fields=["currency", "cutoff", "activated_at", "activated_by"])

        cls.period, _ = Period.objects.get_or_create(
            ledger=cls.ledger,
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
        )

        def _acc(code, name, kind, control=False):
            obj, _ = Account.objects.update_or_create(
                ledger=cls.ledger,
                code=code,
                defaults={"name": name, "kind": kind, "detail": True, "control": control, "active": True},
            )
            return obj

        # Control & offset accounts
        cls.acc_ar = _acc("1200", "AR Control", "asset", True)
        cls.acc_ap = _acc("2100", "AP Control", "liability", True)
        cls.acc_inv = _acc("1300", "Inventory Asset", "asset", True)
        cls.acc_ppe = _acc("1500", "Fixed Assets Cost", "asset", True)
        cls.acc_accum = _acc("1590", "Accumulated Depreciation", "asset", True)
        cls.acc_eosb = _acc("2200", "EOSB Liability", "liability", True)
        cls.acc_bank = _acc("1100", "Main Bank AED", "asset", True)
        cls.acc_assoc = _acc("1600", "Investment in Associates", "asset", True)
        cls.acc_div_rec = _acc("1650", "Dividend Receivable", "asset", True)

        # P&L / Clearing accounts
        cls.acc_rev = _acc("4100", "Sales Revenue", "income")
        cls.acc_exp = _acc("5100", "Operating Expense", "expense")
        cls.acc_depr_exp = _acc("5200", "Depreciation Expense", "expense")
        cls.acc_eosb_exp = _acc("5300", "EOSB Expense", "expense")
        cls.acc_assoc_inc = _acc("4200", "Share of Associate Profit", "income")
        cls.acc_cap = _acc("3100", "Share Capital", "equity")
        cls.acc_bank_chg = _acc("5400", "Bank Charges", "expense")
        cls.acc_bank_int = _acc("4300", "Bank Interest Income", "income")

        purposes = {
            "ar_control": cls.acc_ar,
            "ap_control": cls.acc_ap,
            "inventory_asset": cls.acc_inv,
            "fixed_assets_cost": cls.acc_ppe,
            "accumulated_depreciation": cls.acc_accum,
            "eosb_liability": cls.acc_eosb,
            "cash_bank": cls.acc_bank,
            "associate_investment": cls.acc_assoc,
            "associate_dividend_receivable": cls.acc_div_rec,
        }
        for purpose, acc in purposes.items():
            AccountPurposeMapping.objects.update_or_create(ledger=cls.ledger, purpose=purpose, defaults={'account': acc, 'updated_by': 'v235_auditor'}) # 


    def _post_lines(self, day: date, desc: str, lines: list[tuple[Account, Decimal, object]]):
        formatted = [
            (acc, amt, site.id if site is not None else None, None)
            for acc, amt, site in lines
        ]
        return posted_entry(
            self.ledger,
            self.period,
            day,
            self.user,
            desc,
            "manual",
            formatted,
        )

    def test_00_ast_guard_no_raw_entry_creation_in_reconciliation_modules(self):
        for rel in [
            "subledger_reconciliation.py",
            "management/commands/audit_subledger_reconciliation.py",
        ]:
            path = ACCOUNTING_DIR / rel
            self.assertTrue(path.exists(), f"Missing {rel}")
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
            raw_creates = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "create":
                    val = node.func.value
                    if (
                        isinstance(val, ast.Attribute)
                        and val.attr == "objects"
                        and isinstance(val.value, ast.Name)
                        and val.value.id == "Entry"
                    ):
                        raw_creates.append(node.lineno)
            self.assertEqual(raw_creates, [], f"{rel} contains raw Entry.objects.create at {raw_creates}")

    def test_01_invariant_ar_multi_currency_and_negative_drift(self):
        cust = Customer.objects.create(code="CUST-01", name="Acme Trading LLC")
        # Multi-currency invoice: 1,000 USD @ 3.6725 = 3,672.50 AED; partial receipt 400 USD @ 3.6725 = 1,469.00 AED
        inv = Document.objects.create(
            kind="invoice",
            site=self.site_a,
            customer=cust,
            date=date(2026, 1, 10),
            status="posted",
            currency="USD",
            exchange_rate=Decimal("3.67250000"),
            amount=Decimal("1000.00"),
            actor="v235_auditor",
        )
        Document.objects.create(
            kind="receipt",
            site=self.site_a,
            customer=cust,
            source=inv,
            date=date(2026, 1, 15),
            status="posted",
            currency="USD",
            exchange_rate=Decimal("3.67250000"),
            amount=Decimal("400.00"),
            actor="v235_auditor",
        )
        self._post_lines(
            date(2026, 1, 10),
            "AR Invoice & Partial Settlement",
            [
                (self.acc_ar, Decimal("2203.50"), self.site_a),
                (self.acc_rev, Decimal("-2203.50"), self.site_a),
            ],
        )

        res = reconcile_ar(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "2203.50")
        self.assertEqual(res.gl_balance_base, "2203.50")

        # Negative test: unbacked GL adjustment breaks AR invariant
        self._post_lines(
            date(2026, 1, 20),
            "Unbacked AR GL entry",
            [
                (self.acc_ar, Decimal("150.00"), self.site_a),
                (self.acc_rev, Decimal("-150.00"), self.site_a),
            ],
        )
        bad = reconcile_ar(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(bad.status, "FAIL")
        self.assertEqual(bad.variance_base, "-150.00")

    def test_02_invariant_ap_multi_site_and_negative_drift(self):
        sup = Supplier.objects.create(code="SUP-01", name="Gulf Industrial Supplies", currency_default="AED")
        req = Requisition.objects.create(
            number="PR-2026-001",
            title="Industrial Valves Requisition",
            site=self.site_b,
            currency="AED",
            lines=[{"description": "Industrial Valves", "qty": 1, "unit_price": "4500.00"}],
            total=Decimal("4500.00"),
            status="approved",
        )
        po = PurchaseOrder.objects.create(
            number="PO-2026-001",
            source_pr=req,
            site=self.site_b,
            supplier=sup,
            currency="AED",
            lines=[{"description": "Industrial Valves", "qty": 1, "unit_price": "4500.00"}],
            total=Decimal("4500.00"),
            status="approved",
        )

        e_ap = self._post_lines(
            date(2026, 1, 12),
            "AP Supplier Bill Site B",
            [
                (self.acc_exp, Decimal("4500.00"), self.site_b),
                (self.acc_ap, Decimal("-4500.00"), self.site_b),
            ],
        )
        SupplierInvoice.objects.create(
            order=po,
            supplier=sup,
            site=self.site_b,
            supplier_number="SUP-INV-001",
            supplier_number_key="sup-inv-001",
            invoice_date=date(2026, 1, 12),
            due_date=date(2026, 2, 11),
            created_by=self.user,
            status="posted",
            currency="AED",
            exchange_rate=Decimal("1.00000000"),
            draft_lines=[{"description": "Industrial Valves", "amount": "4500.00"}],
            declared_total=Decimal("4500.00"),
            transaction_total=Decimal("4500.00"),
            total=Decimal("4500.00"),
            entry=e_ap,
        )

        res = reconcile_ap(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_b.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "4500.00")

        # Negative test: manual GL credit on AP without SupplierInvoice
        self._post_lines(
            date(2026, 1, 22),
            "Manual AP drift",
            [
                (self.acc_exp, Decimal("300.00"), self.site_b),
                (self.acc_ap, Decimal("-300.00"), self.site_b),
            ],
        )
        bad = reconcile_ap(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_b.id)
        self.assertEqual(bad.status, "FAIL")
        self.assertEqual(bad.variance_base, "-300.00")

    def test_03_invariant_inventory_cost_layers(self):
        unit = Unit.objects.create(code="PCS-V235", name="Pieces")
        item = Item.objects.create(code="VALVE-402", name="Pneumatic Control Valve", base_unit=unit)
        InventoryCostLayer.objects.create(
            site=self.site_a,
            item=item,
            receipt_date=date(2026, 1, 8),
            source_ref="GRN-1001",
            qty_received=Decimal("10.0000"),
            qty_remaining=Decimal("6.0000"),
            unit_cost_base=Decimal("1250.0000"),
            currency="AED",
        )
        self._post_lines(
            date(2026, 1, 8),
            "Inventory Valuation Sync",
            [
                (self.acc_inv, Decimal("7500.00"), self.site_a),
                (self.acc_cap, Decimal("-7500.00"), self.site_a),
            ],
        )

        res = reconcile_inventory(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "7500.00")

        # Negative test: unposted inventory adjustment in GL
        self._post_lines(
            date(2026, 1, 25),
            "Inventory GL drift",
            [
                (self.acc_inv, Decimal("500.00"), self.site_a),
                (self.acc_cap, Decimal("-500.00"), self.site_a),
            ],
        )
        bad = reconcile_inventory(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(bad.status, "FAIL")
        self.assertEqual(bad.variance_base, "-500.00")

    def test_04_invariant_fixed_assets_nbv(self):
        Asset.objects.create(
            name="CNC Turbine Milling Machine",
            tag="FA-2026-01",
            purchased_on=date(2026, 1, 5),
            purchase_cost=Decimal("50000.00"),
            purchase_currency="AED",
            exchange_rate=Decimal("1.00000000"),
            base_purchase_cost=Decimal("50000.00"),
            depreciation_method="straight_line",
            useful_life_months=60,
            salvage_value=Decimal("0.00"),
            remaining_useful_life_months=59,
            accumulated_depreciation=Decimal("833.33"),
            site=self.site_a,
        )
        self._post_lines(
            date(2026, 1, 5),
            "Asset Acquisition & Monthly Depreciation",
            [
                (self.acc_ppe, Decimal("50000.00"), self.site_a),
                (self.acc_cap, Decimal("-50000.00"), self.site_a),
                (self.acc_depr_exp, Decimal("833.33"), self.site_a),
                (self.acc_accum, Decimal("-833.33"), self.site_a),
            ],
        )

        res = reconcile_fixed_assets(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "49166.67")
        self.assertEqual(res.gl_balance_base, "49166.67")

        # Negative test: direct GL write-off on PPE without Asset update
        self._post_lines(
            date(2026, 1, 28),
            "Unrecorded PPE GL adjustment",
            [
                (self.acc_depr_exp, Decimal("1000.00"), self.site_a),
                (self.acc_ppe, Decimal("-1000.00"), self.site_a),
            ],
        )
        bad = reconcile_fixed_assets(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(bad.status, "FAIL")
        self.assertEqual(bad.variance_base, "1000.00")

    def test_05_invariant_eosb_liability(self):
        emp = Employee.objects.create(
            site=self.site_a,
            number="EMP-001",
            name="Tariq Al Mansoori",
            department="Engineering",
            title="Senior Instrumentation Engineer",
            joined=date(2024, 1, 1),
        )
        e_eosb = self._post_lines(
            date(2026, 1, 31),
            "IAS 19 EOSB January Accrual",
            [
                (self.acc_eosb_exp, Decimal("3200.00"), self.site_a),
                (self.acc_eosb, Decimal("-3200.00"), self.site_a),
            ],
        )
        run = EOSBAccrualRun.objects.create(
            site=self.site_a,
            period_month=date(2026, 1, 1),
            as_of_date=date(2026, 1, 31),
            status="posted",
            entry=e_eosb,
        )
        EOSBAccrualLine.objects.create(
            run=run,
            employee=emp,
            service_days=760,
            service_years=Decimal("2.0822"),
            basic_salary_base=Decimal("12000.00"),
            daily_wage_base=Decimal("400.00"),
            cumulative_entitlement=Decimal("3200.00"),
            prior_accrued=Decimal("2800.00"),
            period_accrual=Decimal("400.00"),
        )

        res = reconcile_eosb(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "3200.00")

        # Negative test: manual GL entry on EOSB liability
        self._post_lines(
            date(2026, 1, 31),
            "Manual EOSB drift",
            [
                (self.acc_eosb_exp, Decimal("250.00"), self.site_a),
                (self.acc_eosb, Decimal("-250.00"), self.site_a),
            ],
        )
        bad = reconcile_eosb(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(bad.status, "FAIL")
        self.assertEqual(bad.variance_base, "-250.00")

    def test_06_invariant_bank_cash_reconciliation(self):
        profile = BankProfile.objects.create(
            site=self.site_a,
            account=self.acc_bank,
            charges=self.acc_bank_chg,
            interest=self.acc_bank_int,
            name="Emirates NBD Operating",
            last_four="4821",
            currency="AED",
        )
        stmt = BankStatement.objects.create(
            profile=profile,
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
            opening_balance=Decimal("0.00"),
            statement_ending_balance=Decimal("15000.00"),
        )
        self._post_lines(
            date(2026, 1, 10),
            "Capital Injection to Bank",
            [
                (self.acc_bank, Decimal("15000.00"), self.site_a),
                (self.acc_cap, Decimal("-15000.00"), self.site_a),
            ],
        )
        bm = BankMatch.objects.create(statement=stmt, actor=self.user)
        BankStatementLine.objects.create(
            statement=stmt,
            date=date(2026, 1, 10),
            description="Wire Capital Deposit",
            reference="WT-991",
            exchange_rate=Decimal("1.00000000"),
            amount=Decimal("15000.00"),
            base_amount=Decimal("15000.00"),
            running_balance=Decimal("15000.00"),
            match=bm,
        )

        res = reconcile_bank_cash(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "15000.00")

        # Negative test: unrecorded GL cash movement not on bank statement
        self._post_lines(
            date(2026, 1, 29),
            "Unrecorded bank fee in GL",
            [
                (self.acc_exp, Decimal("75.00"), self.site_a),
                (self.acc_bank, Decimal("-75.00"), self.site_a),
            ],
        )
        bad = reconcile_bank_cash(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_a.id)
        self.assertEqual(bad.status, "FAIL")
        self.assertEqual(bad.variance_base, "75.00")

    def test_07_and_08_invariants_associate_investments_and_dividend_receivable(self):
        assoc = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-01",
            associate_name="Al Barsha Logistics JV",
            ownership_pct=Decimal("30.0000"),
            acquisition_date=date(2026, 1, 2),
            initial_cost_base=Decimal("100000.00"),
            user=self.user,
        )
        # Post initial acquisition cost into 1600
        self._post_lines(
            date(2026, 1, 2),
            "Initial Investment in Associate",
            [
                (self.acc_assoc, Decimal("100000.00"), None),
                (self.acc_cap, Decimal("-100000.00"), None),
            ],
        )
        # Recognize share of profit (+12,000) via IAS 28 engine
        execute_period_associates_run(
            self.ledger.id,
            self.period,
            self.user,
            profit_shares={assoc.code: Decimal("12000.00")},
        )
        # Declare dividend (5,000) -> reduces Associate Investment to 107,000 and increases Dividend Receivable to 5,000
        decl = declare_associate_distribution(
            assoc.id,
            self.period,
            Decimal("5000.00"),
            self.user,
            declaration_date=date(2026, 1, 20),
            return_record=True,
        )
        # Collect partial dividend (2,000) -> Dividend Receivable becomes 3,000
        receive_associate_distribution(
            assoc.id,
            self.period,
            Decimal("2000.00"),
            self.user,
            receipt_date=date(2026, 1, 25),
            declaration_id=decl.id,
        )

        res_inv = reconcile_associate_investments(self.ledger, as_of=date(2026, 1, 31))
        self.assertEqual(res_inv.status, "PASS")
        self.assertEqual(res_inv.subledger_balance_base, "107000.00")
        self.assertEqual(res_inv.gl_balance_base, "107000.00")

        res_div = reconcile_dividend_receivable(self.ledger, as_of=date(2026, 1, 31))
        self.assertEqual(res_div.status, "PASS")
        self.assertEqual(res_div.subledger_balance_base, "3000.00")
        self.assertEqual(res_div.gl_balance_base, "3000.00")

        # Negative test on Dividend Receivable: manual GL write-off without receipt record
        self._post_lines(
            date(2026, 1, 30),
            "Unbacked dividend receivable adjustment",
            [
                (self.acc_exp, Decimal("500.00"), None),
                (self.acc_div_rec, Decimal("-500.00"), None),
            ],
        )
        bad_div = reconcile_dividend_receivable(self.ledger, as_of=date(2026, 1, 31))
        self.assertEqual(bad_div.status, "FAIL")
        self.assertEqual(bad_div.variance_base, "500.00")

    def test_09_management_command_and_period_close_gate_32(self):
        out = StringIO()
        call_command(
            "audit_subledger_reconciliation",
            ledger_id=self.ledger.id,
            as_of="2026-01-31",
            json=True,
            stdout=out,
        )
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["status"], "CLEAN")
        self.assertEqual(payload["total_checks"], 8)
        self.assertEqual(payload["passed_count"], 8)

        readiness = evaluate_period_close_readiness(apps, self.period)
        gate_32 = next(
            (c for c in readiness["checks"] if c["key"] == "subledger_reconciliation_variances"),
            None,
        )
        self.assertIsNotNone(gate_32)
        self.assertEqual(gate_32["status"], "PASS")
        self.assertEqual(gate_32["count"], 0)

        # Introduce variance and confirm --fail-on-variance raises CommandError and Gate 32 warns
        self._post_lines(
            date(2026, 1, 31),
            "Deliberate variance for Gate 32",
            [
                (self.acc_ar, Decimal("99.00"), None),
                (self.acc_rev, Decimal("-99.00"), None),
            ],
        )
        with self.assertRaises(CommandError):
            call_command(
                "audit_subledger_reconciliation",
                ledger_id=self.ledger.id,
                as_of="2026-01-31",
                fail_on_variance=True,
                stdout=StringIO(),
            )

        readiness_warn = evaluate_period_close_readiness(apps, self.period)
        gate_32_warn = next(
            c for c in readiness_warn["checks"] if c["key"] == "subledger_reconciliation_variances"
        )
        self.assertEqual(gate_32_warn["status"], "WARN")
        self.assertEqual(gate_32_warn["count"], 1)
