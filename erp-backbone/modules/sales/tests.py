from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from importlib import import_module
from threading import Barrier

from django.apps import apps
from django.db import connections
from django.test import Client, TransactionTestCase
from django.utils import timezone

from accounting.models import Posting
from backbone.models import ModuleState
from inventory.models import Item, Location, Movement, Position, Unit, Warehouse
from purchasing.test_orders import PurchaseOrderFixture


class SalesTests(PurchaseOrderFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        for module in ("inventory", "accounting", "sales", "customers"):
            ModuleState.objects.update_or_create(module_id=module, defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0004_sales_rules").seed_sales(apps, editor)
        self.today = timezone.now().date()
        self.date = self.today.isoformat()
        self.period = self.post("/api/accounting/periods", {"start": self.today.replace(day=1).isoformat()}).json()["id"]
        path = "/api/accounting/cutover"
        token = self.post(path, {"cutoff": self.date}).json()["token"]
        self.assertEqual(self.post(path, {"cutoff": self.date, "token": token}).status_code, 201)
        unit, _ = Unit.objects.get_or_create(code="PC", defaults={"name": "Piece"})
        self.item = Item.objects.create(code="SEAL", name="Seal", base_unit=unit)
        self.location = Location.objects.create(code="A1", name="Shelf", warehouse=Warehouse.objects.create(
            site=self.east, code="WH", name="Main"))
        opened = self.post("/api/inventory/opening", {"site_id": self.east.pk, "lines": [
            {"item_id": self.item.pk, "location_id": self.location.pk, "quantity": "10", "unit_cost": "65"}]},
            HTTP_IDEMPOTENCY_KEY="stock")
        self.assertEqual(opened.status_code, 201, opened.content)
        self.customer = self.post("/api/sales/customers", {"code": "ACME", "name": "ACME", "terms": 30}).json()["id"]

    def make(self, kind, key, *, client=None, **values):
        return self.post("/api/sales/documents", {"kind": kind, "date": self.date, **values},
                         client, HTTP_IDEMPOTENCY_KEY=key)

    def action(self, row, action):
        result = self.patch(f"/api/sales/documents/{row['id']}", {"revision": row["revision"], "action": action})
        self.assertEqual(result.status_code, 200, result.content)
        return result.json()

    def order(self, key, qty="10"):
        quote = self.make("quote", key + "-q", site_id=self.east.pk, customer_id=self.customer,
            expires=(self.today + timedelta(days=10)).isoformat(),
            lines=[{"item_id": self.item.pk, "quantity": qty, "price": "100"}])
        self.assertEqual(quote.status_code, 201, quote.content)
        accepted = self.action(self.action(quote.json(), "send"), "accept")
        order = self.make("order", key + "-o", source_id=accepted["id"])
        self.assertEqual(order.status_code, 201, order.content)
        return self.action(order.json(), "confirm")

    def dispatch(self, row, qty, key, client=None):
        return self.make("delivery", key, client=client, source_id=row["id"],
            lines=[{"line_id": 1, "quantity": qty, "location_id": self.location.pk}])

    def child(self, kind, source, qty, key, **extra):
        response = self.make(kind, key, source_id=source["id"], lines=[{"line_id": 1, "quantity": qty}], **extra)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def amounts(self, row):
        return dict(Posting.objects.get(sale__document_id=row["id"]).entry.lines.values_list("account__code", "amount"))

    def test_partial_sales_accounting_and_credit_return(self):
        order = self.order("a")
        shipped = self.dispatch(order, "6", "ship")
        self.assertEqual(shipped.status_code, 201, shipped.content)
        delivery = shipped.json()
        self.assertEqual(self.dispatch(order, "6", "ship").json(), delivery)
        self.assertEqual(self.amounts(delivery), {"SALES-UNB": 600, "SALES-REV": -600, "SALES-COGS": 390, "1200": -390})
        inbox = "/api/inbox?kind=sales&action=invoice"
        self.assertEqual(self.client.get(inbox).json()["items"][0]["remaining"], "6.000")
        invoice = self.child("invoice", delivery, "4", "invoice")
        self.assertEqual(self.client.get(inbox).json()["items"][0]["remaining"], "2.000")
        self.assertEqual(self.amounts(invoice), {"SALES-AR": 400, "SALES-UNB": -400})
        self.assertContains(self.client.get(f"/sales/print/{invoice['id']}"), "ACME")
        invalid = self.make("invoice", "duplicate", source_id=delivery["id"], lines=[{"line_id": 1, "quantity": "3"}])
        self.assertEqual(invalid.json()["error"], "sales_invoice_excess")
        paid = self.make("receipt", "receipt", source_id=invoice["id"], lines=[{"invoice_id": invoice["id"], "amount": "150"}])
        self.assertEqual(paid.status_code, 201, paid.content)
        self.assertEqual(self.amounts(paid.json()), {"1100": 150, "SALES-AR": -150})
        self.assertEqual(self.client.get("/api/sales/aging").json()["items"][0]["outstanding"], "250.00")
        credit = self.child("credit", invoice, "1", "credit", reason="Return accepted")
        self.assertEqual(self.amounts(credit), {"SALES-REV": 100, "SALES-AR": -100})
        self.assertEqual(Position.objects.get(item=self.item).quantity, 4)
        returned = self.child("return", credit, "1", "return", reason="Received")
        self.assertEqual(self.amounts(returned), {"1200": 65, "SALES-COGS": -65})
        unbilled = self.child("return", delivery, "1", "unbilled", reason="Received before invoice")
        self.assertEqual(self.amounts(unbilled), {"1200": 65, "SALES-COGS": -65, "SALES-REV": 100, "SALES-UNB": -100})
        self.assertEqual(Position.objects.get(item=self.item).quantity, 6)
        self.assertEqual(self.client.get("/api/sales/aging").json()["items"][0]["outstanding"], "150.00")
        self.assertEqual(self.outside.get(f"/api/sales/documents/{invoice['id']}").status_code, 404)

    def test_cost_center_on_cost_and_original_return(self):
        center = self.post("/api/budgeting/centers", {"site_id": self.east.pk, "code": "SALES", "name": "Sales"},
                           HTTP_IDEMPOTENCY_KEY="center").json()
        row = self.order("budget")
        path = f"/api/sales/documents/{row['id']}"
        assigned = self.patch(path, {"action": "cost_center", "revision": row["revision"], "cost_center_id": center["id"]})
        self.assertEqual(assigned.status_code, 200, assigned.content)
        shipment = self.dispatch(row, "2", "budget-shipment")
        self.assertEqual(shipment.status_code, 201, shipment.content)
        self.assertEqual(self.patch(path, {"action": "cost_center", "revision": assigned.json()["revision"],
                                          "cost_center_id": None}).status_code, 409)
        returned = self.child("return", shipment.json(), "1", "budget-return", reason="Returned")
        for doc, amount in ((shipment.json(), 130), (returned, -65)):
            posting = Posting.objects.get(sale__document_id=doc["id"])
            line = posting.entry.lines.get(account__code="SALES-COGS")
            self.assertEqual((line.cost_center_id, line.amount), (center["id"], amount))

    def test_concurrent_delivery_never_makes_stock_negative(self):
        orders = [self.order(key, "7") for key in ("one", "two")]
        barrier = Barrier(2)

        def deliver(index):
            try:
                client = Client()
                client.cookies = self.client.cookies.copy()
                barrier.wait(timeout=10)
                result = self.dispatch(orders[index], "7", f"shipment-{index}", client)
                return result.status_code, result.json()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(deliver, (0, 1)))
        self.assertEqual(sorted(status for status, _ in results), [201, 409])
        self.assertEqual(next(data["error"] for status, data in results if status == 409), "insufficient_stock")
        self.assertEqual(Position.objects.get(item=self.item).quantity, Decimal("3"))
        self.assertEqual(Movement.objects.filter(kind="sale").count(), 1)
        self.assertEqual(Posting.objects.filter(sale__document__kind="delivery", state="posted").count(), 1)

    def test_closed_period_and_dependent_posting_retry(self):
        self.assertEqual(self.post(f"/api/accounting/periods/{self.period}/close", {"acknowledge_warnings": True, "reason": "Closed period retry test"}).status_code, 200)
        shipped = self.dispatch(self.order("closed", "2"), "2", "closed-delivery").json()
        self.assertEqual(shipped["posting"]["error"], "finance_period_closed")
        billed = self.child("invoice", shipped, "2", "closed-invoice")
        self.assertEqual(billed["posting"]["error"], "finance_sales_source_pending")
        month = self.today.replace(day=28) + timedelta(days=4)
        later = month.replace(day=1).isoformat()
        self.assertEqual(self.post("/api/accounting/periods", {"start": later}).status_code, 201)
        for doc in (shipped, billed):
            posting = Posting.objects.get(sale__document_id=doc["id"])
            result = self.post(f"/api/accounting/postings/{posting.pk}/retry", {"date": later, "reason": "Late"})
            self.assertEqual(result.json()["state"], "posted", result.content)
            self.assertEqual(result.json()["sale_id"], doc["id"])
            self.assertEqual(self.post(f"/api/accounting/postings/{posting.pk}/retry", {}).json()["entry_id"],
                             result.json()["entry_id"])

    def test_audit_deleted_customer_location_and_inactive_site_guards(self):
        from backbone.models import Site
        from sales.models import Customer

        del_cust = Customer.objects.create(code="DEL-CUST", name="Deleted Cust", active=True, is_deleted=True)
        res_q = self.make(
            "quote", "audit-del-cust-q", site_id=self.east.pk, customer_id=del_cust.pk,
            expires=(self.today + timedelta(days=5)).isoformat(),
            lines=[{"item_id": self.item.pk, "quantity": "1", "price": "100"}],
        )
        self.assertEqual(res_q.status_code, 400)

        # Inactive location rejected in delivery
        order = self.order("audit-loc", qty="2")
        Location.objects.filter(pk=self.location.pk).update(active=False)
        try:
            res_del = self.dispatch(order, "1", "audit-loc-del")
            self.assertEqual(res_del.status_code, 400)
            self.assertEqual(res_del.json()["error"], "invalid_location")
        finally:
            Location.objects.filter(pk=self.location.pk).update(active=True)

        # Inactive site rejected on document PATCH
        Site.objects.filter(pk=self.east.pk).update(active=False)
        try:
            res_patch = self.patch(f"/api/sales/documents/{order['id']}", {"revision": order["revision"], "action": "cancel", "reason": "test"})
            self.assertIn(res_patch.status_code, (403, 409))
        finally:
            Site.objects.filter(pk=self.east.pk).update(active=True)

    def test_multi_currency_ar_flow_and_realized_fx_gain_loss(self):
        from accounting.models import Currency, Entry, ExchangeRate, Ledger
        from sales.models import Document

        ledger = Ledger.objects.first()
        Currency.objects.update_or_create(code="USD", defaults={"name": "US Dollar", "active": True})
        ExchangeRate.objects.create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=self.today, rate=Decimal("3.67000000"), source="manual",
        )

        # Quote -> Order -> Delivery -> Invoice in USD (100 USD @ 3.67 = 367.00 AED)
        quote = self.make(
            "quote", "fx-q-1", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", expires=(self.today + timedelta(days=10)).isoformat(),
            lines=[{"item_id": self.item.pk, "quantity": "1", "price": "100"}],
        )
        self.assertEqual(quote.status_code, 201, quote.content)
        self.assertEqual(quote.json()["currency"], "USD")
        self.assertEqual(Decimal(quote.json()["exchange_rate"]), Decimal("3.67000000"))

        accepted = self.action(self.action(quote.json(), "send"), "accept")
        order = self.action(self.make("order", "fx-o-1", source_id=accepted["id"]).json(), "confirm")
        shipped = self.dispatch(order, "1", "fx-d-1").json()
        billed = self.child("invoice", shipped, "1", "fx-i-1")
        self.assertEqual(billed["currency"], "USD")
        self.assertEqual(Decimal(billed["amount"]), Decimal("100.00"))

        inv_posting = Posting.objects.get(sale__document_id=billed["id"])
        self.assertEqual(inv_posting.state, "posted", f"error={inv_posting.error!r}")
        self.assertEqual(inv_posting.state, "posted")
        inv_lines = list(inv_posting.entry.lines.select_related("account"))
        ar_line = next(ln for ln in inv_lines if ln.amount > 0)
        self.assertEqual(ar_line.amount, Decimal("367.00"))
        self.assertEqual(ar_line.transaction_amount, Decimal("100.00"))

        # Receipt settled at 3.70 AED/USD -> 370.00 AED cash vs 367.00 AED AR => +3.00 AED Realized FX Gain
        from accounting.models import Account
        for code, name in (("FX-REALIZED", "Realized FX Gain/Loss"), ("FX-UNREALIZED", "Unrealized FX Gain/Loss")):
            Account.objects.get_or_create(
                ledger=ledger, code=code,
                defaults={"name": name, "kind": "expense", "active": True, "detail": True, "control": True},
            )

        receipt_res = self.make(
            "receipt", "fx-r-1", source_id=billed["id"],
            currency="USD", exchange_rate="3.70000000",
            lines=[{"invoice_id": billed["id"], "amount": "100"}],
        )
        self.assertEqual(receipt_res.status_code, 201, receipt_res.content)
        rec_posting = Posting.objects.get(sale__document_id=receipt_res.json()["id"])
        self.assertEqual(rec_posting.state, "posted", f"error={rec_posting.error!r}")
        rec_lines = list(rec_posting.entry.lines.select_related("account"))
        cash_line = next(ln for ln in rec_lines if ln.amount > 0)
        fx_line = next(ln for ln in rec_lines if ln.account.code == "FX-REALIZED")
        self.assertEqual(cash_line.amount, Decimal("370.00"))
        self.assertEqual(cash_line.transaction_amount, Decimal("100.00"))
        self.assertEqual(fx_line.amount, Decimal("-3.00"))

        # Currency mismatch on receipt allocation must be rejected
        bad_rec = self.make(
            "receipt", "fx-r-mismatch", source_id=billed["id"],
            currency="AED",
            lines=[{"invoice_id": billed["id"], "amount": "100"}],
        )
        self.assertEqual(bad_rec.status_code, 409)
        self.assertEqual(bad_rec.json()["error"], "sales_invalid_allocation")

    def test_ias21_ar_period_end_unrealized_fx_revaluation(self):
        from accounting.models import Currency, Entry, ExchangeRate, Ledger

        ledger = Ledger.objects.first()
        Currency.objects.update_or_create(code="USD", defaults={"name": "US Dollar", "active": True})
        ExchangeRate.objects.create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=self.today, rate=Decimal("3.67000000"), source="manual",
        )

        # Create open 200 USD invoice @ 3.67 = 734.00 AED
        quote = self.make(
            "quote", "reval-q", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", expires=(self.today + timedelta(days=10)).isoformat(),
            lines=[{"item_id": self.item.pk, "quantity": "2", "price": "100"}],
        )
        accepted = self.action(self.action(quote.json(), "send"), "accept")
        order = self.action(self.make("order", "reval-o", source_id=accepted["id"]).json(), "confirm")
        shipped = self.dispatch(order, "2", "reval-d").json()
        billed = self.child("invoice", shipped, "2", "reval-i")

        # Update period-end closing rate to 3.72 AED/USD (200 * 3.72 = 744.00 -> +10.00 AED unrealized gain)
        from accounting.models import Account
        for code, name in (("FX-REALIZED", "Realized FX Gain/Loss"), ("FX-UNREALIZED", "Unrealized FX Gain/Loss")):
            Account.objects.get_or_create(
                ledger=ledger, code=code,
                defaults={"name": name, "kind": "expense", "active": True, "detail": True, "control": True},
            )

        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=self.today, rate_type=ExchangeRate.RateType.CLOSING,
            defaults={"rate": Decimal("3.72000000")},
        )

        preview = self.post("/api/accounting/revalue-fx", {"as_of_date": self.date, "dry_run": True})
        self.assertEqual(preview.status_code, 200, preview.content)
        self.assertEqual(Decimal(preview.json()["total_unrealized_fx_diff"]), Decimal("10.00"))

        executed = self.post("/api/accounting/revalue-fx", {"as_of_date": self.date, "dry_run": False})
        self.assertEqual(executed.status_code, 200, executed.content)
        self.assertEqual(Decimal(executed.json()["total_unrealized_fx_diff"]), Decimal("10.00"))
        entry_id = executed.json()["entry_id"]
        fx_unrel = Entry.objects.get(pk=entry_id).lines.get(account__code="FX-UNREALIZED")
        self.assertEqual(fx_unrel.amount, Decimal("-10.00"))

        # Re-running at the same rate produces zero delta (idempotent)
        again = self.post("/api/accounting/revalue-fx", {"as_of_date": self.date, "dry_run": False})
        self.assertEqual(again.status_code, 409, again.content)
        self.assertEqual(again.json().get("error"), "finance_fx_revaluation_already_posted")

    def test_credit_note_realized_fx_and_multiple_partial_payments_clamping(self):
        from accounting.models import Account, Currency, ExchangeRate, Ledger, Posting

        ledger = Ledger.objects.first()
        Currency.objects.update_or_create(
            code="USD",
            defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True},
        )
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=self.today, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.67000000")},
        )
        for code, name in (("FX-REALIZED", "Realized FX Gain/Loss"), ("FX-UNREALIZED", "Unrealized FX Gain/Loss")):
            Account.objects.get_or_create(
                ledger=ledger, code=code,
                defaults={"name": name, "kind": "expense", "active": True, "detail": True, "control": True},
            )

        # 1. Invoice 1,000 USD @ 3.67 = 3,670.00 AED
        quote = self.make(
            "quote", "cn-fx-q", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", expires=(self.today + timedelta(days=10)).isoformat(),
            lines=[{"item_id": self.item.pk, "quantity": "10", "price": "100"}],
        )
        accepted = self.action(self.action(quote.json(), "send"), "accept")
        order = self.action(self.make("order", "cn-fx-o", source_id=accepted["id"]).json(), "confirm")
        shipped = self.dispatch(order, "10", "cn-fx-d").json()
        billed = self.child("invoice", shipped, "10", "cn-fx-i")

        # 2. Credit note for 5 units (500 USD) @ 3.70 = 1,850.00 AED vs 1,835.00 AED original revenue
        # Expected: Dr Revenue 1,835.00, Cr AR -1,850.00, Dr FX-REALIZED +15.00
        cn_doc = self.child(
            "credit", billed, "5", "cn-fx-c1",
            exchange_rate="3.70000000",
            reason="Damaged batch FX adjustment",
        )
        self.assertEqual(Decimal(cn_doc["exchange_rate"]), Decimal("3.70000000"))
        cn_posting = Posting.objects.get(sale__document_id=cn_doc["id"])
        self.assertEqual(cn_posting.state, "posted", f"error={cn_posting.error!r}")
        cn_lines = list(cn_posting.entry.lines.select_related("account"))
        rev_line = next(ln for ln in cn_lines if ln.account.kind == "revenue")
        ar_line = next(ln for ln in cn_lines if ln.account.kind == "asset")
        fx_line = next(ln for ln in cn_lines if ln.account.code == "FX-REALIZED")
        self.assertEqual(rev_line.amount, Decimal("1835.00"))
        self.assertEqual(ar_line.amount, Decimal("-1850.00"))
        self.assertEqual(fx_line.amount, Decimal("15.00"))

        # 3. Settle remaining 500 USD in two partial receipts @ 3.675 to verify base AR residual clamping
        rec1 = self.make(
            "receipt", "cn-fx-r1", source_id=billed["id"],
            currency="USD", exchange_rate="3.67500000",
            lines=[{"invoice_id": billed["id"], "amount": "333.33"}],
        )
        self.assertEqual(rec1.status_code, 201, rec1.content)
        rec2 = self.make(
            "receipt", "cn-fx-r2", source_id=billed["id"],
            currency="USD", exchange_rate="3.67500000",
            lines=[{"invoice_id": billed["id"], "amount": "166.67"}],
        )
        self.assertEqual(rec2.status_code, 201, rec2.content)
        r2_posting = Posting.objects.get(sale__document_id=rec2.json()["id"])
        r2_ar = next(ln for ln in r2_posting.entry.lines.select_related("account") if ln.account.code == "SALES-AR")
        # Total AR base settled across credit (1850.00) + rec1 (1223.32) + rec2 must equal 3670.00 exactly
        r1_posting = Posting.objects.get(sale__document_id=rec1.json()["id"])
        r1_ar = next(ln for ln in r1_posting.entry.lines.select_related("account") if ln.account.code == "SALES-AR")
        self.assertEqual(ar_line.amount + r1_ar.amount + r2_ar.amount, Decimal("-3670.00"))


    def test_customer_prepayment_ias21_non_monetary_netting(self):
        from accounting.models import Account, Currency, ExchangeRate, Ledger, Posting

        ledger = Ledger.objects.first()
        Currency.objects.update_or_create(
            code="USD",
            defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True},
        )
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=self.today, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.70000000")},
        )
        Account.objects.get_or_create(
            ledger=ledger, code="FX-REALIZED",
            defaults={"name": "Realized FX Gain/Loss", "kind": "expense", "active": True, "detail": True, "control": True},
        )

        # 1. Receive customer prepayment of 600 USD @ historical rate 3.65 = 2,190.00 AED
        dep_res = self.make(
            "prepayment", "cust-prepay-1", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", exchange_rate="3.65000000", amount="600.00",
            reason="Advance deposit on order",
        )
        self.assertEqual(dep_res.status_code, 201, dep_res.content)
        dep = dep_res.json()
        dep_posting = Posting.objects.get(sale__document_id=dep["id"])
        self.assertEqual(dep_posting.state, "posted", f"error={dep_posting.error!r}")
        dep_lines = {ln.account.code: ln.amount for ln in dep_posting.entry.lines.select_related("account")}
        self.assertEqual(dep_lines["1100"], Decimal("2190.00"))
        self.assertEqual(dep_lines["SALES-PREPAY"], Decimal("-2190.00"))

        # 2. Issue sales invoice for 1,000 USD @ 3.70 = 3,700.00 AED
        quote = self.make(
            "quote", "cust-prepay-q", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", expires=(self.today + timedelta(days=10)).isoformat(),
            lines=[{"item_id": self.item.pk, "quantity": "10", "price": "100"}],
        )
        accepted = self.action(self.action(quote.json(), "send"), "accept")
        order = self.action(self.make("order", "cust-prepay-o", source_id=accepted["id"]).json(), "confirm")
        shipped = self.dispatch(order, "10", "cust-prepay-d").json()
        billed = self.child("invoice", shipped, "10", "cust-prepay-i")

        # 3. Apply 600 USD prepayment to invoice -> IAS 21.16: settled at historical rate 3.65, ZERO FX-REALIZED
        apply_res = self.make(
            "prepay_apply", "cust-prepay-apply-1", source_id=dep["id"],
            lines=[{"invoice_id": billed["id"], "amount": "600.00"}],
            reason="Net customer deposit against invoice",
        )
        self.assertEqual(apply_res.status_code, 201, apply_res.content)
        app_posting = Posting.objects.get(sale__document_id=apply_res.json()["id"])
        self.assertEqual(app_posting.state, "posted", f"error={app_posting.error!r}")
        app_lines = {ln.account.code: ln.amount for ln in app_posting.entry.lines.select_related("account")}
        self.assertEqual(app_lines["SALES-PREPAY"], Decimal("2190.00"))
        self.assertEqual(app_lines["SALES-AR"], Decimal("-2190.00"))
        self.assertNotIn("FX-REALIZED", app_lines)

        # 4. Over-applying remaining prepayment balance is rejected
        over_res = self.make(
            "prepay_apply", "cust-prepay-apply-over", source_id=dep["id"],
            lines=[{"invoice_id": billed["id"], "amount": "1.00"}],
        )
        self.assertEqual(over_res.status_code, 409)

    def test_ifric22_full_lifecycle_zero_orphan_invariant(self):
        """IFRIC 22 Zero-Orphan Invariant: 100% covered prepayment + invoice at different rate closes AR to 0.00 AED & 0.00 FC."""
        from accounting.models import Account, Currency, ExchangeRate, Ledger
        Currency.objects.update_or_create(code="USD", defaults={"name": "US Dollar", "active": True})
        ledger = Ledger.objects.first()
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=self.today, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.70000000")},
        )
        Account.objects.get_or_create(
            ledger=ledger, code="FX-REALIZED",
            defaults={"name": "Realized FX Gain/Loss", "kind": "expense", "active": True, "detail": True, "control": True},
        )
        dep_res = self.make(
            "prepayment", "inv-ar-dep-1", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", exchange_rate="3.67000000", amount="1000.00",
            reason="100% advance payment IFRIC 22",
        )
        self.assertEqual(dep_res.status_code, 201, dep_res.content)
        dep = dep_res.json()

        quote = self.make(
            "quote", "inv-ar-q-1", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", expires=(self.today + timedelta(days=10)).isoformat(),
            lines=[{"item_id": self.item.pk, "quantity": "10", "price": "100"}],
        )
        accepted = self.action(self.action(quote.json(), "send"), "accept")
        order = self.action(self.make("order", "inv-ar-o-1", source_id=accepted["id"]).json(), "confirm")
        shipped = self.dispatch(order, "10", "inv-ar-d-1").json()
        billed = self.child("invoice", shipped, "10", "inv-ar-i-1")

        # Invoice AR carrying amount must equal 3,670.00 AED (IFRIC 22 historical rate 3.67)
        inv_posting = Posting.objects.get(sale__document_id=billed["id"])
        inv_ar = next(ln.amount for ln in inv_posting.entry.lines.select_related("account") if ln.account.code == "SALES-AR")
        self.assertEqual(inv_ar, Decimal("3670.00"))

        app_res = self.make(
            "prepay_apply", "inv-ar-app-1", source_id=dep["id"],
            lines=[{"invoice_id": billed["id"], "amount": "1000.00"}],
        )
        self.assertEqual(app_res.status_code, 201, app_res.content)

        # Verify SALES-AR and SALES-PREPAY both close to 0.00 AED and 0.00 USD
        from accounting.models import Line
        ar_net = sum((ln.amount for ln in Line.objects.filter(account__code="SALES-AR")), Decimal("0.00"))
        ar_tx_net = sum((ln.transaction_amount for ln in Line.objects.filter(account__code="SALES-AR")), Decimal("0.00"))
        prep_net = sum((ln.amount for ln in Line.objects.filter(account__code="SALES-PREPAY")), Decimal("0.00"))
        self.assertEqual(ar_net, Decimal("0.00"))
        self.assertEqual(ar_tx_net, Decimal("0.00"))
        self.assertEqual(prep_net, Decimal("0.00"))

    def test_v220_ar_two_invoices_one_prepayment_before_apply_both_orders(self):
        """IFRIC 22 v2.20 AR: Order-dedicated customer prepayment is never double-consumed across two invoices posted before apply."""
        from accounting.models import Account, Currency, ExchangeRate, Ledger, Posting
        from sales.models import CustomerPrepaymentAllocation, Document

        Currency.objects.update_or_create(code="USD", defaults={"name": "US Dollar", "active": True})
        ledger = Ledger.objects.first()
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=self.today, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.70000000")},
        )
        Account.objects.get_or_create(
            ledger=ledger, code="FX-REALIZED",
            defaults={"name": "Realized FX Gain/Loss", "kind": "expense", "active": True, "detail": True, "control": True},
        )

        def _make_order_to_delivery(tag):
            q = self.make(
                "quote", f"ar-v220-q-{tag}", site_id=self.east.pk, customer_id=self.customer,
                currency="USD", expires=(self.today + timedelta(days=10)).isoformat(),
                lines=[{"item_id": self.item.pk, "quantity": "2", "price": "500"}],
            )
            self.assertEqual(q.status_code, 201, q.content)
            acc = self.action(self.action(q.json(), "send"), "accept")
            ord_doc = self.action(self.make("order", f"ar-v220-o-{tag}", source_id=acc["id"]).json(), "confirm")
            deliv_res = self.dispatch(ord_doc, "2", f"ar-v220-d-{tag}")
            self.assertEqual(deliv_res.status_code, 201, deliv_res.content)
            return ord_doc, deliv_res.json()

        ord_a, deliv_a = _make_order_to_delivery("a")
        ord_b, deliv_b = _make_order_to_delivery("b")

        dep_res = self.make(
            "prepayment", "ar-v220-dep-a", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", exchange_rate="3.67000000", amount="1000.00",
            reason="Order A advance deposit",
        )
        self.assertEqual(dep_res.status_code, 201, dep_res.content)
        dep_a_id = dep_res.json()["id"]
        Document.objects.filter(pk=dep_a_id).update(order_id=ord_a["id"])

        # Post Invoice A then Invoice B before prepay_apply -> A = 3,670.00 AED, B = 3,700.00 AED
        inv_a = self.child("invoice", deliv_a, "2", "ar-v220-inv-a")
        inv_b = self.child("invoice", deliv_b, "2", "ar-v220-inv-b")

        ar_a = next(
            ln.amount for ln in Posting.objects.get(sale__document_id=inv_a["id"]).entry.lines.select_related("account")
            if ln.account.code == "SALES-AR"
        )
        ar_b = next(
            ln.amount for ln in Posting.objects.get(sale__document_id=inv_b["id"]).entry.lines.select_related("account")
            if ln.account.code == "SALES-AR"
        )
        self.assertEqual(ar_a, Decimal("3670.00"))
        self.assertEqual(ar_b, Decimal("3700.00"))
        self.assertEqual(CustomerPrepaymentAllocation.objects.filter(prepayment_id=dep_a_id, invoice_id=inv_a["id"]).count(), 1)
        self.assertEqual(CustomerPrepaymentAllocation.objects.filter(prepayment_id=dep_a_id, invoice_id=inv_b["id"]).count(), 0)

        # Reverse sequence: Order C & Order D where D is invoiced FIRST, then C -> D = 3,700.00, C = 3,670.00
        ord_c, deliv_c = _make_order_to_delivery("c")
        ord_d, deliv_d = _make_order_to_delivery("d")
        dep_c_res = self.make(
            "prepayment", "ar-v220-dep-c", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", exchange_rate="3.67000000", amount="1000.00",
            reason="Order C advance deposit",
        )
        self.assertEqual(dep_c_res.status_code, 201, dep_c_res.content)
        dep_c_id = dep_c_res.json()["id"]
        Document.objects.filter(pk=dep_c_id).update(order_id=ord_c["id"])

        inv_d = self.child("invoice", deliv_d, "2", "ar-v220-inv-d")
        inv_c = self.child("invoice", deliv_c, "2", "ar-v220-inv-c")

        ar_d = next(
            ln.amount for ln in Posting.objects.get(sale__document_id=inv_d["id"]).entry.lines.select_related("account")
            if ln.account.code == "SALES-AR"
        )
        ar_c = next(
            ln.amount for ln in Posting.objects.get(sale__document_id=inv_c["id"]).entry.lines.select_related("account")
            if ln.account.code == "SALES-AR"
        )
        self.assertEqual(ar_d, Decimal("3700.00"))
        self.assertEqual(ar_c, Decimal("3670.00"))
        self.assertEqual(CustomerPrepaymentAllocation.objects.filter(prepayment_id=dep_c_id, invoice_id=inv_c["id"]).count(), 1)
        self.assertEqual(CustomerPrepaymentAllocation.objects.filter(prepayment_id=dep_c_id, invoice_id=inv_d["id"]).count(), 0)
    def test_v2202_customer_partial_apply_preserves_remaining_reservation(self):
        """v2.20.2: Partially applying a reserved customer prepayment keeps the unapplied remainder reserved for Invoice A."""
        from accounting.models import Account, Currency, ExchangeRate, Ledger
        from sales.models import CustomerPrepaymentAllocation, Document

        Currency.objects.update_or_create(code="USD", defaults={"name": "US Dollar", "active": True})
        ledger = Ledger.objects.first()
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=self.today, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.70000000")},
        )
        Account.objects.get_or_create(
            ledger=ledger, code="FX-REALIZED",
            defaults={"name": "Realized FX Gain/Loss", "kind": "expense", "active": True, "detail": True, "control": True},
        )

        def _make_inv(tag, qty, price="100"):
            q = self.make(
                "quote", f"ar-v2202-q-{tag}", site_id=self.east.pk, customer_id=self.customer,
                currency="USD", expires=(self.today + timedelta(days=10)).isoformat(),
                lines=[{"item_id": self.item.pk, "quantity": qty, "price": price}],
            )
            acc = self.action(self.action(q.json(), "send"), "accept")
            ord_doc = self.action(self.make("order", f"ar-v2202-o-{tag}", source_id=acc["id"], currency="USD").json(), "confirm")
            deliv = self.dispatch(ord_doc, qty, f"ar-v2202-d-{tag}").json()
            return self.child("invoice", deliv, qty, f"ar-v2202-inv-{tag}")

        dep_res = self.make(
            "prepayment", "ar-v2202-dep", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", exchange_rate="3.67000000", amount="1000.00",
            reason="General customer advance $1000",
        )
        self.assertEqual(dep_res.status_code, 201, dep_res.content)
        dep_id = dep_res.json()["id"]

        # Invoice A for $600 -> reserves $600 of the $1000 deposit
        inv_a = _make_inv("a", "2", "300")
        alloc = CustomerPrepaymentAllocation.objects.get(prepayment_id=dep_id, invoice_id=inv_a["id"])
        self.assertEqual(alloc.transaction_amount, Decimal("600.00"))
        self.assertEqual(alloc.status, CustomerPrepaymentAllocation.Status.RESERVED)

        # Partially apply $100 to Invoice A -> $500 must remain reserved for Invoice A
        app_a = self.make(
            "prepay_apply", "ar-v2202-app-a1", site_id=self.east.pk, customer_id=self.customer,
            source_id=dep_id, currency="USD",
            lines=[{"invoice_id": inv_a["id"], "amount": "100.00"}],
        )
        self.assertEqual(app_a.status_code, 201, app_a.content)
        alloc.refresh_from_db()
        self.assertEqual(alloc.status, CustomerPrepaymentAllocation.Status.RESERVED)
        self.assertEqual(alloc.consumed_transaction_amount, Decimal("100.00"))
        self.assertEqual(alloc.remaining_reserved_transaction_amount, Decimal("500.00"))

        # Invoice B for $450 (created without reservation)
        Document.objects.filter(pk=dep_id).update(order_id=inv_a["order_id"])
        inv_b = _make_inv("b", "2", "225")

        # Attempting to apply $450 to Invoice B must fail posting (sales_prepayment_insufficient) because $500 is still reserved for A
        app_b_fail = self.make(
            "prepay_apply", "ar-v2202-app-b-fail", site_id=self.east.pk, customer_id=self.customer,
            source_id=dep_id, currency="USD",
            lines=[{"invoice_id": inv_b["id"], "amount": "450.00"}],
        )
        self.assertEqual(app_b_fail.status_code, 201, app_b_fail.content)
        self.assertEqual(app_b_fail.json()["posting"]["error"], "sales_prepayment_insufficient")
        # Applying $400 (exact free unreserved balance) to Invoice C posts cleanly
        inv_c = _make_inv("c", "2", "200")
        app_b_ok = self.make(
            "prepay_apply", "ar-v2202-app-c-ok", site_id=self.east.pk, customer_id=self.customer,
            source_id=dep_id, currency="USD",
            lines=[{"invoice_id": inv_c["id"], "amount": "400.00"}],
        )
        self.assertEqual(app_b_ok.status_code, 201, app_b_ok.content)
        self.assertEqual(app_b_ok.json()["posting"]["state"], "posted")


    def test_ifric22_multi_rate_prepayment_classifies_to_revenue_not_fx_realized(self):
        from decimal import Decimal
        from django.db.models import Sum
        from accounting.models import Currency, Line, Posting
        from sales.models import Document

        from accounting.models import Account, Ledger
        Currency.objects.update_or_create(code="USD", defaults={"name": "US Dollar", "symbol": "$", "active": True})
        ledger = Ledger.objects.first()
        Account.objects.get_or_create(
            ledger=ledger,
            code="FX-REALIZED",
            defaults={"name": "Realized FX", "kind": "expense", "detail": True, "control": True, "active": True},
        )

        # 1. Create USD quote & order for 10 units @ 100 = $1,000.00 USD
        quote = self.make(
            "quote", "ifric22-multi-q", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", exchange_rate="3.67",
            expires=(self.today + timedelta(days=10)).isoformat(),
            lines=[{"item_id": self.item.pk, "quantity": "10", "price": "100"}],
        )
        self.assertEqual(quote.status_code, 201, quote.content)
        accepted = self.action(self.action(quote.json(), "send"), "accept")
        order_res = self.make("order", "ifric22-multi-o", source_id=accepted["id"], currency="USD", exchange_rate="3.67")
        self.assertEqual(order_res.status_code, 201, order_res.content)
        order = self.action(order_res.json(), "confirm")
        order_id = order["id"]

        # 2. Two customer prepayments at different historical rates: $400 @ 3.65 and $300 @ 3.68
        dep1 = self.make(
            "prepayment", "ifric22-dep1", site_id=self.east.pk, customer_id=self.customer,
            order_id=order_id, currency="USD", exchange_rate="3.65", amount="400.00",
        )
        self.assertEqual(dep1.status_code, 201, dep1.content)
        self.assertEqual(dep1.json()["posting"]["state"], "posted")

        dep2 = self.make(
            "prepayment", "ifric22-dep2", site_id=self.east.pk, customer_id=self.customer,
            order_id=order_id, currency="USD", exchange_rate="3.68", amount="300.00",
        )
        self.assertEqual(dep2.status_code, 201, dep2.content)
        self.assertEqual(dep2.json()["posting"]["state"], "posted")

        # 3. Delivery for full $1,000 @ 3.67 (3,670.00 AED)
        shipped_res = self.make(
            "delivery", "ifric22-del", source_id=order_id, currency="USD", exchange_rate="3.67",
            lines=[{"line_id": 1, "quantity": "10", "location_id": self.location.pk}],
        )
        self.assertEqual(shipped_res.status_code, 201, shipped_res.content)
        shipped = shipped_res.json()
        self.assertEqual(shipped["posting"]["state"], "posted")

        # 4. Invoice for full $1,000 @ 3.70 -> $700 covered (1,460 + 1,104 = 2,564) + $300 uncovered @ 3.70 (1,110) = 3,674.00 AED
        billed = self.child("invoice", shipped, "10", "ifric22-inv", currency="USD", exchange_rate="3.70")
        self.assertEqual(billed["posting"]["state"], "posted", billed["posting"])

        inv_doc = Document.objects.get(pk=billed["id"])
        self.assertEqual(inv_doc.snapshot["ifric22_covered_fc"], "700.00")
        self.assertEqual(inv_doc.snapshot["ifric22_base_total"], "3674.00")

        # Verify ledger entries across delivery + invoice (IFRIC 22 multi-rate split):
        # - Covered $700: 1,460 + 1,104 = 2,564.00 AED vs delivery 700*3.67 = 2,569.00 -> -5.00 AED adjusts Revenue (NOT FX-REALIZED)
        # - Uncovered $300: 300*3.70 = 1,110.00 AED vs delivery 300*3.67 = 1,101.00 -> +9.00 AED is FX-REALIZED (Cr = -9.00)
        # - Total Revenue across delivery + invoice = 3,670.00 - 5.00 = 3,665.00 AED (Cr = -3,665.00)
        doc_ids = [shipped["id"], billed["id"]]
        entry_ids = list(
            Posting.objects.filter(sale__document_id__in=doc_ids, state="posted")
            .values_list("entry_id", flat=True)
        )
        fx_sum = (
            Line.objects.filter(entry_id__in=entry_ids, account__code="FX-REALIZED")
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(fx_sum, Decimal("-9.00"))

        rev_sum = (
            Line.objects.filter(entry_id__in=entry_ids, account__kind="revenue")
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(rev_sum, Decimal("-3665.00"))

        # 5. Apply both prepayments ($400 @ 3.65 + $300 @ 3.68 = $700) -> exact historical AR base cleared (2,564.00),
        # remaining open SALES-AR = 1,110.00 AED ($300 @ 3.70), and ZERO FX-REALIZED created during prepay_apply.
        app1 = self.make(
            "prepay_apply", "ifric22-app1", site_id=self.east.pk, customer_id=self.customer,
            source_id=dep1.json()["id"], currency="USD",
            lines=[{"invoice_id": billed["id"], "amount": "400.00"}],
        )
        self.assertEqual(app1.status_code, 201, app1.content)
        self.assertEqual(app1.json()["posting"]["state"], "posted")

        app2 = self.make(
            "prepay_apply", "ifric22-app2", site_id=self.east.pk, customer_id=self.customer,
            source_id=dep2.json()["id"], currency="USD",
            lines=[{"invoice_id": billed["id"], "amount": "300.00"}],
        )
        self.assertEqual(app2.status_code, 201, app2.content)
        self.assertEqual(app2.json()["posting"]["state"], "posted")

        apply_entry_ids = list(
            Posting.objects.filter(
                sale__document_id__in=[app1.json()["id"], app2.json()["id"]],
                state="posted",
            ).values_list("entry_id", flat=True)
        )
        apply_fx_sum = (
            Line.objects.filter(entry_id__in=apply_entry_ids, account__code="FX-REALIZED")
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(apply_fx_sum, Decimal("0.00"))

        apply_prepay_sum = (
            Line.objects.filter(entry_id__in=apply_entry_ids, account__code="SALES-PREPAY")
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(apply_prepay_sum, Decimal("2564.00"))

        all_entry_ids = list(
            Posting.objects.filter(
                sale__document_id__in=[shipped["id"], billed["id"], app1.json()["id"], app2.json()["id"]],
                state="posted",
            ).values_list("entry_id", flat=True)
        )
        ar_net = (
            Line.objects.filter(
                entry_id__in=all_entry_ids,
                account__code="SALES-AR",
            ).aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(ar_net, Decimal("1110.00"))

    def test_ifric22_multi_prepayment_apply_order_reversal_invariance(self):
        """Applying $300@3.68 first then $400@3.65 yields identical 1,110.00 AED AR balance and zero apply FX."""
        from decimal import Decimal
        from django.db.models import Sum
        from accounting.models import Currency, Line, Posting
        from sales.models import Document

        from accounting.models import Account, Ledger
        Currency.objects.update_or_create(code="USD", defaults={"name": "US Dollar", "symbol": "$", "active": True})
        ledger = Ledger.objects.first()
        Account.objects.get_or_create(
            ledger=ledger,
            code="FX-REALIZED",
            defaults={"name": "Realized FX", "kind": "expense", "detail": True, "control": True, "active": True},
        )

        # 1. Create USD quote & order for 10 units @ 100 = $1,000.00 USD
        quote = self.make(
            "quote", "ifric22-rev-multi-q", site_id=self.east.pk, customer_id=self.customer,
            currency="USD", exchange_rate="3.67",
            expires=(self.today + timedelta(days=10)).isoformat(),
            lines=[{"item_id": self.item.pk, "quantity": "10", "price": "100"}],
        )
        self.assertEqual(quote.status_code, 201, quote.content)
        accepted = self.action(self.action(quote.json(), "send"), "accept")
        order_res = self.make("order", "ifric22-rev-multi-o", source_id=accepted["id"], currency="USD", exchange_rate="3.67")
        self.assertEqual(order_res.status_code, 201, order_res.content)
        order = self.action(order_res.json(), "confirm")
        order_id = order["id"]

        # 2. Two customer prepayments at different historical rates: $400 @ 3.65 and $300 @ 3.68
        dep1 = self.make(
            "prepayment", "ifric22-rev-dep1", site_id=self.east.pk, customer_id=self.customer,
            order_id=order_id, currency="USD", exchange_rate="3.65", amount="400.00",
        )
        self.assertEqual(dep1.status_code, 201, dep1.content)
        self.assertEqual(dep1.json()["posting"]["state"], "posted")

        dep2 = self.make(
            "prepayment", "ifric22-rev-dep2", site_id=self.east.pk, customer_id=self.customer,
            order_id=order_id, currency="USD", exchange_rate="3.68", amount="300.00",
        )
        self.assertEqual(dep2.status_code, 201, dep2.content)
        self.assertEqual(dep2.json()["posting"]["state"], "posted")

        # 3. Delivery for full $1,000 @ 3.67 (3,670.00 AED)
        shipped_res = self.make(
            "delivery", "ifric22-rev-del", source_id=order_id, currency="USD", exchange_rate="3.67",
            lines=[{"line_id": 1, "quantity": "10", "location_id": self.location.pk}],
        )
        self.assertEqual(shipped_res.status_code, 201, shipped_res.content)
        shipped = shipped_res.json()
        self.assertEqual(shipped["posting"]["state"], "posted")

        # 4. Invoice for full $1,000 @ 3.70 -> $700 covered (1,460 + 1,104 = 2,564) + $300 uncovered @ 3.70 (1,110) = 3,674.00 AED
        billed = self.child("invoice", shipped, "10", "ifric22-rev-inv", currency="USD", exchange_rate="3.70")
        self.assertEqual(billed["posting"]["state"], "posted", billed["posting"])

        inv_doc = Document.objects.get(pk=billed["id"])
        self.assertEqual(inv_doc.snapshot["ifric22_covered_fc"], "700.00")
        self.assertEqual(inv_doc.snapshot["ifric22_base_total"], "3674.00")

        # Verify ledger entries across delivery + invoice (IFRIC 22 multi-rate split):
        # - Covered $700: 1,460 + 1,104 = 2,564.00 AED vs delivery 700*3.67 = 2,569.00 -> -5.00 AED adjusts Revenue (NOT FX-REALIZED)
        # - Uncovered $300: 300*3.70 = 1,110.00 AED vs delivery 300*3.67 = 1,101.00 -> +9.00 AED is FX-REALIZED (Cr = -9.00)
        # - Total Revenue across delivery + invoice = 3,670.00 - 5.00 = 3,665.00 AED (Cr = -3,665.00)
        doc_ids = [shipped["id"], billed["id"]]
        entry_ids = list(
            Posting.objects.filter(sale__document_id__in=doc_ids, state="posted")
            .values_list("entry_id", flat=True)
        )
        fx_sum = (
            Line.objects.filter(entry_id__in=entry_ids, account__code="FX-REALIZED")
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(fx_sum, Decimal("-9.00"))

        rev_sum = (
            Line.objects.filter(entry_id__in=entry_ids, account__kind="revenue")
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(rev_sum, Decimal("-3665.00"))

        # 5. Apply both prepayments ($400 @ 3.65 + $300 @ 3.68 = $700) -> exact historical AR base cleared (2,564.00),
        # remaining open SALES-AR = 1,110.00 AED ($300 @ 3.70), and ZERO FX-REALIZED created during prepay_apply.
        app1 = self.make(
            "prepay_apply", "ifric22-rev-app1", site_id=self.east.pk, customer_id=self.customer,
            source_id=dep2.json()["id"], currency="USD",
            lines=[{"invoice_id": billed["id"], "amount": "300.00"}],
        )
        self.assertEqual(app1.status_code, 201, app1.content)
        self.assertEqual(app1.json()["posting"]["state"], "posted")

        app2 = self.make(
            "prepay_apply", "ifric22-rev-app2", site_id=self.east.pk, customer_id=self.customer,
            source_id=dep1.json()["id"], currency="USD",
            lines=[{"invoice_id": billed["id"], "amount": "400.00"}],
        )
        self.assertEqual(app2.status_code, 201, app2.content)
        self.assertEqual(app2.json()["posting"]["state"], "posted")

        apply_entry_ids = list(
            Posting.objects.filter(
                sale__document_id__in=[app1.json()["id"], app2.json()["id"]],
                state="posted",
            ).values_list("entry_id", flat=True)
        )
        apply_fx_sum = (
            Line.objects.filter(entry_id__in=apply_entry_ids, account__code="FX-REALIZED")
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(apply_fx_sum, Decimal("0.00"))

        apply_prepay_sum = (
            Line.objects.filter(entry_id__in=apply_entry_ids, account__code="SALES-PREPAY")
            .aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(apply_prepay_sum, Decimal("2564.00"))

        all_entry_ids = list(
            Posting.objects.filter(
                sale__document_id__in=[shipped["id"], billed["id"], app1.json()["id"], app2.json()["id"]],
                state="posted",
            ).values_list("entry_id", flat=True)
        )
        ar_net = (
            Line.objects.filter(
                entry_id__in=all_entry_ids,
                account__code="SALES-AR",
            ).aggregate(total=Sum("amount"))["total"]
            or Decimal("0.00")
        )
        self.assertEqual(ar_net, Decimal("1110.00"))

