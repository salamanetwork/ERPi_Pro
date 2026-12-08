from datetime import date
from decimal import Decimal
import json

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState
from backbone.registry import MANIFESTS
from accounting.hedge_accounting import execute_period_hedges_run, upsert_hedging_instrument
from accounting.held_for_sale import classify_held_for_sale_asset, execute_period_held_for_sale_run
from accounting.models import Ledger, Period
from accounting.prepayment_audit import evaluate_period_close_readiness


class Priority19IFRS5AndIFRS9HedgeTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_superuser("v231_admin", "v231@example.com", "StrongPass!231")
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

    def test_ifrs5_held_for_sale_writedown_and_gate_23(self):
        classify_held_for_sale_asset(
            ledger_id=self.ledger.id,
            code="HFS-PLANT-01",
            name="Decommissioned Turbine Unit B",
            classification_date=date(2026, 12, 10),
            initial_carrying_amount_base=Decimal("450000.00"),
            fair_value_less_costs_to_sell_base=Decimal("410000.00"),
            user=self.user,
            is_discontinued_operation=True,
        )
        before = evaluate_period_close_readiness(apps, self.period)
        self.assertEqual(len(before["checks"]), 24)
        g23 = next(c for c in before["checks"] if c["key"] == "unassessed_held_for_sale_assets")
        self.assertEqual(g23["status"], "WARN")

        run = execute_period_held_for_sale_run(self.ledger.id, self.period, self.user)
        self.assertEqual(run.total_writedown_loss_base, Decimal("40000.00"))
        self.assertIsNotNone(run.entry_id)

        after = evaluate_period_close_readiness(apps, self.period)
        g23_after = next(c for c in after["checks"] if c["key"] == "unassessed_held_for_sale_assets")
        self.assertEqual(g23_after["status"], "PASS")

    def test_ifrs9_cash_flow_hedge_oci_and_gate_24(self):
        upsert_hedging_instrument(
            ledger_id=self.ledger.id,
            code="HEDGE-FX-01",
            name="EUR/AED Forward Contract",
            hedged_item_description="Forecasted Q1 2027 Turbine Spare Parts Import",
            notional_amount_base=Decimal("1000000.00"),
            designation_date=date(2026, 11, 15),
            maturity_date=date(2027, 3, 31),
            hedge_type="cash_flow_hedge",
            instrument_fv_change_base=Decimal("25000.00"),
            hedged_item_fv_change_base=Decimal("-26000.00"),
            user=self.user,
        )
        before = evaluate_period_close_readiness(apps, self.period)
        g24 = next(c for c in before["checks"] if c["key"] == "unassessed_hedge_instruments")
        self.assertEqual(g24["status"], "WARN")

        run = execute_period_hedges_run(self.ledger.id, self.period, self.user)
        self.assertEqual(run.total_oci_effective_base, Decimal("25000.00"))
        self.assertEqual(run.total_pnl_gain_loss_base, Decimal("0.00"))
        self.assertIsNotNone(run.entry_id)

        after = evaluate_period_close_readiness(apps, self.period)
        g24_after = next(c for c in after["checks"] if c["key"] == "unassessed_hedge_instruments")
        self.assertEqual(g24_after["status"], "PASS")

    def test_rest_api_roundtrip_and_idempotency(self):
        client = self._mfa_client()
        r_hfs = client.post(
            "/api/accounting/held-for-sale",
            data=json.dumps({
                "ledger_id": self.ledger.id,
                "code": "HFS-API-01",
                "name": "API Fleet Vehicle",
                "classification_date": "2026-12-01",
                "initial_carrying_amount_base": "90000.00",
                "fair_value_less_costs_to_sell_base": "82000.00",
            }),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v231-hfs-1",
        )
        self.assertIn(r_hfs.status_code, (200, 201), r_hfs.content)

        r_hdg = client.post(
            "/api/accounting/hedging-instruments",
            data=json.dumps({
                "ledger_id": self.ledger.id,
                "code": "HEDGE-API-01",
                "name": "Interest Rate Swap",
                "hedged_item_description": "Fixed Rate Term Loan",
                "notional_amount_base": "500000.00",
                "designation_date": "2026-12-01",
                "maturity_date": "2028-12-01",
                "hedge_type": "fair_value_hedge",
                "instrument_fv_change_base": "-12000.00",
                "hedged_item_fv_change_base": "12000.00",
            }),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v231-hdg-1",
        )
        self.assertIn(r_hdg.status_code, (200, 201), r_hdg.content)

        run_hdg = client.post(
            f"/api/accounting/periods/{self.period.id}/hedges-run",
            data="{}",
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY="v231-hdg-run-1",
        )
        self.assertIn(run_hdg.status_code, (200, 201), run_hdg.content)
        self.assertEqual(run_hdg.json()["total_pnl_gain_loss_base"], "-12000.00")
