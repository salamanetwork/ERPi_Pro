import json
import uuid
from datetime import date
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.db import connections
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase

from accounting.models import Account, Entry, Ledger, Line, Period
from accounting.prepayment_audit import evaluate_period_close_readiness
from backbone.models import ModuleState
from hr.models import Compensation, EOSBPolicy, Employee
from purchasing.test_orders import PurchaseOrderFixture
from sales.models import Customer, Document as SalesDocument


class V225IAS19AndIFRS9Tests(PurchaseOrderFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        for mod in ("accounting", "hr", "payroll", "sales"):
            ModuleState.objects.update_or_create(module_id=mod, defaults={"enabled": True})

        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)

        self.actor_user = get_user_model().objects.first()
        self.site_hq = self.east
        self.ledger = Ledger.objects.first()
        self.ledger.currency = "AED"
        self.ledger.save(update_fields=["currency"])
        CenterModel = Compensation._meta.get_field("center").related_model
        self.cost_center = CenterModel.objects.filter(kind="center").first() or CenterModel.objects.create(ledger=self.ledger, kind="center", code="CC-HQ", name="Headquarters")

        for start_str in ("2026-01-01", "2026-02-01"):
            r = self.post("/api/accounting/periods", {"start": start_str})
            self.assertEqual(r.status_code, 201, r.content)

        preview = self.post("/api/accounting/cutover", {"cutoff": "2026-01-01"}).json()
        act = self.post("/api/accounting/cutover", {"cutoff": preview["cutoff"], "token": preview["token"]})
        self.assertEqual(act.status_code, 201, act.content)

        self.period_jan = Period.objects.get(ledger=self.ledger, start=date(2026, 1, 1))
        self.period_feb = Period.objects.get(ledger=self.ledger, start=date(2026, 2, 1))

        # Ensure GL accounts exist for IAS 19 EOSB & IFRS 9 ECL
        self.acc_eosb_exp = Account.objects.get_or_create(
            ledger=self.ledger, code="EOSB-EXPENSE", defaults={"name": "EOSB Gratuity Expense", "kind": "expense", "detail": True}
        )[0]
        self.acc_eosb_prov = Account.objects.get_or_create(
            ledger=self.ledger, code="EOSB-PROVISION", defaults={"name": "EOSB Gratuity Provision", "kind": "liability", "detail": True}
        )[0]
        self.acc_ecl_exp = Account.objects.get_or_create(
            ledger=self.ledger, code="ECL-EXPENSE", defaults={"name": "Expected Credit Loss Expense", "kind": "expense", "detail": True}
        )[0]
        self.acc_ecl_allow = Account.objects.get_or_create(
            ledger=self.ledger, code="AR-ECL-ALLOWANCE", defaults={"name": "Allowance for Expected Credit Losses", "kind": "asset", "detail": True}
        )[0]

    def post(self, path, payload=None, **kwargs):
        kwargs.setdefault("HTTP_IDEMPOTENCY_KEY", str(uuid.uuid4()))
        return super().post(path, payload or {}, **kwargs)

    def test_ias19_eosb_uae_ksa_accrual_posting_and_incremental_rollforward(self):
        # 1. Configure UAE Labor Law policy (21d <= 5y, 30d > 5y, 24-month cap)
        pol_res = self.post(
            "/api/hr/eosb/policy",
            {"site_id": self.site_hq.id, "jurisdiction": "uae_labor_law"},
        )
        self.assertIn(pol_res.status_code, (200, 201), pol_res.content)
        self.assertEqual(pol_res.json()["first_five_years_days"], "21.00")

        # Employee A: 2 years service (within 5-year band) -> basic 9,000 AED => 300 AED/day
        emp_a = Employee.objects.create(
            site=self.site_hq,
            number="EMP-101",
            name="Tariq Al Mansoori",
            joined=date(2024, 2, 1),
        )
        Compensation.objects.create(
            actor=self.actor_user,
            center=self.cost_center,
            employee=emp_a,
            effective=date(2024, 2, 1),
            currency="AED",
            basic=Decimal("9000.00"),
            allowance=Decimal("3000.00"),
        )

        # Employee B: > 5 years service (cross-band) -> basic 15,000 AED => 500 AED/day
        emp_b = Employee.objects.create(
            site=self.site_hq,
            number="EMP-102",
            name="Nadia Al Hashimi",
            joined=date(2020, 1, 1),
        )
        Compensation.objects.create(
            actor=self.actor_user,
            center=self.cost_center,
            employee=emp_b,
            effective=date(2020, 1, 1),
            currency="AED",
            basic=Decimal("15000.00"),
            allowance=Decimal("5000.00"),
        )

        # Preview January 2026 EOSB
        prev_jan = self.client.get(f"/api/hr/eosb/preview?site_id={self.site_hq.id}&month=2026-01-01")
        self.assertIn(prev_jan.status_code, (200, 201), prev_jan.content)
        jan_data = prev_jan.json()
        self.assertEqual(jan_data["employees_count"], 2)
        jan_total = Decimal(jan_data["total_cumulative_liability"])
        self.assertGreater(jan_total, Decimal("50000.00"))
        self.assertEqual(jan_data["total_prior_accrued"], "0.00")
        self.assertEqual(Decimal(jan_data["total_period_expense"]), jan_total)

        # Post January 2026 EOSB Run
        run_jan_res = self.post(
            "/api/hr/eosb/runs",
            {"site_id": self.site_hq.id, "month": "2026-01-01", "auto_post": True},
        )
        self.assertIn(run_jan_res.status_code, (200, 201), run_jan_res.content)
        run_jan = run_jan_res.json()
        self.assertEqual(run_jan["status"], "posted")
        self.assertIsNotNone(run_jan["entry_id"])

        # Verify balanced GL entry (Debit EOSB-EXPENSE, Credit EOSB-PROVISION)
        entry_jan = Entry.objects.get(pk=run_jan["entry_id"])
        lines_jan = list(Line.objects.filter(entry=entry_jan).select_related("account"))
        self.assertEqual(len(lines_jan), 2)
        by_code = {ln.account.code: ln.amount for ln in lines_jan}
        self.assertEqual(by_code["EOSB-EXPENSE"], jan_total)
        self.assertEqual(by_code["EOSB-PROVISION"], -jan_total)

        # Duplicate posting in same period is blocked with 409
        dup_res = self.post(
            "/api/hr/eosb/runs",
            {"site_id": self.site_hq.id, "month": "2026-01-01", "auto_post": True},
        )
        self.assertEqual(dup_res.status_code, 409)

        # February 2026 rollforward: only incremental 1-month accrual is expensed
        prev_feb = self.client.get(f"/api/hr/eosb/preview?site_id={self.site_hq.id}&month=2026-02-01").json()
        self.assertEqual(Decimal(prev_feb["total_prior_accrued"]), jan_total)
        feb_incremental = Decimal(prev_feb["total_period_expense"])
        self.assertGreater(feb_incremental, Decimal("1000.00"))
        self.assertLess(feb_incremental, Decimal("2500.00"))

        # Verify KSA policy switch updates rates (15d <= 5y, 30d > 5y)
        ksa_res = self.post(
            "/api/hr/eosb/policy",
            {"site_id": self.site_hq.id, "jurisdiction": "ksa_labor_law"},
        )
        self.assertEqual(ksa_res.status_code, 200)
        self.assertEqual(ksa_res.json()["first_five_years_days"], "15.00")

    def test_ifrs9_ecl_aging_matrix_accrual_and_reversal_and_close_gates(self):
        # Configure standard IFRS 9 provision matrix
        rule_res = self.post(
            "/api/accounting/ecl/rule",
            {
                "rate_current": "0.0100",   # 1%
                "rate_1_30": "0.0500",      # 5%
                "rate_31_60": "0.1000",     # 10%
                "rate_61_90": "0.2500",     # 25%
                "rate_90_plus": "0.5000",   # 50%
            },
        )
        self.assertIn(rule_res.status_code, (200, 201), rule_res.content)

        cust = Customer.objects.create(name="Gulf Horizon Trading LLC")

        # Invoice 1: Current on 2026-01-31 (due 2026-02-15) -> 10,000 AED * 1% = 100.00
        inv1 = SalesDocument.objects.create(
            customer=cust,
            site=self.site_hq,
            kind="invoice",
            status="posted",
            date=date(2026, 1, 15),
            due=date(2026, 2, 15),
            currency="AED",
            exchange_rate=Decimal("1.000000"),
            amount=Decimal("10000.00"),
        )

        # Invoice 2: Overdue > 90 days on 2026-01-31 (due 2025-10-15) -> 8,000 AED minus 2,000 receipt = 6,000 * 50% = 3,000.00
        inv2 = SalesDocument.objects.create(
            customer=cust,
            site=self.site_hq,
            kind="invoice",
            status="posted",
            date=date(2025, 9, 15),
            due=date(2025, 10, 15),
            currency="AED",
            exchange_rate=Decimal("1.000000"),
            amount=Decimal("8000.00"),
        )
        SalesDocument.objects.create(
            customer=cust,
            site=self.site_hq,
            source=inv2,
            kind="receipt",
            status="posted",
            date=date(2025, 12, 10),
            currency="AED",
            exchange_rate=Decimal("1.000000"),
            amount=Decimal("2000.00"),
        )

        # Add an active employee so both Gate #11 (EOSB) and Gate #12 (ECL) fire WARN before posting
        emp = Employee.objects.create(site=self.site_hq, number="EMP-201", name="Omar Saeed", joined=date(2025, 1, 1))
        Compensation.objects.create(actor=self.actor_user,
            center=self.cost_center, employee=emp, effective=date(2025, 1, 1), currency="AED", basic=Decimal("6000.00"), allowance=Decimal("0.00"))

        readiness_before = evaluate_period_close_readiness(apps, self.period_jan)
        checks_before = {c["key"]: c["status"] for c in readiness_before["checks"]}
        self.assertEqual(checks_before["unposted_period_eosb"], "WARN")
        self.assertEqual(checks_before["unposted_period_ecl"], "WARN")

        # Preview January 2026 ECL: 100.00 + 3000.00 = 3100.00 AED
        prev_jan = self.client.get(f"/api/accounting/periods/{self.period_jan.id}/ecl-preview")
        self.assertIn(prev_jan.status_code, (200, 201), prev_jan.content)
        jan_ecl = prev_jan.json()
        self.assertEqual(jan_ecl["gross_receivables_base"], "16000.00")
        self.assertEqual(jan_ecl["required_allowance_base"], "3100.00")
        self.assertEqual(jan_ecl["net_adjustment_base"], "3100.00")

        # Post January 2026 ECL Run
        run_jan = self.post(f"/api/accounting/periods/{self.period_jan.id}/ecl-run", {})
        self.assertIn(run_jan.status_code, (200, 201), run_jan.content)
        self.assertEqual(run_jan.json()["status"], "posted")
        self.assertEqual(run_jan.json()["net_adjustment_base"], "3100.00")

        # Also post January 2026 EOSB Run and re-check period close Gates #11 & #12 -> both PASS
        eosb_run = self.post("/api/hr/eosb/runs", {"site_id": self.site_hq.id, "month": "2026-01-01", "auto_post": True})
        self.assertIn(eosb_run.status_code, (200, 201))

        readiness_after = evaluate_period_close_readiness(apps, self.period_jan)
        checks_after = {c["key"]: c["status"] for c in readiness_after["checks"]}
        self.assertEqual(checks_after["unposted_period_eosb"], "PASS")
        self.assertEqual(checks_after["unposted_period_ecl"], "PASS")

        # February 2026: Customer settles overdue inv2 completely (6,000 AED) on 2026-02-10
        SalesDocument.objects.create(
            customer=cust,
            site=self.site_hq,
            source=inv2,
            kind="receipt",
            status="posted",
            date=date(2026, 2, 10),
            currency="AED",
            exchange_rate=Decimal("1.000000"),
            amount=Decimal("6000.00"),
        )
        # On 2026-02-28, inv1 (10,000 AED, due 2026-02-15) is 13 days overdue (1-30 bucket @ 5% = 500.00 AED)
        # Existing allowance = 3,100.00 AED => Required reversal = -2,600.00 AED
        prev_feb = self.client.get(f"/api/accounting/periods/{self.period_feb.id}/ecl-preview").json()
        self.assertEqual(prev_feb["gross_receivables_base"], "10000.00")
        self.assertEqual(prev_feb["required_allowance_base"], "500.00")
        self.assertEqual(prev_feb["existing_allowance_base"], "3100.00")
        self.assertEqual(prev_feb["net_adjustment_base"], "-2600.00")

        run_feb = self.post(f"/api/accounting/periods/{self.period_feb.id}/ecl-run", {})
        self.assertIn(run_feb.status_code, (200, 201), run_feb.content)
        feb_entry = Entry.objects.get(pk=run_feb.json()["entry_id"])
        feb_lines = {ln.account.code: ln.amount for ln in Line.objects.filter(entry=feb_entry).select_related("account")}
        # Reversal: Credit ECL-EXPENSE (-2600.00), Debit AR-ECL-ALLOWANCE (+2600.00)
        self.assertEqual(feb_lines["ECL-EXPENSE"], Decimal("-2600.00"))
        self.assertEqual(feb_lines["AR-ECL-ALLOWANCE"], Decimal("2600.00"))
