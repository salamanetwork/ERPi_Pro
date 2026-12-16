import io
import zipfile
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from xml.etree import ElementTree

from django.test import TestCase
from django.utils import timezone

from backbone.http import Problem
from backbone.models import Site
from .custom_reports import evaluate_custom_report, render_pdf_bytes, render_xlsx_bytes
from .models import Account, CustomReportTemplate, Entry, Ledger, Line, Reference


class FinancialReports(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ledger, _ = Ledger.objects.update_or_create(
            pk=1, defaults={"currency": "AED", "activated_at": timezone.now()}
        )
        cls.a = Site.objects.create(name="Report A")
        cls.b = Site.objects.create(name="Report B")
        cls.user = SimpleNamespace(is_superuser=False, _erp_assignments=[
            (cls.a.pk, ["accounting.view"])
        ], _erp_delegations=[])
        cls.tpl = CustomReportTemplate.objects.create(name_en="Results", name_ar="الدخل")
        cls.cash = cls.account("R100", "asset")
        cls.sales = cls.account("R400", "revenue")
        cls.cost = cls.account("R500", "expense")
        cls.day = date(2026, 1, 10)
        cls.post(cls.a, cls.cash, cls.sales, 100000)
        cls.post(cls.a, cls.cost, cls.cash, 60000)
        cls.post(cls.b, cls.cash, cls.sales, 700)

    @classmethod
    def account(cls, code, kind):
        return Account.objects.create(ledger=cls.ledger, code=code, kind=kind, detail=True, name="حساب " + code)

    @classmethod
    def post(cls, site, debit, credit, amount, posted=True, center=None):
        entry = Entry.objects.create(ledger=cls.ledger, date=cls.day, kind="manual",
                                     posted_at=timezone.now() if posted else None)
        for account, value in ((debit, amount), (credit, -amount)):
            Line.objects.create(entry=entry, site=site, account=account, amount=value, cost_center=center)

    def run_report(self, **options):
        params = dict(date_from=self.day, date_to=self.day, user=self.user)
        return evaluate_custom_report(self.tpl, **{**params, **options})

    def test_foreign_site_denied(self):
        with self.assertRaises(Problem):
            self.run_report(site_id=self.b.pk)

    def test_no_implicit_global_access(self):
        with self.assertRaises(Problem):
            self.run_report(user=None)

    def test_empty_grants_denied(self):
        self.user._erp_assignments = []
        with self.assertRaises(Problem):
            self.run_report()

    def test_scoped_total(self):
        self.assertEqual(self.run_report()["totals"]["credit"], "160000.00")

    def test_explicit_permitted_site(self):
        self.assertEqual(self.run_report(site_id=self.a.pk)["totals"]["debit"], "160000.00")

    def test_global_aggregate(self):
        self.assertEqual(self.run_report(user=SimpleNamespace(is_superuser=True))["totals"]["debit"], "160700.00")

    def test_foreign_currency_label_denied(self):
        self.tpl.currency = "USD"
        with self.assertRaises(Problem):
            self.run_report()

    def test_reversed_range_denied(self):
        with self.assertRaises(Problem):
            self.run_report(date_from=date(2026, 2, 1))

    def test_inactive_historical_account(self):
        Account.objects.filter(pk=self.cash.pk).update(active=False)
        self.assertIn("R100", [r["code"] for r in self.run_report()["rows"]])

    def test_opening_is_separate(self):
        later = date(2026, 2, 1)
        cash = self.run_report(date_from=later, date_to=later)["rows"][0]
        self.assertEqual((cash["opening"], cash["debit"], cash["balance"]), ("40000.00", "0.00", "40000.00"))

    def test_movement_not_netted(self):
        cash = self.run_report()["rows"][0]
        self.assertEqual((cash["debit"], cash["credit"]), ("100000.00", "60000.00"))

    def test_balanced_ledger(self):
        self.assertEqual(self.run_report()["totals"]["net_balance"], "0.00")

    def test_income_result(self):
        self.tpl.account_kinds = ["revenue", "expense"]
        self.assertEqual(self.run_report()["totals"]["net_balance"], "40000.00")

    def test_income_alias(self):
        self.post(self.a, self.cash, self.account("R410", "income"), 30)
        self.tpl.account_kinds = ["revenue"]
        self.assertEqual(self.run_report()["totals"]["net_balance"], "100030.00")

    def test_prior_income_excluded(self):
        self.tpl.account_kinds = ["revenue", "expense"]
        later = date(2026, 2, 1)
        self.assertEqual(self.run_report(date_from=later, date_to=later)["totals"]["net_balance"], "0.00")

    def test_unposted_excluded(self):
        self.post(self.a, self.cash, self.sales, 555, posted=False)
        self.assertEqual(self.run_report()["totals"]["debit"], "160000.00")

    def test_cost_center(self):
        center = Reference.objects.create(ledger=self.ledger, kind="cost", code="CENTER", name="Test")
        self.post(self.a, self.cost, self.cash, 80, center=center)
        self.tpl.cost_center_code = center.code
        self.assertEqual(self.run_report()["totals"]["debit"], "80.00")

    def test_pdf_all_pages(self):
        report = self.run_report()
        report["rows"] *= 20
        pdf = render_pdf_bytes(report)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreaterEqual(pdf.count(b"/Type /Page"), 3)

    def test_excel_detail(self):
        data = render_xlsx_bytes(self.run_report())
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            xml = ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml"))
        self.assertEqual(len(xml.findall(".//{*}row")), 8)
        self.assertIn("حساب R400", "".join(xml.itertext()))

    def test_multipage_arabic_pdf_renders_without_trailer_loop(self):
        import re
        from accounting.custom_reports import render_pdf_bytes

        report = self.run_report()
        base_row = dict(report["rows"][0])
        report["title_ar"] = "تقرير ١٠٠ حساب عربي متعدد الصفحات"
        report["rows"] = [
            {
                **base_row,
                "code": f"6{idx:04d}",
                "name": f"مصروف تشغيلي عربي رقم {idx}",
                "debit": "10.00",
                "credit": "0.00",
                "balance": "10.00",
            }
            for idx in range(1, 101)
        ]

        pdf_bytes = render_pdf_bytes(report)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        self.assertTrue(pdf_bytes.rstrip().endswith(b"%%EOF"))
        self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", pdf_bytes)), 4)
