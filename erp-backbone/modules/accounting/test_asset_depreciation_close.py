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

    def test_v2211_supplementary_run_and_period_completeness_delta(self):
        # Initial asset posted in November 2026
        self._create_asset("AST-SUP-1", "Primary Compressor", self.east)
        r1 = self.post(f"/api/accounting/periods/{self.period.id}/depreciation-run", {}, HTTP_IDEMPOTENCY_KEY="sup-run-1")
        self.assertEqual(r1.status_code, 201, r1.content)
        self.assertEqual(r1.json()["run_sequence"], 1)

        # Readiness passes initially
        rd1 = self.client.get(f"/api/accounting/periods/{self.period.id}/readiness").json()
        chk1 = next(c for c in rd1["checks"] if c["key"] == "unposted_period_depreciation")
        self.assertEqual(chk1["status"], "PASS")

        # Late asset added with start date inside November 2026 AFTER first run
        late_asset = self._create_asset(
            "AST-SUP-2",
            "Late Delivery Generator",
            self.west,
            purchase_cost=Decimal("600.00"),
            base_purchase_cost=Decimal("600.00"),
            salvage_value=Decimal("0.00"),
            useful_life_months=6,
            depreciation_start_date=date(2026, 11, 15),
        )

        # Readiness must immediately flip back to WARN for the 1 unposted asset (100.00)
        rd2 = self.client.get(f"/api/accounting/periods/{self.period.id}/readiness").json()
        chk2 = next(c for c in rd2["checks"] if c["key"] == "unposted_period_depreciation")
        self.assertEqual(chk2["status"], "WARN")
        self.assertEqual(chk2["count"], 1)
        self.assertEqual(chk2["total_amount"], "100.00")

        # Preview flags requires_supplementary_run=True and lists only the delta asset
        prev = self.client.get(f"/api/accounting/periods/{self.period.id}/depreciation-preview").json()
        self.assertTrue(prev["requires_supplementary_run"])
        self.assertEqual(prev["assets_count"], 1)
        self.assertEqual(prev["items"][0]["asset_tag"], "AST-SUP-2")

        # Post supplementary run (run_sequence=2)
        r2 = self.post(f"/api/accounting/periods/{self.period.id}/depreciation-run", {}, HTTP_IDEMPOTENCY_KEY="sup-run-2")
        self.assertEqual(r2.status_code, 201, r2.content)
        r2_data = r2.json()
        self.assertEqual(r2_data["run_sequence"], 2)
        self.assertTrue(r2_data["is_supplementary"])
        self.assertEqual(r2_data["total_amount"], "100.00")
        self.assertEqual(DepreciationRun.objects.filter(period=self.period).count(), 2)

        late_asset.refresh_from_db()
        self.assertEqual(late_asset.accumulated_depreciation, Decimal("100.00"))

        # Readiness returns to PASS after supplementary run
        rd3 = self.client.get(f"/api/accounting/periods/{self.period.id}/readiness").json()
        chk3 = next(c for c in rd3["checks"] if c["key"] == "unposted_period_depreciation")
        self.assertEqual(chk3["status"], "PASS")
        self.assertEqual(chk3["count"], 0)

    def test_v2211_account_kind_validation_rejects_wrong_class(self):
        self._create_asset("AST-KIND-1", "Test Press", self.east)
        Account.objects.create(
            ledger=self.ledger,
            code="REV-WRONG",
            name="Sales Revenue",
            kind="income",
            detail=True,
            control=False,
            active=True,
        )
        Account.objects.create(
            ledger=self.ledger,
            code="LIAB-WRONG",
            name="Trade Payables",
            kind="liability",
            detail=True,
            control=False,
            active=True,
        )

        # Wrong expense account kind (income instead of expense)
        bad_exp = self.post(
            f"/api/accounting/periods/{self.period.id}/depreciation-run",
            {"expense_account_code": "REV-WRONG", "accumulated_account_code": "ACCUM-DEPR"},
            HTTP_IDEMPOTENCY_KEY="bad-exp-kind-1",
        )
        self.assertEqual(bad_exp.status_code, 409)
        self.assertEqual(bad_exp.json().get("error"), "finance_depreciation_account_kind_mismatch")
        self.assertEqual(DepreciationRun.objects.count(), 0)

        # Wrong accumulated account kind (liability instead of asset)
        bad_acc = self.post(
            f"/api/accounting/periods/{self.period.id}/depreciation-run",
            {"expense_account_code": "DEPR-EXP", "accumulated_account_code": "LIAB-WRONG"},
            HTTP_IDEMPOTENCY_KEY="bad-acc-kind-1",
        )
        self.assertEqual(bad_acc.status_code, 409)
        self.assertEqual(bad_acc.json().get("error"), "finance_depreciation_account_kind_mismatch")
        self.assertEqual(DepreciationRun.objects.count(), 0)

    def test_v2211_last_month_rounding_absorption_and_available_for_use_date(self):
        # Create Dec 2026 and Jan 2027 periods
        self.post("/api/accounting/periods", {"start": "2026-12-01"})
        self.post("/api/accounting/periods", {"start": "2027-01-01"})
        p_dec = Period.objects.get(start=date(2026, 12, 1))
        p_jan = Period.objects.get(start=date(2027, 1, 1))

        # Purchased Oct 15, 2026, but available_for_use_date is Nov 1, 2026; 100.00 over 3 months -> 33.33, 33.33, 33.34
        asset = self._create_asset(
            "AST-RND-1",
            "Precision Gauge",
            self.east,
            purchased_on=date(2026, 10, 15),
            available_for_use_date=date(2026, 11, 1),
            depreciation_start_date=None,
            purchase_cost=Decimal("100.00"),
            base_purchase_cost=Decimal("100.00"),
            salvage_value=Decimal("0.00"),
            useful_life_months=3,
        )
        # Asset available for use in Jan 2027 must NOT be depreciated in Nov or Dec 2026
        future_use = self._create_asset(
            "AST-IAS16-1",
            "Cleanroom Line",
            self.east,
            purchased_on=date(2026, 10, 1),
            available_for_use_date=date(2027, 1, 10),
            depreciation_start_date=None,
            purchase_cost=Decimal("1200.00"),
            base_purchase_cost=Decimal("1200.00"),
            salvage_value=Decimal("0.00"),
            useful_life_months=12,
        )

        # Month 1 (Nov 2026): 33.33
        r1 = self.post(f"/api/accounting/periods/{self.period.id}/depreciation-run", {}, HTTP_IDEMPOTENCY_KEY="rnd-m1").json()
        self.assertEqual(r1["total_amount"], "33.33")
        # Month 2 (Dec 2026): 33.33
        r2 = self.post(f"/api/accounting/periods/{p_dec.id}/depreciation-run", {}, HTTP_IDEMPOTENCY_KEY="rnd-m2").json()
        self.assertEqual(r2["total_amount"], "33.33")
        # Month 3 (Jan 2027): AST-RND-1 absorbs 33.34 final cent + AST-IAS16-1 starts at 100.00 = 133.34
        r3 = self.post(f"/api/accounting/periods/{p_jan.id}/depreciation-run", {}, HTTP_IDEMPOTENCY_KEY="rnd-m3").json()
        self.assertEqual(r3["total_amount"], "133.34")

        asset.refresh_from_db()
        future_use.refresh_from_db()
        self.assertEqual(asset.accumulated_depreciation, Decimal("100.00"))
        self.assertEqual(future_use.accumulated_depreciation, Decimal("100.00"))

    def test_v2211_prospective_estimate_change_preserves_history(self):
        self.post("/api/accounting/periods", {"start": "2026-12-01"})
        p_dec = Period.objects.get(start=date(2026, 12, 1))

        # 1200 cost, 0 salvage, 12 months -> 100.00 in Nov 2026
        asset = self._create_asset(
            "AST-EST-1",
            "Packaging Robot",
            self.east,
            purchase_cost=Decimal("1200.00"),
            base_purchase_cost=Decimal("1200.00"),
            salvage_value=Decimal("0.00"),
            useful_life_months=12,
        )
        r_nov = self.post(f"/api/accounting/periods/{self.period.id}/depreciation-run", {}, HTTP_IDEMPOTENCY_KEY="est-nov").json()
        self.assertEqual(r_nov["total_amount"], "100.00")
        nov_entry_id = r_nov["entry_id"]

        # Patch asset via API: extend useful life to 23 months (remaining 22 months) and set salvage to 100.00
        # Remaining depreciable = (1200 - 100 accum) - 100 salvage = 1000.00 over 20 remaining months = 50.00/mo
        detail_res = self.client.get(f"/api/assets/{asset.id}").json()
        fin_payload = dict(detail_res["financial"])
        fin_payload["useful_life_months"] = 21
        fin_payload["salvage_value"] = "100.00"
        fin_payload["estimate_effective_date"] = "2026-12-01"
        patch_res = self.client.patch(
            f"/api/assets/{asset.id}",
            data={
                "name": asset.name,
                "revision": detail_res["revision"],
                "financial": fin_payload,
            },
            content_type="application/json",
        )
        self.assertEqual(patch_res.status_code, 200, patch_res.content)

        # December 2026 depreciation must prospectively charge 50.00 while November JE stays untouched at 100.00
        r_dec_res = self.post(f"/api/accounting/periods/{p_dec.id}/depreciation-run", {}, HTTP_IDEMPOTENCY_KEY="est-dec")
        self.assertEqual(r_dec_res.status_code, 201, r_dec_res.content)
        r_dec = r_dec_res.json()
        self.assertEqual(r_dec["total_amount"], "50.00")
        self.assertEqual(DepreciationRun.objects.get(entry_id=nov_entry_id).total_amount, Decimal("100.00"))
        asset.refresh_from_db()
        self.assertEqual(asset.accumulated_depreciation, Decimal("150.00"))
