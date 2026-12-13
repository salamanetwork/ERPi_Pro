from __future__ import annotations

from datetime import date, datetime
from django.utils import timezone
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from accounting.models import (
    Account,
    AccountPurposeMapping,
    Currency,
    ExchangeRate,
    Ledger,
    Period,
    Posting,
    Rule,
)
from accounting.services import period_for, posted_entry
from accounting.subledger_reconciliation import (
    reconcile_sales_revenue,
    reconcile_sales_vat,
    run_subledger_reconciliation,
)
from backbone.models import Site
from pos.models import PosSale, PosShift, PosTerminal
from sales.models import Customer, Document, PostingEvent

User = get_user_model()


from accounting.amortization import resolve_schedule_accounts, run_period_amortization
from accounting.models import AmortizationSchedule
from accounting.subledger_reconciliation import (
    reconcile_deferred_revenue,
    reconcile_prepaid_expenses,
    run_subledger_reconciliation,
)


class V2360AmortizationInvariantsTests(TestCase):
    def setUp(self):
        self.today = date(2026, 12, 10)
        self.user = User.objects.create_superuser(
            username="v2360_auditor",
            email="v2360@example.com",
            password="StrongPassword!123",
        )
        self.site = Site.objects.create(name="Dubai HQ", active=True)
        self.ledger = Ledger.objects.create(
            pk=99,
            currency="AED",
            cutoff=date(2026, 1, 1),
            activated_at=timezone.make_aware(datetime(2026, 1, 1, 0, 0)),
        )
        self.period = Period.objects.create(
            ledger=self.ledger,
            start=date(2026, 12, 1),
            end=date(2026, 12, 31),
            closed_at=None,
        )

        self.cash_acc = Account.objects.create(
            ledger=self.ledger, code="1100", name="Cash and Bank", kind="asset", control=True, detail=True, active=True
        )
        self.inv_acc = Account.objects.create(
            ledger=self.ledger, code="1200", name="Inventory", kind="asset", control=True, detail=True, active=True
        )
        self.ar_acc = Account.objects.create(
            ledger=self.ledger, code="1300", name="Accounts Receivable", kind="asset", control=True, detail=True, active=True
        )
        self.unbilled_acc = Account.objects.create(
            ledger=self.ledger, code="SALES-UNB", name="Unbilled Receivables", kind="asset", control=True, detail=True, active=True
        )
        self.vat_out_acc = Account.objects.create(
            ledger=self.ledger, code="2300", name="UAE VAT Output Payable (5%)", kind="liability", detail=True, active=True
        )
        self.rev_acc = Account.objects.create(
            ledger=self.ledger, code="SALES-REV", name="Sales Revenue", kind="revenue", control=True, detail=True, active=True
        )
        self.pos_rev_acc = Account.objects.create(
            ledger=self.ledger, code="4100", name="POS Retail Revenue", kind="revenue", detail=True, active=True
        )
        self.cogs_acc = Account.objects.create(
            ledger=self.ledger, code="SALES-COGS", name="Cost of Goods Sold", kind="expense", detail=True, active=True
        )
        self.fx_gain_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="FX-GAIN",
            defaults={"name": "Realized FX Gain", "kind": "revenue", "detail": True, "active": True},
        )

        AccountPurposeMapping.objects.create(ledger=self.ledger, purpose="bank_cash", account=self.cash_acc)
        AccountPurposeMapping.objects.create(ledger=self.ledger, purpose="inventory_asset", account=self.inv_acc)
        AccountPurposeMapping.objects.create(ledger=self.ledger, purpose="ar_control", account=self.ar_acc)
        AccountPurposeMapping.objects.create(ledger=self.ledger, purpose="vat_output", account=self.vat_out_acc)
        AccountPurposeMapping.objects.create(ledger=self.ledger, purpose="sales_revenue", account=self.rev_acc)

        self.del_rule = Rule.objects.create(
            ledger=self.ledger,
            kind="sales_delivery",
            starts=date(2026, 1, 1),
            inventory=self.inv_acc,
            offset=self.unbilled_acc,
            variance=self.cogs_acc,
            revenue=self.rev_acc,
        )
        self.inv_rule = Rule.objects.create(
            ledger=self.ledger,
            kind="sales_invoice",
            starts=date(2026, 1, 1),
            inventory=self.inv_acc,
            offset=self.ar_acc,
            variance=self.cogs_acc,
            revenue=self.rev_acc,
        )
        self.customer = Customer.objects.create(code="CUST-01", name="Emirates Industrial Co", terms=30)

        Currency.objects.update_or_create(code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True})
        ExchangeRate.objects.create(
            ledger=self.ledger,
            from_currency="USD",
            to_currency="AED",
            effective_date=self.today,
            rate=Decimal("3.67000000"),
            source="amortization",
        )

    def _post_sales_doc(self, doc: Document, gl_lines: list[tuple[Account, Decimal, Decimal]]):
        entry = posted_entry(
            self.ledger,
            self.period,
            doc.date,
            "system",
            f"Sales {doc.kind} / {doc.number}",
            doc.kind,
            [(acc, amt, self.site.id, None, tx) for acc, amt, tx in gl_lines],
            source_date=doc.date,
            rule=self.del_rule if doc.kind == "delivery" else self.inv_rule,
            currency=doc.currency,
            exchange_rate=doc.exchange_rate,
        )
        pe = PostingEvent.objects.create(document=doc)
        Posting.objects.create(ledger=self.ledger, sale=pe, entry=entry, state="posted")
        return entry

    # -------------------------------------------------------------------------
    # Invariant #9 Tests (6 Tests — includes Negative Drift Tests per RL47)
    # -------------------------------------------------------------------------

        self.p1 = Period.objects.create(
            ledger=self.ledger,
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
        )
        self.p2 = Period.objects.create(
            ledger=self.ledger,
            start=date(2026, 2, 1),
            end=date(2026, 2, 28),
        )
        self.bank_acc = Account.objects.filter(ledger=self.ledger, kind="asset", detail=True, control=False).first()
        if self.bank_acc is None:
            self.bank_acc = Account.objects.create(
                ledger=self.ledger,
                code="1110-AMORT",
                name="Amortization Settlement Bank",
                kind="asset",
                detail=True,
                control=False,
                active=True,
            )
        self.prepaid_acc, self.amort_exp_acc = resolve_schedule_accounts(
            self.ledger, AmortizationSchedule.TYPE_PREPAID_EXPENSE
        )
        self.deferred_acc, self.recog_rev_acc = resolve_schedule_accounts(
            self.ledger, AmortizationSchedule.TYPE_DEFERRED_REVENUE
        )

    def _init_amort_fixtures(self):
        if hasattr(self, "p1"):
            return
        self.p1, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 1, 1),
            defaults={"end": date(2026, 1, 31)},
        )
        self.p2, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 2, 1),
            defaults={"end": date(2026, 2, 28)},
        )
        self.bank_acc = Account.objects.filter(ledger=self.ledger, kind="asset", detail=True).first()
        if self.bank_acc is None:
            self.bank_acc = Account.objects.create(
                ledger=self.ledger,
                code="1110-AMORT",
                name="Amortization Settlement Bank",
                kind="asset",
                detail=True,
                active=True,
            )
        self.prepaid_acc, self.amort_exp_acc = resolve_schedule_accounts(
            self.ledger, AmortizationSchedule.TYPE_PREPAID_EXPENSE
        )
        self.deferred_acc, self.recog_rev_acc = resolve_schedule_accounts(
            self.ledger, AmortizationSchedule.TYPE_DEFERRED_REVENUE
        )

    def test_01_inv11_prepaid_expense_lifecycle_and_as_of_reconciliation(self):
        self._init_amort_fixtures()
        posted_entry(
            self.ledger,
            self.p1,
            date(2026, 1, 5),
            "amort_auditor",
            "Annual cloud infrastructure prepayment",
            "amortization",
            [
                (self.prepaid_acc, Decimal("12000.00"), None, None),
                (self.bank_acc, Decimal("-12000.00"), None, None),
            ],
        )
        sched = AmortizationSchedule.objects.create(
            ledger=self.ledger,
            code="PRE-001",
            name="Annual Cloud Infrastructure Prepaid",
            schedule_type=AmortizationSchedule.TYPE_PREPAID_EXPENSE,
            start_date=date(2026, 1, 1),
            total_months=12,
            total_amount=Decimal("12000.00"),
            deferral_account=self.prepaid_acc,
            recognition_account=self.amort_exp_acc,
            created_by="amort_auditor",
        )

        res0 = reconcile_prepaid_expenses(self.ledger)
        self.assertEqual(res0.status, "PASS")
        self.assertEqual(res0.subledger_balance_base, "12000.00")
        self.assertEqual(res0.gl_balance_base, "12000.00")

        run_period_amortization(self.ledger, self.p1, self.user)
        run_period_amortization(self.ledger, self.p2, self.user)
        sched.refresh_from_db()
        self.assertEqual(sched.remaining_amount, Decimal("10000.00"))

        res_now = reconcile_prepaid_expenses(self.ledger)
        self.assertEqual(res_now.status, "PASS")
        self.assertEqual(res_now.subledger_balance_base, "10000.00")
        self.assertEqual(res_now.gl_balance_base, "10000.00")

        res_jan = reconcile_prepaid_expenses(self.ledger, as_of=date(2026, 1, 31))
        self.assertEqual(res_jan.status, "PASS")
        self.assertEqual(res_jan.subledger_balance_base, "11000.00")
        self.assertEqual(res_jan.gl_balance_base, "11000.00")

    def test_02_inv11_rl47_detects_unbacked_prepaid_gl_drift(self):
        self._init_amort_fixtures()
        posted_entry(
            self.ledger,
            self.p1,
            date(2026, 1, 10),
            "amort_auditor",
            "Unbacked manual prepaid entry",
            "amortization",
            [
                (self.prepaid_acc, Decimal("4500.00"), None, None),
                (self.bank_acc, Decimal("-4500.00"), None, None),
            ],
        )
        res = reconcile_prepaid_expenses(self.ledger)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "4500.00")
        self.assertEqual(res.variance_base, "-4500.00")

    def test_03_inv12_deferred_revenue_lifecycle_and_clean_summary(self):
        self._init_amort_fixtures()
        posted_entry(
            self.ledger,
            self.p1,
            date(2026, 1, 2),
            "amort_auditor",
            "Annual SaaS subscription advance",
            "amortization",
            [
                (self.bank_acc, Decimal("24000.00"), None, None),
                (self.deferred_acc, Decimal("-24000.00"), None, None),
            ],
        )
        AmortizationSchedule.objects.create(
            ledger=self.ledger,
            code="DEF-001",
            name="Annual Enterprise ERP License",
            schedule_type=AmortizationSchedule.TYPE_DEFERRED_REVENUE,
            start_date=date(2026, 1, 1),
            total_months=12,
            total_amount=Decimal("24000.00"),
            deferral_account=self.deferred_acc,
            recognition_account=self.recog_rev_acc,
            created_by="amort_auditor",
        )

        run_period_amortization(self.ledger, self.p1, self.user)

        res_def = reconcile_deferred_revenue(self.ledger)
        self.assertEqual(res_def.status, "PASS")
        self.assertEqual(res_def.subledger_balance_base, "22000.00")
        self.assertEqual(res_def.gl_balance_base, "22000.00")

        summary = run_subledger_reconciliation(self.ledger, domain="deferred_revenue")
        self.assertEqual(summary["status"], "CLEAN")
        self.assertEqual(summary["passed_count"], 1)

    def test_04_inv12_rl47_detects_deferred_revenue_gl_drift(self):
        self._init_amort_fixtures()
        posted_entry(
            self.ledger,
            self.p1,
            date(2026, 1, 15),
            "amort_auditor",
            "Unbacked manual deferred revenue",
            "amortization",
            [
                (self.bank_acc, Decimal("9000.00"), None, None),
                (self.deferred_acc, Decimal("-9000.00"), None, None),
            ],
        )
        res = reconcile_deferred_revenue(self.ledger)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "9000.00")
        self.assertEqual(res.variance_base, "-9000.00")
