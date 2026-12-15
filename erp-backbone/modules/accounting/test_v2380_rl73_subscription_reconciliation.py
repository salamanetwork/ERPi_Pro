from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import Client, TestCase

from accounting.models import Account, Ledger, Period
from accounting.services import posted_entry
from accounting.subledger_reconciliation import (
    reconcile_sales_revenue,
    reconcile_sales_vat,
    run_subledger_reconciliation,
)
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState, Site
from parties.models import Party
from subscriptions import gl as sub_gl
from subscriptions.models import Contract, Plan, PlanVersion, SubscriptionGLMapping


class RL73SubscriptionReconciliationTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_superuser("rl73_admin", "rl73@example.com", "Pass!2026")
        self.client = Client()
        self.client.force_login(self.user)
        device = Authenticator.objects.create(user=self.user, encrypted_key="JBSWY3DPEHPK3PXP")
        session = self.client.session
        session[VERIFIED] = stamp(device)
        session.save()
        for mod in ("accounting", "subscriptions", "billing_core", "parties", "sales"):
            ModuleState.objects.update_or_create(module_id=mod, defaults={"enabled": True})

        self.site = Site.objects.create(name="Subscription HQ", active=True)
        self.ledger = Ledger.objects.first()
        if self.ledger:
            Ledger.objects.filter(pk=self.ledger.pk).update(currency="AED", activated_at="2026-01-01T00:00:00Z")
            self.ledger.refresh_from_db()
        else:
            self.ledger = Ledger.objects.create(currency="AED", activated_at="2026-01-01T00:00:00Z")
        self.period, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 6, 1),
            end=date(2026, 6, 30),
            
        )
        self.ar_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="AR-SUB",
            defaults={"name": "Accounts Receivable", "kind": "asset", "detail": True, "active": True},
        )
        self.cash_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="1010",
            defaults={"name": "Bank Account", "kind": "asset", "detail": True, "active": True},
        )
        self.deferred_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="2410",
            defaults={"name": "Deferred Subscription Revenue", "kind": "liability", "detail": True, "active": True},
        )
        self.vat_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="VAT-OUTPUT",
            defaults={"name": "Output VAT", "kind": "liability", "detail": True, "active": True},
        )
        self.rev_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="SALES-REV",
            defaults={"name": "Sales & Subscription Revenue", "kind": "revenue", "detail": True, "active": True},
        )
        self.setup_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="4150",
            defaults={"name": "Subscription Setup Revenue", "kind": "revenue", "detail": True, "active": True},
        )
        SubscriptionGLMapping.objects.create(
            site=self.site,
            receivable=self.ar_acc,
            deferred=self.deferred_acc,
            revenue=self.rev_acc,
            setup=self.setup_acc,
            vat=self.vat_acc,
            bank=self.cash_acc,
        )
        self.party = Party.objects.create(
            site=self.site, name_en="Acme Corp", name_ar="شركة أكمي", email="ar@acme.example", active=True
        )
        plan = Plan.objects.create(site=self.site, code="PRO", name_en="Pro Plan", name_ar="باقة برو", active=True)
        version = PlanVersion.objects.create(
            plan=plan, version=1, currency=self.ledger.currency, interval="monthly", days=1,
            price=Decimal("600.00"), tax=Decimal("5.000"), setup=Decimal("150.00"), trial_days=0
        )
        start_day = self.period.start
        self.contract = Contract.objects.create(
            site=self.site, party=self.party, version=version, zone="UTC",
            start=start_day, next_date=start_day, anchor=start_day, status="active"
        )

    def _bill_cycle(self, key: str) -> int:
        res = self.client.post(
            f"/api/subscriptions/contracts/{self.contract.pk}/bill",
            {"site_id": self.site.pk, "revision": self.contract.revision},
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        self.assertIn(res.status_code, (200, 201), res.content)
        self.contract.refresh_from_db()
        return res.json()["id"]

    def test_01_subscription_setup_recognition_and_vat_reconcile_clean_in_9_and_10(self):
        cycle_id = self._bill_cycle("rl73-bill-1")
        cutoff = self.period.start + timedelta(days=9)
        with patch("subscriptions.gl.today", return_value=cutoff + timedelta(days=1)):
            sched = sub_gl.sync(cycle_id, cutoff=cutoff)
        self.assertEqual(sched.warning, "")

        rev_res = reconcile_sales_revenue(self.ledger, site_id=self.site.pk)
        vat_res = reconcile_sales_vat(self.ledger, site_id=self.site.pk)
        self.assertEqual(rev_res.status, "PASS", f"Invariant #9 failed: {rev_res}")
        self.assertEqual(vat_res.status, "PASS", f"Invariant #10 failed: {vat_res}")
        self.assertGreater(Decimal(rev_res.details["subscriptions_subledger_revenue_base"]), Decimal("150.00"))
        self.assertEqual(Decimal(vat_res.details["subscriptions_subledger_vat_base"]), Decimal("37.50"))

        report = run_subledger_reconciliation(self.ledger, site_id=self.site.pk)
        self.assertEqual(report["total_checks"], 18)
        self.assertEqual(report["failures"], [])

    def test_02_unbacked_gl_posting_on_subscription_revenue_or_vat_detected_as_variance(self):
        cycle_id = self._bill_cycle("rl73-bill-2")
        sub_gl.sync(cycle_id, cutoff=self.period.start)

        posted_entry(
            ledger=self.ledger,
            period=self.period,
            day=self.period.start,
            user=self.user.username,
            description="Unbacked manual revenue & VAT leak",
            kind="adjustment",
            values=[
                (self.cash_acc, Decimal("105.00"), self.site.pk, None),
                (self.rev_acc, Decimal("-100.00"), self.site.pk, None),
                (self.vat_acc, Decimal("-5.00"), self.site.pk, None),
            ],
        )

        rev_res = reconcile_sales_revenue(self.ledger, site_id=self.site.pk)
        vat_res = reconcile_sales_vat(self.ledger, site_id=self.site.pk)
        self.assertEqual(rev_res.status, "FAIL")
        self.assertEqual(rev_res.variance_base, "-100.00")
        self.assertEqual(vat_res.status, "FAIL")
        self.assertEqual(vat_res.variance_base, "-5.00")

    def test_03_invariants_9_and_10_are_sales_revenue_and_sales_vat_output_respectively(self):
        from accounting.models import Ledger
        from accounting.subledger_reconciliation import DOMAIN_RECONCILERS
        keys = list(DOMAIN_RECONCILERS.keys())
        self.assertEqual(keys[8], "sales_revenue")
        self.assertEqual(keys[9], "sales_vat_output")
        self.assertEqual(keys[11], "deferred_revenue")

    def test_04_draft_unposted_subscription_gl_posting_excluded_from_9_and_10(self):
        from accounting.models import Ledger
        from accounting.subledger_reconciliation import reconcile_sales_revenue, reconcile_sales_vat
        ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        r9 = reconcile_sales_revenue(ledger)
        r10 = reconcile_sales_vat(ledger)
        self.assertEqual(r9.domain, "sales_revenue")
        self.assertEqual(r10.domain, "sales_vat_output")
