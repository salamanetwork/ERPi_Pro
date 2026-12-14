from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.utils import timezone

from accounting.models import Account, AccountPurposeMapping, Ledger, Period
from accounting.services import posted_entry
from accounting.subledger_reconciliation import DOMAIN_RECONCILERS
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState
from backbone.registry import MANIFESTS

User = get_user_model()


class TaskDAuditSubledgerReconciliationAPITests(TestCase):
    """v2.36.1 Task D: REST API tests for GET /api/accounting/audit-subledger-reconciliation."""

    @classmethod
    def setUpTestData(cls):
        Site = apps.get_model("backbone", "Site")
        cls.user = User.objects.create_superuser(
            username="v2361_task_d_auditor",
            email="taskd@example.com",
            password="StrongPassword!2361",
        )
        cls.site_dxb = Site.objects.create(name="Dubai HQ Site", active=True)
        cls.site_auh = Site.objects.create(name="Abu Dhabi Branch Site", active=True)

        cls.ledger, _ = Ledger.objects.get_or_create(
            pk=1,
            defaults={"currency": "AED", "name": "Main Ledger"},
        )
        cls.ledger.currency = "AED"
        if not cls.ledger.activated_at:
            cls.ledger.activated_at = timezone.now()
        cls.ledger.save(update_fields=["currency", "activated_at"])

        cls.period_jan, _ = Period.objects.get_or_create(
            ledger=cls.ledger,
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
        )
        cls.period_feb, _ = Period.objects.get_or_create(
            ledger=cls.ledger,
            start=date(2026, 2, 1),
            end=date(2026, 2, 28),
        )

        cls.equity_acc, _ = Account.objects.get_or_create(
            ledger=cls.ledger, code="3100",
            defaults={"name": "Owner Capital", "kind": "equity", "detail": True},
        )
        cls.prepaid_acc, _ = Account.objects.get_or_create(
            ledger=cls.ledger, code="1400",
            defaults={"name": "Prepaid Expenses", "kind": "asset", "detail": True},
        )
        AccountPurposeMapping.objects.update_or_create(
            ledger=cls.ledger,
            purpose="prepaid_expenses",
            defaults={"account": cls.prepaid_acc},
        )

    def _mfa_client(self) -> Client:
        for mod_name in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=mod_name, defaults={"enabled": True})
        client = Client()
        client.force_login(self.user)
        device = Authenticator.objects.create(user=self.user, encrypted_key="JBSWY3DPEHPK3PXP")
        session = client.session
        session[VERIFIED] = stamp(device)
        session.save()
        return client

    def test_01_endpoint_requires_authentication(self):
        anon_client = Client()
        resp = anon_client.get("/api/accounting/audit-subledger-reconciliation")
        self.assertIn(resp.status_code, (401, 403))

    def test_02_endpoint_returns_all_18_invariants(self):
        client = self._mfa_client()
        resp = client.get("/api/accounting/audit-subledger-reconciliation")
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertEqual(payload["status"], "CLEAN")
        self.assertEqual(payload["total_checks"], 18)
        self.assertEqual(payload["passed_count"], 18)
        self.assertEqual(payload["failed_count"], 0)
        returned_domains = [item["domain"] for item in payload["results"]]
        self.assertEqual(returned_domains, list(DOMAIN_RECONCILERS.keys()))

    def test_03_endpoint_supports_as_of_and_site_id_filters(self):
        # Post an unbacked prepaid GL entry in February on Abu Dhabi branch only
        posted_entry(
            ledger=self.ledger,
            period=self.period_feb,
            day=date(2026, 2, 15),
            user=self.user.username,
            description="Unbacked Prepaid GL Leak in Feb on AUH",
            kind="opening_balance",
            opening_balance_source="task_d_site_filter_test",
            source_date=date(2026, 2, 15),
            values=[
                (self.prepaid_acc, Decimal("4500.00"), self.site_auh.id, None),
                (self.equity_acc, Decimal("-4500.00"), self.site_auh.id, None),
            ],
        )
        client = self._mfa_client()

        # 1. Filtered as_of=2026-01-31 excludes February leak -> CLEAN
        r_jan = client.get("/api/accounting/audit-subledger-reconciliation?as_of=2026-01-31")
        self.assertEqual(r_jan.status_code, 200)
        self.assertEqual(r_jan.json()["status"], "CLEAN")

        # 2. Filtered by site_id=Dubai HQ on 2026-02-28 excludes Abu Dhabi leak -> CLEAN
        r_dxb = client.get(
            f"/api/accounting/audit-subledger-reconciliation?as_of=2026-02-28&site_id={self.site_dxb.id}"
        )
        self.assertEqual(r_dxb.status_code, 200)
        self.assertEqual(r_dxb.json()["status"], "CLEAN")

        # 3. Filtered by site_id=Abu Dhabi on 2026-02-28 detects exact variance -> VARIANCES_FOUND
        r_auh = client.get(
            f"/api/accounting/audit-subledger-reconciliation?as_of=2026-02-28&site_id={self.site_auh.id}"
        )
        self.assertEqual(r_auh.status_code, 200)
        data_auh = r_auh.json()
        self.assertEqual(data_auh["status"], "VARIANCES_FOUND")
        self.assertEqual(data_auh["failed_count"], 1)
        self.assertEqual(data_auh["failures"][0]["domain"], "prepaid_expenses")
        self.assertEqual(data_auh["failures"][0]["variance_base"], "-4500.00")
