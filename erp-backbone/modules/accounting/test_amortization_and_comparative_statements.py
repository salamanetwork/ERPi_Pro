from datetime import date
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connections
from django.test import TransactionTestCase
from django.utils import timezone

from accounting.models import (
    Account,
    AmortizationRun,
    AmortizationSchedule,
    BudgetMonth,
    BudgetVersion,
    Entry,
    Ledger,
    Line,
    Period,
    Reference,
)
from backbone.models import ModuleState
from purchasing.test_orders import PurchaseOrderFixture


class AmortizationAndComparativeStatementsTests(PurchaseOrderFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        ModuleState.objects.update_or_create(module_id="accounting", defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)

        self.site = self.east
        self.ledger = Ledger.objects.first()
        self.ledger.currency = "AED"
        self.ledger.save(update_fields=["currency"])

        for start_str in ("2026-01-01", "2026-02-01", "2026-03-01"):
            r = self.post("/api/accounting/periods", {"start": start_str})
            self.assertEqual(r.status_code, 201, r.content)

        preview = self.post("/api/accounting/cutover", {"cutoff": "2026-01-01"}).json()
        act = self.post("/api/accounting/cutover", {"cutoff": preview["cutoff"], "token": preview["token"]})
        self.assertEqual(act.status_code, 201, act.content)

        self.p1 = Period.objects.get(start=date(2026, 1, 1))
        self.p2 = Period.objects.get(start=date(2026, 2, 1))
        self.p3 = Period.objects.get(start=date(2026, 3, 1))

        self.center = Reference.objects.create(
            ledger=self.ledger, kind="cost_center", code="CC-OPS", name="Operations"
        )
        self.cash = Account.objects.create(
            ledger=self.ledger, code="1010-CASH", name="Cash", kind="asset", detail=True, active=True
        )
        self.equity = Account.objects.create(
            ledger=self.ledger, code="3010-CAP", name="Share Capital", kind="equity", detail=True, active=True
        )
        self.sales_rev = Account.objects.create(
            ledger=self.ledger, code="4010-SALES", name="Service Revenue", kind="revenue", detail=True, active=True
        )
        self.rent_exp = Account.objects.create(
            ledger=self.ledger, code="5010-RENT", name="Office Rent", kind="expense", detail=True, active=True
        )

    def _post_journal(self, period, day, desc, lines):
        entry = Entry.objects.create(
            ledger=self.ledger,
            period=period,
            date=day,
            description=desc,
            kind="manual",
            created_by="tester",
            posted_by="tester",
            posted_at=timezone.now(),
        )
        Line.objects.bulk_create([
            Line(entry=entry, account=acct, amount=amt, site=self.site, cost_center=self.center)
            for acct, amt in lines
        ])
        return entry

    def test_amortization_lifecycle_rounding_and_close_readiness_gate(self):
        # 1. Create Prepaid Expense schedule (100.00 over 3 months -> 33.33, 33.33, 33.34)
        res1 = self.post(
            "/api/accounting/amortization-schedules",
            {
                "code": "PRE-INS-2026",
                "name": "Annual Insurance Prepaid",
                "schedule_type": "prepaid_expense",
                "reference_number": "POL-9001",
                "start_date": "2026-01-01",
                "total_months": 3,
                "total_amount": "100.00",
                "site_id": self.site.id,
                "cost_center_id": self.center.id,
            },
            HTTP_IDEMPOTENCY_KEY="amort-sched-1",
        )
        self.assertEqual(res1.status_code, 201, res1.content)
        body1 = res1.json()
        self.assertEqual(body1["deferral_account_code"], "PREPAID-EXP")
        self.assertEqual(body1["recognition_account_code"], "AMORT-EXP")

        # 2. Create Deferred Revenue schedule (600.00 over 3 months -> 200.00/month)
        res2 = self.post(
            "/api/accounting/amortization-schedules",
            {
                "code": "DEF-SUB-2026",
                "name": "Enterprise SaaS Annual Contract",
                "schedule_type": "deferred_revenue",
                "reference_number": "INV-7712",
                "start_date": "2026-01-01",
                "total_months": 3,
                "total_amount": "600.00",
                "site_id": self.site.id,
                "cost_center_id": self.center.id,
            },
            HTTP_IDEMPOTENCY_KEY="amort-sched-2",
        )
        self.assertEqual(res2.status_code, 201, res2.content)

        # 3. Period 1 readiness check warns on unposted amortization
        r_ready = self.client.get(f"/api/accounting/periods/{self.p1.id}/readiness")
        self.assertEqual(r_ready.status_code, 200, r_ready.content)
        checks = {c["key"]: c for c in r_ready.json()["checks"]}
        self.assertIn("unposted_period_amortization", checks)
        self.assertEqual(checks["unposted_period_amortization"]["status"], "WARN")
        self.assertEqual(checks["unposted_period_amortization"]["count"], 2)
        self.assertEqual(checks["unposted_period_amortization"]["total_amount"], "233.33")

        # 4. Run amortization for Period 1, Period 2, and Period 3
        for idx, (period, exp_prepaid, exp_total) in enumerate(
            [
                (self.p1, "33.33", "233.33"),
                (self.p2, "33.33", "233.33"),
                (self.p3, "33.34", "233.34"),
            ],
            start=1,
        ):
            run_res = self.post(
                f"/api/accounting/periods/{period.id}/amortization-run",
                {},
                HTTP_IDEMPOTENCY_KEY=f"amort-run-p{idx}",
            )
            self.assertEqual(run_res.status_code, 201, run_res.content)
            run_data = run_res.json()
            self.assertEqual(run_data["prepaid_total"], exp_prepaid)
            self.assertEqual(run_data["deferred_revenue_total"], "200.00")
            self.assertEqual(run_data["total_amount"], exp_total)

        # 5. Re-running Period 1 is blocked (no eligible schedules left)
        dup_run = self.post(
            f"/api/accounting/periods/{self.p1.id}/amortization-run",
            {},
            HTTP_IDEMPOTENCY_KEY="amort-run-p1-again",
        )
        self.assertEqual(dup_run.status_code, 409)

        # 6. Both schedules are now completed with zero remaining
        sched_pre = AmortizationSchedule.objects.get(code="PRE-INS-2026")
        sched_def = AmortizationSchedule.objects.get(code="DEF-SUB-2026")
        self.assertEqual(sched_pre.status, "completed")
        self.assertEqual(sched_pre.amortized_amount, Decimal("100.00"))
        self.assertEqual(sched_pre.remaining_amount, Decimal("0.00"))
        self.assertEqual(sched_def.status, "completed")
        self.assertEqual(sched_def.amortized_amount, Decimal("600.00"))
        self.assertEqual(AmortizationRun.objects.count(), 3)

        # 7. Readiness check for Period 1 now passes unposted_period_amortization
        r_ready_after = self.client.get(f"/api/accounting/periods/{self.p1.id}/readiness")
        checks_after = {c["key"]: c for c in r_ready_after.json()["checks"]}
        self.assertEqual(checks_after["unposted_period_amortization"]["status"], "PASS")

        # 8. Report & CSV UTF-8-SIG export
        rep = self.client.get("/api/accounting/reports/amortization-schedule")
        self.assertEqual(rep.status_code, 200)
        self.assertEqual(rep.json()["summary"]["total_schedules"], 2)
        csv_rep = self.client.get("/api/accounting/reports/amortization-schedule?format=csv")
        self.assertEqual(csv_rep.status_code, 200)
        self.assertTrue(csv_rep.content.startswith(b"\xef\xbb\xbfCode,Name,Type"))

    def test_comparative_income_statement_and_balance_sheet_with_budget_variance(self):
        # Capital injection in Jan
        self._post_journal(
            self.p1,
            date(2026, 1, 2),
            "Capital Injection",
            [(self.cash, Decimal("10000.00")), (self.equity, Decimal("-10000.00"))],
        )
        # Jan Revenue 4000, Rent 1500 -> Net 2500
        self._post_journal(
            self.p1,
            date(2026, 1, 15),
            "Jan Revenue",
            [(self.cash, Decimal("4000.00")), (self.sales_rev, Decimal("-4000.00"))],
        )
        self._post_journal(
            self.p1,
            date(2026, 1, 20),
            "Jan Rent",
            [(self.rent_exp, Decimal("1500.00")), (self.cash, Decimal("-1500.00"))],
        )

        # Feb Revenue 5000 (+25% vs Jan), Rent 1800 (+20% vs Jan) -> Net 3200 (+28% vs Jan)
        self._post_journal(
            self.p2,
            date(2026, 2, 15),
            "Feb Revenue",
            [(self.cash, Decimal("5000.00")), (self.sales_rev, Decimal("-5000.00"))],
        )
        self._post_journal(
            self.p2,
            date(2026, 2, 20),
            "Feb Rent",
            [(self.rent_exp, Decimal("1800.00")), (self.cash, Decimal("-1800.00"))],
        )

        # 1. Comparative Income Statement (Feb vs Jan prior period)
        pnl_res = self.client.get(
            "/api/accounting/reports/comparative-statement"
            "?statement=income_statement&start=2026-02-01&end=2026-02-28"
            "&compare_mode=prior_period&compare_start=2026-01-01&compare_end=2026-01-31"
        )
        self.assertEqual(pnl_res.status_code, 200, pnl_res.content)
        pnl = pnl_res.json()
        self.assertEqual(pnl["totals"]["revenue"]["current"], "5000.00")
        self.assertEqual(pnl["totals"]["revenue"]["comparative"], "4000.00")
        self.assertEqual(pnl["totals"]["revenue"]["variance"], "1000.00")
        self.assertEqual(pnl["totals"]["revenue"]["variance_pct"], "25.00")
        self.assertEqual(pnl["totals"]["net_income"]["current"], "3200.00")
        self.assertEqual(pnl["totals"]["net_income"]["comparative"], "2500.00")
        self.assertEqual(pnl["totals"]["net_income"]["variance"], "700.00")
        self.assertEqual(pnl["totals"]["net_income"]["variance_pct"], "28.00")

        # 2. Comparative Income Statement vs Budget
        creator = get_user_model().objects.first()
        bv_rev = BudgetVersion.objects.create(
            site=self.site, center=self.center, account=self.sales_rev, year=2026, version=1, current=True, created_by=creator
        )
        BudgetMonth.objects.create(
            budget=bv_rev,
            site=self.site,
            center=self.center,
            account=self.sales_rev,
            year=2026,
            version=1,
            month=2,
            amount=Decimal("4500.00"),
        )
        bv_exp = BudgetVersion.objects.create(
            site=self.site, center=self.center, account=self.rent_exp, year=2026, version=1, current=True, created_by=creator
        )
        BudgetMonth.objects.create(
            budget=bv_exp,
            site=self.site,
            center=self.center,
            account=self.rent_exp,
            year=2026,
            version=1,
            month=2,
            amount=Decimal("2000.00"),
        )
        pnl_bud = self.client.get(
            "/api/accounting/reports/comparative-statement"
            "?statement=income_statement&start=2026-02-01&end=2026-02-28&compare_mode=budget"
        )
        self.assertEqual(pnl_bud.status_code, 200, pnl_bud.content)
        b_data = pnl_bud.json()
        self.assertEqual(b_data["totals"]["revenue"]["variance"], "500.00")
        self.assertEqual(b_data["totals"]["expenses"]["variance"], "-200.00")
        self.assertEqual(b_data["totals"]["net_income"]["current"], "3200.00")
        self.assertEqual(b_data["totals"]["net_income"]["comparative"], "2500.00")

        # 3. Comparative Balance Sheet (2026-02-28 vs 2026-01-31)
        bs_res = self.client.get(
            "/api/accounting/reports/comparative-statement"
            "?statement=balance_sheet&as_of=2026-02-28&compare_as_of=2026-01-31"
        )
        self.assertEqual(bs_res.status_code, 200, bs_res.content)
        bs = bs_res.json()
        self.assertTrue(bs["balanced"]["current"])
        self.assertTrue(bs["balanced"]["comparative"])
        self.assertEqual(bs["totals"]["assets"]["current"], "15700.00")
        self.assertEqual(bs["totals"]["assets"]["comparative"], "12500.00")
        self.assertEqual(bs["totals"]["assets"]["variance"], "3200.00")
        self.assertEqual(bs["totals"]["liabilities_and_equity"]["current"], "15700.00")

        # 4. CSV UTF-8-SIG exports for both statements
        csv_pnl = self.client.get(
            "/api/accounting/reports/comparative-statement"
            "?statement=income_statement&start=2026-02-01&end=2026-02-28&format=csv"
        )
        self.assertEqual(csv_pnl.status_code, 200)
        self.assertTrue(csv_pnl.content.startswith(b"\xef\xbb\xbfSection,Account Code"))

        csv_bs = self.client.get(
            "/api/accounting/reports/comparative-statement"
            "?statement=balance_sheet&as_of=2026-02-28&format=csv"
        )
        self.assertEqual(csv_bs.status_code, 200)
        self.assertTrue(csv_bs.content.startswith(b"\xef\xbb\xbfSection,Account Code"))
