from datetime import date
from decimal import Decimal
import json

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState
from backbone.registry import MANIFESTS
from accounting.grants import create_government_grant, execute_period_government_grants_run
from accounting.investment_property import execute_period_investment_properties_run, upsert_investment_property
from accounting.models import Ledger, Period
from accounting.prepayment_audit import evaluate_period_close_readiness


class Priority18IAS20AndIAS40Tests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_superuser("v230_admin", "v230@example.com", "StrongPass!230")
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

    def test_ias20_grant_amortization_and_gate_21(self):
        create_government_grant(
            ledger_id=self.ledger.id,
            code="GRANT-SOLAR-01",
            title="Industrial Energy Efficiency Grant",
            grant_amount_base=Decimal("60000.00"),
            grant_date=date(2026, 12, 5),
            user=self.user,
            useful_life_months=60,
        )
        before = evaluate_period_close_readiness(apps, self.period)
        self.assertEqual(len(before["checks"]), 31)
        g21 = next(c for c in before["checks"] if c["key"] == "unamortized_government_grants")
        self.assertEqual(g21["status"], "WARN")

        run = execute_period_government_grants_run(self.ledger.id, self.period, self.user)
        self.assertEqual(run.total_recognized_base, Decimal("1000.00"))
        self.assertIsNotNone(run.entry_id)

        after = evaluate_period_close_readiness(apps, self.period)
        g21_after = next(c for c in after["checks"] if c["key"] == "unamortized_government_grants")
        self.assertEqual(g21_after["status"], "PASS")

    def test_ias40_investment_property_fv_and_gate_22(self):
        upsert_investment_property(
            ledger_id=self.ledger.id,
            code="INV-PROP-DXB-01",
            name="Dubai Commercial Tower Floor 14",
            acquisition_date=date(2026, 1, 15),
            initial_cost_base=Decimal("2000000.00"),
            carrying_amount_base=Decimal("2000000.00"),
            latest_fair_value_base=Decimal("2150000.00"),
            user=self.user,
        )
        before = evaluate_period_close_readiness(apps, self.period)
        g22 = next(c for c in before["checks"] if c["key"] == "unvalued_investment_properties")
        self.assertEqual(g22["status"], "WARN")

        run = execute_period_investment_properties_run(self.ledger.id, self.period, self.user)
        self.assertEqual(run.total_fv_gain_base, Decimal("150000.00"))
        self.assertEqual(run.total_fv_loss_base, Decimal("0.00"))
        self.assertIsNotNone(run.entry_id)

        after = evaluate_period_close_readiness(apps, self.period)
        g22_after = next(c for c in after["checks"] if c["key"] == "unvalued_investment_properties")
        self.assertEqual(g22_after["status"], "PASS")

    def test_rest_api_roundtrip_and_idempotency(self):
        client = self._mfa_client()
        r_g = client.post(
            "/api/accounting/government-grants",
            data=json.dumps({
                "ledger_id": self.ledger.id,
                "code": "GRANT-API-01",
                "title": "API Grant",
                "grant_amount_base": "12000.00",
                "grant_date": "2026-12-01",
                "useful_life_months": 12,
            }),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v230-grant-1",
        )
        self.assertIn(r_g.status_code, (200, 201), r_g.content)

        r_p = client.post(
            "/api/accounting/investment-properties",
            data=json.dumps({
                "ledger_id": self.ledger.id,
                "code": "PROP-API-01",
                "name": "API Warehouse",
                "acquisition_date": "2026-06-01",
                "initial_cost_base": "500000.00",
                "latest_fair_value_base": "485000.00",
            }),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v230-prop-1",
        )
        self.assertIn(r_p.status_code, (200, 201), r_p.content)

        run_p = client.post(
            f"/api/accounting/periods/{self.period.id}/investment-properties-run",
            data="{}",
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v230-prop-run-1",
        )
        self.assertIn(run_p.status_code, (200, 201), run_p.content)
        self.assertEqual(run_p.json()["total_fv_loss_base"], "15000.00")
