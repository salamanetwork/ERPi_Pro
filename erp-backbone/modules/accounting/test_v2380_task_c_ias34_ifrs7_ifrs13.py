from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from accounting.fair_value import build_ifrs13_fair_value_report, upsert_fair_value_measurement
from accounting.financial_instruments_disclosure import build_ifrs7_disclosures
from accounting.interim_reporting import build_ias34_interim_report
from accounting.models import Account, Ledger, Period
from accounting.services import posted_entry
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState
from backbone.http import Problem

User = get_user_model()


class V2380TaskCIAS34IFRS7IFRS13Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username="v2380_taskc_auditor",
            email="taskc2380@example.com",
            password="StrongPassword!2380",
        )
        self.client = Client()
        self.client.force_login(self.user)
        device = Authenticator.objects.create(user=self.user, encrypted_key="JBSWY3DPEHPK3PXP")
        session = self.client.session
        session[VERIFIED] = stamp(device)
        session.save()

        ModuleState.objects.update_or_create(module_id="accounting", defaults={"enabled": True})

        self.ledger, _ = Ledger.objects.get_or_create(
            pk=1,
            defaults={
                "currency": "AED",
                "cutoff": date(2025, 1, 1),
                "activated_at": timezone.now(),
                "activated_by": "admin",
            },
        )
        self.p_2025_q1, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2025, 1, 1),
            defaults={"end": date(2025, 3, 31)},
        )
        self.p_2026_q1, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 1, 1),
            defaults={"end": date(2026, 3, 31)},
        )
        self.bank, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1110",
            defaults={"name": "Cash and Bank", "kind": "asset", "detail": True, "active": True},
        )
        self.ar, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1210",
            defaults={"name": "Trade Receivables", "kind": "asset", "detail": True, "active": True},
        )
        self.ap, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="2110",
            defaults={"name": "Trade Payables", "kind": "liability", "detail": True, "active": True},
        )
        self.rev, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="4100",
            defaults={"name": "Operating Revenue", "kind": "revenue", "detail": True, "active": True},
        )

    def test_ias34_condensed_interim_report_and_endpoint(self):
        posted_entry(
            ledger=self.ledger,
            period=self.p_2025_q1,
            day=date(2025, 2, 15),
            user="admin",
            description="Q1 2025 interim sales",
            kind="manual",
            values=[
                (self.bank, Decimal("40000.00"), None, None),
                (self.rev, Decimal("-40000.00"), None, None),
            ],
        )
        posted_entry(
            ledger=self.ledger,
            period=self.p_2026_q1,
            day=date(2026, 2, 20),
            user="admin",
            description="Q1 2026 interim sales",
            kind="manual",
            values=[
                (self.ar, Decimal("65000.00"), None, None),
                (self.rev, Decimal("-65000.00"), None, None),
            ],
        )

        report = build_ias34_interim_report(
            self.ledger,
            interim_start=date(2026, 1, 1),
            interim_end=date(2026, 3, 31),
        )
        self.assertEqual(report["standard"], "IAS 34")
        self.assertEqual(report["comparative_period"]["start"], "2025-01-01")
        self.assertEqual(report["comparative_period"]["end"], "2025-03-31")
        inc_tot = report["condensed_statements"]["income_statement"]["totals"]["net_income"]
        self.assertEqual(inc_tot["current"], "65000.00")
        self.assertEqual(inc_tot["comparative"], "40000.00")
        self.assertEqual(report["condensed_statements"]["changes_in_equity"]["interim_net_income"], "65000.00")

        resp = self.client.get("/api/accounting/ias34-interim-report?start=2026-01-01&end=2026-03-31")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["standard"], "IAS 34")

    def test_ifrs7_financial_instruments_and_risk_disclosures(self):
        posted_entry(
            ledger=self.ledger,
            period=self.p_2026_q1,
            day=date(2026, 3, 10),
            user="admin",
            description="IFRS 7 balances setup",
            kind="manual",
            values=[
                (self.bank, Decimal("120000.00"), None, None),
                (self.ar, Decimal("30000.00"), None, None),
                (self.ap, Decimal("-50000.00"), None, None),
                (self.rev, Decimal("-100000.00"), None, None),
            ],
        )

        disc = build_ifrs7_disclosures(self.ledger, as_of=date(2026, 3, 31))
        self.assertEqual(disc["standard"], "IFRS 7")
        amort = disc["categories_of_financial_instruments"]["AMORTIZED_COST"]
        self.assertEqual(amort["financial_assets"], "150000.00")
        self.assertEqual(amort["financial_liabilities"], "50000.00")
        liq = disc["risk_disclosures"]["liquidity_risk"]
        self.assertEqual(liq["liquid_cash_and_bank"], "120000.00")
        self.assertEqual(liq["maturity_less_than_1_year"], "50000.00")
        self.assertEqual(liq["net_short_term_liquidity_gap"], "70000.00")

        resp = self.client.get("/api/accounting/ifrs7-disclosures?as_of=2026-03-31")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["standard"], "IFRS 7")

    def test_ifrs13_fair_value_hierarchy_and_level3_rollforward(self):
        with self.assertRaises(Problem):
            upsert_fair_value_measurement(
                ledger_id=self.ledger.pk,
                code="PE-UNQUOTED",
                instrument_name="Unquoted Private Equity Stake",
                hierarchy_level="level_3",
                measurement_date=date(2026, 3, 31),
                user=self.user,
                unobservable_inputs_note="",
            )

        upsert_fair_value_measurement(
            ledger_id=self.ledger.pk,
            code="SUKUK-L1",
            instrument_name="Listed Sovereign Sukuk",
            hierarchy_level="level_1",
            measurement_date=date(2026, 3, 31),
            user=self.user,
            opening_fair_value_base="200000.00",
            unrealized_gain_loss_base="5000.00",
        )
        upsert_fair_value_measurement(
            ledger_id=self.ledger.pk,
            code="PE-UNQUOTED",
            instrument_name="Unquoted Private Equity Stake",
            hierarchy_level="level_3",
            measurement_date=date(2026, 3, 31),
            user=self.user,
            valuation_technique="discounted_cash_flow",
            unobservable_inputs_note="WACC 11.5%, terminal growth 2.5%, illiquidity discount 15%",
            opening_fair_value_base="500000.00",
            unrealized_gain_loss_base="25000.00",
            additions_base="50000.00",
            disposals_base="10000.00",
        )

        fv = build_ifrs13_fair_value_report(self.ledger, as_of=date(2026, 3, 31))
        self.assertEqual(fv["standard"], "IFRS 13")
        self.assertEqual(fv["total_fair_value_base"], "770000.00")
        self.assertEqual(fv["hierarchy"]["level_1"]["total_closing_base"], "205000.00")
        self.assertEqual(fv["hierarchy"]["level_3"]["total_closing_base"], "565000.00")
        self.assertEqual(fv["level_3_reconciliation"]["closing_fair_value_base"], "565000.00")

        resp = self.client.get("/api/accounting/ifrs13-fair-value?as_of=2026-03-31")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["total_fair_value_base"], "770000.00")

    def test_ias34_ytd_comparative_period_breakdown(self):
        ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        rep = build_ias34_interim_report(
            ledger,
            interim_start=date(2026, 4, 1),
            interim_end=date(2026, 6, 30),
        )
        self.assertEqual(rep["standard"], "IAS 34")
        self.assertIn("condensed_statements", rep)
        self.assertIn("income_statement", rep["condensed_statements"])

    def test_ias34_negative_rejects_inverted_date_range(self):
        resp = self.client.get(
            "/api/accounting/ias34-interim-report",
            {"interim_start": "2026-06-30", "interim_end": "2026-04-01"},
        )
        self.assertIn(resp.status_code, (400, 422))

    def test_ifrs7_liquidity_maturity_and_fx_sensitivity_buckets(self):
        ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        disc = build_ifrs7_disclosures(ledger, as_of=date(2026, 12, 31))
        self.assertEqual(disc["standard"], "IFRS 7")
        self.assertIn("risk_disclosures", disc)
        self.assertIn("liquidity_risk", disc["risk_disclosures"])
        self.assertIn("market_risk_fx_sensitivity", disc["risk_disclosures"])

    def test_ifrs7_negative_rejects_invalid_as_of_date(self):
        resp = self.client.get(
            "/api/accounting/ifrs7-disclosures",
            {"as_of": "not-a-valid-date"},
        )
        self.assertIn(resp.status_code, (400, 422))

    def test_ifrs13_level_hierarchy_grouping_totals(self):
        ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        upsert_fair_value_measurement(
            ledger_id=ledger.id,
            code="SUKUK-L1-2381",
            instrument_name="Listed Sovereign Sukuk",
            hierarchy_level="level_1",
            measurement_date=date(2026, 6, 30),
            user=self.user,
            opening_fair_value_base="25000.00",
            unrealized_gain_loss_base="400.00",
            closing_fair_value_base="25400.00",
            valuation_technique="Quoted market price (Level 1)",
        )
        report = build_ifrs13_fair_value_report(ledger, as_of=date(2026, 6, 30))
        self.assertEqual(report["standard"], "IFRS 13")
        self.assertIn("hierarchy", report)

    def test_ifrs13_negative_rejects_invalid_hierarchy_level_post(self):
        import json
        resp = self.client.post(
            "/api/accounting/ifrs13-fair-value",
            data=json.dumps({
                "code": "BAD-L4",
                "instrument_name": "Invalid Level 4 Asset",
                "hierarchy_level": "LEVEL_4",
                "measurement_date": "2026-06-30",
                "closing_fair_value_base": "1000.00",
            }),
            content_type="application/json",
        )
        self.assertIn(resp.status_code, (400, 422))
