from datetime import date
from decimal import Decimal
import json

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState
from backbone.registry import MANIFESTS
from accounting.earnings_per_share import execute_period_eps_run, upsert_share_capital_class
from accounting.models import Ledger, Period
from accounting.prepayment_audit import evaluate_period_close_readiness
from accounting.share_based_payment import execute_period_sbp_run, upsert_sbp_plan


class Priority20IFRS2AndIAS33Tests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_superuser("v232_admin", "v232@example.com", "StrongPass!232")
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

    def _mfa_client(self):
        for mod_name in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=mod_name, defaults={"enabled": True})
        client = Client()
        client.force_login(self.user)
        device = Authenticator.objects.create(user=self.user, encrypted_key="JBSWY3DPEHPK3PXP")
        session = client.session
        session[VERIFIED] = stamp(device)
        session.save()
        return client

    def test_ifrs2_sbp_vesting_and_gate_25(self):
        upsert_sbp_plan(
            ledger_id=self.ledger.id,
            code="ESOP-2026-A",
            name="Engineering Leadership ESOP",
            grant_date=date(2026, 12, 1),
            granted_units=Decimal("10000.00"),
            grant_date_fair_value_base=Decimal("18.0000"),
            vesting_months=36,
            user=self.user,
        )
        before = evaluate_period_close_readiness(apps, self.period)
        self.assertEqual(len(before["checks"]), 32)
        g25 = next(c for c in before["checks"] if c["key"] == "unvested_share_based_payments")
        self.assertEqual(g25["status"], "WARN")

        run = execute_period_sbp_run(self.ledger.id, self.period, self.user)
        self.assertEqual(run.total_equity_settled_expense_base, Decimal("5000.00"))
        self.assertIsNotNone(run.entry_id)

        after = evaluate_period_close_readiness(apps, self.period)
        g25_after = next(c for c in after["checks"] if c["key"] == "unvested_share_based_payments")
        self.assertEqual(g25_after["status"], "PASS")

    def test_ias33_basic_and_diluted_eps_and_gate_26(self):
        upsert_share_capital_class(
            ledger_id=self.ledger.id,
            code="ORD-SHARES",
            name="Ordinary Voting Shares",
            shares_count=Decimal("1000000.00"),
            effective_date=date(2026, 1, 1),
            share_class="ordinary",
            user=self.user,
        )
        upsert_share_capital_class(
            ledger_id=self.ledger.id,
            code="PREF-SHARES",
            name="Cumulative Preference Shares",
            shares_count=Decimal("100000.00"),
            effective_date=date(2026, 1, 1),
            share_class="preference",
            preference_dividend_base=Decimal("100000.00"),
            user=self.user,
        )
        upsert_share_capital_class(
            ledger_id=self.ledger.id,
            code="OPT-DILUTIVE",
            name="Employee Share Options",
            shares_count=Decimal("250000.00"),
            effective_date=date(2026, 1, 1),
            share_class="dilutive_option",
            user=self.user,
        )
        before = evaluate_period_close_readiness(apps, self.period)
        g26 = next(c for c in before["checks"] if c["key"] == "uncomputed_earnings_per_share")
        self.assertEqual(g26["status"], "WARN")

        run = execute_period_eps_run(self.ledger.id, self.period, self.user, net_profit_override=Decimal("2600000.00"))
        self.assertEqual(run.attributable_ordinary_earnings_base, Decimal("2500000.00"))
        self.assertEqual(run.basic_eps, Decimal("2.5000"))
        self.assertEqual(run.diluted_eps, Decimal("2.0000"))

        after = evaluate_period_close_readiness(apps, self.period)
        g26_after = next(c for c in after["checks"] if c["key"] == "uncomputed_earnings_per_share")
        self.assertEqual(g26_after["status"], "PASS")

    def test_rest_api_roundtrip_and_idempotency(self):
        client = self._mfa_client()
        r_sbp = client.post(
            "/api/accounting/share-based-payments",
            data=json.dumps({
                "ledger_id": self.ledger.id,
                "code": "SAR-API-01",
                "name": "Cash SARs Plan",
                "settlement_type": "cash_settled",
                "grant_date": "2026-12-01",
                "granted_units": "2400.00",
                "grant_date_fair_value_base": "10.0000",
                "current_fair_value_base": "12.0000",
                "vesting_months": 24,
            }),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v232-sbp-1",
        )
        self.assertIn(r_sbp.status_code, (200, 201), r_sbp.content)

        run_sbp = client.post(
            f"/api/accounting/periods/{self.period.id}/sbp-run",
            data="{}",
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v232-sbp-run-1",
        )
        self.assertIn(run_sbp.status_code, (200, 201), run_sbp.content)
        self.assertEqual(run_sbp.json()["total_cash_settled_expense_base"], "1200.00")

        r_sh = client.post(
            "/api/accounting/share-capital",
            data=json.dumps({
                "ledger_id": self.ledger.id,
                "code": "ORD-API-01",
                "name": "API Ordinary",
                "shares_count": "500000.00",
                "effective_date": "2026-01-01",
            }),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v232-sh-1",
        )
        self.assertIn(r_sh.status_code, (200, 201), r_sh.content)

        run_eps = client.post(
            f"/api/accounting/periods/{self.period.id}/eps-run",
            data=json.dumps({"net_profit_override": "1000000.00"}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v232-eps-run-1",
        )
        self.assertIn(run_eps.status_code, (200, 201), run_eps.content)
        self.assertEqual(run_eps.json()["basic_eps"], "2.0000")
