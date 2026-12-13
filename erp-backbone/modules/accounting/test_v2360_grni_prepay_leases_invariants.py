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


from accounting.leases import create_and_activate_lease, execute_period_lease_run
from accounting.models import (
    Accrual,
    Period,
    SupplierPrepayment,
    SupplierPrepaymentApplication,
    SupplierPrepaymentRefund,
)
from accounting.subledger_reconciliation import (
    reconcile_grni_accruals,
    reconcile_ifrs16_lease_liability,
    reconcile_ifrs16_rou_asset,
    reconcile_supplier_prepayments,
    run_subledger_reconciliation,
)


class V2360GrniPrepayLeasesInvariantsTests(TestCase):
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


    def _ensure_periods_and_accounts(self):
        if hasattr(self, "_ready"):
            return
        self._ready = True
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
        self.bank_acc = Account.objects.filter(ledger=self.ledger, kind="asset", detail=True, control=False).first()
        if self.bank_acc is None:
            self.bank_acc = Account.objects.create(
                ledger=self.ledger, code="1110-BANK", name="Operating Bank", kind="asset", detail=True, control=False, active=True
            )
        self.inv_acc = Account.objects.filter(ledger=self.ledger, kind="asset", detail=True).exclude(id=self.bank_acc.id).first()
        if self.inv_acc is None:
            self.inv_acc = Account.objects.create(
                ledger=self.ledger, code="1200-INV", name="Inventory Asset", kind="asset", detail=True, active=True
            )
        self.grni_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="GRNI",
            defaults={"name": "Goods Received Not Invoiced", "kind": "liability", "detail": True, "active": True},
        )
        self.prepay_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="AP-PREPAY",
            defaults={"name": "Supplier Prepayments", "kind": "asset", "detail": True, "active": True},
        )

    def test_01_inv13_grni_accrual_and_rl47_drift(self):
        self._ensure_periods_and_accounts()
        from inventory.models import Item, Location, Movement, Unit, Warehouse

        wh = Warehouse.objects.create(site=self.site, code="WH-GRNI", name="GRNI Warehouse")
        loc = Location.objects.create(warehouse=wh, code="LOC-1", name="Bin 1")
        unit = Unit.objects.create(code="PCS-G", name="Pieces")
        item = Item.objects.create(code="SKU-GRNI-1", name="Control Valve", base_unit=unit)

        mov = Movement.objects.create(
            site=self.site,
            location=loc,
            item=item,
            actor=self.user.username,
            actor_id=self.user.id,
            occurred_at=timezone.now(),
            facts={},
            kind="receipt",
            quantity=Decimal("10.000"),
            value=Decimal("5000.00"),
            business_date=date(2026, 1, 12),
        )
        grni_entry = posted_entry(
            self.ledger,
            self.p1,
            date(2026, 1, 12),
            "auditor",
            "GRNI receipt posting",
            "receipt",
            [
                (self.inv_acc, Decimal("5000.00"), self.site.id, None),
                (self.grni_acc, Decimal("-5000.00"), self.site.id, None),
            ],
        )
        Accrual.objects.create(
            ledger=self.ledger,
            receipt_movement=mov,
            account=self.grni_acc,
            inventory_account=self.inv_acc,
            entry=grni_entry,
            remaining=Decimal("5000.00"),
        )

        res_clean = reconcile_grni_accruals(self.ledger)
        self.assertEqual(res_clean.status, "PASS")
        self.assertEqual(res_clean.subledger_balance_base, "5000.00")
        self.assertEqual(res_clean.gl_balance_base, "5000.00")

        # RL47 negative drift: unbacked GRNI credit
        posted_entry(
            self.ledger,
            self.p1,
            date(2026, 1, 15),
            "auditor",
            "Unbacked GRNI drift",
            "receipt",
            [
                (self.inv_acc, Decimal("1200.00"), self.site.id, None),
                (self.grni_acc, Decimal("-1200.00"), self.site.id, None),
            ],
        )
        res_drift = reconcile_grni_accruals(self.ledger)
        self.assertEqual(res_drift.status, "FAIL")
        self.assertEqual(res_drift.variance_base, "-1200.00")

    def test_02_inv14_supplier_prepayment_as_of_and_rl47_drift(self):
        self._ensure_periods_and_accounts()
        from purchasing.models import Supplier

        sup = Supplier.objects.create(code="SUP-VP-1", name="Emirates Industrial Supply")
        prep_entry = posted_entry(
            self.ledger,
            self.p1,
            date(2026, 1, 8),
            "auditor",
            "Supplier advance payment",
            "ap_prepay",
            [
                (self.prepay_acc, Decimal("8000.00"), self.site.id, None),
                (self.bank_acc, Decimal("-8000.00"), self.site.id, None),
            ],
        )
        sp = SupplierPrepayment.objects.create(
            supplier=sup,
            site=self.site,
            reference="ADV-2026-01",
            currency="AED",
            exchange_rate=Decimal("1.00000000"),
            transaction_amount=Decimal("8000.00"),
            amount=Decimal("8000.00"),
            entry=prep_entry,
        )

        # Partial refund in Feb 2026 of 2,500.00
        ref_entry = posted_entry(
            self.ledger,
            self.p2,
            date(2026, 2, 10),
            "auditor",
            "Supplier prepayment partial refund",
            "ap_prepay_refund",
            [
                (self.bank_acc, Decimal("2500.00"), self.site.id, None),
                (self.prepay_acc, Decimal("-2500.00"), self.site.id, None),
            ],
        )
        SupplierPrepaymentRefund.objects.create(
            prepayment=sp,
            bank_account=self.bank_acc,
            reference="REF-2026-01",
            transaction_amount=Decimal("2500.00"),
            amount=Decimal("2500.00"),
            prepayment_carrying_amount=Decimal("2500.00"),
            entry=ref_entry,
        )

        # Current balance = 5,500.00
        res_now = reconcile_supplier_prepayments(self.ledger)
        self.assertEqual(res_now.status, "PASS")
        self.assertEqual(res_now.subledger_balance_base, "5500.00")
        self.assertEqual(res_now.gl_balance_base, "5500.00")

        # RL48 historical as_of Jan 31 = 8,000.00
        res_jan = reconcile_supplier_prepayments(self.ledger, as_of=date(2026, 1, 31))
        self.assertEqual(res_jan.status, "PASS")
        self.assertEqual(res_jan.subledger_balance_base, "8000.00")
        self.assertEqual(res_jan.gl_balance_base, "8000.00")

        # RL47 negative drift
        posted_entry(
            self.ledger,
            self.p2,
            date(2026, 2, 15),
            "auditor",
            "Unbacked prepayment debit",
            "ap_prepay",
            [
                (self.prepay_acc, Decimal("1500.00"), self.site.id, None),
                (self.bank_acc, Decimal("-1500.00"), self.site.id, None),
            ],
        )
        res_drift = reconcile_supplier_prepayments(self.ledger)
        self.assertEqual(res_drift.status, "FAIL")
        self.assertEqual(res_drift.variance_base, "-1500.00")

    def test_03_inv15_and_inv16_ifrs16_leases_and_rl47_drift(self):
        self._ensure_periods_and_accounts()
        from accounting.models import Ledger
        primary_ledger = Ledger.objects.order_by("id").first() or self.ledger
        self.p1, _ = Period.objects.get_or_create(ledger=primary_ledger, start=date(2026, 1, 1), defaults={"end": date(2026, 1, 31)})
        self.p2, _ = Period.objects.get_or_create(ledger=primary_ledger, start=date(2026, 2, 1), defaults={"end": date(2026, 2, 28)})
        self.ledger = primary_ledger
        self.bank_acc = Account.objects.filter(ledger=self.ledger, kind="asset", detail=True, control=False).first() or Account.objects.create(
            ledger=self.ledger, code="1110-LSE-BANK", name="Lease Bank", kind="asset", detail=True, control=False, active=True
        )
        contract = create_and_activate_lease(
            self.ledger.id,
            {
                "code": "LSE-DXB-01",
                "lessor_name": "Jebel Ali Logistics Park",
                "asset_description": "Warehouse Unit B4",
                "commencement_date": "2026-01-01",
                "term_months": 12,
                "monthly_payment": "10000.00",
                "annual_discount_rate": "0.0600",
                "site_id": self.site.id,
            },
            self.user,
            activate=True,
        )

        # At commencement (before installment runs)
        res_liab_0 = reconcile_ifrs16_lease_liability(self.ledger)
        res_rou_0 = reconcile_ifrs16_rou_asset(self.ledger)
        self.assertEqual(res_liab_0.status, "PASS")
        self.assertEqual(res_rou_0.status, "PASS")
        self.assertEqual(Decimal(res_liab_0.subledger_balance_base), contract.initial_lease_liability)
        self.assertEqual(Decimal(res_rou_0.subledger_balance_base), contract.initial_rou_asset)

        # Run Jan & Feb installments
        execute_period_lease_run(self.ledger.id, self.p1, self.user)
        execute_period_lease_run(self.ledger.id, self.p2, self.user)

        res_liab_feb = reconcile_ifrs16_lease_liability(self.ledger)
        res_rou_feb = reconcile_ifrs16_rou_asset(self.ledger)
        self.assertEqual(res_liab_feb.status, "PASS")
        self.assertEqual(res_rou_feb.status, "PASS")

        # RL48 historical as_of Jan 31
        res_liab_jan = reconcile_ifrs16_lease_liability(self.ledger, as_of=date(2026, 1, 31))
        res_rou_jan = reconcile_ifrs16_rou_asset(self.ledger, as_of=date(2026, 1, 31))
        self.assertEqual(res_liab_jan.status, "PASS")
        self.assertEqual(res_rou_jan.status, "PASS")
        self.assertNotEqual(res_liab_jan.subledger_balance_base, res_liab_feb.subledger_balance_base)

        # RL47 negative drift on LEASE-LIABILITY
        liab_acc = Account.objects.get(ledger=self.ledger, code="LEASE-LIABILITY")
        posted_entry(
            self.ledger,
            self.p2,
            date(2026, 2, 25),
            "auditor",
            "Unbacked lease liability adjustment",
            "ifrs16_lease",
            [
                (self.bank_acc, Decimal("3000.00"), None, None),
                (liab_acc, Decimal("-3000.00"), None, None),
            ],
        )
        res_drift = reconcile_ifrs16_lease_liability(self.ledger)
        self.assertEqual(res_drift.status, "FAIL")
        self.assertEqual(res_drift.variance_base, "-3000.00")
