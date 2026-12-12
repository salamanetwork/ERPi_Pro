from concurrent.futures import ThreadPoolExecutor
from datetime import date
from decimal import Decimal
from importlib import import_module
from threading import Barrier
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import IntegrityError, connections, transaction
from django.test import Client, TransactionTestCase

from backbone.models import Assignment, ModuleState, Role
from inventory.models import Item, Location, Unit, Warehouse
from purchasing.test_orders import PurchaseOrderFixture
from .models import Accrual, Entry, SupplierInvoice


class PayablesTests(PurchaseOrderFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        for name in ("inventory", "accounting", "supplier_invoices"):
            ModuleState.objects.update_or_create(module_id=name, defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0006_payable_accounts").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)
            import_module("accounting.migrations.0015_multi_currency_ap").seed_ap_fx(apps, editor)
        for day in ("2026-11-01", "2026-12-01"):
            response = self.post("/api/accounting/periods", {"start": day})
            self.assertEqual(response.status_code, 201, response.content)
        draft = self.convert().json()
        self.po = self.post(f"/api/purchase-orders/{draft['id']}/issue", {"revision": draft["revision"]}).json()
        self.warehouse = Warehouse.objects.create(site=self.east, code="WH", name="Main")
        self.location = Location.objects.create(warehouse=self.warehouse, code="01", name="Shelf")
        self.unit, _ = Unit.objects.get_or_create(code="PC", defaults={"name": "Piece"})
        self.item = Item.objects.create(code="SEAL", name="Seal", base_unit=self.unit)
        self.actor = get_user_model().objects.create_user(username="ap_poster")
        role = Role.objects.create(name="AP poster", permissions=["ap.view", "ap.post", "ap.pay", "ap.credit"])
        Assignment.objects.create(user=self.actor, role=role, site=self.east)
        self.poster = Client()
        self.poster.force_login(self.actor)

    def activate(self):
        path = "/api/accounting/cutover"
        payload = {"cutoff": "2026-11-01"}
        preview = self.post(path, payload).json()
        self.assertEqual(self.post(path, {**payload, "token": preview["token"]}).status_code, 201)

    def receipt(self, quantity, day, key):
        response = self.post("/api/inventory/receipts", {"order_id": self.po["id"], "warehouse_id": self.warehouse.pk,
            "lines": [{"order_line_id": 1, "quantity": quantity, "item_id": self.item.pk, "unit_id": self.unit.pk,
                       "location_id": self.location.pk}]}, HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(response.status_code, 201, response.content)
        row = response.json()
        with patch("inventory.stock.business_date", return_value=date.fromisoformat(day)):
            response = self.post(f"/api/inventory/receipts/{row['id']}/confirm", {"revision": row["revision"]},
                                 HTTP_IDEMPOTENCY_KEY=key)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["lines"][0]["movement_id"]

    def draft(self, number, lines, total, key=None):
        return self.post("/api/ap/invoices", {"order_id": self.po["id"], "supplier_number": number,
            "invoice_date": "2026-11-05", "due_date": "2026-11-10", "declared_total": total,
            "lines": [{"movement_id": move, "quantity": qty, "unit_price": price} for move, qty, price in lines]},
            HTTP_IDEMPOTENCY_KEY=key or number)

    def finalize(self, invoice, client=None):
        return self.post(f"/api/ap/invoices/{invoice['id']}/post", {"revision": invoice["revision"],
            "posting_date": "2026-11-05"}, client or self.poster, HTTP_IDEMPOTENCY_KEY=invoice["number"])

    def aging(self, day):
        return self.poster.get("/api/ap/aging", {"as_of": day}).json()

    def test_finance_role_needs_explicit_ap_permissions_for_existing_draft(self):
        self.activate()
        move = self.receipt("3", "2026-11-02", "routing-receipt")
        draft = self.draft("ROUTING", [(move, "3", "33.3333")], "100.00").json()
        user = get_user_model().objects.create_user(username="finance_test")
        finance = Client()
        finance.force_login(user)
        role = Role.objects.create(name="Accounting_ROLES", permissions=["accounting.view", "accounting.post"])
        Assignment.objects.create(user=user, role=role)
        path = f"/api/ap/invoices/{draft['id']}"
        inbox = "/api/inbox?kind=si"
        self.assertTrue(self.post(path + "/match", {"posting_date": "2026-11-05", "revision": 1}).json()["matched"])
        self.assertEqual(finance.get(inbox).json()["items"], [])
        self.assertEqual(self.finalize(draft, finance).status_code, 404)
        routing = self.client.get(path).json()["posting_routing"]
        self.assertEqual(routing, {"site_id": self.east.pk, "created_by": "admin", "eligible_reviewers": ["ap_poster"]})

        ap_role = Role.objects.create(name="Supplier invoice poster", permissions=["ap.view", "ap.post"])
        grant = Assignment.objects.create(user=user, role=ap_role, site=self.west)
        self.assertEqual(finance.get(inbox).json()["items"], [])
        grant.site = self.east
        grant.save(update_fields=["site"])
        self.assertEqual([row["number"] for row in finance.get(inbox).json()["items"]], [draft["number"]])
        info = finance.get(path).json()
        self.assertNotIn("posting_routing", info)
        self.assertTrue(info["can_post"])
        self.assertIn("finance_test", self.client.get(path).json()["posting_routing"]["eligible_reviewers"])
        response = self.finalize(draft, finance)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(finance.get(inbox).json()["items"], [])

    def test_cutover_partial_invoicing_return_payment_and_historical_aging(self):
        first = self.receipt("1", "2026-10-31", "opening")
        self.activate()
        second = self.receipt("2", "2026-11-02", "regular")
        lines = [(first, "1", "33.3333"), (second, "1", "33.3333")]
        draft = self.draft("INV-01", lines, "66.67").json()
        self.assertEqual(self.draft(" inv-01 ", lines, "66.67", "duplicate").json()["error"], "ap_duplicate_invoice")
        with self.assertRaises(IntegrityError), transaction.atomic():
            duplicate = SupplierInvoice.objects.get(pk=draft["id"])
            duplicate.pk = None
            duplicate.save(force_insert=True)
        self.assertEqual(self.finalize(draft, self.client).status_code, 403)
        self.assertEqual(len(self.poster.get("/api/inbox?kind=si").json()["items"]), 1)
        posted = self.finalize(draft)
        self.assertEqual(posted.status_code, 201, posted.content)
        self.assertEqual(self.finalize(draft).json(), posted.json())
        self.assertEqual(self.poster.get("/api/inbox?kind=si").json()["items"], [])
        self.assertEqual(self.aging("2026-11-04")["items"], [])
        self.assertEqual(self.aging("2026-11-10")["total"], "66.67")
        with patch("inventory.views.business_date", return_value=date(2026, 11, 6)), patch(
                "inventory.stock.business_date", return_value=date(2026, 11, 6)):
            returned = self.post(f"/api/inventory/movements/{second}/reverse", {"kind": "return", "quantity": "2",
                "reason": "Return remaining and invoiced stock"}, HTTP_IDEMPOTENCY_KEY="return")
        self.assertEqual(returned.status_code, 201, returned.content)
        row = Accrual.objects.get(receipt_movement_id=second)
        self.assertEqual(row.remaining, 0)
        payment = self.post("/api/ap/payments", {"posting_date": "2026-11-12", "reference": "BANK-1",
            "allocations": [{"invoice_id": draft["id"], "amount": "15.00"}]}, self.poster, HTTP_IDEMPOTENCY_KEY="payment")
        self.assertEqual(payment.status_code, 201, payment.content)
        credit = self.post(f"/api/ap/invoices/{draft['id']}/credits", {"posting_date": "2026-11-20", "reference": "CN-1",
            "movement_id": returned.json()["id"], "reason": "Supplier confirmed", "amount": "33.34"},
            self.poster, HTTP_IDEMPOTENCY_KEY="credit")
        self.assertEqual(credit.status_code, 201, credit.content)
        self.assertEqual(self.aging("2026-11-10")["total"], "66.67")
        self.assertEqual(self.aging("2026-11-15")["total"], "51.67")
        self.assertEqual(self.aging("2026-11-20")["total"], "18.33")
        trace = self.client.get("/api/accounting/reports/grni").json()["items"]
        self.assertEqual(next(row for row in trace if row["movement_id"] == second)["returned_value"], "33.33")
        accounts = {row["code"]: Decimal(row["closing"]) for row in self.client.get(
            "/api/accounting/reports/trial?start=2026-11-01&end=2026-11-20").json()["items"]}
        self.assertEqual(accounts["2100"], 0)
        self.assertEqual(accounts["AP-RETURNS"], 0)
        self.assertEqual(accounts["AP-CONTROL"], Decimal("-18.33"))
        self.assertEqual(sum(accounts.values()), 0)

    def test_two_posts_cannot_consume_same_receipt(self):
        self.activate()
        move = self.receipt("3", "2026-11-02", "race-receipt")
        mismatch = self.draft("WRONG", [(move, "3", "33.3334")], "100.00").json()
        self.assertEqual(self.finalize(mismatch).json()["error"], "ap_price_mismatch")
        invoices = [self.draft(f"RACE-{key}", [(move, "3", "33.3333")], "100.00").json() for key in (1, 2)]
        barrier = Barrier(2)

        def send(row):
            try:
                client = Client()
                client.force_login(get_user_model().objects.get(pk=self.actor.pk))
                barrier.wait(10)
                response = self.finalize(row, client)
                return response.status_code, response.json()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(send, invoices))
        self.assertEqual(sorted(status for status, _ in results), [201, 409])
        self.assertEqual(next(data["error"] for status, data in results if status == 409), "ap_quantity_conflict")
        self.assertEqual(Entry.objects.filter(kind="ap_invoice").count(), 1)
        self.assertEqual(Accrual.objects.get(receipt_movement_id=move).remaining, 0)

    def test_invoice_reversal_restores_quantity_without_rewriting_aging(self):
        self.activate()
        move = self.receipt("3", "2026-11-02", "reverse-receipt")
        row = self.finalize(self.draft("REVERSE", [(move, "3", "33.3333")], "100.00").json()).json()
        response = self.post(f"/api/ap/invoices/{row['id']}/reverse", {"revision": row["revision"],
            "posting_date": "2026-11-20", "reason": "Wrong supplier document"}, self.poster, HTTP_IDEMPOTENCY_KEY="reverse")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Accrual.objects.get(receipt_movement_id=move).remaining, 100)
        self.assertEqual(self.aging("2026-11-19")["total"], "100.00")
        self.assertEqual(self.aging("2026-11-20")["total"], "0.00")

    def test_multi_currency_po_grn_invoice_payment_and_realized_fx(self):
        self.activate()
        from purchasing.models import Requisition

        cur_res = self.post("/api/accounting/currencies", {"code": "USD", "name": "US Dollar", "symbol": "$", "decimal_places": 2})
        self.assertIn(cur_res.status_code, (200, 201), cur_res.content)
        for day, rate in (("2026-11-02", "3.67000000"), ("2026-11-10", "3.68000000"), ("2026-11-20", "3.66000000")):
            r = self.post("/api/accounting/exchange-rates", {"from_currency": "USD", "to_currency": "AED", "rate": rate, "effective_date": day})
            self.assertEqual(r.status_code, 201, r.content)

        req = Requisition.objects.create(
            number="PR-USD-01", site=self.east, currency="USD", total=Decimal("1000.00"), status="approved",
            lines=[{"line_id": 1, "description": "Valve", "quantity": "10", "unit_price": "100.00"}],
        )
        po_res = self.convert(source=req, key="conv-usd-1")
        self.assertEqual(po_res.status_code, 201, po_res.content)
        po_draft = po_res.json()
        po_usd = self.post(f"/api/purchase-orders/{po_draft['id']}/issue", {"revision": po_draft["revision"]}).json()
        self.assertEqual(po_usd["currency"], "USD")

        rec_res = self.post("/api/inventory/receipts", {
            "order_id": po_usd["id"], "warehouse_id": self.warehouse.pk,
            "lines": [{"order_line_id": 1, "quantity": "10", "item_id": self.item.pk, "unit_id": self.unit.pk, "location_id": self.location.pk}],
        }, HTTP_IDEMPOTENCY_KEY="usd-grn-create")
        self.assertEqual(rec_res.status_code, 201, rec_res.content)
        rec = rec_res.json()
        with patch("inventory.stock.business_date", return_value=date(2026, 11, 2)):
            conf = self.post(f"/api/inventory/receipts/{rec['id']}/confirm", {"revision": rec["revision"]}, HTTP_IDEMPOTENCY_KEY="usd-grn")
        self.assertEqual(conf.status_code, 201, conf.content)
        move_id = conf.json()["lines"][0]["movement_id"]
        accrual = Accrual.objects.get(receipt_movement_id=move_id)
        self.assertEqual(accrual.remaining, Decimal("3670.00"))

        inv_draft = self.post("/api/ap/invoices", {
            "order_id": po_usd["id"], "supplier_number": "USD-INV-01",
            "invoice_date": "2026-11-10", "due_date": "2026-11-25", "declared_total": "1000.00",
            "lines": [{"movement_id": move_id, "quantity": "10", "unit_price": "100.00"}],
        }, HTTP_IDEMPOTENCY_KEY="usd-inv").json()
        self.assertEqual(inv_draft["currency"], "USD")

        inv_posted = self.post(f"/api/ap/invoices/{inv_draft['id']}/post", {
            "revision": inv_draft["revision"], "posting_date": "2026-11-10",
        }, self.poster, HTTP_IDEMPOTENCY_KEY="usd-inv-post")
        self.assertEqual(inv_posted.status_code, 201, inv_posted.content)
        inv_data = inv_posted.json()
        self.assertEqual(inv_data["transaction_total"], "1000.00")
        self.assertEqual(inv_data["total"], "3680.00")
        self.assertEqual(Accrual.objects.get(receipt_movement_id=move_id).remaining, Decimal("0.00"))

        pay = self.post("/api/ap/payments", {
            "posting_date": "2026-11-20", "reference": "USD-WIRE-01",
            "allocations": [{"invoice_id": inv_data["id"], "amount": "1000.00"}],
        }, self.poster, HTTP_IDEMPOTENCY_KEY="usd-pay")
        self.assertEqual(pay.status_code, 201, pay.content)
        self.assertEqual(pay.json()["transaction_total"], "1000.00")
        self.assertEqual(pay.json()["total"], "3660.00")

        accounts = {row["code"]: Decimal(row["closing"]) for row in self.client.get(
            "/api/accounting/reports/trial?start=2026-11-01&end=2026-11-25").json()["items"]}
        self.assertEqual(accounts["2100"], Decimal("0.00"))
        self.assertEqual(accounts["AP-CONTROL"], Decimal("0.00"))
        self.assertEqual(accounts["FX-REALIZED"], Decimal("-10.00"))
        self.assertEqual(sum(accounts.values()), Decimal("0.00"))

    def test_ias21_period_end_unrealized_fx_revaluation(self):
        self.activate()
        from purchasing.models import Requisition

        self.post("/api/accounting/currencies", {"code": "USD", "name": "US Dollar", "symbol": "$", "decimal_places": 2})
        self.post("/api/accounting/exchange-rates", {"from_currency": "USD", "to_currency": "AED", "rate": "3.67000000", "effective_date": "2026-11-05"})
        self.post("/api/accounting/exchange-rates", {"from_currency": "USD", "to_currency": "AED", "rate": "3.70000000", "effective_date": "2026-11-30", "rate_type": "closing"})

        req = Requisition.objects.create(
            number="PR-USD-02", site=self.east, currency="USD", total=Decimal("1000.00"), status="approved",
            lines=[{"line_id": 1, "description": "Sensor", "quantity": "10", "unit_price": "100.00"}],
        )
        po_res = self.convert(source=req, key="conv-usd-2")
        self.assertEqual(po_res.status_code, 201, po_res.content)
        po_draft = po_res.json()
        po_usd = self.post(f"/api/purchase-orders/{po_draft['id']}/issue", {"revision": po_draft["revision"]}).json()

        rec_res = self.post("/api/inventory/receipts", {
            "order_id": po_usd["id"], "warehouse_id": self.warehouse.pk,
            "lines": [{"order_line_id": 1, "quantity": "10", "item_id": self.item.pk, "unit_id": self.unit.pk, "location_id": self.location.pk}],
        }, HTTP_IDEMPOTENCY_KEY="usd-grn-2-create")
        self.assertEqual(rec_res.status_code, 201, rec_res.content)
        rec = rec_res.json()
        with patch("inventory.stock.business_date", return_value=date(2026, 11, 5)):
            conf = self.post(f"/api/inventory/receipts/{rec['id']}/confirm", {"revision": rec["revision"]}, HTTP_IDEMPOTENCY_KEY="usd-grn-2")
        move_id = conf.json()["lines"][0]["movement_id"]

        inv_draft = self.post("/api/ap/invoices", {
            "order_id": po_usd["id"], "supplier_number": "USD-INV-02",
            "invoice_date": "2026-11-05", "due_date": "2026-12-15", "declared_total": "1000.00",
            "lines": [{"movement_id": move_id, "quantity": "10", "unit_price": "100.00"}],
        }, HTTP_IDEMPOTENCY_KEY="usd-inv-2").json()
        self.post(f"/api/ap/invoices/{inv_draft['id']}/post", {
            "revision": inv_draft["revision"], "posting_date": "2026-11-05",
        }, self.poster, HTTP_IDEMPOTENCY_KEY="usd-inv-2-post")

        preview = self.post("/api/accounting/revalue-fx", {"as_of_date": "2026-11-30", "dry_run": True})
        self.assertEqual(preview.status_code, 200, preview.content)
        self.assertEqual(preview.json()["total_unrealized_fx_diff"], "30.00")
        self.assertIsNone(preview.json()["entry_id"])

        posted = self.post("/api/accounting/revalue-fx", {"as_of_date": "2026-11-30", "dry_run": False})
        self.assertEqual(posted.status_code, 200, posted.content)
        self.assertEqual(posted.json()["total_unrealized_fx_diff"], "30.00")
        self.assertIsNotNone(posted.json()["entry_id"])

        accounts = {row["code"]: Decimal(row["closing"]) for row in self.client.get(
            "/api/accounting/reports/trial?start=2026-11-01&end=2026-11-30").json()["items"]}
        self.assertEqual(accounts["AP-CONTROL"], Decimal("-3700.00"))
        self.assertEqual(accounts["FX-UNREALIZED"], Decimal("30.00"))
        self.assertEqual(sum(accounts.values()), Decimal("0.00"))

    def test_supplier_credit_note_realized_fx(self):
        from purchasing.models import Requisition, Supplier
        self.activate()
        sup = Supplier.objects.filter(active=True).first() or Supplier.objects.create(code="SUP-PREP", name="Prepay Supplier", active=True)
        self.post("/api/accounting/currencies", {"code": "USD", "name": "US Dollar", "symbol": "$", "decimal_places": 2})
        self.post("/api/accounting/exchange-rates", {"from_currency": "USD", "to_currency": "AED", "rate": "3.67000000", "effective_date": "2026-11-01", "rate_type": "spot"})

        req = Requisition.objects.create(
            number="PR-USD-CN", site=self.east, currency="USD", total=Decimal("1000.00"), status="approved",
            lines=[{"line_id": 1, "description": "Valve", "quantity": "10", "unit_price": "100.00"}],
        )
        po_draft = self.convert(source=req, key="conv-usd-cn").json()
        po_usd = self.post(f"/api/purchase-orders/{po_draft['id']}/issue", {"revision": po_draft["revision"]}).json()

        rec = self.post("/api/inventory/receipts", {
            "order_id": po_usd["id"], "warehouse_id": self.warehouse.pk,
            "lines": [{"order_line_id": 1, "quantity": "10", "item_id": self.item.pk, "unit_id": self.unit.pk, "location_id": self.location.pk}],
        }, HTTP_IDEMPOTENCY_KEY="usd-cn-grn-create").json()
        with patch("inventory.stock.business_date", return_value=date(2026, 11, 5)):
            conf = self.post(f"/api/inventory/receipts/{rec['id']}/confirm", {"revision": rec["revision"]}, HTTP_IDEMPOTENCY_KEY="usd-cn-grn")
        move_id = conf.json()["lines"][0]["movement_id"]

        inv_draft = self.post("/api/ap/invoices", {
            "order_id": po_usd["id"], "supplier_number": "USD-INV-CN",
            "invoice_date": "2026-11-05", "due_date": "2026-12-15", "declared_total": "1000.00",
            "lines": [{"movement_id": move_id, "quantity": "10", "unit_price": "100.00"}],
        }, HTTP_IDEMPOTENCY_KEY="usd-cn-inv").json()
        self.post(f"/api/ap/invoices/{inv_draft['id']}/post", {
            "revision": inv_draft["revision"], "posting_date": "2026-11-05",
        }, self.poster, HTTP_IDEMPOTENCY_KEY="usd-cn-inv-post")

        # Return 5 units (500 USD) and issue supplier credit note at 3.70 AED/USD (1,850.00 AED vs 1,835.00 AED)
        with patch("inventory.views.business_date", return_value=date(2026, 11, 10)), patch(
                "inventory.stock.business_date", return_value=date(2026, 11, 10)):
            returned = self.post(f"/api/inventory/movements/{move_id}/reverse", {
                "kind": "return", "quantity": "5", "reason": "Defective batch",
            }, HTTP_IDEMPOTENCY_KEY="usd-cn-return")
        self.assertEqual(returned.status_code, 201, returned.content)

        open_cn = self.poster.get(f"/api/ap/invoices/{inv_draft['id']}/credits").json()["items"]
        self.assertEqual(len(open_cn), 1)
        self.assertEqual(open_cn[0]["currency"], "USD")
        self.assertEqual(open_cn[0]["transaction_amount"], "500.00")
        self.assertEqual(open_cn[0]["amount"], "1835.00")

        cn_res = self.post(f"/api/ap/invoices/{inv_draft['id']}/credits", {
            "posting_date": "2026-11-12", "reference": "SCN-USD-01",
            "movement_id": returned.json()["id"], "reason": "Supplier FX credit note",
            "amount": "500.00", "exchange_rate": "3.70000000",
        }, self.poster, HTTP_IDEMPOTENCY_KEY="usd-cn-post")
        self.assertEqual(cn_res.status_code, 201, cn_res.content)
        self.assertEqual(cn_res.json()["currency"], "USD")
        self.assertEqual(cn_res.json()["transaction_total"], "500.00")
        self.assertEqual(cn_res.json()["total"], "1850.00")

        accounts = {row["code"]: Decimal(row["closing"]) for row in self.client.get(
            "/api/accounting/reports/trial?start=2026-11-01&end=2026-11-12").json()["items"]}
        self.assertEqual(accounts["AP-CONTROL"], Decimal("-1835.00"))
        self.assertEqual(accounts["FX-REALIZED"], Decimal("15.00"))
        self.assertEqual(sum(accounts.values()), Decimal("0.00"))


    def test_supplier_prepayment_ias21_non_monetary_netting(self):
        from purchasing.models import Requisition
        self.activate()
        sup_res = self.post("/api/suppliers", {
            "name": "Prepay Supplier", "code": "SUP-PREP", "legal_name": "Prepay Supplier LLC",
            "currency_default": "USD", "tax_id": "TEST-999", "active": True,
        })
        self.assertEqual(sup_res.status_code, 201, sup_res.content)
        sup_pk = sup_res.json()["id"]
        self.post("/api/accounting/currencies", {"code": "USD", "name": "US Dollar", "symbol": "$", "decimal_places": 2})
        self.post("/api/accounting/exchange-rates", {"from_currency": "USD", "to_currency": "AED", "rate": "3.70000000", "effective_date": "2026-11-01", "rate_type": "spot"})

        # 1. Create PO, GRN & supplier invoice for 1,000 USD @ 3.70 = 3,700.00 AED
        req = Requisition.objects.create(
            number="PR-USD-PREP", site=self.east, currency="USD", total=Decimal("1000.00"), status="approved",
            lines=[{"line_id": 1, "description": "Transmitter", "quantity": "10", "unit_price": "100.00"}],
        )
        po_draft = self.convert(source=req, key="conv-usd-prep", supplier=sup_pk).json()
        po_usd = self.post(f"/api/purchase-orders/{po_draft['id']}/issue", {"revision": po_draft["revision"]}).json()

        # 2. Pay supplier advance of 600 USD @ historical rate 3.65 = 2,190.00 AED
        prep_res = self.post("/api/ap/prepayments", {
            "site_id": self.east.pk,
            "supplier_id": sup_pk,
            "posting_date": "2026-11-02",
            "reference": "ADV-USD-001",
            "currency": "USD",
            "exchange_rate": "3.65000000",
            "amount": "600.00",
            "reason": "60% advance payment",
        }, HTTP_IDEMPOTENCY_KEY="ap-prep-1")
        self.assertEqual(prep_res.status_code, 201, prep_res.content)
        prep = prep_res.json()
        self.assertEqual(prep["amount"], "2190.00")

        rec = self.post("/api/inventory/receipts", {
            "order_id": po_usd["id"], "warehouse_id": self.warehouse.pk,
            "lines": [{"order_line_id": 1, "quantity": "10", "item_id": self.item.pk, "unit_id": self.unit.pk, "location_id": self.location.pk}],
        }, HTTP_IDEMPOTENCY_KEY="usd-prep-grn-create").json()
        with patch("inventory.stock.business_date", return_value=date(2026, 11, 5)):
            conf = self.post(f"/api/inventory/receipts/{rec['id']}/confirm", {"revision": rec["revision"]}, HTTP_IDEMPOTENCY_KEY="usd-prep-grn")
        move_id = conf.json()["lines"][0]["movement_id"]

        inv_draft = self.post("/api/ap/invoices", {
            "order_id": po_usd["id"], "supplier_number": "USD-INV-PREP",
            "invoice_date": "2026-11-05", "due_date": "2026-12-15", "declared_total": "1000.00",
            "lines": [{"movement_id": move_id, "quantity": "10", "unit_price": "100.00"}],
        }, HTTP_IDEMPOTENCY_KEY="usd-prep-inv").json()
        self.post(f"/api/ap/invoices/{inv_draft['id']}/post", {
            "revision": inv_draft["revision"], "posting_date": "2026-11-05",
        }, self.poster, HTTP_IDEMPOTENCY_KEY="usd-prep-inv-post")

        # 3. Apply 600 USD prepayment against supplier invoice -> IAS 21.16: settled at 3.65, ZERO FX-REALIZED
        app_res = self.post(f"/api/ap/prepayments/{prep['id']}/apply", {
            "posting_date": "2026-11-06",
            "allocations": [{"invoice_id": inv_draft["id"], "amount": "600.00"}],
        }, HTTP_IDEMPOTENCY_KEY="ap-prep-apply-1")
        self.assertEqual(app_res.status_code, 201, app_res.content)
        self.assertEqual(app_res.json()["remaining_transaction_amount"], "0.00")

        # Verify trial balance (IFRIC 22): AP-PREPAY = 0.00, AP-CONTROL = -1,480.00 (400 USD @ 3.70), NO FX-REALIZED
        accounts = {row["code"]: Decimal(row["closing"]) for row in self.client.get(
            "/api/accounting/reports/trial?start=2026-11-01&end=2026-11-06").json()["items"]}
        self.assertEqual(accounts["AP-PREPAY"], Decimal("0.00"))
        self.assertEqual(accounts["AP-CONTROL"], Decimal("-1480.00"))
        self.assertEqual(accounts["FX-REALIZED"], Decimal("-30.00"))
        self.assertEqual(sum(accounts.values()), Decimal("0.00"))

    def test_audit_orphan_fx_command(self):
        """Verify audit_orphan_fx reports CLEAN on settled books and detects orphan base residuals."""
        from io import StringIO
        from django.core.management import call_command, CommandError
        from accounting.models import Account, Entry, Ledger, Line

        out = StringIO()
        call_command("audit_orphan_fx", "--json", stdout=out)
        self.assertIn('"status": "CLEAN"', out.getvalue())

        # Inject a deliberate 30.00 AED orphan (0.00 USD transaction_amount) to verify detection
        ledger = Ledger.objects.first()
        ar_acc, _ = Account.objects.get_or_create(
            ledger=ledger, code="SALES-AR",
            defaults={"name": "Accounts Receivable", "kind": "asset", "active": True, "detail": True, "control": True},
        )
        offset_acc, _ = Account.objects.get_or_create(
            ledger=ledger, code="9999",
            defaults={"name": "Suspense", "kind": "expense", "active": True, "detail": True},
        )
        entry = Entry.objects.create(
            ledger=ledger, date=date(2026, 11, 6), currency="USD", exchange_rate=Decimal("3.70000000"),
            description="Simulated orphan FX residual", kind="sale",
        )
        Line.objects.create(entry=entry, account=ar_acc, amount=Decimal("30.00"), transaction_amount=Decimal("0.00"))
        Line.objects.create(entry=entry, account=offset_acc, amount=Decimal("-30.00"), transaction_amount=Decimal("0.00"))

        with self.assertRaises(CommandError):
            call_command("audit_orphan_fx", "--fail-on-orphan", stdout=StringIO())
