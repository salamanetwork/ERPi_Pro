from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase

from accounting.grants import (
    _ensure_ias20_accounts,
    create_government_grant,
    execute_period_government_grants_run,
)
from accounting.investment_property import (
    _ensure_ias40_accounts,
    execute_period_investment_properties_run,
    upsert_investment_property,
)
from accounting.models import (
    Account,
    Currency,
    Entry,
    GovernmentGrant,
    InvestmentProperty,
    Ledger,
    Line,
    Period,
)
from accounting.services import posted_entry
from accounting.subledger_reconciliation import (
    reconcile_ias20_deferred_grants,
    reconcile_ias40_investment_property,
    run_subledger_reconciliation,
)
from backbone.models import Site


class V2360GrantsInvestmentPropertyInvariantsTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="v2360_ias20_40", password="pw", is_staff=True)
        Currency.objects.get_or_create(code="AED", defaults={"name": "UAE Dirham", "decimals": 2})
        self.ledger = Ledger.objects.order_by("id").first() or Ledger.objects.create(
            name="Main AED Ledger", base_currency_id="AED"
        )
        self.site = Site.objects.order_by("id").first() or Site.objects.create(name="Dubai HQ")
        self.p1, _ = Period.objects.get_or_create(
            ledger=self.ledger, start=date(2026, 1, 1), defaults={"end": date(2026, 1, 31)}
        )
        self.p2, _ = Period.objects.get_or_create(
            ledger=self.ledger, start=date(2026, 2, 1), defaults={"end": date(2026, 2, 28)}
        )
        self.clearing_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="2990-CLEARING-TEST",
            defaults={"name": "Capital Clearing Account", "kind": "liability", "detail": True, "active": True},
        )

    def test_01_inv17_ias20_deferred_grants_as_of_and_rl47_drift(self):
        ias20_accs = _ensure_ias20_accounts(self.ledger)
        deferred_acc = ias20_accs["DEFERRED-GRANT-INCOME"]

        grant = create_government_grant(
            ledger_id=self.ledger.id,
            code="GR-2026-01",
            title="Solar Desalination Efficiency Grant",
            grant_amount_base=Decimal("60000.00"),
            grant_date=date(2026, 1, 1),
            user=self.user,
            site_id=self.site.id,
            grant_type=GovernmentGrant.TYPE_ASSET,
            useful_life_months=60,
        )
        posted_entry(
            self.ledger,
            self.p1,
            date(2026, 1, 1),
            self.user,
            "Initial Government Grant Receipt",
            "manual",
            [
                (self.clearing_acc, Decimal("60000.00"), None, None, Decimal("60000.00")),
                (deferred_acc, Decimal("-60000.00"), None, None, Decimal("-60000.00")),
            ],
        )

        run1 = execute_period_government_grants_run(self.ledger.id, self.p1, self.user)
        grant.refresh_from_db()
        expected_p1 = Decimal("60000.00") - grant.recognized_to_date_base

        res_p1 = reconcile_ias20_deferred_grants(self.ledger).to_dict()
        self.assertEqual(res_p1["status"], "PASS", f"res_p1={res_p1}")
        self.assertEqual(Decimal(res_p1["subledger_balance_base"]), expected_p1)
        self.assertEqual(Decimal(res_p1["gl_balance_base"]), expected_p1)

        run2 = execute_period_government_grants_run(self.ledger.id, self.p2, self.user)
        grant.refresh_from_db()
        expected_p2 = Decimal("60000.00") - grant.recognized_to_date_base

        res_curr = reconcile_ias20_deferred_grants(self.ledger).to_dict()
        self.assertEqual(res_curr["status"], "PASS")
        self.assertEqual(Decimal(res_curr["subledger_balance_base"]), expected_p2)
        self.assertEqual(Decimal(res_curr["gl_balance_base"]), expected_p2)

        res_hist = reconcile_ias20_deferred_grants(self.ledger, as_of=date(2026, 1, 31)).to_dict()
        self.assertEqual(res_hist["status"], "PASS")
        self.assertEqual(Decimal(res_hist["subledger_balance_base"]), expected_p1)
        self.assertEqual(Decimal(res_hist["gl_balance_base"]), expected_p1)

        drift_entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.p2,
            currency="AED",
            exchange_rate=Decimal("1.00000000"),
            date=date(2026, 2, 28),
            description="Unbacked grant adjustment",
            kind="manual",
            created_by=self.user.username,
            posted_by=self.user.username,
            posted_at=self.p2.end,
            allow_control_accounts=True,
        )
        Line.objects.create(entry=drift_entry, account=deferred_acc, amount=Decimal("2500.00"), transaction_amount=Decimal("2500.00"))
        Line.objects.create(entry=drift_entry, account=self.clearing_acc, amount=Decimal("-2500.00"), transaction_amount=Decimal("-2500.00"))

        res_drift = reconcile_ias20_deferred_grants(self.ledger).to_dict()
        self.assertEqual(res_drift["status"], "FAIL")
        self.assertEqual(res_drift["variance_base"], "2500.00")

    def test_02_inv18_ias40_investment_property_as_of_and_rl47_drift(self):
        ias40_accs = _ensure_ias40_accounts(self.ledger)
        ip_acc = ias40_accs["INVESTMENT-PROPERTY"]

        prop = upsert_investment_property(
            ledger_id=self.ledger.id,
            code="IP-DXB-01",
            name="Jebel Ali Commercial Plot",
            acquisition_date=date(2026, 1, 5),
            initial_cost_base=Decimal("1000000.00"),
            latest_fair_value_base=Decimal("1050000.00"),
            user=self.user,
            site_id=self.site.id,
            measurement_model=InvestmentProperty.MODEL_FAIR_VALUE,
        )
        posted_entry(
            self.ledger,
            self.p1,
            date(2026, 1, 5),
            self.user,
            "Acquire Investment Property",
            "manual",
            [
                (ip_acc, Decimal("1000000.00"), None, None, Decimal("1000000.00")),
                (self.clearing_acc, Decimal("-1000000.00"), None, None, Decimal("-1000000.00")),
            ],
        )

        execute_period_investment_properties_run(self.ledger.id, self.p1, self.user)
        res_p1 = reconcile_ias40_investment_property(self.ledger).to_dict()
        self.assertEqual(res_p1["status"], "PASS")
        self.assertEqual(res_p1["subledger_balance_base"], "1050000.00")
        self.assertEqual(res_p1["gl_balance_base"], "1050000.00")

        prop.latest_fair_value_base = Decimal("1020000.00")
        prop.save(update_fields=["latest_fair_value_base"])
        execute_period_investment_properties_run(self.ledger.id, self.p2, self.user)

        res_curr = reconcile_ias40_investment_property(self.ledger).to_dict()
        self.assertEqual(res_curr["status"], "PASS")
        self.assertEqual(res_curr["subledger_balance_base"], "1020000.00")
        self.assertEqual(res_curr["gl_balance_base"], "1020000.00")

        res_hist = reconcile_ias40_investment_property(self.ledger, as_of=date(2026, 1, 31)).to_dict()
        self.assertEqual(res_hist["status"], "PASS")
        self.assertEqual(res_hist["subledger_balance_base"], "1050000.00")
        self.assertEqual(res_hist["gl_balance_base"], "1050000.00")

        full = run_subledger_reconciliation(self.ledger)
        self.assertEqual(full["total_checks"], 18)
        self.assertEqual(full["status"], "CLEAN", f"failures={full['failures']}")

        drift_entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.p2,
            currency="AED",
            exchange_rate=Decimal("1.00000000"),
            date=date(2026, 2, 28),
            description="Unbacked IP write-down",
            kind="manual",
            created_by=self.user.username,
            posted_by=self.user.username,
            posted_at=self.p2.end,
            allow_control_accounts=True,
        )
        Line.objects.create(entry=drift_entry, account=ip_acc, amount=Decimal("-15000.00"), transaction_amount=Decimal("-15000.00"))
        Line.objects.create(entry=drift_entry, account=self.clearing_acc, amount=Decimal("15000.00"), transaction_amount=Decimal("15000.00"))

        res_drift = reconcile_ias40_investment_property(self.ledger).to_dict()
        self.assertEqual(res_drift["status"], "FAIL")
        self.assertEqual(res_drift["variance_base"], "15000.00")
