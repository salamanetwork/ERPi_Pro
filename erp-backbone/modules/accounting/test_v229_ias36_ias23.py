import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from accounting.borrowing_costs import (
    create_qualifying_asset_project,
    execute_period_borrowing_costs_run,
    preview_period_borrowing_costs,
)
from accounting.impairment import (
    execute_period_impairment_run,
    upsert_cgu,
)
from accounting.models import (
    Account,
    BorrowingCostCapitalizationRun,
    ImpairmentTestRun,
    Ledger,
    Line,
    Period,
    QualifyingAssetProject,
)
from accounting.prepayment_audit import evaluate_period_close_readiness
from assets.models import Asset
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState, Site
from backbone.registry import MANIFESTS
from projects.models import Project

User = get_user_model()


class Priority17IAS36AndIAS23Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username="ias36_ias23_admin",
            email="assets_cap@example.com",
            password="StrongPass123!",
        )
        self.site = Site.objects.create(name="Dubai Industrial Plant", active=True)
        self.ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        if not self.ledger.activated_at:
            self.ledger.activated_at = "2026-01-01T00:00:00Z"
        self.ledger.cutoff = date(2026, 1, 1)
        self.ledger.save(update_fields=["activated_at", "cutoff"])

        self.period_nov, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 11, 1),
            end=date(2026, 11, 30),
        )
        self.period_dec, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 12, 1),
            end=date(2026, 12, 31),
        )

    def _mfa_client(self) -> Client:
        for mod_name in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=mod_name, defaults={"enabled": True})
        client = Client()
        client.force_login(self.user)
        device = Authenticator.objects.create(
            user=self.user,
            encrypted_key="JBSWY3DPEHPK3PXP",
        )
        session = client.session
        session[VERIFIED] = stamp(device)
        session.save()
        return client

    def test_ias36_impairment_loss_reversal_cap_and_gate_19(self):
        cgu = upsert_cgu(
            ledger_id=self.ledger.id,
            code="CGU-TURBINE-01",
            name="Gas Turbine Generation Unit",
            user=self.user,
            site_id=self.site.id,
            has_impairment_indicator=True,
        )
        asset = Asset.objects.create(
            name="Main Steam Condenser",
            tag="AST-IAS36-001",
            purchase_cost=Decimal("100000.00"),
            base_purchase_cost=Decimal("100000.00"),
            accumulated_depreciation=Decimal("20000.00"),
            site=self.site,
        )

        # Gate #19 should be WARN before impairment assessment is posted
        readiness_before = evaluate_period_close_readiness(django_apps, self.period_nov)
        gate_19_before = next(c for c in readiness_before["checks"] if c["key"] == "unassessed_asset_impairment")
        self.assertEqual(gate_19_before["status"], "WARN")
        self.assertEqual(gate_19_before["count"], 1)

        # Nov 2026: Carrying = 80,000; FVLCD = 55,000; VIU = 62,000 -> Recoverable = 62,000 -> Loss = 18,000
        run_nov = execute_period_impairment_run(
            self.ledger.id,
            self.period_nov,
            [
                {
                    "asset_id": asset.id,
                    "cgu_id": cgu.id,
                    "fair_value_less_costs_base": "55000.00",
                    "value_in_use_base": "62000.00",
                }
            ],
            self.user,
        )
        self.assertEqual(run_nov.status, ImpairmentTestRun.STATUS_POSTED)
        self.assertEqual(run_nov.total_impairment_loss_base, Decimal("18000.00"))
        self.assertEqual(run_nov.total_impairment_reversal_base, Decimal("0.00"))
        self.assertIsNotNone(run_nov.entry_id)

        # Gate #19 transitions to PASS
        readiness_after = evaluate_period_close_readiness(django_apps, self.period_nov)
        gate_19_after = next(c for c in readiness_after["checks"] if c["key"] == "unassessed_asset_impairment")
        self.assertEqual(gate_19_after["status"], "PASS")

        # Dec 2026: Additional 10,000 depreciation -> Accum Depr = 30,000.
        # Historical depreciated cap = 100,000 - 30,000 = 70,000.
        # Carrying after prior 18,000 impairment = 70,000 - 18,000 = 52,000.
        # Recoverable rebounds to 75,000 -> Reversal capped at 70,000 - 52,000 = 18,000 (IAS 36.114).
        asset.accumulated_depreciation = Decimal("30000.00")
        asset.save(update_fields=["accumulated_depreciation"])

        run_dec = execute_period_impairment_run(
            self.ledger.id,
            self.period_dec,
            [
                {
                    "asset_id": asset.id,
                    "cgu_id": cgu.id,
                    "fair_value_less_costs_base": "72000.00",
                    "value_in_use_base": "75000.00",
                }
            ],
            self.user,
        )
        self.assertEqual(run_dec.total_impairment_loss_base, Decimal("0.00"))
        self.assertEqual(run_dec.total_impairment_reversal_base, Decimal("18000.00"))

        rev_line = Line.objects.get(entry_id=run_dec.entry_id, account__code="IMPAIRMENT-REVERSAL")
        self.assertEqual(rev_line.amount, Decimal("-18000.00"))

    def test_ias23_borrowing_cost_capitalization_and_gate_20(self):
        project = Project.objects.create(
            site=self.site,
            code="PRJ-DESAL-02",
            name="MSF Desalination Expansion",
            start=date(2026, 10, 1),
            end=date(2027, 6, 30),
            state="active",
        )
        # Specific borrowing: 500,000 @ 6% = 2,500/mo minus 6,000/12 = 500/mo temp income => 2,000.00
        qa_spec = create_qualifying_asset_project(
            ledger_id=self.ledger.id,
            code="QA-SPEC-01",
            name="Desalination Evaporator Line",
            commencement_date=date(2026, 10, 1),
            user=self.user,
            site_id=self.site.id,
            project_id=project.id,
            borrowing_type=QualifyingAssetProject.BORROWING_SPECIFIC,
            annual_interest_rate="0.0600",
            accumulated_expenditure_base="450000.00",
            specific_borrowing_principal_base="500000.00",
            temporary_investment_income_base="6000.00",
        )
        # General borrowing: 400,000 @ 6% = 2,000.00/mo
        qa_gen = create_qualifying_asset_project(
            ledger_id=self.ledger.id,
            code="QA-GEN-02",
            name="Substation Switchgear Upgrade",
            commencement_date=date(2026, 11, 1),
            user=self.user,
            site_id=self.site.id,
            borrowing_type=QualifyingAssetProject.BORROWING_GENERAL,
            annual_interest_rate="0.0600",
            accumulated_expenditure_base="400000.00",
        )

        # Gate #20 should be WARN before capitalization run is posted
        readiness_before = evaluate_period_close_readiness(django_apps, self.period_dec)
        gate_20_before = next(c for c in readiness_before["checks"] if c["key"] == "unposted_borrowing_capitalization")
        self.assertEqual(gate_20_before["status"], "WARN")
        self.assertEqual(gate_20_before["count"], 2)

        preview = preview_period_borrowing_costs(self.ledger, self.period_dec)
        self.assertEqual(preview["total_capitalized_base"], "4000.00")

        run = execute_period_borrowing_costs_run(self.ledger.id, self.period_dec, self.user)
        self.assertEqual(run.status, BorrowingCostCapitalizationRun.STATUS_POSTED)
        self.assertEqual(run.total_capitalized_base, Decimal("4000.00"))
        self.assertIsNotNone(run.entry_id)

        qa_spec.refresh_from_db()
        qa_gen.refresh_from_db()
        self.assertEqual(qa_spec.capitalized_to_date_base, Decimal("2000.00"))
        self.assertEqual(qa_gen.capitalized_to_date_base, Decimal("2000.00"))

        # Gate #20 transitions to PASS
        readiness_after = evaluate_period_close_readiness(django_apps, self.period_dec)
        gate_20_after = next(c for c in readiness_after["checks"] if c["key"] == "unposted_borrowing_capitalization")
        self.assertEqual(gate_20_after["status"], "PASS")
        self.assertEqual(len(readiness_after["checks"]), 26)

    def test_rest_api_roundtrip_and_idempotency(self):
        client = self._mfa_client()

        # 1. Create CGU via REST API
        cgu_payload = {
            "ledger_id": self.ledger.id,
            "code": "CGU-API-01",
            "name": "API Boiler Unit",
            "has_impairment_indicator": True,
        }
        resp_cgu = client.post(
            "/api/accounting/cgus",
            data=json.dumps(cgu_payload),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertIn(resp_cgu.status_code, (200, 201), resp_cgu.content)
        cgu_id = resp_cgu.json()["id"]

        # 2. Run IAS 36 Impairment test via REST API with Idempotency
        imp_key = str(uuid4())
        imp_payload = {
            "assessments": [
                {
                    "cgu_id": cgu_id,
                    "carrying_amount_base": "50000.00",
                    "fair_value_less_costs_base": "42000.00",
                    "value_in_use_base": "45000.00",
                }
            ]
        }
        r1 = client.post(
            f"/api/accounting/periods/{self.period_dec.id}/impairment-run",
            data=json.dumps(imp_payload),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=imp_key,
        )
        self.assertIn(r1.status_code, (200, 201), r1.content)
        self.assertEqual(r1.json()["total_impairment_loss_base"], "5000.00")

        r2 = client.post(
            f"/api/accounting/periods/{self.period_dec.id}/impairment-run",
            data=json.dumps(imp_payload),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=imp_key,
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r1.json()["entry_id"], r2.json()["entry_id"])

        # 3. Create Qualifying Asset & run IAS 23 Capitalization via REST API
        qa_payload = {
            "ledger_id": self.ledger.id,
            "code": "QA-API-01",
            "name": "API Solar Thermal Plant",
            "commencement_date": "2026-12-01",
            "borrowing_type": "general",
            "annual_interest_rate": "0.1200",
            "accumulated_expenditure_base": "100000.00",
        }
        resp_qa = client.post(
            "/api/accounting/qualifying-assets",
            data=json.dumps(qa_payload),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertIn(resp_qa.status_code, (200, 201), resp_qa.content)

        prev_resp = client.get(f"/api/accounting/periods/{self.period_dec.id}/borrowing-costs-preview")
        self.assertEqual(prev_resp.status_code, 200)
        self.assertEqual(prev_resp.json()["total_capitalized_base"], "1000.00")

        cap_resp = client.post(
            f"/api/accounting/periods/{self.period_dec.id}/borrowing-costs-run",
            data=json.dumps({}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=str(uuid4()),
        )
        self.assertIn(cap_resp.status_code, (200, 201), cap_resp.content)
        self.assertEqual(cap_resp.json()["total_capitalized_base"], "1000.00")
