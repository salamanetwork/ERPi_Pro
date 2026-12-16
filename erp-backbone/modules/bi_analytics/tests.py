from datetime import timedelta
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounting.models import Account, Entry, Ledger, Line, Period, SupplierInvoice
from backbone.models import Assignment, Role, Site
from bi_analytics.models import ExecutiveSnapshot
from bi_analytics.services import capture_snapshot, compute_site_kpis, forecast_cashflow
from purchasing.models import PurchaseOrder, Requisition, Supplier
from sales.models import Customer, Document as SalesDocument


class ExecutiveBiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("bi_exec")
        self.site_east = Site.objects.create(name="Dubai East")
        self.site_west = Site.objects.create(name="Abu Dhabi West")
        self.client.force_login(self.user)

        self.ledger, _ = Ledger.objects.get_or_create(pk=1, defaults={"currency": "AED"})
        today = timezone.localdate()
        self.period = Period.objects.create(
            ledger=self.ledger,
            start=today.replace(day=1),
            end=today.replace(day=28),
        )
        self.cash_acc = Account.objects.create(ledger=self.ledger, code="1010", name="Main Cash Bank", kind="asset", detail=True)
        self.ar_acc = Account.objects.create(ledger=self.ledger, code="1110", name="Accounts Receivable", kind="asset", detail=True)
        self.ap_acc = Account.objects.create(ledger=self.ledger, code="2010", name="Accounts Payable", kind="liability", detail=True)
        self.rev_acc = Account.objects.create(ledger=self.ledger, code="4010", name="Operating Revenue", kind="revenue", detail=True)
        self.exp_acc = Account.objects.create(ledger=self.ledger, code="5010", name="Operating Expense", kind="expense", detail=True)

        entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.period,
            currency="AED",
            exchange_rate=Decimal("1.000000"),
            date=today,
            source_date=today,
            description="East Opening & MTD Activity",
            kind="manual",
            posted_at=timezone.now(),
        )
        Line.objects.create(entry=entry, account=self.cash_acc, amount=Decimal("120000.00"), transaction_amount=Decimal("120000.00"), site=self.site_east)
        Line.objects.create(entry=entry, account=self.ar_acc, amount=Decimal("30000.00"), transaction_amount=Decimal("30000.00"), site=self.site_east)
        Line.objects.create(entry=entry, account=self.ap_acc, amount=Decimal("-50000.00"), transaction_amount=Decimal("-50000.00"), site=self.site_east)
        Line.objects.create(entry=entry, account=self.rev_acc, amount=Decimal("-100000.00"), transaction_amount=Decimal("-100000.00"), site=self.site_east)

    def _permit(self, *perms, site=None):
        role = Role.objects.create(name=" / ".join(perms), permissions=list(perms))
        Assignment.objects.create(user=self.user, role=role, site=site)

    def test_kpi_calculation_and_snapshot_capture(self):
        kpis = compute_site_kpis(site_id=self.site_east.pk)
        self.assertEqual(kpis["cash_balance"], "120000.00")
        self.assertEqual(kpis["ar_balance"], "30000.00")
        self.assertEqual(kpis["ap_balance"], "50000.00")
        self.assertEqual(kpis["revenue_mtd"], "100000.00")
        self.assertEqual(kpis["quick_ratio"], "3.00")

        snap = capture_snapshot(site_id=self.site_east.pk)
        self.assertEqual(snap.cash_balance, Decimal("120000.00"))
        self.assertEqual(ExecutiveSnapshot.objects.count(), 1)

    def test_cashflow_forecast_buckets(self):
        today = timezone.localdate()
        cust = Customer.objects.create(code="C01", name="Alpha Client")
        sup = Supplier.objects.create(code="S01", name="Beta Vendor")
        pr = Requisition.objects.create(
            number="PR-99",
            title="Vendor Service PR",
            site=self.site_east,
            currency="AED",
            lines=[],
            total=Decimal("15000.00"),
            status="approved",
        )
        po = PurchaseOrder.objects.create(
            source_pr=pr,
            number="PO-99",
            site=self.site_east,
            supplier=sup,
            title="Vendor Service PO",
            currency="AED",
            lines=[],
            total=Decimal("15000.00"),
            price_changes=[],
            status="issued",
            issued_by=self.user,
        )
        SalesDocument.objects.create(
            kind="invoice",
            site=self.site_east,
            customer=cust,
            date=today,
            due=today + timedelta(days=10),
            status="posted",
            currency="AED",
            exchange_rate=Decimal("1.000000"),
            amount=Decimal("40000.00"),
        )
        SupplierInvoice.objects.create(
            order=po,
            supplier=sup,
            site=self.site_east,
            supplier_number="INV-99",
            supplier_number_key="inv-99",
            invoice_date=today,
            due_date=today + timedelta(days=45),
            status="posted",
            currency="AED",
            exchange_rate=Decimal("1.000000"),
            draft_lines=[],
            declared_total=Decimal("15000.00"),
            total=Decimal("15000.00"),
            transaction_total=Decimal("15000.00"),
            created_by=self.user,
        )
        fc = forecast_cashflow(site_ids=[self.site_east.pk], horizon_days=90, as_of=today)
        self.assertEqual(fc["opening_cash"], "120000.00")
        self.assertEqual(fc["buckets"][0]["projected_inflow"], "40000.00")
        self.assertEqual(fc["buckets"][1]["projected_outflow"], "15000.00")
        self.assertEqual(fc["closing_cash"], "145000.00")

    def test_site_scoped_bi_api_and_thresholds(self):
        self._permit("bi.view", "bi.configure", "bi.export", site=self.site_east)

        r_forbidden = self.client.get(f"/api/bi/executive-summary?site_id={self.site_west.pk}")
        self.assertEqual(r_forbidden.status_code, 403)

        r_thr = self.client.post(
            "/api/bi/thresholds",
            {"site_id": self.site_east.pk, "metric_key": "operating_margin_pct", "comparator": "lt", "threshold_value": "120.00"},
            content_type="application/json",
        )
        self.assertEqual(r_thr.status_code, 201)

        r_ok = self.client.get(f"/api/bi/executive-summary?site_id={self.site_east.pk}")
        self.assertEqual(r_ok.status_code, 200)
        body = r_ok.json()
        self.assertEqual(body["kpis"]["cash_balance"], "120000.00")
        self.assertEqual(len(body["breaches"]), 1)

        r_cmp = self.client.get("/api/bi/site-comparison")
        self.assertEqual(r_cmp.status_code, 200)
        self.assertEqual(len(r_cmp.json()["sites"]), 1)
        self.assertEqual(r_cmp.json()["sites"][0]["site_id"], self.site_east.pk)

        r_csv = self.client.get("/api/bi/export.csv")
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("Dubai East", r_csv.content.decode("utf-8"))
