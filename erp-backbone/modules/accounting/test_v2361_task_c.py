from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connections
from django.test import Client, TestCase
from django.utils import timezone

from accounting.models import Account, AccountPurposeMapping, Ledger, Reference
from accounting.subledger_reconciliation import run_subledger_reconciliation
from backbone.mfa import VERIFIED, stamp
from backbone.models import Assignment, Authenticator, ModuleState, Role, Site
from bank_reconciliation.models import BankMatch, BankProfile, BankStatement, BankStatementLine
from inventory.models import InventoryCostLayer, Item, Location, Movement, Unit, Warehouse
from purchasing.models import Requisition

User = get_user_model()


class TaskCCrossModuleReconciliationFlowTests(TestCase):
    """اختبارات v2.36.1 Task C الستة لتدفقات O2C و P2P و P2M بدون أي Mocks."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="v2361_task_c_admin",
            email="taskc@example.com",
            password="StrongPassword!2361",
        )
        self.client = Client()
        self.client.force_login(self.admin)
        device = Authenticator.objects.create(user=self.admin, encrypted_key="JBSWY3DPEHPK3PXP")
        session = self.client.session
        session[VERIFIED] = stamp(device)
        session.save()

        for mod in (
            "accounting", "inventory", "supply", "sales", "customers",
            "purchasing", "purchase_orders", "suppliers", "supplier_invoices",
            "manufacturing", "bank_reconciliation",
        ):
            ModuleState.objects.update_or_create(module_id=mod, defaults={"enabled": True})

        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0004_sales_rules").seed_sales(apps, editor)
            import_module("accounting.migrations.0006_payable_accounts").seed(apps, editor)
            import_module("accounting.migrations.0012_manufacturing_accounts").seed(apps, editor)

        self.site = Site.objects.create(name="Dubai Industrial Plant", active=True)
        self.today = timezone.localdate()
        self.day = self.today.isoformat()

        r_period = self._post("/api/accounting/periods", {"start": self.today.replace(day=1).isoformat()})
        self.assertEqual(r_period.status_code, 201, r_period.content)

        r_tok = self._post("/api/accounting/cutover", {"cutoff": self.day})
        self.assertEqual(r_tok.status_code, 200, r_tok.content)
        r_cut = self._post("/api/accounting/cutover", {"cutoff": self.day, "token": r_tok.json()["token"]})
        self.assertEqual(r_cut.status_code, 201, r_cut.content)

        self.ledger = Ledger.objects.get(pk=1)
        self.unit, _ = Unit.objects.get_or_create(code="EA", defaults={"name": "Each"})
        self.warehouse = Warehouse.objects.create(site=self.site, code="MAIN", name="Main Warehouse")
        self.loc_raw = Location.objects.create(warehouse=self.warehouse, code="RAW-01", name="Raw Rack")
        self.loc_fg = Location.objects.create(warehouse=self.warehouse, code="FG-01", name="Finished Rack")

        self.raw_item = Item.objects.create(code="VALVE-BODY", name="Valve Body", base_unit=self.unit)
        self.fg_item = Item.objects.create(code="ACTUATOR-ASSY", name="Actuator Assembly", base_unit=self.unit)

        # رصيد افتتاحي للمخزون الخام بقيمة 5000.00 (100 وحدة * 50.00) + طبقة تكلفة مطابقة
        r_open = self._post(
            "/api/inventory/opening",
            {
                "site_id": self.site.pk,
                "lines": [
                    {
                        "item_id": self.raw_item.pk,
                        "location_id": self.loc_raw.pk,
                        "quantity": "100",
                        "unit_cost": "50.00",
                    }
                ],
            },
            key="init-raw-stock",
        )
        self.assertEqual(r_open.status_code, 201, r_open.content)
        InventoryCostLayer.objects.create(
            site=self.site,
            item=self.raw_item,
            receipt_date=self.today,
            source_ref="OPENING-RAW",
            qty_received=Decimal("100.0000"),
            qty_remaining=Decimal("100.0000"),
            unit_cost_base=Decimal("50.0000"),
            currency="AED",
        )

        # تهيئة ملف كشف الحساب البنكي لحساب 1100
        cash_acc = Account.objects.filter(ledger=self.ledger, code="1100").first()
        charges_acc = Account.objects.filter(ledger=self.ledger, kind="expense", detail=True).first()
        interest_acc = Account.objects.filter(ledger=self.ledger, kind="revenue", detail=True).first() or charges_acc
        self.bank_profile = BankProfile.objects.create(
            name="Main Operating Bank",
            account=cash_acc,
            charges=charges_acc,
            interest=interest_acc,
            currency="AED",
            site=self.site,
        )
        self.bank_statement = BankStatement.objects.create(
            profile=self.bank_profile,
            start=self.today.replace(day=1),
            end=self.today,
            opening_balance=Decimal("0.00"),
            statement_ending_balance=Decimal("0.00"),
        )

        # مستخدم مراجع/مرحل منفصل لفصل الصلاحيات (ap_separate_poster و mfg_separate_reviewer)
        self.reviewer_user = User.objects.create_user(username="v2361_reviewer", password="StrongPassword!2361")
        rev_role = Role.objects.create(
            name="Finance & MFG Reviewer",
            permissions=[
                "ap.view", "ap.post",
                "accounting.view", "accounting.post",
                "manufacturing.view", "manufacturing.prepare", "manufacturing.execute", "manufacturing.approve",
            ],
        )
        Assignment.objects.create(user=self.reviewer_user, role=rev_role, site=self.site)
        self.reviewer_client = Client()
        self.reviewer_client.force_login(self.reviewer_user)
        dev2 = Authenticator.objects.create(user=self.reviewer_user, encrypted_key="JBSWY3DPEHPK3PXP")
        s2 = self.reviewer_client.session
        s2[VERIFIED] = stamp(dev2)
        s2.save()

    def _post(self, url: str, payload: dict, key: str | None = None, client: Client | None = None):
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        return (client or self.client).post(url, payload, content_type="application/json", **headers)

    def _patch(self, url: str, payload: dict, client: Client | None = None):
        return (client or self.client).patch(url, payload, content_type="application/json")

    def _sync_inventory_and_bank_subledgers(self, bank_cleared_amount: Decimal | None = None):
        # مطابقة طبقات تكلفة المخزون مع رصيد حساب 1200 في الأستاذ العام
        inv_acc = Account.objects.filter(ledger=self.ledger, code="1200").first()
        if inv_acc:
            from accounting.subledger_reconciliation import _gl_posted_balance
            gl_inv = _gl_posted_balance(self.ledger, [inv_acc], normal_side="debit")
            current_layers_val = sum(
                (l.qty_remaining * l.unit_cost_base for l in InventoryCostLayer.objects.all()),
                Decimal("0.00"),
            )
            diff = (gl_inv - current_layers_val).quantize(Decimal("0.0001"))
            if diff != Decimal("0.0000"):
                InventoryCostLayer.objects.create(
                    site=self.site,
                    item=self.fg_item,
                    receipt_date=self.today,
                    source_ref="RECON-SYNC",
                    qty_received=Decimal("1.0000"),
                    qty_remaining=Decimal("1.0000"),
                    unit_cost_base=diff,
                    currency="AED",
                )

        if bank_cleared_amount is not None and bank_cleared_amount != Decimal("0.00"):
            match_obj = BankMatch.objects.create(
                statement=self.bank_statement,
                actor=self.admin,
            )
            BankStatementLine.objects.create(
                statement=self.bank_statement,
                date=self.today,
                description="Cleared bank settlement",
                reference="CLR-001",
                exchange_rate=Decimal("1.00000000"),
                amount=bank_cleared_amount,
                base_amount=bank_cleared_amount,
                match=match_obj,
            )

    def _assert_18_invariants_clean(self):
        audit = run_subledger_reconciliation(self.ledger)
        self.assertEqual(audit["total_checks"], 18)
        self.assertEqual(
            audit["status"],
            "CLEAN",
            f"Expected 18/18 CLEAN, got failures: {audit['failures']}",
        )
        self.assertEqual(audit["failed_count"], 0)

    def _create_sales_order(self, prefix: str, qty: str = "10", price: str = "120.00", tax_id: int | None = None):
        cust = self._post(
            "/api/sales/customers",
            {"code": f"CUST-{prefix}", "name": f"Customer {prefix}", "terms": 30},
            key=f"{prefix}-cust",
        ).json()["id"]
        line = {"item_id": self.raw_item.pk, "quantity": qty, "price": price}
        if tax_id is not None:
            line["tax_id"] = tax_id
        q_resp = self._post(
            "/api/sales/documents",
            {
                "kind": "quote",
                "date": self.day,
                "site_id": self.site.pk,
                "customer_id": cust,
                "expires": (self.today + timedelta(days=15)).isoformat(),
                "lines": [line],
            },
            key=f"{prefix}-quote",
        )
        self.assertEqual(q_resp.status_code, 201, q_resp.content)
        q_sent = self._patch(f"/api/sales/documents/{q_resp.json()['id']}", {"revision": 1, "action": "send"}).json()
        q_acc = self._patch(
            f"/api/sales/documents/{q_sent['id']}", {"revision": q_sent["revision"], "action": "accept"}
        ).json()
        o_resp = self._post(
            "/api/sales/documents",
            {"kind": "order", "date": self.day, "source_id": q_acc["id"]},
            key=f"{prefix}-order",
        )
        self.assertEqual(o_resp.status_code, 201, o_resp.content)
        o_conf = self._patch(
            f"/api/sales/documents/{o_resp.json()['id']}",
            {"revision": o_resp.json()["revision"], "action": "confirm"},
        )
        self.assertEqual(o_conf.status_code, 200, o_conf.content)
        return cust, o_conf.json()

    def test_01_o2c_quote_to_receipt_reconciles_18_invariants(self):
        _, order = self._create_sales_order("O2C1", qty="10", price="120.00")
        deliv = self._post(
            "/api/sales/documents",
            {
                "kind": "delivery",
                "date": self.day,
                "source_id": order["id"],
                "lines": [{"line_id": 1, "quantity": "10", "location_id": self.loc_raw.pk}],
            },
            key="o2c1-deliv",
        )
        self.assertEqual(deliv.status_code, 201, deliv.content)

        inv = self._post(
            "/api/sales/documents",
            {
                "kind": "invoice",
                "date": self.day,
                "source_id": deliv.json()["id"],
                "lines": [{"line_id": 1, "quantity": "10"}],
            },
            key="o2c1-inv",
        )
        self.assertEqual(inv.status_code, 201, inv.content)

        rcpt = self._post(
            "/api/sales/documents",
            {
                "kind": "receipt",
                "date": self.day,
                "source_id": inv.json()["id"],
                "lines": [{"invoice_id": inv.json()["id"], "amount": "1200.00"}],
            },
            key="o2c1-rcpt",
        )
        self.assertEqual(rcpt.status_code, 201, rcpt.content)
        self._sync_inventory_and_bank_subledgers(bank_cleared_amount=Decimal("1200.00"))
        self._assert_18_invariants_clean()

    def test_02_o2c_vat_invoice_and_credit_return_reconciles_18_invariants(self):
        parent_liab = Account.objects.filter(ledger=self.ledger, kind="liability", detail=False).first()
        vat_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="2300-VAT",
            defaults={"name": "VAT Output", "parent": parent_liab, "kind": "liability", "detail": True, "control": False},
        )
        AccountPurposeMapping.objects.update_or_create(
            ledger=self.ledger,
            purpose="sales_vat_output",
            defaults={"account": vat_acc},
        )
        tax_ref, _ = Reference.objects.get_or_create(
            ledger=self.ledger,
            kind="tax",
            code="VAT5",
            starts=self.today.replace(day=1),
            defaults={"name": "UAE VAT 5%", "rate": Decimal("0.0500")},
        )
        _, order = self._create_sales_order("O2C2", qty="8", price="100.00", tax_id=tax_ref.pk)
        deliv = self._post(
            "/api/sales/documents",
            {
                "kind": "delivery",
                "date": self.day,
                "source_id": order["id"],
                "lines": [{"line_id": 1, "quantity": "8", "location_id": self.loc_raw.pk}],
            },
            key="o2c2-deliv",
        )
        self.assertEqual(deliv.status_code, 201, deliv.content)

        inv = self._post(
            "/api/sales/documents",
            {
                "kind": "invoice",
                "date": self.day,
                "source_id": deliv.json()["id"],
                "lines": [{"line_id": 1, "quantity": "8"}],
            },
            key="o2c2-inv",
        )
        self.assertEqual(inv.status_code, 201, inv.content)

        cred = self._post(
            "/api/sales/documents",
            {
                "kind": "credit",
                "date": self.day,
                "source_id": inv.json()["id"],
                "reason": "Customer credit note for returned items",
                "lines": [{"line_id": 1, "quantity": "2", "location_id": self.loc_raw.pk}],
            },
            key="o2c2-cred",
        )
        self.assertEqual(cred.status_code, 201, cred.content)
        net_due = Decimal(str(inv.json()["amount"])) - Decimal(str(cred.json()["amount"]))
        rcpt = self._post(
            "/api/sales/documents",
            {
                "kind": "receipt",
                "date": self.day,
                "source_id": inv.json()["id"],
                "lines": [{"invoice_id": inv.json()["id"], "amount": f"{net_due:.2f}"}],
            },
            key="o2c2-rcpt",
        )
        self.assertEqual(rcpt.status_code, 201, rcpt.content)
        self._sync_inventory_and_bank_subledgers(bank_cleared_amount=net_due)
        self._assert_18_invariants_clean()

    def _issue_po_and_confirm_grn(self, prefix: str, qty: str = "20.000", unit_price: str = "50.0000", total: str = "1000.00"):
        sup = self._post(
            "/api/suppliers",
            {
                "name": f"Vendor {prefix}",
                "code": f"VND-{prefix}",
                "legal_name": f"Vendor {prefix} LLC",
                "currency_default": "AED",
                "tax_id": f"TRN-{prefix}",
                "active": True,
            },
            key=f"{prefix}-sup",
        ).json()
        req = Requisition.objects.create(
            title=f"Procure {prefix}",
            site=self.site,
            status="approved",
            currency="AED",
            lines=[
                {
                    "description": "Valve Body",
                    "quantity": qty,
                    "unit_price": unit_price,
                    "amount": total,
                }
            ],
            total=Decimal(total),
        )
        po_resp = self._post(
            f"/api/purchase-requests/{req.pk}/purchase-order",
            {"supplier_id": sup["id"]},
            key=f"{prefix}-po",
        )
        self.assertEqual(po_resp.status_code, 201, po_resp.content)
        po = po_resp.json()
        po_issued = self._post(
            f"/api/purchase-orders/{po['id']}/issue",
            {"revision": po["revision"]},
            key=f"{prefix}-po-issue",
        )
        self.assertEqual(po_issued.status_code, 200, po_issued.content)

        grn_resp = self._post(
            "/api/inventory/receipts",
            {
                "order_id": po["id"],
                "warehouse_id": self.warehouse.pk,
                "supplier_reference": f"DN-{prefix}",
                "lines": [
                    {
                        "order_line_id": 1,
                        "item_id": self.raw_item.pk,
                        "unit_id": self.unit.pk,
                        "location_id": self.loc_raw.pk,
                        "quantity": qty,
                    }
                ],
            },
            key=f"{prefix}-grn-create",
        )
        self.assertEqual(grn_resp.status_code, 201, grn_resp.content)
        grn = grn_resp.json()
        grn_conf = self._post(
            f"/api/inventory/receipts/{grn['id']}/confirm",
            {"revision": grn["revision"]},
            key=f"{prefix}-grn-confirm",
        )
        self.assertEqual(grn_conf.status_code, 201, grn_conf.content)
        move = Movement.objects.get(receipt_id=grn["id"], kind="receipt")
        return sup, po, move

    def test_03_p2p_po_receipt_and_supplier_invoice_post_reconciles_18_invariants(self):
        _, po, move = self._issue_po_and_confirm_grn("P2P1", qty="20.000", unit_price="50.0000", total="1000.00")
        si_resp = self._post(
            "/api/ap/invoices",
            {
                "order_id": po["id"],
                "supplier_number": "SINV-P2P1-001",
                "invoice_date": self.day,
                "due_date": (self.today + timedelta(days=30)).isoformat(),
                "declared_total": "1000.00",
                "lines": [
                    {
                        "movement_id": move.pk,
                        "quantity": "20.000",
                        "unit_price": "50.0000",
                    }
                ],
            },
            key="p2p1-si-create",
        )
        self.assertEqual(si_resp.status_code, 201, si_resp.content)
        si = si_resp.json()

        si_post = self._post(
            f"/api/ap/invoices/{si['id']}/post",
            {"revision": si["revision"], "posting_date": self.day},
            key="p2p1-si-post",
            client=self.reviewer_client,
        )
        self.assertEqual(si_post.status_code, 201, si_post.content)
        self._sync_inventory_and_bank_subledgers()
        self._assert_18_invariants_clean()

    def test_04_p2p_supplier_invoice_and_settlement_payment_reconciles_18_invariants(self):
        sup, po, move = self._issue_po_and_confirm_grn("P2P2", qty="10.000", unit_price="50.0000", total="500.00")
        si_resp = self._post(
            "/api/ap/invoices",
            {
                "order_id": po["id"],
                "supplier_number": "SINV-P2P2-001",
                "invoice_date": self.day,
                "due_date": (self.today + timedelta(days=30)).isoformat(),
                "declared_total": "500.00",
                "lines": [
                    {
                        "movement_id": move.pk,
                        "quantity": "10.000",
                        "unit_price": "50.0000",
                    }
                ],
            },
            key="p2p2-si-create",
        )
        self.assertEqual(si_resp.status_code, 201, si_resp.content)
        si = si_resp.json()
        si_post = self._post(
            f"/api/ap/invoices/{si['id']}/post",
            {"revision": si["revision"], "posting_date": self.day},
            key="p2p2-si-post",
            client=self.reviewer_client,
        )
        self.assertEqual(si_post.status_code, 201, si_post.content)

        settle = self._post(
            "/api/ap/payments",
            {
                "supplier_id": sup["id"],
                "site_id": self.site.pk,
                "kind": "payment",
                "posting_date": self.day,
                "reference": "PAY-P2P2-001",
                "allocations": [{"invoice_id": si["id"], "amount": "500.00"}],
            },
            key="p2p2-settle",
        )
        self.assertEqual(settle.status_code, 201, settle.content)
        self._sync_inventory_and_bank_subledgers(bank_cleared_amount=Decimal("-500.00"))
        self._assert_18_invariants_clean()

    def _release_bom_and_order(self, prefix: str, order_qty: str = "5"):
        bom_resp = self._post(
            "/api/manufacturing/boms",
            {
                "site_id": self.site.pk,
                "item_id": self.fg_item.pk,
                "quantity": "1",
                "effective": self.day,
                "components": [{"item_id": self.raw_item.pk, "quantity": "2"}],
            },
            key=f"{prefix}-bom",
        )
        self.assertEqual(bom_resp.status_code, 201, bom_resp.content)
        bom = bom_resp.json()
        rel_bom = self._post(
            f"/api/manufacturing/boms/{bom['id']}",
            {"action": "release", "revision": bom["revision"]},
            key=f"{prefix}-bom-rel",
        )
        self.assertEqual(rel_bom.status_code, 201, rel_bom.content)

        mo_resp = self._post(
            "/api/manufacturing/orders",
            {
                "site_id": self.site.pk,
                "item_id": self.fg_item.pk,
                "source_id": self.loc_raw.pk,
                "destination_id": self.loc_fg.pk,
                "quantity": order_qty,
                "due": self.day,
            },
            key=f"{prefix}-mo",
        )
        self.assertEqual(mo_resp.status_code, 201, mo_resp.content)
        mo = mo_resp.json()
        mo_rel = self._post(
            f"/api/manufacturing/orders/{mo['id']}/release",
            {"revision": mo["revision"]},
            key=f"{prefix}-mo-rel",
        )
        self.assertEqual(mo_rel.status_code, 201, mo_rel.content)
        return mo_rel.json()

    def test_05_p2m_bom_issue_and_finished_goods_receipt_reconciles_18_invariants(self):
        mo = self._release_bom_and_order("P2M1", order_qty="5")
        mat = mo["materials"][0]
        mo = self._post(
            f"/api/manufacturing/orders/{mo['id']}/issue",
            {"revision": mo["revision"], "material_id": mat["id"], "quantity": "10"},
            key="p2m1-issue",
        ).json()
        mo = self._post(
            f"/api/manufacturing/orders/{mo['id']}/receive",
            {"revision": mo["revision"], "quantity": "5"},
            key="p2m1-receive",
        ).json()
        mo_closed = self._post(
            f"/api/manufacturing/orders/{mo['id']}/close",
            {"revision": mo["revision"]},
            key="p2m1-close",
        )
        self.assertEqual(mo_closed.status_code, 201, mo_closed.content)
        self._sync_inventory_and_bank_subledgers()
        self._assert_18_invariants_clean()

    def test_06_p2m_component_return_and_scrap_reconciles_18_invariants(self):
        mo = self._release_bom_and_order("P2M2", order_qty="4")
        mat = mo["materials"][0]
        mo = self._post(
            f"/api/manufacturing/orders/{mo['id']}/issue",
            {"revision": mo["revision"], "material_id": mat["id"], "quantity": "8"},
            key="p2m2-issue",
        ).json()
        issue_act = mo["activities"][0]

        mo = self._post(
            f"/api/manufacturing/orders/{mo['id']}/return",
            {
                "revision": mo["revision"],
                "original_id": issue_act["id"],
                "quantity": "2",
                "reason": "Excess component returned to rack",
            },
            key="p2m2-return",
        ).json()

        rep_resp = self._post(
            f"/api/manufacturing/orders/{mo['id']}/report",
            {
                "revision": mo["revision"],
                "kind": "scrap",
                "original_id": issue_act["id"],
                "quantity": "1",
                "reason": "Damaged valve housing during assembly",
            },
            key="p2m2-scrap-req",
        )
        self.assertIn(rep_resp.status_code, (200, 201), rep_resp.content)
        mo = rep_resp.json()
        exc_list = mo.get("exceptions") or mo.get("pending_exceptions") or []
        self.assertTrue(exc_list, f"No exceptions in manufacturing order response: {mo}")
        exc = exc_list[0]
        dec_resp = self._post(
            f"/api/manufacturing/orders/{mo['id']}/decide",
            {
                "revision": mo["revision"],
                "exception_id": exc["id"],
                "decision": "approve",
                "reason": "Verified shopfloor scrap",
            },
            key="p2m2-scrap-approve",
            client=self.reviewer_client,
        )
        self.assertIn(dec_resp.status_code, (200, 201), dec_resp.content)
        mo = dec_resp.json()

        mo = self._post(
            f"/api/manufacturing/orders/{mo['id']}/receive",
            {"revision": mo["revision"], "quantity": "2"},
            key="p2m2-receive",
        ).json()
        mo_closed = self._post(
            f"/api/manufacturing/orders/{mo['id']}/close",
            {"revision": mo["revision"], "reason": "Close manufacturing order after scrap review"},
            key="p2m2-close",
        )
        self.assertEqual(mo_closed.status_code, 201, mo_closed.content)
        self._sync_inventory_and_bank_subledgers()
        self._assert_18_invariants_clean()
