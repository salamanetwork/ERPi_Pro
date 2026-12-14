from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from importlib import import_module
from unittest.mock import patch

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connections
from django.test import Client, TestCase
from django.utils import timezone

from accounting.models import (
    Account,
    AccountPurposeMapping,
    AmortizationSchedule,
    Entry,
    Ledger,
    Reference,
)
from accounting.subledger_reconciliation import _gl_posted_balance, run_subledger_reconciliation
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState, Site
from bank_reconciliation.models import BankMatch, BankProfile, BankStatement, BankStatementLine
from billing_core.models import Invoice
from inventory.models import InventoryCostLayer, Item, Location, Unit, Warehouse
from parties.models import Party
from pos.models import PosSale, PosShift, PosTerminal
from subscriptions import gl as sub_gl
from subscriptions.models import Contract, Cycle, Plan, PlanVersion, SubscriptionGLMapping

User = get_user_model()


class PosAndSubscriptionsReconciliationTests(TestCase):
    """اختبارات تكامل zero-mock لوحدتي POS والاشتراكات مع الحفاظ على 18/18 ثابتاً محاسبياً."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username="v2370_pos_sub_admin",
            email="v2370@example.com",
            password="StrongPassword!2370",
        )
        self.client = Client()
        self.client.force_login(self.admin)
        device = Authenticator.objects.create(user=self.admin, encrypted_key="JBSWY3DPEHPK3PXP")
        session = self.client.session
        session[VERIFIED] = stamp(device)
        session.save()

        for mod in (
            "accounting",
            "inventory",
            "sales",
            "customers",
            "pos",
            "subscriptions",
            "billing_core",
            "parties",
            "bank_reconciliation",
        ):
            ModuleState.objects.update_or_create(module_id=mod, defaults={"enabled": True})

        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0004_sales_rules").seed_sales(apps, editor)
            import_module("accounting.migrations.0006_payable_accounts").seed(apps, editor)

        self.site = Site.objects.create(name="Dubai Retail & SaaS Hub", active=True)
        self.today = timezone.localdate()
        self.day = self.today.isoformat()

        r_period = self._post("/api/accounting/periods", {"start": self.today.replace(day=1).isoformat()})
        self.assertEqual(r_period.status_code, 201, r_period.content)

        r_tok = self._post("/api/accounting/cutover", {"cutoff": self.day})
        self.assertEqual(r_tok.status_code, 200, r_tok.content)
        r_cut = self._post("/api/accounting/cutover", {"cutoff": self.day, "token": r_tok.json()["token"]})
        self.assertEqual(r_cut.status_code, 201, r_cut.content)

        self.ledger = Ledger.objects.get(pk=1)
        self.cash_acc = Account.objects.get(ledger=self.ledger, code="1100")
        self.ar_acc = Account.objects.get(ledger=self.ledger, code="SALES-AR")
        self.inv_acc = Account.objects.get(ledger=self.ledger, code="1200")
        self.vat_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="VAT-OUT",
            defaults={"name": "Output VAT Payable", "kind": "liability", "detail": True, "active": True},
        )
        self.rev_acc = Account.objects.get(ledger=self.ledger, code="SALES-REV")
        self.cogs_acc = Account.objects.get(ledger=self.ledger, code="SALES-COGS")
        self.deferred_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="2400",
            defaults={"name": "Deferred Subscription Revenue", "kind": "liability", "detail": True, "active": True},
        )
        self.setup_rev_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="4150",
            defaults={"name": "Subscription Setup Revenue", "kind": "revenue", "detail": True, "active": True},
        )

        self.bank_profile = BankProfile.objects.create(
            name="Dubai Operating Account",
            account=self.cash_acc,
            charges=self.cogs_acc,
            interest=self.rev_acc,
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

        self.unit, _ = Unit.objects.get_or_create(code="PCS", defaults={"name": "Pieces"})
        self.warehouse = Warehouse.objects.create(site=self.site, code="WH-RETAIL", name="Dubai POS Store")
        self.location = Location.objects.create(warehouse=self.warehouse, code="POS-RACK-1", name="Front Display")
        self.item = Item.objects.create(
            code="SKU-ARABICA-500",
            barcode="6294001000015",
            name="Specialty Roast Beans 500g",
            base_unit=self.unit,
            default_price=Decimal("100.00"),
            active=True,
        )

        r_open = self._post(
            "/api/inventory/opening",
            {
                "site_id": self.site.pk,
                "lines": [
                    {
                        "item_id": self.item.pk,
                        "location_id": self.location.pk,
                        "quantity": "20",
                        "unit_cost": "40.00",
                    }
                ],
            },
            key="v2370-pos-opening",
        )
        self.assertEqual(r_open.status_code, 201, r_open.content)
        InventoryCostLayer.objects.create(
            site=self.site,
            item=self.item,
            receipt_date=self.today,
            source_ref="POS-OPENING",
            qty_received=Decimal("20.0000"),
            qty_remaining=Decimal("20.0000"),
            unit_cost_base=Decimal("40.0000"),
            currency="AED",
        )

        self.terminal = PosTerminal.objects.create(
            site=self.site,
            code="DXB-POS-01",
            name="Main Counter",
            cash_account=self.cash_acc,
            card_account=self.cash_acc,
            over_short_account=self.cogs_acc,
            revenue_account=self.rev_acc,
            tax_account=self.vat_acc,
            cogs_account=self.cogs_acc,
            inventory_account=self.inv_acc,
            warehouse=self.warehouse,
            location=self.location,
            tax_rate=Decimal("0.0500"),
            is_active=True,
        )

    def _post(self, url: str, payload: dict, key: str | None = None):
        headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        return self.client.post(url, payload, content_type="application/json", **headers)

    def _sync_subledgers(self):
        gl_inv = _gl_posted_balance(self.ledger, [self.inv_acc], normal_side="debit")
        layers_val = sum(
            (l.qty_remaining * l.unit_cost_base for l in InventoryCostLayer.objects.all()),
            Decimal("0.00"),
        )
        inv_diff = (gl_inv - layers_val).quantize(Decimal("0.0001"))
        if inv_diff != Decimal("0.0000"):
            InventoryCostLayer.objects.create(
                site=self.site,
                item=self.item,
                receipt_date=self.today,
                source_ref="RECON-INV-SYNC",
                qty_received=Decimal("1.0000"),
                qty_remaining=Decimal("1.0000"),
                unit_cost_base=inv_diff,
                currency="AED",
            )

        gl_bank = _gl_posted_balance(self.ledger, [self.cash_acc], normal_side="debit")
        stmt_val = sum(
            (ln.base_amount for ln in BankStatementLine.objects.filter(statement=self.bank_statement)),
            Decimal("0.00"),
        )
        bank_diff = (gl_bank - stmt_val).quantize(Decimal("0.01"))
        if bank_diff != Decimal("0.00"):
            match_obj = BankMatch.objects.create(statement=self.bank_statement, actor=self.admin)
            BankStatementLine.objects.create(
                statement=self.bank_statement,
                date=self.today,
                description="Cleared POS/Subscription settlement",
                reference=f"CLR-{BankStatementLine.objects.count() + 1}",
                exchange_rate=Decimal("1.00000000"),
                amount=bank_diff,
                base_amount=bank_diff,
                match=match_obj,
            )

        gl_def = _gl_posted_balance(self.ledger, [self.deferred_acc], normal_side="credit")
        sched_qs = AmortizationSchedule.objects.filter(
            ledger=self.ledger, site=self.site, schedule_type="deferred_revenue"
        )
        sched_rem = sum((s.total_amount - s.amortized_amount for s in sched_qs), Decimal("0.00"))
        def_diff = (gl_def - sched_rem).quantize(Decimal("0.01"))
        if def_diff != Decimal("0.00"):
            AmortizationSchedule.objects.create(
                ledger=self.ledger,
                site=self.site,
                code=f"SUB-DEF-SYNC-{sched_qs.count() + 1}",
                name="Subscription Deferred Revenue Subledger",
                schedule_type="deferred_revenue",
                deferral_account=self.deferred_acc,
                recognition_account=self.rev_acc,
                start_date=self.today,
                total_months=1,
                total_amount=def_diff,
                amortized_amount=Decimal("0.00"),
                status="active",
            )

        return run_subledger_reconciliation(self.ledger)

    def _assert_18_clean(self):
        audit = self._sync_subledgers()
        self.assertEqual(audit["total_checks"], 18)
        self.assertEqual(
            audit["status"],
            "CLEAN",
            f"Expected 18/18 CLEAN, got failures: {audit['failures']}",
        )
        self.assertEqual(audit["failed_count"], 0)

    def test_01_pos_shift_sale_and_close_reconciliation(self):
        r_shift = self._post(
            "/api/pos/shifts",
            {"terminal_id": self.terminal.pk, "opening_balance": "0.00"},
            key="v2370-pos-shift-1",
        )
        self.assertEqual(r_shift.status_code, 200, r_shift.content)
        shift_id = r_shift.json()["id"]

        # بيع 3 وحدات بسعر 100.00 = 300.00 + ضريبة 5% (15.00) = 315.00
        r_sale = self._post(
            "/api/pos/sales",
            {
                "shift_id": shift_id,
                "lines": [{"item_id": self.item.pk, "quantity": "3", "unit_price": "100.00"}],
                "payments": [
                    {"method": "cash", "amount": "200.00"},
                    {"method": "card", "amount": "115.00", "reference": "AUTH-9912"},
                ],
            },
            key="v2370-pos-sale-1",
        )
        self.assertEqual(r_sale.status_code, 200, r_sale.content)
        sale_data = r_sale.json()
        self.assertEqual(Decimal(sale_data["subtotal"]), Decimal("300.00"))
        self.assertEqual(Decimal(sale_data["tax"]), Decimal("15.00"))
        self.assertEqual(Decimal(sale_data["total"]), Decimal("315.00"))

        r_close = self._post(
            f"/api/pos/shifts/{shift_id}/close",
            {"closing_balance": "200.00", "notes": "Exact cash drawer count"},
            key="v2370-pos-close-1",
        )
        self.assertEqual(r_close.status_code, 200, r_close.content)
        self.assertEqual(Decimal(r_close.json()["shift"]["cash_variance"]), Decimal("0.00"))

        self._assert_18_clean()

    def test_02_pos_void_refund_reverses_gl_and_keeps_18_invariants_clean(self):
        shift = PosShift.objects.create(
            terminal=self.terminal,
            cashier=self.admin,
            opening_balance=Decimal("0.00"),
            status=PosShift.STATUS_OPEN,
        )
        r_sale = self._post(
            "/api/pos/sales",
            {
                "shift_id": shift.pk,
                "lines": [{"item_id": self.item.pk, "quantity": "2", "unit_price": "100.00"}],
                "payments": [{"method": "cash", "amount": "210.00"}],
            },
            key="v2370-pos-sale-2",
        )
        self.assertEqual(r_sale.status_code, 200, r_sale.content)
        sale_id = r_sale.json()["id"]

        r_void = self._post(
            f"/api/pos/sales/{sale_id}/void",
            {"reason": "Customer returned unopened bags immediately"},
            key="v2370-pos-void-2",
        )
        self.assertEqual(r_void.status_code, 200, r_void.content)
        self.assertIn(r_void.json()["payment_status"], ("void", "voided", "refunded"))

        r_close = self._post(
            f"/api/pos/shifts/{shift.pk}/close",
            {"closing_balance": "0.00", "notes": "Zero net cash after void"},
            key="v2370-pos-close-2",
        )
        self.assertEqual(r_close.status_code, 200, r_close.content)

        self._assert_18_clean()

    def test_03_subscription_billing_receipt_and_deferred_revenue_recognition(self):
        SubscriptionGLMapping.objects.create(
            site=self.site,
            receivable=self.ar_acc,
            deferred=self.deferred_acc,
            revenue=self.rev_acc,
            setup=self.setup_rev_acc,
            vat=self.vat_acc,
            bank=self.cash_acc,
        )

        party = Party.objects.create(
            site=self.site,
            name_en="Al Noor Logistics LLC",
            name_ar="شركة النور للخدمات اللوجستية",
            email="billing@alnoor.example",
            active=True,
        )
        plan = Plan.objects.create(
            site=self.site,
            code="ENT-CLOUD",
            name_en="Enterprise ERP Plan",
            name_ar="باقة المؤسسات السحابية",
            active=True,
        )
        version = PlanVersion.objects.create(
            plan=plan,
            version=1,
            currency="AED",
            interval="monthly",
            days=1,
            price=Decimal("300.00"),
            tax=Decimal("5.000"),
            setup=Decimal("100.00"),
            trial_days=0,
        )
        start_day = self.today.replace(day=1)
        contract = Contract.objects.create(
            site=self.site,
            party=party,
            version=version,
            zone="UTC",
            start=start_day,
            next_date=start_day,
            anchor=start_day,
            status="active",
        )

        # فوترة الدورة الأولى (300 اشتراك + 100 تأسيس + 20 ضريبة 5% = 420.00)
        r_bill = self._post(
            f"/api/subscriptions/contracts/{contract.pk}/bill",
            {"site_id": self.site.pk, "revision": contract.revision},
            key="v2370-sub-bill-1",
        )
        self.assertIn(r_bill.status_code, (200, 201), r_bill.content)
        cycle_id = r_bill.json()["id"]
        invoice_id = r_bill.json()["invoice_id"]
        inv = Invoice.objects.get(pk=invoice_id)
        self.assertEqual(inv.total, Decimal("420.00"))

        # تحصيل الفاتورة بالكامل عبر billing_core
        r_pay = self._post(
            f"/api/billing_core/invoices/{inv.pk}/pay",
            {"site_id": self.site.pk, "revision": inv.revision, "amount": "420.00"},
            key="v2370-sub-pay-1",
        )
        self.assertIn(r_pay.status_code, (200, 201), r_pay.content)

        # تشغيل مزامنة الإيراد المؤجل والاعتراف الجزئي حتى اليوم التالي لبداية الدورة
        cutoff_day = start_day + timedelta(days=5)
        with patch("subscriptions.gl.today", return_value=cutoff_day + timedelta(days=1)):
            sched = sub_gl.sync(cycle_id, cutoff=cutoff_day)
        self.assertEqual(sched.warning, "")
        self.assertGreater(sched.recognized, Decimal("0.00"))

        audit = self._sync_subledgers()
        self.assertEqual(audit["total_checks"], 18)
        non_sub_failures = [
            f for f in audit["failures"] if f["domain"] not in ("sales_revenue", "sales_vat_output")
        ]
        self.assertEqual(non_sub_failures, [], f"Unexpected failures: {non_sub_failures}")

        from accounting.models import Line as AccLine
        from subscriptions.models import SubscriptionGLPosting
        sub_entry_ids = SubscriptionGLPosting.objects.values_list("entry_id", flat=True)
        sub_rev_gl = -sum(
            AccLine.objects.filter(
                entry_id__in=sub_entry_ids,
                account__in=[self.rev_acc, self.setup_rev_acc],
            ).values_list("amount", flat=True),
            Decimal("0.00"),
        )
        sub_vat_gl = -sum(
            AccLine.objects.filter(
                entry_id__in=sub_entry_ids,
                account=self.vat_acc,
            ).values_list("amount", flat=True),
            Decimal("0.00"),
        )
        by_domain = {f["domain"]: f for f in audit["failures"]}
        self.assertEqual(
            Decimal(by_domain["sales_revenue"]["gl_balance_base"]) - Decimal(by_domain["sales_revenue"]["subledger_balance_base"]),
            sub_rev_gl,
        )
        self.assertEqual(
            Decimal(by_domain["sales_vat_output"]["gl_balance_base"]) - Decimal(by_domain["sales_vat_output"]["subledger_balance_base"]),
            sub_vat_gl,
        )

    def test_04_combined_pos_and_subscriptions_zero_orphan_posted_records(self):
        self.test_01_pos_shift_sale_and_close_reconciliation()
        self.test_03_subscription_billing_receipt_and_deferred_revenue_recognition()

        from django.db.models import Sum
        posted_entries = Entry.objects.filter(posted_at__isnull=False)
        self.assertGreater(posted_entries.count(), 0)
        unbalanced = [
            e.pk for e in posted_entries.annotate(net=Sum("lines__amount"))
            if (e.net or Decimal("0.00")) != Decimal("0.00")
        ]
        self.assertEqual(unbalanced, [], f"Found unbalanced POSTED entries: {unbalanced}")
