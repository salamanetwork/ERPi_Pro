from backbone.models import Assignment, AuditEvent, ModuleState, Role
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator
from uuid import uuid4
import json
from datetime import date
from decimal import Decimal

from django.apps import apps as django_apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from accounting.deferred_tax import (
    execute_period_deferred_tax_run,
    get_or_create_dt_config,
    preview_period_deferred_tax,
)
from accounting.leases import (
    create_and_activate_lease,
    execute_period_lease_run,
    preview_period_leases,
)
from accounting.models import (
    Account,
    DeferredTaxItem,
    DeferredTaxRun,
    LeaseContract,
    LeaseScheduleLine,
    Ledger,
    Line,
    Period,
)
from accounting.prepayment_audit import evaluate_period_close_readiness
from accounting.services import posted_entry


class IFRS16AndIAS12Tests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="ifrs16_admin", password="pw", is_superuser=True, is_staff=True)


        self.ledger = Ledger.objects.get(pk=1)
        if not self.ledger.activated_at:
            from django.utils import timezone
            self.ledger.activated_at = timezone.now()
            self.ledger.save(update_fields=["activated_at"])

        self.period = Period.objects.create(
            ledger=self.ledger,
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
        )
        (self.cash, _) = Account.objects.get_or_create(
            ledger=self.ledger,
            code="CASH",
            defaults={"name": "Cash on Hand", "kind": "asset", "detail": True},
        )
        (self.equity, _) = Account.objects.get_or_create(
            ledger=self.ledger,
            code="EQUITY-OPENING",
            defaults={"name": "Opening Equity", "kind": "equity", "detail": True},
        )
        posted_entry(
            self.ledger,
            self.period,
            date(2026, 1, 1),
            self.user,
            "Seed Cash",
            "opening",
            [
                (self.cash, Decimal("500000.00"), None, None),
                (self.equity, Decimal("-500000.00"), None, None),
            ],
        )

    def test_ifrs16_lease_recognition_schedule_and_period_posting(self):
        contract = create_and_activate_lease(
            ledger_id=self.ledger.id,
            payload={
                "code": "LEASE-HQ-01",
                "lessor_name": "Dubai Properties LLC",
                "asset_description": "Head Office Floor 12",
                "commencement_date": "2026-01-01",
                "term_months": 12,
                "monthly_payment": "10000.00",
                "annual_discount_rate": "0.0600",
                "initial_direct_costs": "2400.00",
                "prepaid_lease_payment": "0.00",
            },
            user=self.user,
            activate=True,
        )

        # PV of 12 monthly payments of 10,000 at 0.5%/month = 116,189.32
        self.assertEqual(contract.initial_lease_liability, Decimal("116189.32"))
        self.assertEqual(contract.initial_rou_asset, Decimal("118589.32"))
        self.assertIsNotNone(contract.recognition_entry_id)

        lines = list(contract.schedule_lines.order_by("installment_no"))
        self.assertEqual(len(lines), 12)
        self.assertEqual(lines[-1].closing_liability, Decimal("0.00"))
        self.assertEqual(lines[-1].closing_rou_carrying, Decimal("0.00"))

        # Gate #13 should warn while installment 1 is unposted
        readiness_before = evaluate_period_close_readiness(django_apps, self.period)
        gate13_before = next(c for c in readiness_before["checks"] if c["key"] == "unposted_period_leases")
        self.assertEqual(gate13_before["status"], "WARN")
        self.assertEqual(gate13_before["count"], 1)

        # Preview and execute January lease run
        prev = preview_period_leases(self.ledger, self.period)
        self.assertEqual(prev["unposted_installments_count"], 1)
        res = execute_period_lease_run(self.ledger.id, self.period, self.user)
        self.assertEqual(res["posted_count"], 1)
        self.assertIsNotNone(res["entry_id"])

        # Verify balanced entry
        entry_sum = sum(
            Line.objects.filter(entry_id=res["entry_id"]).values_list("amount", flat=True),
            Decimal("0.00"),
        )
        self.assertEqual(entry_sum, Decimal("0.00"))

        # Gate #13 should now PASS
        readiness_after = evaluate_period_close_readiness(django_apps, self.period)
        gate13_after = next(c for c in readiness_after["checks"] if c["key"] == "unposted_period_leases")
        self.assertEqual(gate13_after["status"], "PASS")

    

    def test_ias12_deferred_tax_dta_dtl_and_close_gate_14(self):
        cfg = get_or_create_dt_config(self.ledger)
        self.assertEqual(cfg.corporate_tax_rate, Decimal("0.0900"))

        # 1) Liability item (IAS 19 EOSB): Carrying Amount = 50,000, Tax Base = 0 => Deductible diff = 50,000 => DTA = 4,500
        DeferredTaxItem.objects.create(
            ledger=self.ledger,
            code="DT-EOSB",
            name="IAS 19 End of Service Provision",
            category="eosb_provision",
            carrying_amount=Decimal("50000.00"),
            tax_base=Decimal("0.00"),
            is_liability_item=True,
            active=True,
        )
        # 2) Asset item (Fixed Assets accelerated tax depreciation): Carrying Amount = 120,000, Tax Base = 100,000 => Taxable diff = 20,000 => DTL = 1,800
        DeferredTaxItem.objects.create(
            ledger=self.ledger,
            code="DT-FA",
            name="Fixed Assets Accelerated Tax Depreciation",
            category="fixed_assets",
            carrying_amount=Decimal("120000.00"),
            tax_base=Decimal("100000.00"),
            is_liability_item=False,
            active=True,
        )

        # Gate #14 should warn before posting deferred tax run
        readiness_before = evaluate_period_close_readiness(django_apps, self.period)
        gate14_before = next(c for c in readiness_before["checks"] if c["key"] == "unposted_period_deferred_tax")
        self.assertEqual(gate14_before["status"], "WARN")
        self.assertEqual(gate14_before["count"], 2)

        preview = preview_period_deferred_tax(self.ledger, self.period)
        self.assertEqual(preview["deductible_temp_diff"], "50000.00")
        self.assertEqual(preview["taxable_temp_diff"], "20000.00")
        self.assertEqual(preview["required_dta_base"], "4500.00")
        self.assertEqual(preview["required_dtl_base"], "1800.00")
        self.assertEqual(preview["net_dta_movement_base"], "2700.00")

        run = execute_period_deferred_tax_run(self.ledger.id, self.period, self.user)
        self.assertEqual(run.status, DeferredTaxRun.STATUS_POSTED)
        self.assertIsNotNone(run.entry_id)

        # Verify balanced entry (DTA +4500, DTL -1800, Deferred Tax Benefit -2700 => sum 0.00)
        entry_lines = list(Line.objects.filter(entry_id=run.entry_id).select_related("account"))
        self.assertEqual(sum((ln.amount for ln in entry_lines), Decimal("0.00")), Decimal("0.00"))
        by_code = {ln.account.code: ln.amount for ln in entry_lines}
        self.assertEqual(by_code["DEFERRED-TAX-ASSET"], Decimal("4500.00"))
        self.assertEqual(by_code["DEFERRED-TAX-LIABILITY"], Decimal("-1800.00"))
        self.assertEqual(by_code["DEFERRED-TAX-EXPENSE"], Decimal("-2700.00"))

        # Gate #14 should now PASS
        readiness_after = evaluate_period_close_readiness(django_apps, self.period)
        gate14_after = next(c for c in readiness_after["checks"] if c["key"] == "unposted_period_deferred_tax")
        self.assertEqual(gate14_after["status"], "PASS")

    def test_v226_api_endpoints_roundtrip(self):
        from backbone.registry import MANIFESTS
        for mid in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=mid, defaults={"enabled": True})
        client = Client()
        client.force_login(self.user)
        device = Authenticator.objects.create(user=self.user, encrypted_key="v226-test-device")
        sess = client.session
        sess[VERIFIED] = stamp(device)
        sess.save()

        resp_lease = client.post(
            "/api/accounting/leases",
            data=json.dumps(
                {
                    "code": "LEASE-WH-02",
                    "lessor_name": "JAFZA Warehousing",
                    "asset_description": "Logistics Warehouse B4",
                    "commencement_date": "2026-01-01",
                    "term_months": 6,
                    "monthly_payment": "5000.00",
                    "annual_discount_rate": "0.0600",
                }
            ),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertIn(resp_lease.status_code, (200, 201), resp_lease.content)
        lease_data = resp_lease.json()
        self.assertEqual(lease_data["code"], "LEASE-WH-02")

        resp_sched = client.get(f"/api/accounting/leases/{lease_data['id']}/schedule")
        self.assertIn(resp_sched.status_code, (200, 201))
        self.assertEqual(len(resp_sched.json()["schedule"]), 6)

        resp_dt_cfg = client.post(
            "/api/accounting/deferred-tax/config",
            data=json.dumps({"corporate_tax_rate": "0.0900", "jurisdiction": "uae_ct"}),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertIn(resp_dt_cfg.status_code, (200, 201))

        resp_dt_item = client.post(
            "/api/accounting/deferred-tax/items",
            data=json.dumps(
                {
                    "code": "DT-ECL",
                    "name": "IFRS 9 ECL Allowance",
                    "category": "ecl_allowance",
                    "carrying_amount": "10000.00",
                    "tax_base": "0.00",
                    "is_liability_item": True,
                }
            ),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertIn(resp_dt_item.status_code, (200, 201))

        resp_dt_run = client.post(f"/api/accounting/periods/{self.period.id}/deferred-tax-run", HTTP_IDEMPOTENCY_KEY=uuid4().hex)
        self.assertIn(resp_dt_run.status_code, (200, 201), resp_dt_run.content)
        self.assertEqual(resp_dt_run.json()["required_dta_base"], "900.00")
