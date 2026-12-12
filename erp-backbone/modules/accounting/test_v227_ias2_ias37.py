from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.apps import apps
from django.test import TestCase

from accounting.models import (
    Account,
    Entry,
    Ledger,
    Line,
    Period,
    Posting,
    ProvisionCase,
    ProvisionMovement,
    Rule,
    WarrantyAccrualRecord,
)
from accounting.prepayment_audit import evaluate_period_close_readiness
from accounting.provisions import (
    configure_warranty_policy,
    create_provision_case,
    record_provision_movement,
    release_expired_warranties,
)
from backbone.models import Site
from inventory.models import InventoryCostLayer, InventoryNRVValuationRun, Item, Unit
from inventory.valuation import consume_cost_layers, execute_period_nrv_run, preview_period_nrv, record_cost_layer
from sales.ledger import process_sales
from sales.models import Customer, Document, PostingEvent

User = get_user_model()


class Priority15IAS2IAS37Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(username="cfo_v227", email="cfo@example.com", password="pass")
        self.site = Site.objects.create(name="Dubai HQ", active=True)
        self.ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        if not self.ledger.activated_at:
            self.ledger.activated_at = "2026-01-01T00:00:00Z"
        self.ledger.cutoff = date(2026, 1, 1)
        self.ledger.save(update_fields=["activated_at", "cutoff"])
        self.period, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 12, 1),
            end=date(2026, 12, 31),
        )
        self.unit = Unit.objects.create(code="PCS", name="Pieces")
        self.item_fifo = Item.objects.create(
            code="ITM-FIFO", name="Industrial Valve", default_price=Decimal("200.00"), base_unit=self.unit
        )
        self.item_avco = Item.objects.create(
            code="ITM-AVCO", name="Pressure Transmitter", default_price=Decimal("150.00"), base_unit=self.unit
        )

    def test_ias2_fifo_and_avco_consumption(self):
        record_cost_layer(self.site, self.item_fifo, date(2026, 12, 1), Decimal("10"), Decimal("100.00"), "PO-1")
        record_cost_layer(self.site, self.item_fifo, date(2026, 12, 5), Decimal("10"), Decimal("130.00"), "PO-2")
        cogs_fifo = consume_cost_layers(self.site, self.item_fifo, Decimal("12"), method="FIFO")
        # 10 * 100 + 2 * 130 = 1260.00
        self.assertEqual(cogs_fifo, Decimal("1260.00"))
        rem_fifo = sum(
            l.qty_remaining for l in InventoryCostLayer.objects.filter(site=self.site, item=self.item_fifo)
        )
        self.assertEqual(rem_fifo, Decimal("8.0000"))

        record_cost_layer(self.site, self.item_avco, date(2026, 12, 1), Decimal("10"), Decimal("100.00"), "PO-3")
        record_cost_layer(self.site, self.item_avco, date(2026, 12, 5), Decimal("10"), Decimal("140.00"), "PO-4")
        # AVCO unit = (1000 + 1400) / 20 = 120.00 -> 5 * 120 = 600.00
        cogs_avco = consume_cost_layers(self.site, self.item_avco, Decimal("5"), method="AVCO")
        self.assertEqual(cogs_avco, Decimal("600.00"))

    def test_ias2_nrv_writedown_and_gate15(self):
        record_cost_layer(self.site, self.item_fifo, date(2026, 12, 2), Decimal("10"), Decimal("100.00"), "PO-10")
        # Before NRV run, Gate #15 should WARN
        rep_before = evaluate_period_close_readiness(apps, self.period)
        gate15_before = next(c for c in rep_before["checks"] if c["key"] == "unreconciled_inventory_nrv")
        self.assertEqual(gate15_before["status"], "WARN")

        # NRV = 85 - 5 = 80/unit vs cost 100/unit -> write-down = 10 * 20 = 200.00
        overrides = {
            str(self.item_fifo.id): {"estimated_selling_price": "85.00", "selling_costs": "5.00"}
        }
        prev = preview_period_nrv(self.ledger, self.period, site_id=self.site.id, nrv_overrides=overrides)
        self.assertEqual(prev["required_allowance_base"], "200.00")

        run = execute_period_nrv_run(
            self.ledger.id, self.period.id, self.user, site_id=self.site.id, nrv_overrides=overrides
        )
        self.assertEqual(run.status, InventoryNRVValuationRun.STATUS_POSTED)
        self.assertIsNotNone(run.entry_id)
        lines = list(Line.objects.filter(entry=run.entry))
        self.assertEqual(sum(l.amount for l in lines), Decimal("0.00"))

        rep_after = evaluate_period_close_readiness(apps, self.period)
        gate15_after = next(c for c in rep_after["checks"] if c["key"] == "unreconciled_inventory_nrv")
        self.assertEqual(gate15_after["status"], "PASS")

    def test_ias37_provisions_and_subsequent_movements(self):
        # Possible contingent liability -> no GL entry
        contingent = create_provision_case(
            self.ledger.id,
            "LEG-CONT-01",
            "Disputed Supplier Penalty",
            ProvisionCase.CAT_LEGAL,
            ProvisionCase.PROB_POSSIBLE,
            date(2026, 12, 10),
            Decimal("5000.00"),
            self.user,
        )
        self.assertIsNone(contingent.initial_entry_id)

        # Probable provision -> posts balanced GL entry
        legal = create_provision_case(
            self.ledger.id,
            "LEG-PROB-01",
            "Confirmed Legal Claim",
            ProvisionCase.CAT_LEGAL,
            ProvisionCase.PROB_PROBABLE,
            date(2026, 12, 10),
            Decimal("10000.00"),
            self.user,
        )
        self.assertIsNotNone(legal.initial_entry_id)

        # Utilize 6,000 and reverse remaining 4,000
        record_provision_movement(legal.id, date(2026, 12, 20), ProvisionMovement.TYPE_UTILIZATION, Decimal("6000.00"), self.user)
        record_provision_movement(legal.id, date(2026, 12, 28), ProvisionMovement.TYPE_REVERSAL, Decimal("4000.00"), self.user)
        legal.refresh_from_db()
        self.assertEqual(legal.remaining_balance_base, Decimal("0.00"))
        self.assertEqual(legal.status, ProvisionCase.STATUS_SETTLED)

    def test_automated_sales_warranty_and_expiry_release_gate16(self):
        ar_acc = Account.objects.create(ledger=self.ledger, code="AR-TRADE", name="Accounts Receivable", kind="asset", detail=True)
        rev_acc = Account.objects.create(ledger=self.ledger, code="REV-SALES", name="Sales Revenue", kind="revenue", detail=True)
        inv_acc = Account.objects.create(ledger=self.ledger, code="INV-ASSET", name="Inventory Asset", kind="asset", detail=True)
        var_acc = Account.objects.create(ledger=self.ledger, code="COGS-VAR", name="COGS Variance", kind="expense", detail=True)
        for rk in ("sale", "order", "delivery", "invoice", "receipt"):
            Rule.objects.update_or_create(
                ledger=self.ledger,
                kind=rk,
                defaults={
                    "inventory": inv_acc,
                    "revenue": rev_acc,
                    "offset": ar_acc,
                    "variance": var_acc,
                    "starts": date(2026, 1, 1),
                },
            )
        # Configure 3% warranty policy with 0-month window (expires immediately at invoice date for period-end release test)
        policy = configure_warranty_policy(
            self.ledger.id,
            "Standard Equipment Warranty",
            warranty_months=0,
            provision_rate_pct=Decimal("0.0300"),
            user=self.user,
            site_id=self.site.id,
        )
        customer = Customer.objects.create(code="CUST-01", name="Emirates Power Co")
        so = Document.objects.create(
            kind="order",
            site=self.site,
            customer=customer,
            date=date(2026, 12, 14),
            status="approved",
            currency="AED",
            exchange_rate=Decimal("1"),
            amount=Decimal("20000.00"),
            lines=[{"description": "Turbine Sensor", "quantity": "2", "price": "10000.00", "cost": "0"}],
            actor="cfo_v227",
        )
        inv = Document.objects.create(
            kind="invoice",
            source=so,
            site=self.site,
            customer=customer,
            date=date(2026, 12, 15),
            status="approved",
            currency="AED",
            exchange_rate=Decimal("1"),
            amount=Decimal("20000.00"),
            lines=[{"description": "Turbine Sensor", "quantity": "2", "price": "10000.00", "cost": "0"}],
            actor="cfo_v227",
        )
        order_rule = Rule.objects.get(ledger=self.ledger, kind="order")
        so_entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.period,
            date=date(2026, 12, 14),
            kind="order",
            rule=order_rule,
            created_by=self.user,
        )
        so_evt, _ = PostingEvent.objects.get_or_create(document=so)
        so_posting, _ = Posting.objects.get_or_create(
            ledger=self.ledger,
            sale=so_evt,
            defaults={"state": "posted", "entry": so_entry},
        )
        if so_posting.entry_id is None:
            so_posting.state = "posted"
            so_posting.entry = so_entry
            so_posting.save(update_fields=["state", "entry"])

        sale_evt, _ = PostingEvent.objects.get_or_create(document=inv)
        posting, _ = Posting.objects.get_or_create(ledger=self.ledger, sale=sale_evt, defaults={"state": "pending"})
        process_sales(posting, self.user, date(2026, 12, 15), "Sales Invoice GL Posting")
        posting.refresh_from_db()
        self.assertEqual(posting.state, "posted", f"Posting stayed {posting.state}: {posting.error}")

        # Verify automated warranty accrual = 3% of 20,000 = 600.00
        accrual = WarrantyAccrualRecord.objects.get(ledger=self.ledger, invoice_ref=inv.number)
        self.assertEqual(accrual.accrued_amount_base, Decimal("600.00"))
        self.assertEqual(accrual.status, WarrantyAccrualRecord.STATUS_ACTIVE)

        # Gate #16 should WARN because expired warranty has not yet been released
        rep_before = evaluate_period_close_readiness(apps, self.period)
        gate16_before = next(c for c in rep_before["checks"] if c["key"] == "unreviewed_period_provisions")
        self.assertEqual(gate16_before["status"], "WARN")

        # Release expired warranties
        rel_res = release_expired_warranties(self.ledger.id, self.period.id, self.user)
        self.assertEqual(rel_res["released_records_count"], 1)
        self.assertEqual(rel_res["total_released_base"], "600.00")

        rep_after = evaluate_period_close_readiness(apps, self.period)
        gate16_after = next(c for c in rep_after["checks"] if c["key"] == "unreviewed_period_provisions")
        self.assertEqual(gate16_after["status"], "PASS")
