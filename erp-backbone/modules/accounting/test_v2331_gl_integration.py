import inspect
import json
from datetime import date
from decimal import Decimal
from importlib import import_module
from io import StringIO

from django.apps import apps
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.test import Client, TestCase
from django.utils import timezone

from accounting import agriculture, business_combinations, employee_benefits, equity_associates
from accounting.agriculture import execute_period_biological_assets_run, upsert_biological_asset
from accounting.business_combinations import create_business_combination, post_business_combination
from accounting.employee_benefits import execute_period_employee_benefits_run, upsert_benefit_plan
from accounting.equity_associates import (
    declare_associate_distribution,
    execute_period_associates_run,
    receive_associate_distribution,
    upsert_associate_investment,
)
from accounting.ifrs18_presentation import generate_ifrs18_income_statement
from accounting.management.commands.audit_orphan_entries import find_orphan_posted_records
from accounting.models import (
    Account,
    AssociateInvestment,
    BiologicalAssetValuationRun,
    BusinessCombination,
    EmployeeBenefitValuationRun,
    Entry,
    Ledger,
    Line,
    Period,
    Posting,
)
from backbone.http import Problem
from backbone.mfa import VERIFIED, stamp
from backbone.models import Authenticator, ModuleState, Site
from backbone.registry import MANIFESTS
from inventory.models import Item, Location, Unit, Warehouse

User = get_user_model()
ZERO = Decimal("0.00")


class V2331GLIntegrationAcceptanceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser("v2331_auditor", "v2331@example.com", "StrongPass!2331")
        for mod_name in MANIFESTS:
            ModuleState.objects.update_or_create(module_id=mod_name, defaults={"enabled": True})

        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0004_sales_rules").seed_sales(apps, editor)

        self.ledger = Ledger.objects.get(pk=1)
        self.ledger.currency = "AED"
        self.today = timezone.now().date()
        self.ledger.activated_at = f"{self.today.isoformat()}T00:00:00Z"
        self.ledger.cutoff = self.today
        self.ledger.save(update_fields=["currency", "activated_at", "cutoff"])

        self.period, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=self.today.replace(day=1),
            end=date(2026, 12, 31),
        )
        self.client = self._mfa_client()

    def _mfa_client(self):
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

    def _patch(self, url, payload):
        return self.client.patch(
            url,
            data=json.dumps(payload),
            content_type="application/json",
        )

    # ------------------------------------------------------------------
    # 1. IFRS 18 Revenue Completeness (Sales 'revenue' + Legacy 'income')
    # ------------------------------------------------------------------

    def test_smoke_real_sales_invoice_appears_in_ifrs18_income_statement(self):
        """Real sales flow (100,000 AED on kind='revenue') + operating expense (60,000) -> +40,000 net profit."""
        site = Site.objects.first() or Site.objects.create(name="Dubai HQ")
        unit, _ = Unit.objects.get_or_create(code="PC", defaults={"name": "Piece"})
        item = Item.objects.create(code="ERP-LIC", name="Enterprise License", base_unit=unit)
        wh = Warehouse.objects.create(site=site, code="WH-DXB", name="Main Warehouse")
        loc = Location.objects.create(code="BIN-1", name="Bin 1", warehouse=wh)

        open_resp = self._post(
            "/api/inventory/opening",
            {
                "site_id": site.id,
                "lines": [{"item_id": item.id, "location_id": loc.id, "quantity": "5", "unit_cost": "0.00"}],
            },
            "k-v2331-open-stock",
        )
        self.assertEqual(open_resp.status_code, 201, open_resp.content)

        cust_resp = self._post(
            "/api/sales/customers",
            {"code": "CUST-18", "name": "Al Noor Trading LLC", "terms": 30},
            "k-v2331-cust",
        )
        self.assertEqual(cust_resp.status_code, 201, cust_resp.content)
        cust_id = cust_resp.json()["id"]

        # Quote -> Send -> Accept -> Order -> Confirm -> Delivery -> Invoice
        q = self._post(
            "/api/sales/documents",
            {
                "kind": "quote",
                "date": self.today.isoformat(),
                "site_id": site.id,
                "customer_id": cust_id,
                "expires": (self.today + timezone.timedelta(days=10)).isoformat(),
                "lines": [{"item_id": item.id, "quantity": "1", "price": "100000.00"}],
            },
            "k-v2331-q",
        ).json()
        q = self._patch(f"/api/sales/documents/{q['id']}", {"revision": q["revision"], "action": "send"}).json()
        q = self._patch(f"/api/sales/documents/{q['id']}", {"revision": q["revision"], "action": "accept"}).json()

        order = self._post(
            "/api/sales/documents",
            {"kind": "order", "date": self.today.isoformat(), "source_id": q["id"]},
            "k-v2331-o",
        ).json()
        order = self._patch(f"/api/sales/documents/{order['id']}", {"revision": order["revision"], "action": "confirm"}).json()

        delivery = self._post(
            "/api/sales/documents",
            {
                "kind": "delivery",
                "date": self.today.isoformat(),
                "source_id": order["id"],
                "lines": [{"line_id": 1, "quantity": "1", "location_id": loc.id}],
            },
            "k-v2331-del",
        ).json()
        invoice = self._post(
            "/api/sales/documents",
            {
                "kind": "invoice",
                "date": self.today.isoformat(),
                "source_id": delivery["id"],
                "lines": [{"line_id": 1, "quantity": "1"}],
            },
            "k-v2331-inv",
        )
        self.assertEqual(invoice.status_code, 201, invoice.content)

        # Verify sales posted onto a kind='revenue' account (SALES-REV)
        del_posting = Posting.objects.get(sale__document_id=delivery["id"])
        rev_lines = del_posting.entry.lines.filter(account__kind="revenue")
        self.assertTrue(rev_lines.exists())
        self.assertEqual(rev_lines.first().amount, Decimal("-100000.00"))

        # Post operating expense of 60,000 AED
        exp_acc = Account.objects.filter(ledger=self.ledger, detail=True, kind="expense").order_by("code").first()
        cash_acc = Account.objects.filter(ledger=self.ledger, detail=True, kind="asset").order_by("code").first()
        exp_entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.period,
            date=self.today,
            description="Operating Expense 60k",
            kind="adjustment",
            created_by="v2331_auditor",
            posted_by="v2331_auditor",
            posted_at=f"{self.today.isoformat()}T10:00:00Z",
        )
        Line.objects.create(entry=exp_entry, account=exp_acc, amount=Decimal("60000.00"))
        Line.objects.create(entry=exp_entry, account=cash_acc, amount=Decimal("-60000.00"))

        rep = self.client.get(f"/api/accounting/periods/{self.period.id}/ifrs18-statement").json()
        self.assertEqual(rep["total_revenue_base"], "100000.00")
        self.assertEqual(rep["total_expense_base"], "60000.00")
        self.assertEqual(rep["operating_profit_base"], "40000.00")
        self.assertEqual(rep["net_profit_base"], "40000.00")

    def test_ifrs18_supports_legacy_income_kind_alongside_revenue(self):
        """Accounts using legacy kind='income' remain included alongside kind='revenue'."""
        inc_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="4990",
            defaults={"name": "Legacy Other Operating Income", "kind": "income", "detail": True},
        )
        cash_acc = Account.objects.filter(ledger=self.ledger, detail=True, kind="asset").order_by("code").first()
        entry = Entry.objects.create(
            ledger=self.ledger,
            period=self.period,
            date=date(2026, 12, 12),
            description="Legacy Income Entry",
            kind="adjustment",
            created_by="v2331_auditor",
            posted_by="v2331_auditor",
            posted_at="2026-12-12T10:00:00Z",
        )
        Line.objects.create(entry=entry, account=cash_acc, amount=Decimal("25000.00"))
        Line.objects.create(entry=entry, account=inc_acc, amount=Decimal("-25000.00"))

        rep = generate_ifrs18_income_statement(self.ledger, self.period)
        self.assertEqual(rep["total_revenue_base"], "25000.00")
        self.assertEqual(rep["net_profit_base"], "25000.00")

    # ------------------------------------------------------------------
    # 2. require_postable Guard Across IFRS 3, IAS 19, IAS 41 & Audit
    # ------------------------------------------------------------------

    def test_static_guard_all_engines_use_require_postable(self):
        for mod in (business_combinations, employee_benefits, agriculture, equity_associates):
            self.assertIn("require_postable", inspect.getsource(mod))

    def test_ifrs3_missing_account_blocks_post_and_recovers_on_retry(self):
        bc = create_business_combination(
            ledger_id=self.ledger.id,
            code="BC-GUARD-1",
            acquiree_name="Target Corp",
            acquisition_date=date(2026, 12, 5),
            consideration_transferred_base="200000.00",
            identifiable_net_assets_fv_base="150000.00",
            user=self.user,
        )
        entries_before = Entry.objects.count()

        asset_ids = list(Account.objects.filter(ledger=self.ledger, detail=True, kind="asset").values_list("id", flat=True))
        Account.objects.filter(id__in=asset_ids).update(detail=False)

        with self.assertRaises(Problem) as ctx:
            post_business_combination(bc.id, self.period, self.user)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.code, "finance_missing_required_account")

        bc.refresh_from_db()
        self.assertEqual(bc.status, BusinessCombination.STATUS_DRAFT)
        self.assertIsNone(bc.entry_id)
        self.assertEqual(Entry.objects.count(), entries_before)

        Account.objects.filter(id__in=asset_ids).update(detail=True)
        posted = post_business_combination(bc.id, self.period, self.user)
        self.assertEqual(posted.status, BusinessCombination.STATUS_POSTED)
        self.assertIsNotNone(posted.entry_id)
        self.assertEqual(Entry.objects.count(), entries_before + 1)

    def test_ias19_missing_account_blocks_post_and_zero_impact_requires_reason(self):
        plan = upsert_benefit_plan(
            ledger_id=self.ledger.id,
            code="PLAN-GUARD",
            name="Gratuity Plan",
            present_value_obligation_base="100000.00",
            current_service_cost_base="4000.00",
            user=self.user,
        )
        exp_ids = list(Account.objects.filter(ledger=self.ledger, detail=True, kind="expense").values_list("id", flat=True))
        Account.objects.filter(id__in=exp_ids).update(detail=False)

        with self.assertRaises(Problem) as ctx:
            execute_period_employee_benefits_run(self.ledger.id, self.period, self.user)
        self.assertEqual(ctx.exception.status, 409)
        self.assertFalse(EmployeeBenefitValuationRun.objects.filter(ledger=self.ledger, period=self.period).exists())

        Account.objects.filter(id__in=exp_ids).update(detail=True)

        plan.present_value_obligation_base = ZERO
        plan.current_service_cost_base = ZERO
        plan.save()

        with self.assertRaises(Problem) as zctx:
            execute_period_employee_benefits_run(self.ledger.id, self.period, self.user, reason="")
        self.assertEqual(zctx.exception.code, "finance_zero_impact_requires_reason")

        zero_run = execute_period_employee_benefits_run(
            self.ledger.id, self.period, self.user, reason="No active accrual movement in period"
        )
        self.assertEqual(zero_run.status, EmployeeBenefitValuationRun.STATUS_POSTED)
        self.assertIsNone(zero_run.entry_id)
        self.assertEqual(zero_run.audit_reason, "No active accrual movement in period")

    def test_ias41_missing_account_preserves_carrying_amount_and_detects_orphans(self):
        bio = upsert_biological_asset(
            ledger_id=self.ledger.id,
            code="BIO-GUARD",
            name="Orchard",
            acquisition_date=date(2026, 12, 1),
            carrying_amount_base="80000.00",
            fair_value_less_costs_to_sell_base="95000.00",
            user=self.user,
        )
        inc_ids = list(
            Account.objects.filter(ledger=self.ledger, detail=True, kind__in=("revenue", "income")).values_list("id", flat=True)
        )
        Account.objects.filter(id__in=inc_ids).update(detail=False)

        with self.assertRaises(Problem) as ctx:
            execute_period_biological_assets_run(self.ledger.id, self.period, self.user)
        self.assertEqual(ctx.exception.status, 409)

        bio.refresh_from_db()
        self.assertEqual(bio.carrying_amount_base, Decimal("80000.00"))
        self.assertFalse(BiologicalAssetValuationRun.objects.filter(ledger=self.ledger, period=self.period).exists())

        Account.objects.filter(id__in=inc_ids).update(detail=True)

        orphan = BusinessCombination.objects.create(
            ledger=self.ledger,
            code="BC-ORPHAN",
            acquiree_name="Legacy Unposted",
            acquisition_date=date(2026, 12, 2),
            consideration_transferred_base=Decimal("50000.00"),
            identifiable_net_assets_fv_base=Decimal("50000.00"),
            status=BusinessCombination.STATUS_POSTED,
            entry=None,
        )
        orphans = find_orphan_posted_records()
        self.assertTrue(any(o["code"] == "BC-ORPHAN" for o in orphans))
        out = StringIO()
        with self.assertRaises(CommandError):
            call_command("audit_orphan_entries", stdout=out)
        self.assertIn("BC-ORPHAN", out.getvalue())
        orphan.delete()

    # ------------------------------------------------------------------
    # 3. IAS 28 Equity Method (Split Entries, Equal 40k/40k, Losses, Accrual)
    # ------------------------------------------------------------------

    def test_ias28_splits_profit_100k_and_distribution_40k_into_separate_entries(self):
        inv_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="INV-ASSOC",
            defaults={"name": "Investment in Associates", "kind": "asset", "detail": True},
        )
        assoc = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-SPLIT",
            associate_name="Emirates Logistics Associate",
            ownership_pct="40.0000",
            acquisition_date=date(2026, 12, 1),
            initial_cost_base="200000.00",
            user=self.user,
        )
        run = execute_period_associates_run(
            self.ledger.id,
            self.period,
            self.user,
            profit_shares={"ASSOC-SPLIT": "100000.00"},
            dividends={"ASSOC-SPLIT": "40000.00"},
        )
        self.assertIsNotNone(run.entry_id)
        self.assertIsNotNone(run.distribution_entry_id)
        self.assertNotEqual(run.entry_id, run.distribution_entry_id)

        self.assertEqual(run.entry.lines.get(account=inv_acc).amount, Decimal("100000.00"))
        self.assertEqual(run.entry.lines.exclude(account=inv_acc).first().amount, Decimal("-100000.00"))

        self.assertEqual(run.distribution_entry.lines.get(account=inv_acc).amount, Decimal("-40000.00"))
        self.assertEqual(run.distribution_entry.lines.exclude(account=inv_acc).first().amount, Decimal("40000.00"))

        assoc.refresh_from_db()
        self.assertEqual(assoc.carrying_amount_base, Decimal("260000.00"))

    def test_ias28_equal_profit_40k_and_distribution_40k_still_posts_both_entries(self):
        """ChatGPT Edge Case: Net carrying change = 0, yet both economic events MUST post."""
        Account.objects.get_or_create(
            ledger=self.ledger,
            code="INV-ASSOC",
            defaults={"name": "Investment in Associates", "kind": "asset", "detail": True},
        )
        assoc = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-EQ",
            associate_name="Equal Flow JV",
            ownership_pct="50.0000",
            acquisition_date=date(2026, 12, 1),
            initial_cost_base="100000.00",
            user=self.user,
        )
        run = execute_period_associates_run(
            self.ledger.id,
            self.period,
            self.user,
            profit_shares={"ASSOC-EQ": "40000.00"},
            dividends={"ASSOC-EQ": "40000.00"},
        )
        self.assertIsNotNone(run.entry_id)
        self.assertIsNotNone(run.distribution_entry_id)
        assoc.refresh_from_db()
        self.assertEqual(assoc.carrying_amount_base, Decimal("100000.00"))

    def test_ias28_38_loss_floor_at_zero_and_recovery_absorption(self):
        """DeepSeek Edge Case: Losses stop at zero carrying, track unrecognized_losses_base, and absorb future profits."""
        Account.objects.get_or_create(
            ledger=self.ledger,
            code="INV-ASSOC",
            defaults={"name": "Investment in Associates", "kind": "asset", "detail": True},
        )
        assoc = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-LOSS",
            associate_name="Turnaround JV",
            ownership_pct="50.0000",
            acquisition_date=date(2026, 12, 1),
            initial_cost_base="30000.00",
            user=self.user,
        )
        r1 = execute_period_associates_run(
            self.ledger.id,
            self.period,
            self.user,
            profit_shares={"ASSOC-LOSS": "-50000.00"},
        )
        assoc.refresh_from_db()
        self.assertEqual(assoc.carrying_amount_base, ZERO)
        self.assertEqual(assoc.unrecognized_losses_base, Decimal("20000.00"))
        self.assertEqual(r1.entry.lines.filter(account__kind="expense").first().amount, Decimal("30000.00"))

        p2 = Period.objects.create(ledger=self.ledger, start=date(2027, 1, 1), end=date(2027, 1, 31))
        r2 = execute_period_associates_run(
            self.ledger.id,
            p2,
            self.user,
            profit_shares={"ASSOC-LOSS": "100000.00"},
        )
        assoc.refresh_from_db()
        self.assertEqual(assoc.unrecognized_losses_base, ZERO)
        self.assertEqual(assoc.carrying_amount_base, Decimal("80000.00"))
        self.assertEqual(r2.entry.lines.filter(account__kind__in=("revenue", "income")).first().amount, Decimal("-80000.00"))

    def test_ias28_declared_vs_received_dividend_no_double_reduction(self):
        """Declare dividend (Dr ASSOC-DIV-RECV / Cr INV-ASSOC), then receive cash (Dr Cash / Cr ASSOC-DIV-RECV)."""
        inv_acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="INV-ASSOC",
            defaults={"name": "Investment in Associates", "kind": "asset", "detail": True},
        )
        assoc = upsert_associate_investment(
            ledger_id=self.ledger.id,
            code="ASSOC-DIV",
            associate_name="Dividend JV",
            ownership_pct="25.0000",
            acquisition_date=date(2026, 12, 1),
            initial_cost_base="120000.00",
            user=self.user,
        )
        e_decl = declare_associate_distribution(assoc.id, self.period, "40000.00", self.user, self.today)
        recv_acc = Account.objects.get(ledger=self.ledger, code="ASSOC-DIV-RECV")
        self.assertEqual(e_decl.lines.get(account=recv_acc).amount, Decimal("40000.00"))
        self.assertEqual(e_decl.lines.get(account=inv_acc).amount, Decimal("-40000.00"))

        assoc.refresh_from_db()
        self.assertEqual(assoc.carrying_amount_base, Decimal("80000.00"))

        e_recv = receive_associate_distribution(assoc.id, self.period, "40000.00", self.user, date(2026, 12, 28))
        self.assertEqual(e_recv.lines.get(account=recv_acc).amount, Decimal("-40000.00"))

        assoc.refresh_from_db()
        self.assertEqual(assoc.carrying_amount_base, Decimal("80000.00"))
