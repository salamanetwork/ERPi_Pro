import json
from datetime import date
from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState
from backbone.registry import MANIFESTS
from accounting.models import Account, Ledger, Period
from accounting.prepayment_audit import evaluate_period_close_readiness

User = get_user_model()


class RemainingAllIfrsIasStandardsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("ifrs_master", "ifrs@example.com", "StrongPass!233")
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
        Account.objects.get_or_create(ledger=self.ledger, code="1110", defaults={"name": "Cash & Bank", "kind": "asset", "detail": True})
        Account.objects.get_or_create(ledger=self.ledger, code="2110", defaults={"name": "Accrued Liabilities", "kind": "liability", "detail": True})
        Account.objects.get_or_create(ledger=self.ledger, code="4110", defaults={"name": "Operating Revenue", "kind": "income", "detail": True})
        Account.objects.get_or_create(ledger=self.ledger, code="5110", defaults={"name": "Operating Expense", "kind": "expense", "detail": True})
        self.client = self._mfa_client()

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

    def _post(self, url, payload, key):
        return self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_all_eight_standards_and_gates_27_to_31(self):
        # 1. IAS 28 Associate Investment + Gate 27
        r1 = self._post("/api/accounting/associate-investments", {
            "ledger_id": self.ledger.id,
            "code": "ASSOC-01",
            "associate_name": "Gulf Logistics JV",
            "ownership_pct": "30.0000",
            "acquisition_date": "2026-12-01",
            "initial_cost_base": "500000.00",
        }, "k-ias28-1")
        self.assertIn(r1.status_code, (200, 201))

        # 2. IFRS 3 Business Combination + Gate 28
        r2 = self._post("/api/accounting/business-combinations", {
            "ledger_id": self.ledger.id,
            "code": "BC-01",
            "acquiree_name": "Delta Tech LLC",
            "acquisition_date": "2026-12-10",
            "consideration_transferred_base": "800000.00",
            "identifiable_net_assets_fv_base": "650000.00",
        }, "k-ifrs3-1")
        self.assertIn(r2.status_code, (200, 201))
        self.assertEqual(r2.json()["goodwill_base"], "150000.00")

        # 3. IAS 19 Employee Benefits + Gate 29
        r3 = self._post("/api/accounting/employee-benefit-plans", {
            "ledger_id": self.ledger.id,
            "code": "EOSB-UAE",
            "name": "UAE Gratuity Plan",
            "plan_type": "eosb",
            "present_value_obligation_base": "120000.00",
            "current_service_cost_base": "5000.00",
        }, "k-ias19-1")
        self.assertIn(r3.status_code, (200, 201))

        # 4. IAS 10 Adjusting Subsequent Event + Gate 30
        r4 = self._post("/api/accounting/subsequent-events", {
            "ledger_id": self.ledger.id,
            "period_id": self.period.id,
            "code": "EVT-01",
            "title": "Customer Bankruptcy Settlement",
            "event_date": "2027-01-05",
            "event_type": "adjusting",
            "financial_impact_base": "12500.00",
        }, "k-ias10-1")
        self.assertIn(r4.status_code, (200, 201))
        evt_id = r4.json()["id"]

        # 5. IAS 41 Biological Asset + Gate 31
        r5 = self._post("/api/accounting/biological-assets", {
            "ledger_id": self.ledger.id,
            "code": "BIO-01",
            "name": "Date Palm Plantation",
            "category": "consumable_crops",
            "acquisition_date": "2026-12-01",
            "carrying_amount_base": "200000.00",
            "fair_value_less_costs_to_sell_base": "235000.00",
        }, "k-ias41-1")
        self.assertIn(r5.status_code, (200, 201))

        # Verify all 31 readiness gates are active and Gates 27-31 report WARN before runs
        before = evaluate_period_close_readiness(apps, self.period)
        self.assertEqual(len(before["checks"]), 32)
        for gate_key in (
            "unprocessed_associate_investments",
            "unposted_business_combinations",
            "unvalued_employee_benefits",
            "unresolved_adjusting_events",
            "unvalued_biological_assets",
        ):
            g = next(c for c in before["checks"] if c["key"] == gate_key)
            self.assertEqual(g["status"], "WARN")

        # Execute period runs / postings for all 5 gated standards
        self.assertIn(self._post(f"/api/accounting/periods/{self.period.id}/associates-run", {
            "profit_shares": {"ASSOC-01": "45000.00"},
            "dividends": {"ASSOC-01": "10000.00"},
        }, "k-ias28-run").status_code, (200, 201))
        self.assertIn(self._post(f"/api/accounting/business-combinations/{r2.json()['id']}/post", {"period_id": self.period.id}, "k-ifrs3-post").status_code, (200, 201))
        self.assertIn(self._post(f"/api/accounting/periods/{self.period.id}/employee-benefits-run", {}, "k-ias19-run").status_code, (200, 201))
        self.assertIn(self._post(f"/api/accounting/subsequent-events/{evt_id}/resolve", {}, "k-ias10-res").status_code, (200, 201))
        self.assertIn(self._post(f"/api/accounting/periods/{self.period.id}/biological-assets-run", {}, "k-ias41-run").status_code, (200, 201))

        after = evaluate_period_close_readiness(apps, self.period)
        for gate_key in (
            "unprocessed_associate_investments",
            "unposted_business_combinations",
            "unvalued_employee_benefits",
            "unresolved_adjusting_events",
            "unvalued_biological_assets",
        ):
            g = next(c for c in after["checks"] if c["key"] == gate_key)
            self.assertEqual(g["status"], "PASS")

        # 6. IFRS 8 Operating Segment + Report
        self.assertIn(self._post("/api/accounting/operating-segments", {
            "ledger_id": self.ledger.id,
            "code": "SEG-DXB",
            "name": "Dubai Operations",
            "allocated_assets_base": "1000000.00",
        }, "k-ifrs8-1").status_code, (200, 201))
        seg_rep = self.client.get(f"/api/accounting/periods/{self.period.id}/segment-report")
        self.assertEqual(seg_rep.status_code, 200)
        self.assertEqual(seg_rep.json()["segments_count"], 1)

        # 7. IAS 24 Related Party + Transaction + Disclosure
        rp = self._post("/api/accounting/related-parties", {
            "ledger_id": self.ledger.id,
            "code": "RP-01",
            "name": "Executive Director",
            "relationship_type": "kmp",
        }, "k-ias24-1")
        self.assertIn(rp.status_code, (200, 201))
        tx = self._post("/api/accounting/related-party-transactions", {
            "ledger_id": self.ledger.id,
            "period_id": self.period.id,
            "related_party_id": rp.json()["id"],
            "transaction_date": "2026-12-20",
            "nature": "kmp_compensation",
            "description": "Annual Executive Bonus",
            "transaction_amount_base": "75000.00",
            "outstanding_balance_base": "15000.00",
        }, "k-ias24-tx")
        self.assertIn(tx.status_code, (200, 201))
        rp_rep = self.client.get(f"/api/accounting/periods/{self.period.id}/related-party-disclosures")
        self.assertEqual(rp_rep.status_code, 200)
        self.assertEqual(rp_rep.json()["total_transaction_volume_base"], "75000.00")

        # 8. IFRS 18 MPM + Income Statement Subtotals
        mpm = self._post("/api/accounting/ifrs18-mpms", {
            "ledger_id": self.ledger.id,
            "code": "ADJ-EBITDA",
            "name": "Adjusted Operating Profit",
            "subtotal_category": "operating",
            "adjustment_amount_base": "25000.00",
        }, "k-ifrs18-1")
        self.assertIn(mpm.status_code, (200, 201))
        st18 = self.client.get(f"/api/accounting/periods/{self.period.id}/ifrs18-statement")
        self.assertEqual(st18.status_code, 200)
        self.assertEqual(len(st18.json()["mpm_reconciliations"]), 1)
