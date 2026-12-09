import io
import json
from datetime import date
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.test import TestCase
from django.urls import Resolver404, resolve

from accounting.agriculture import execute_period_biological_assets_run
from accounting.business_combinations import create_business_combination, post_business_combination
from accounting.employee_benefits import execute_period_employee_benefits_run
from accounting.equity_associates import execute_period_associates_run, upsert_associate_investment
from accounting.models import (
    Account,
    ActuarialBenefitPlan,
    AssociateDividendDeclaration,
    AssociateDividendReceipt,
    BiologicalAsset,
    BiologicalAssetValuationRun,
    BusinessCombination,
    Ledger,
    Line,
    Period,
)
from backbone.http import Problem
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator
from backbone.models import ModuleState
from backbone.registry import MANIFESTS

User = get_user_model()

DOCUMENTED_V2332_ENDPOINTS = [
    ("GET", "/api/accounting/associate-investments"),
    ("POST", "/api/accounting/associate-investments"),
    ("POST", "/api/accounting/associate-investments/<pk>/declare-dividend"),
    ("POST", "/api/accounting/associate-investments/<pk>/receive-dividend"),
    ("GET", "/api/accounting/periods/<pk>/associates-preview"),
    ("POST", "/api/accounting/periods/<pk>/associates-run"),
    ("GET", "/api/accounting/business-combinations"),
    ("POST", "/api/accounting/business-combinations"),
    ("POST", "/api/accounting/business-combinations/<pk>/post"),
    ("GET", "/api/accounting/periods/<pk>/employee-benefits-preview"),
    ("POST", "/api/accounting/periods/<pk>/employee-benefits-run"),
    ("GET", "/api/accounting/biological-assets"),
    ("POST", "/api/accounting/biological-assets"),
    ("GET", "/api/accounting/periods/<pk>/biological-assets-preview"),
    ("POST", "/api/accounting/periods/<pk>/biological-assets-run"),
    ("GET", "/api/accounting/periods/<pk>/ifrs18-statement"),
]


class V2332GLIntegrationGapsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("auditor_v2332", "v2332@example.com", "StrongPass!2332")
        for mod_name in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=mod_name, defaults={"enabled": True})

        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0004_sales_rules").seed_sales(apps, editor)

        self.ledger = Ledger.objects.get(pk=1)
        self.ledger.currency = "AED"
        self.ledger.save(update_fields=["currency"])

        self.today = date(2026, 12, 15)
        self.period, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 12, 1),
            defaults={
                "end": date(2026, 12, 31),
                "closed_at": None,
            },
        )

        self.cash_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="1110",
            defaults={"name": "Bank Operating", "kind": "asset", "detail": True, "active": True},
        )
        self.inv_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="INV-ASSOC",
            defaults={"name": "Investment in Associates", "kind": "asset", "detail": True, "active": True},
        )
        self.bio_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="BIOLOGICAL-ASSET",
            defaults={"name": "Biological Assets", "kind": "asset", "detail": True, "active": True},
        )
        self.assoc_inc_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="ASSOC-PROFIT-SHARE",
            defaults={"name": "Share of Associate Profit", "kind": "revenue", "detail": True, "active": True},
        )
        self.assoc_loss_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="ASSOC-LOSS-SHARE",
            defaults={"name": "Share of Associate Loss", "kind": "expense", "detail": True, "active": True},
        )
        self.bio_gain_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="BIO-FV-GAIN",
            defaults={"name": "Biological FV Gain", "kind": "revenue", "detail": True, "active": True},
        )
        self.bio_loss_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="BIO-FV-LOSS",
            defaults={"name": "Biological FV Loss", "kind": "expense", "detail": True, "active": True},
        )
        self.act_exp_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="ACTUARIAL-EXPENSE",
            defaults={"name": "Employee Benefit Cost", "kind": "expense", "detail": True, "active": True},
        )
        self.dbo_liab_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger, code="DBO-LIABILITY",
            defaults={"name": "Defined Benefit Obligation", "kind": "liability", "detail": True, "active": True},
        )

    def _login_verified(self):
        device, _ = Authenticator.objects.get_or_create(
            user=self.user,
            defaults={"encrypted_key": "test-mfa-encrypted-key-placeholder"},
        )
        self.client.force_login(self.user)
        session = self.client.session
        session[VERIFIED] = stamp(device)
        session.save()

    def _post_json(self, url, payload, idem_key):
        return self.client.post(
            url,
            data=json.dumps(payload),
            content_type="application/json",
            HTTP_IDEMPOTENCY_KEY=idem_key,
        )

    # 1. HTTP Wiring & Auth Gate
    def test_01_all_documented_endpoints_are_routable_and_require_auth(self):
        for method, pattern in DOCUMENTED_V2332_ENDPOINTS:
            sample_url = pattern.replace("<pk>", "1").replace("<int:pk>", "1")
            try:
                match = resolve(sample_url)
                self.assertIsNotNone(match.func, f"Unresolved view for {method} {pattern}")
            except Resolver404:
                self.fail(f"DOCUMENTED ENDPOINT NOT WIRED IN URLS: {method} {pattern}")

            resp = getattr(self.client, method.lower())(sample_url)
            self.assertIn(resp.status_code, (401, 403), f"{method} {pattern} allowed unauthenticated access")

    # 2. Full HTTP Dividend Lifecycle: Declare 40k -> Receive 25k -> Reject 20k -> Receive 15k -> Idempotency
    def test_02_dividend_lifecycle_via_http_api_with_partial_tracking_and_idempotency(self):
        self._login_verified()
        assoc = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-API-01",
            associate_name="Al Noor Logistics LLC",
            ownership_pct="30.0000",
            acquisition_date=date(2026, 1, 10),
            initial_cost_base="200000.00",
            user=self.user,
        )

        # Declare 40,000 via HTTP API
        r_decl = self._post_json(
            f"/api/accounting/associate-investments/{assoc.id}/declare-dividend",
            {"amount": "40000.00", "declared_date": "2026-12-10", "period_id": self.period.id},
            idem_key="v2332-decl-40k",
        )
        self.assertIn(r_decl.status_code, (200, 201), r_decl.content)
        decl_body = r_decl.json()
        decl_id = decl_body["declaration_id"]
        self.assertEqual(Decimal(decl_body["open_receivable_base"]), Decimal("40000.00"))
        assoc.refresh_from_db()
        self.assertEqual(assoc.carrying_amount_base, Decimal("160000.00"))

        # Partial receive 25,000 via HTTP API
        r_recv1 = self._post_json(
            f"/api/accounting/associate-investments/{assoc.id}/receive-dividend",
            {
                "declaration_id": decl_id,
                "amount": "25000.00",
                "receipt_date": "2026-12-18",
                "period_id": self.period.id,
            },
            idem_key="v2332-recv-25k",
        )
        self.assertIn(r_recv1.status_code, (200, 201), r_recv1.content)
        self.assertEqual(Decimal(r_recv1.json()["remaining"]), Decimal("15000.00"))

        # Over-collection 20,000 must be rejected with 409 assoc_dividend_exceeds_receivable
        r_over = self._post_json(
            f"/api/accounting/associate-investments/{assoc.id}/receive-dividend",
            {
                "declaration_id": decl_id,
                "amount": "20000.00",
                "receipt_date": "2026-12-20",
                "period_id": self.period.id,
            },
            idem_key="v2332-recv-over-20k",
        )
        self.assertEqual(r_over.status_code, 409)
        self.assertEqual(r_over.json()["error"], "assoc_dividend_exceeds_receivable")

        # Negative amount must be rejected with 400
        r_neg = self._post_json(
            f"/api/accounting/associate-investments/{assoc.id}/receive-dividend",
            {
                "declaration_id": decl_id,
                "amount": "-100.00",
                "receipt_date": "2026-12-20",
                "period_id": self.period.id,
            },
            idem_key="v2332-recv-neg",
        )
        self.assertEqual(r_neg.status_code, 400)

        # Final receipt of remaining 15,000 -> status settled, remaining 0.00
        final_payload = {
            "declaration_id": decl_id,
            "amount": "15000.00",
            "receipt_date": "2026-12-28",
            "period_id": self.period.id,
        }
        r_recv2 = self._post_json(
            f"/api/accounting/associate-investments/{assoc.id}/receive-dividend",
            final_payload,
            idem_key="v2332-recv-final-15k",
        )
        self.assertIn(r_recv2.status_code, (200, 201), r_recv2.content)
        self.assertEqual(Decimal(r_recv2.json()["remaining"]), Decimal("0.00"))
        self.assertEqual(r_recv2.json()["status"], AssociateDividendDeclaration.STATUS_SETTLED)

        # Replay with same Idempotency-Key returns exact same entry_id without creating a 3rd receipt
        r_replay = self._post_json(
            f"/api/accounting/associate-investments/{assoc.id}/receive-dividend",
            final_payload,
            idem_key="v2332-recv-final-15k",
        )
        self.assertEqual(r_replay.status_code, 200)
        self.assertEqual(r_replay.json()["entry_id"], r_recv2.json()["entry_id"])
        self.assertEqual(AssociateDividendReceipt.objects.filter(declaration_id=decl_id).count(), 2)

        # Carrying amount stayed at 160,000 (not double-reduced by cash collections)
        assoc.refresh_from_db()
        self.assertEqual(assoc.carrying_amount_base, Decimal("160000.00"))

    # 3. Two Associates Opposite P&L (+50k and -50k) Must Post GL Lines Instead of Canceling Out
    def test_03_two_associates_opposite_pnl_create_gl_entry_and_lines(self):
        assoc_a = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-GAIN",
            associate_name="Alpha Tech Associate",
            ownership_pct="40.0000",
            acquisition_date=date(2026, 1, 1),
            initial_cost_base="300000.00",
            user=self.user,
        )
        assoc_b = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-LOSS",
            associate_name="Beta Trading Associate",
            ownership_pct="35.0000",
            acquisition_date=date(2026, 1, 1),
            initial_cost_base="250000.00",
            user=self.user,
        )

        run = execute_period_associates_run(
            self.ledger.id,
            self.period,
            self.user,
            profit_shares={"ASSOC-GAIN": "50000.00", "ASSOC-LOSS": "-50000.00"},
            dividends={},
        )
        self.assertIsNotNone(run.entry_id)
        lines = list(Line.objects.filter(entry_id=run.entry_id).order_by("id"))
        self.assertEqual(len(lines), 4)
        self.assertTrue(any(l.account_id == self.assoc_inc_acc.id and l.amount == Decimal("-50000.00") for l in lines))
        self.assertTrue(any(l.account_id == self.assoc_loss_acc.id and l.amount == Decimal("50000.00") for l in lines))

        assoc_a.refresh_from_db()
        assoc_b.refresh_from_db()
        self.assertEqual(assoc_a.carrying_amount_base, Decimal("350000.00"))
        self.assertEqual(assoc_b.carrying_amount_base, Decimal("200000.00"))

    # 4. Two Biological Assets Opposite Fair Value Changes (+10k and -10k) Must Post GL Lines
    def test_04_two_biological_assets_opposite_fv_changes_create_gl_entry(self):
        BiologicalAsset.objects.create(
            ledger=self.ledger,
            code="BIO-UP",
            name="Date Palm Orchard A",
            category=BiologicalAsset.CATEGORY_BEARER_PRODUCE,
            acquisition_date=date(2026, 2, 1),
            carrying_amount_base=Decimal("100000.00"),
            fair_value_less_costs_to_sell_base=Decimal("110000.00"),
            status=BiologicalAsset.STATUS_ACTIVE,
        )
        BiologicalAsset.objects.create(
            ledger=self.ledger,
            code="BIO-DOWN",
            name="Dairy Herd B",
            category=BiologicalAsset.CATEGORY_BEARER_PRODUCE,
            acquisition_date=date(2026, 2, 1),
            carrying_amount_base=Decimal("80000.00"),
            fair_value_less_costs_to_sell_base=Decimal("70000.00"),
            status=BiologicalAsset.STATUS_ACTIVE,
        )

        run = execute_period_biological_assets_run(self.ledger.id, self.period, self.user)
        self.assertIsNotNone(run.entry_id)
        lines = list(Line.objects.filter(entry_id=run.entry_id))
        self.assertEqual(len(lines), 4)
        self.assertTrue(any(l.account_id == self.bio_gain_acc.id and l.amount == Decimal("-10000.00") for l in lines))
        self.assertTrue(any(l.account_id == self.bio_loss_acc.id and l.amount == Decimal("10000.00") for l in lines))

    # 5. Active Account Enforcement & Explicit Zero-Impact Reason in IFRS 3 / IAS 19
    def test_05_inactive_account_rejected_with_purpose_and_notes_not_used_as_reason(self):
        bc_zero = create_business_combination(
            ledger_id=self.ledger.id,
            code="BC-ZERO-NOTES",
            acquiree_name="Dormant Shell Co",
            acquisition_date=self.today,
            consideration_transferred_base="0.00",
            identifiable_net_assets_fv_base="0.00",
            user=self.user,
            notes="General memo in notes field",
        )
        with self.assertRaises(Problem) as ctx_zero:
            post_business_combination(bc_zero.id, self.period, self.user, reason=None)
        self.assertEqual(ctx_zero.exception.status, 409)

        Account.objects.filter(ledger=self.ledger, kind="expense").update(active=False)
        ActuarialBenefitPlan.objects.create(
            ledger=self.ledger,
            code="EOSB-TEST",
            name="UAE EOSB Plan",
            plan_type=ActuarialBenefitPlan.TYPE_EOSB,
            present_value_obligation_base=Decimal("120000.00"),
            plan_assets_fv_base=Decimal("0.00"),
            discount_rate_pct=Decimal("4.5000"),
            current_service_cost_base=Decimal("5000.00"),
            active=True,
        )
        with self.assertRaises(Problem) as ctx_acc:
            execute_period_employee_benefits_run(self.ledger.id, self.period, self.user)
        self.assertEqual(ctx_acc.exception.status, 409)
        self.assertIn("employee_benefit_service_and_interest_expense", ctx_acc.exception.fields)

    # 6. audit_orphan_entries Logic & Exit Code Gate (--strict)
    def test_06_audit_orphan_entries_detects_nonzero_with_reason_and_zero_without_reason(self):
        bc_bad = BusinessCombination.objects.create(
            ledger=self.ledger,
            code="BC-ORPHAN-WITH-REASON",
            acquiree_name="Orphan Target",
            acquisition_date=self.today,
            consideration_transferred_base=Decimal("10000.00"),
            identifiable_net_assets_fv_base=Decimal("10000.00"),
            goodwill_base=Decimal("0.00"),
            status=BusinessCombination.STATUS_POSTED,
            entry=None,
            audit_reason="Attempted to hide missing entry behind text reason",
        )
        with self.assertRaises(CommandError):
            call_command("audit_orphan_entries", stdout=io.StringIO())
        bc_bad.delete()

        bio_warn = BiologicalAssetValuationRun.objects.create(
            ledger=self.ledger,
            period=self.period,
            as_of_date=self.period.end,
            status=BiologicalAssetValuationRun.STATUS_POSTED,
            total_fv_gain_loss_base=Decimal("0.00"),
            asset_breakdown=[],
            entry=None,
            audit_reason="",
        )
        call_command("audit_orphan_entries", stdout=io.StringIO())
        with self.assertRaises(CommandError):
            call_command("audit_orphan_entries", "--strict", stdout=io.StringIO())
        bio_warn.delete()

        assoc_cap = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-CAP",
            associate_name="Zero Carrying Associate",
            ownership_pct="25.0000",
            acquisition_date=date(2026, 1, 1),
            initial_cost_base="0.00",
            user=self.user,
        )
        assoc_cap.carrying_amount_base = Decimal("0.00")
        assoc_cap.save(update_fields=["carrying_amount_base"])
        execute_period_associates_run(
            self.ledger.id,
            self.period,
            self.user,
            profit_shares={"ASSOC-CAP": "-30000.00"},
            reason="Loss deferred under IAS 28.38 because carrying amount is already zero",
        )
        out = io.StringIO()
        call_command("audit_orphan_entries", "--strict", stdout=out)
        self.assertIn("OK: 0 orphan", out.getvalue())
