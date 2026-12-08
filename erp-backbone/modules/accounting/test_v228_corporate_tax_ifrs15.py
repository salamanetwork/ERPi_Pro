import json
from datetime import date
from decimal import Decimal
from uuid import uuid4

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from accounting.corporate_tax import (
    add_corporate_tax_adjustment,
    execute_period_corporate_tax_run,
    preview_period_corporate_tax,
)
from accounting.ifrs15_contracts import (
    create_revenue_contract,
    execute_period_contract_revenue_run,
    preview_period_contract_revenue,
)
from accounting.models import (
    Account,
    CorporateTaxAdjustment,
    CorporateTaxReturn,
    Ledger,
    Line,
    Period,
)
from accounting.prepayment_audit import evaluate_period_close_readiness
from accounting.services import posted_entry
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState, Site
from backbone.registry import MANIFESTS

User = get_user_model()


class Priority16CorporateTaxAndIFRS15Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username="tax_ifrs15_admin",
            email="tax@example.com",
            password="StrongPass123!",
        )
        self.site = Site.objects.create(name="Dubai HQ", active=True)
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
        self.rev_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="4000-SALES",
            defaults={"name": "Operating Revenue", "kind": "income", "detail": True},
        )
        self.exp_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="5000-OPEX",
            defaults={"name": "Operating Expense", "kind": "expense", "detail": True},
        )
        self.ar_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1200-AR",
            defaults={"name": "Accounts Receivable", "kind": "asset", "detail": True},
        )
        self.cash_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1000-CASH",
            defaults={"name": "Operating Cash", "kind": "asset", "detail": True},
        )

    def test_uae_corporate_tax_engine_threshold_addbacks_and_gate_17(self):
        # Post 800,000 AED revenue and 350,000 AED operating expenses -> 450,000 AED accounting profit
        posted_entry(
            self.ledger,
            self.period,
            date(2026, 12, 10),
            self.user,
            "December Revenue",
            "manual",
            [
                (self.ar_acc, Decimal("800000.00"), None, None),
                (self.rev_acc, Decimal("-800000.00"), None, None),
            ],
        )
        posted_entry(
            self.ledger,
            self.period,
            date(2026, 12, 15),
            self.user,
            "December OPEX",
            "manual",
            [
                (self.exp_acc, Decimal("350000.00"), None, None),
                (self.cash_acc, Decimal("-350000.00"), None, None),
            ],
        )

        # Gate #17 must warn prior to corporate tax computation
        readiness_before = evaluate_period_close_readiness(django_apps, self.period)
        checks_before = {c["key"]: c for c in readiness_before["checks"]}
        self.assertEqual(len(checks_before), 20)
        self.assertEqual(checks_before["uncalculated_corporate_tax"]["status"], "WARN")

        # Add 30,000 AED non-deductible fines & 5,000 AED exempt dividend income
        add_corporate_tax_adjustment(
            ledger_id=self.ledger.id,
            period_id=self.period.id,
            code="FINES-01",
            description="Administrative penalties (non-deductible)",
            adjustment_type=CorporateTaxAdjustment.TYPE_ADDBACK,
            amount_base=Decimal("30000.00"),
            user=self.user,
        )
        add_corporate_tax_adjustment(
            ledger_id=self.ledger.id,
            period_id=self.period.id,
            code="DIV-EXEMPT-01",
            description="Exempt domestic dividend income",
            adjustment_type=CorporateTaxAdjustment.TYPE_EXEMPT,
            amount_base=Decimal("5000.00"),
            user=self.user,
        )

        # Taxable income = 450,000 + 30,000 - 5,000 = 475,000 AED
        # Above 375,000 AED threshold = 100,000 AED -> 9% CT = 9,000.00 AED
        preview = preview_period_corporate_tax(self.ledger, self.period)
        self.assertEqual(preview["accounting_profit_base"], "450000.00")
        self.assertEqual(preview["taxable_income_base"], "475000.00")
        self.assertEqual(preview["taxable_above_threshold_base"], "100000.00")
        self.assertEqual(preview["current_tax_expense_base"], "9000.00")

        ct_run = execute_period_corporate_tax_run(self.ledger.id, self.period, self.user)
        self.assertEqual(ct_run.status, CorporateTaxReturn.STATUS_POSTED)
        self.assertEqual(ct_run.current_tax_expense_base, Decimal("9000.00"))
        self.assertIsNotNone(ct_run.entry_id)

        # Idempotency check
        ct_run_2 = execute_period_corporate_tax_run(self.ledger.id, self.period, self.user)
        self.assertEqual(ct_run.id, ct_run_2.id)

        # Gate #17 transitions to PASS
        readiness_after = evaluate_period_close_readiness(django_apps, self.period)
        checks_after = {c["key"]: c for c in readiness_after["checks"]}
        self.assertEqual(checks_after["uncalculated_corporate_tax"]["status"], "PASS")

    def test_ifrs15_multi_obligation_poc_contract_asset_liability_and_gate_18(self):
        # Create a 300,000 AED contract with 2 performance obligations:
        # PO-1 (SSP 100,000) & PO-2 (SSP 300,000) -> Total SSP 400,000 -> Allocated: 75,000 & 225,000
        # Customer billed 100,000 AED upfront (Contract Liability initially)
        contract = create_revenue_contract(
            ledger_id=self.ledger.id,
            site_id=self.site.id,
            contract_number="CNT-2026-001",
            customer_name="Emirates Industrial Grid LLC",
            contract_date=date(2026, 12, 1),
            total_transaction_price_base=Decimal("300000.00"),
            billed_to_date_base=Decimal("100000.00"),
            obligations=[
                {
                    "code": "PO-DESIGN",
                    "description": "Engineering Design & Commissioning",
                    "standalone_selling_price_base": Decimal("100000.00"),
                    "recognition_method": "cost_to_cost",
                    "estimated_total_cost_base": Decimal("50000.00"),
                    "actual_cost_to_date_base": Decimal("50000.00"),  # 100% -> 75,000
                },
                {
                    "code": "PO-INSTALL",
                    "description": "Field SCADA Installation",
                    "standalone_selling_price_base": Decimal("300000.00"),
                    "recognition_method": "milestone_pct",
                    "manual_completion_pct": Decimal("40.0000"),  # 40% -> 90,000
                },
            ],
            user=self.user,
        )
        # Total recognized = 75,000 + 90,000 = 165,000 AED
        # Billed = 100,000 AED -> Contract Asset (Unbilled Revenue) = 65,000 AED
        self.assertEqual(contract.contract_liability_balance_base, Decimal("100000.00"))

        readiness_before = evaluate_period_close_readiness(django_apps, self.period)
        checks_before = {c["key"]: c for c in readiness_before["checks"]}
        self.assertEqual(checks_before["unrecognized_contract_revenue"]["status"], "WARN")

        preview = preview_period_contract_revenue(self.ledger, self.period)
        self.assertEqual(preview["recognized_delta_base"], "165000.00")
        self.assertEqual(preview["contracts"][0]["contract_asset_base"], "65000.00")
        self.assertEqual(preview["contracts"][0]["contract_liability_base"], "0.00")

        run = execute_period_contract_revenue_run(self.ledger.id, self.period, self.user)
        self.assertEqual(run.recognized_delta_base, Decimal("165000.00"))
        self.assertIsNotNone(run.entry_id)

        # Verify balanced GL entry
        lines = list(Line.objects.filter(entry=run.entry))
        self.assertEqual(sum(l.amount for l in lines), Decimal("0.00"))

        contract.refresh_from_db()
        self.assertEqual(contract.recognized_to_date_base, Decimal("165000.00"))
        self.assertEqual(contract.contract_asset_balance_base, Decimal("65000.00"))

        readiness_after = evaluate_period_close_readiness(django_apps, self.period)
        checks_after = {c["key"]: c for c in readiness_after["checks"]}
        self.assertEqual(checks_after["unrecognized_contract_revenue"]["status"], "PASS")

    def test_rest_api_roundtrip_idempotency(self):
        for mid in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=mid, defaults={"enabled": True})
        client = Client()
        client.force_login(self.user)
        device = Authenticator.objects.create(user=self.user, encrypted_key="v228-test-device")
        sess = client.session
        sess[VERIFIED] = stamp(device)
        sess.save()

        # 1. Create Revenue Contract via API
        resp_cnt = client.post(
            "/api/accounting/revenue-contracts",
            data=json.dumps(
                {
                    "ledger_id": self.ledger.id,
                    "contract_number": "CNT-API-100",
                    "customer_name": "Dubai Water & Power",
                    "contract_date": "2026-12-05",
                    "total_transaction_price_base": "200000.00",
                    "billed_to_date_base": "50000.00",
                    "obligations": [
                        {
                            "code": "OB-1",
                            "description": "Turnkey Boiler Controls",
                            "standalone_selling_price_base": "200000.00",
                            "recognition_method": "milestone_pct",
                            "manual_completion_pct": "50.0000",
                        }
                    ],
                }
            ),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertIn(resp_cnt.status_code, (200, 201), resp_cnt.content)
        self.assertEqual(resp_cnt.json()["contract_number"], "CNT-API-100")

        # 2. Run IFRS 15 POC recognition via API
        resp_rev = client.post(
            f"/api/accounting/periods/{self.period.id}/contract-revenue-run",
            data=json.dumps({}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertIn(resp_rev.status_code, (200, 201), resp_rev.content)
        self.assertEqual(resp_rev.json()["recognized_delta_base"], "100000.00")

        # 3. Run UAE Corporate Tax via API (100k profit < 375k threshold -> 0.00 CT)
        resp_ct = client.post(
            f"/api/accounting/periods/{self.period.id}/corporate-tax-run",
            data=json.dumps({}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertIn(resp_ct.status_code, (200, 201), resp_ct.content)
        self.assertEqual(resp_ct.json()["taxable_income_base"], "100000.00")
        self.assertEqual(resp_ct.json()["current_tax_expense_base"], "0.00")
