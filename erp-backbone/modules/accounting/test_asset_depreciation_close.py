from datetime import date
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.db import connections
from django.test import TransactionTestCase

from backbone.models import ModuleState
from purchasing.test_orders import PurchaseOrderFixture
from .models import Account, DepreciationRun, Entry, Ledger, Line, Period


class AssetDepreciationCloseTests(PurchaseOrderFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        for name in ("assets", "accounting"):
            ModuleState.objects.update_or_create(module_id=name, defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)

        res = self.post("/api/accounting/periods", {"start": "2026-11-01"})
        self.assertEqual(res.status_code, 201, res.content)
        self.period = Period.objects.get(start=date(2026, 11, 1))
        self.ledger = Ledger.objects.first()

        preview = self.post("/api/accounting/cutover", {"cutoff": "2026-11-01"}).json()
        act = self.post("/api/accounting/cutover", {"cutoff": preview["cutoff"], "token": preview["token"]})
        self.assertEqual(act.status_code, 201, act.content)

    def _create_asset(self, tag, name, site, **kwargs):
        Asset = apps.get_model("assets", "Asset")
        defaults = {
            "name": name,
            "tag": tag,
            "site": site,
            "purchased_on": date(2026, 10, 15),
            "purchase_cost": Decimal("1250.00"),
            "purchase_currency": self.ledger.currency,
            "exchange_rate": Decimal("1.00000000"),
            "base_purchase_cost": Decimal("1250.00"),
            "depreciation_method": "straight_line",
            "useful_life_months": 12,
            "salvage_value": Decimal("50.00"),
            "depreciation_start_date": date(2026, 11, 1),
        }
        defaults.update(kwargs)
        return Asset.objects.create(**defaults)

    def test_end_to_end_monthly_depreciation_and_period_close_gate(self):
        # Asset 1: (1250 - 50) / 12 = 100.00 / month
        a1 = self._create_asset("AST-001", "CNC Lathe", self.east)
        # Asset 2: final month cap test -> base 1000, salvage 100, accum 860 -> remaining 40.00 (< 75.00 monthly)
        a2 = self._create_asset(
            "AST-002",
            "Laser Cutter",
            self.west,
            purchase_cost=Decimal("1000.00"),
            base_purchase_cost=Decimal("1000.00"),
            salvage_value=Decimal("100.00"),
            useful_life_months=12,
            accumulated_depreciation=Decimal("860.00"),
        )
        # Asset 3: non-depreciable (method = none), must be excluded
        self._create_asset("AST-003", "Land Plot", self.east, depreciation_method="none", useful_life_months=None)
        # Asset 4: starts in December 2026, must be excluded from November 2026 run
        self._create_asset("AST-004", "Future Server", self.east, depreciation_start_date=date(2026, 12, 1))

        # 1. Period close readiness should report unposted_period_depreciation warning
        readiness_before = self.client.get(f"/api/accounting/periods/{self.period.id}/readiness")
        self.assertEqual(readiness_before.status_code, 200, readiness_before.content)
        r_data = readiness_before.json()
        depr_check = next(c for c in r_data["checks"] if c["key"] == "unposted_period_depreciation")
        self.assertEqual(depr_check["status"], "WARN")
        self.assertEqual(depr_check["count"], 2)
        self.assertEqual(depr_check["total_amount"], "140.00")

        # 2. Preview endpoint verifies exact amounts and final-month NBV capping
        preview_res = self.client.get(f"/api/accounting/periods/{self.period.id}/depreciation-preview")
        self.assertEqual(preview_res.status_code, 200, preview_res.content)
        p_data = preview_res.json()
        self.assertFalse(p_data["already_posted"])
        self.assertEqual(p_data["assets_count"], 2)
        self.assertEqual(p_data["total_amount"], "140.00")
        by_tag = {row["asset_tag"]: row for row in p_data["items"]}
        self.assertEqual(by_tag["AST-001"]["depreciation_amount"], "100.00")
        self.assertEqual(by_tag["AST-001"]["net_book_value_after"], "1150.00")
        self.assertEqual(by_tag["AST-002"]["depreciation_amount"], "40.00")
        self.assertEqual(by_tag["AST-002"]["accumulated_after"], "900.00")
        self.assertEqual(by_tag["AST-002"]["net_book_value_after"], "100.00")

        # 3. Execute monthly depreciation run
        run_res = self.post(f"/api/accounting/periods/{self.period.id}/depreciation-run", {}, HTTP_IDEMPOTENCY_KEY="depr-nov-2026-run-001")
        self.assertEqual(run_res.status_code, 201, run_res.content)
        run_data = run_res.json()
        self.assertEqual(run_data["assets_count"], 2)
        self.assertEqual(run_data["total_amount"], "140.00")
        self.assertEqual(DepreciationRun.objects.count(), 1)

        # Verify balanced journal entry grouped by site
        entry = Entry.objects.get(pk=run_data["entry_id"])
        self.assertEqual(entry.kind, "depreciation")
        lines = list(Line.objects.filter(entry=entry))
        self.assertEqual(len(lines), 4)
        self.assertEqual(sum((ln.amount for ln in lines), Decimal("0.00")), Decimal("0.00"))
        self.assertTrue(Account.objects.filter(ledger=self.ledger, code="DEPR-EXP").exists())
        self.assertTrue(Account.objects.filter(ledger=self.ledger, code="ACCUM-DEPR").exists())

        # Verify asset accumulated balances updated
        a1.refresh_from_db()
        a2.refresh_from_db()
        self.assertEqual(a1.accumulated_depreciation, Decimal("100.00"))
        self.assertEqual(a1.last_depreciated_on, date(2026, 11, 30))
        self.assertEqual(a2.accumulated_depreciation, Decimal("900.00"))
        self.assertEqual(a2.last_depreciated_on, date(2026, 11, 30))

        # 4. Duplicate run for same period is rejected with 409
        dup_res = self.post(f"/api/accounting/periods/{self.period.id}/depreciation-run", {}, HTTP_IDEMPOTENCY_KEY="depr-nov-2026-run-002")
        self.assertEqual(dup_res.status_code, 409)
        self.assertEqual(dup_res.json().get("error"), "finance_depreciation_already_posted")

        # 5. Readiness check now passes cleanly
        readiness_after = self.client.get(f"/api/accounting/periods/{self.period.id}/readiness").json()
        depr_check_after = next(c for c in readiness_after["checks"] if c["key"] == "unposted_period_depreciation")
        self.assertEqual(depr_check_after["status"], "PASS")
        self.assertEqual(depr_check_after["count"], 0)
