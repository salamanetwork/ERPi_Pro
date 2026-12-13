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


class V2360RevenueAndVatInvariantsTests(TestCase):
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
            source="manual",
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

    def test_01_inv9_clean_when_empty(self):
        res = reconcile_sales_revenue(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "0.00")
        self.assertEqual(res.variance_base, "0.00")

    def test_02_inv9_matches_sales_delivery_credit_and_unbilled_return(self):
        deliv = Document.objects.create(
            kind="delivery",
            site=self.site,
            customer=self.customer,
            date=self.today,
            status="delivered",
            amount=Decimal("10000.00"),
            lines=[{"id": 1, "quantity": "10", "price": "1000.00", "amount": "10000.00"}],
            actor="tester",
        )
        self._post_sales_doc(
            deliv,
            [
                (self.unbilled_acc, Decimal("10000.00"), Decimal("0.00")),
                (self.rev_acc, Decimal("-10000.00"), Decimal("0.00")),
            ],
        )

        credit_doc = Document.objects.create(
            kind="credit",
            site=self.site,
            customer=self.customer,
            source=deliv,
            date=self.today,
            status="issued",
            amount=Decimal("1500.00"),
            lines=[{"id": 1, "quantity": "1.5", "amount": "1500.00"}],
            actor="tester",
        )
        self._post_sales_doc(
            credit_doc,
            [
                (self.rev_acc, Decimal("1500.00"), Decimal("0.00")),
                (self.ar_acc, Decimal("-1500.00"), Decimal("0.00")),
            ],
        )

        unbilled_ret = Document.objects.create(
            kind="return",
            site=self.site,
            customer=self.customer,
            source=deliv,
            date=self.today,
            status="confirmed",
            amount=Decimal("500.00"),
            snapshot={"credited": False},
            lines=[{"id": 1, "quantity": "0.5", "amount": "500.00"}],
            actor="tester",
        )
        self._post_sales_doc(
            unbilled_ret,
            [
                (self.rev_acc, Decimal("500.00"), Decimal("0.00")),
                (self.unbilled_acc, Decimal("-500.00"), Decimal("0.00")),
            ],
        )

        res = reconcile_sales_revenue(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "8000.00")
        self.assertEqual(res.gl_balance_base, "8000.00")
        self.assertEqual(res.variance_base, "0.00")

    def test_03_inv9_matches_pos_sales_and_ignores_fx_gain(self):
        terminal = PosTerminal.objects.create(
            site=self.site,
            code="POS-01",
            name="Counter 1",
            cash_account=self.cash_acc,
            revenue_account=self.pos_rev_acc,
            tax_account=self.vat_out_acc,
        )
        pos_entry = posted_entry(
            self.ledger,
            self.period,
            self.today,
            "cashier",
            "POS Sale #POS-1001",
            "pos_sale",
            [
                (self.cash_acc, Decimal("2100.00"), self.site.id, None, Decimal("0.00")),
                (self.pos_rev_acc, Decimal("-2000.00"), self.site.id, None, Decimal("0.00")),
                (self.vat_out_acc, Decimal("-100.00"), self.site.id, None, Decimal("0.00")),
            ],
            source_date=self.today,
        )
        shift = PosShift.objects.create(terminal=terminal, cashier=self.user)
        PosSale.objects.create(
            terminal=terminal,
            cashier=self.user,
            shift=shift,
            receipt_number="POS-1001",
            sale_date=self.today,
            gl_entry=pos_entry,
            subtotal=Decimal("2200.00"),
            discount=Decimal("200.00"),
            tax=Decimal("100.00"),
            total=Decimal("2100.00"),
            payment_status="paid",
            idempotency_key="pos-1001",
        )
        posted_entry(
            self.ledger,
            self.period,
            self.today,
            "system",
            "Realized FX Gain",
            "fx_realized",
            [
                (self.cash_acc, Decimal("50.00"), self.site.id, None, Decimal("0.00")),
                (self.fx_gain_acc, Decimal("-50.00"), self.site.id, None, Decimal("0.00")),
            ],
            source_date=self.today,
        )

        res = reconcile_sales_revenue(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "2000.00")
        self.assertEqual(res.gl_balance_base, "2000.00")
        self.assertEqual(res.variance_base, "0.00")

    def test_04_inv9_negative_drift_detects_phantom_manual_revenue(self):
        """RL47 Negative Drift Test: Un-subledgered phantom revenue in GL must FAIL immediately."""
        posted_entry(
            self.ledger,
            self.period,
            self.today,
            "rogue_user",
            "Phantom manual revenue injection (654,050 simulation)",
            "manual",
            [
                (self.ar_acc, Decimal("654050.00"), self.site.id, None, Decimal("0.00")),
                (self.rev_acc, Decimal("-654050.00"), self.site.id, None, Decimal("0.00")),
            ],
            allow_control_accounts=True,
            source_date=self.today,
        )
        res = reconcile_sales_revenue(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "654050.00")
        self.assertEqual(res.variance_base, "-654050.00")

    def test_05_inv9_negative_drift_detects_unposted_sales_delivery(self):
        """RL47 Negative Drift Test: Subledger delivery posted without matching GL revenue credit must FAIL."""
        deliv = Document.objects.create(
            kind="delivery",
            site=self.site,
            customer=self.customer,
            date=self.today,
            status="delivered",
            amount=Decimal("4200.00"),
            lines=[{"id": 1, "quantity": "4", "price": "1050.00", "amount": "4200.00"}],
            actor="tester",
        )
        self._post_sales_doc(
            deliv,
            [
                (self.unbilled_acc, Decimal("4200.00"), Decimal("0.00")),
                (self.cogs_acc, Decimal("-4200.00"), Decimal("0.00")),
            ],
        )
        res = reconcile_sales_revenue(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "4200.00")
        self.assertEqual(res.gl_balance_base, "0.00")
        self.assertEqual(res.variance_base, "4200.00")

    def test_06_inv9_multicurrency_delivery_and_ifric22_adjustment(self):
        """RL48 Multi-currency: USD delivery @ 3.67 + IFRIC 22 covered slice @ 3.65 reconciles cleanly."""
        deliv = Document.objects.create(
            kind="delivery",
            site=self.site,
            customer=self.customer,
            date=self.today,
            status="delivered",
            currency="USD",
            exchange_rate=Decimal("3.67000000"),
            amount=Decimal("1000.00"),
            lines=[{"id": 1, "quantity": "10", "price": "100.00", "amount": "1000.00"}],
            actor="tester",
        )
        self._post_sales_doc(
            deliv,
            [
                (self.unbilled_acc, Decimal("3670.00"), Decimal("1000.00")),
                (self.rev_acc, Decimal("-3670.00"), Decimal("-1000.00")),
            ],
        )

        inv = Document.objects.create(
            kind="invoice",
            site=self.site,
            customer=self.customer,
            source=deliv,
            date=self.today,
            status="issued",
            currency="USD",
            exchange_rate=Decimal("3.70000000"),
            amount=Decimal("1000.00"),
            snapshot={"ifric22_covered_fc": "700.00", "ifric22_base_total": "3665.00"},
            lines=[{"id": 1, "quantity": "10", "price": "100.00", "amount": "1000.00"}],
            actor="tester",
        )
        self._post_sales_doc(
            inv,
            [
                (self.ar_acc, Decimal("3665.00"), Decimal("1000.00")),
                (self.unbilled_acc, Decimal("-3670.00"), Decimal("-1000.00")),
                (self.rev_acc, Decimal("14.00"), Decimal("0.00")),
                (self.cogs_acc, Decimal("-9.00"), Decimal("0.00")),
            ],
        )

        res = reconcile_sales_revenue(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "3656.00")
        self.assertEqual(res.gl_balance_base, "3656.00")
        self.assertEqual(res.variance_base, "0.00")

    # -------------------------------------------------------------------------
    # Invariant #10 Tests (5 Tests — includes Multi-Currency per RL48 & Drift)
    # -------------------------------------------------------------------------

    def test_07_inv10_clean_when_empty(self):
        res = reconcile_sales_vat(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "0.00")
        self.assertEqual(res.variance_base, "0.00")

    def test_08_inv10_matches_aed_sales_invoice_and_pos_vat(self):
        inv = Document.objects.create(
            kind="invoice",
            site=self.site,
            customer=self.customer,
            date=self.today,
            status="issued",
            currency="AED",
            exchange_rate=Decimal("1.00000000"),
            amount=Decimal("10500.00"),
            snapshot={"vat_amount": "500.00"},
            lines=[{"id": 1, "quantity": "10", "price": "1000.00", "tax_rate": "0.05", "amount": "10000.00"}],
            actor="tester",
        )
        self._post_sales_doc(
            inv,
            [
                (self.ar_acc, Decimal("10500.00"), Decimal("0.00")),
                (self.unbilled_acc, Decimal("-10000.00"), Decimal("0.00")),
                (self.vat_out_acc, Decimal("-500.00"), Decimal("0.00")),
            ],
        )

        terminal = PosTerminal.objects.create(
            site=self.site,
            code="POS-02",
            name="Counter 2",
            cash_account=self.cash_acc,
            revenue_account=self.pos_rev_acc,
            tax_account=self.vat_out_acc,
        )
        pos_entry = posted_entry(
            self.ledger,
            self.period,
            self.today,
            "cashier",
            "POS Sale #POS-2001",
            "pos_sale",
            [
                (self.cash_acc, Decimal("1050.00"), self.site.id, None, Decimal("0.00")),
                (self.pos_rev_acc, Decimal("-1000.00"), self.site.id, None, Decimal("0.00")),
                (self.vat_out_acc, Decimal("-50.00"), self.site.id, None, Decimal("0.00")),
            ],
            source_date=self.today,
        )
        shift = PosShift.objects.create(terminal=terminal, cashier=self.user)
        PosSale.objects.create(
            terminal=terminal,
            cashier=self.user,
            shift=shift,
            receipt_number="POS-2001",
            sale_date=self.today,
            gl_entry=pos_entry,
            subtotal=Decimal("1000.00"),
            discount=Decimal("0.00"),
            tax=Decimal("50.00"),
            total=Decimal("1050.00"),
            payment_status="paid",
            idempotency_key="pos-2001",
        )

        res = reconcile_sales_vat(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "550.00")
        self.assertEqual(res.gl_balance_base, "550.00")
        self.assertEqual(res.variance_base, "0.00")

    def test_09_inv10_multicurrency_usd_invoice_and_credit_note_vat(self):
        """RL48 Multi-currency: 1,000 USD invoice with 50 USD VAT @ 3.67 (183.50 AED) + 200 USD credit note with 10 USD VAT @ historical 3.67 (36.70 AED)."""
        inv = Document.objects.create(
            kind="invoice",
            site=self.site,
            customer=self.customer,
            date=self.today,
            status="issued",
            currency="USD",
            exchange_rate=Decimal("3.67000000"),
            amount=Decimal("1050.00"),
            lines=[{"id": 1, "quantity": "10", "price": "100.00", "tax_rate": "0.05", "amount": "1000.00"}],
            actor="tester",
        )
        self._post_sales_doc(
            inv,
            [
                (self.ar_acc, Decimal("3853.50"), Decimal("1050.00")),
                (self.unbilled_acc, Decimal("-3670.00"), Decimal("-1000.00")),
                (self.vat_out_acc, Decimal("-183.50"), Decimal("-50.00")),
            ],
        )

        cn = Document.objects.create(
            kind="credit",
            site=self.site,
            customer=self.customer,
            source=inv,
            date=self.today,
            status="issued",
            currency="USD",
            exchange_rate=Decimal("3.70000000"),
            amount=Decimal("210.00"),
            lines=[{"id": 1, "quantity": "2", "price": "100.00", "tax_rate": "0.05", "amount": "200.00"}],
            actor="tester",
        )
        self._post_sales_doc(
            cn,
            [
                (self.rev_acc, Decimal("734.00"), Decimal("200.00")),
                (self.vat_out_acc, Decimal("36.70"), Decimal("10.00")),
                (self.ar_acc, Decimal("-777.00"), Decimal("-210.00")),
                (self.cogs_acc, Decimal("6.30"), Decimal("0.00")),
            ],
        )

        res = reconcile_sales_vat(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "146.80")
        self.assertEqual(res.gl_balance_base, "146.80")
        self.assertEqual(res.variance_base, "0.00")

    def test_10_inv10_negative_drift_detects_phantom_vat_in_gl(self):
        """RL47 Negative Drift Test: Un-subledgered phantom VAT in 2300 (32,702.50 simulation) must FAIL immediately."""
        posted_entry(
            self.ledger,
            self.period,
            self.today,
            "rogue_user",
            "Phantom manual VAT injection (32,702.50 simulation)",
            "manual",
            [
                (self.ar_acc, Decimal("32702.50"), self.site.id, None, Decimal("0.00")),
                (self.vat_out_acc, Decimal("-32702.50"), self.site.id, None, Decimal("0.00")),
            ],
            allow_control_accounts=True,
            source_date=self.today,
        )
        res = reconcile_sales_vat(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "32702.50")
        self.assertEqual(res.variance_base, "-32702.50")

    def test_11_full_10_invariants_suite_runs_clean(self):
        """Verify run_subledger_reconciliation executes all 10 invariants and audit command passes."""
        report = run_subledger_reconciliation(self.ledger, as_of=self.today, site_id=self.site.id)
        self.assertEqual(report["total_checks"], 18)
        self.assertEqual(report["status"], "CLEAN")
        self.assertEqual(report["passed_count"], 18)
        call_command("audit_subledger_reconciliation", "--ledger-id", str(self.ledger.id), "--fail-on-variance")
