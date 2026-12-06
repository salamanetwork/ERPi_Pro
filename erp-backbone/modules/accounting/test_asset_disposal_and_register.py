from datetime import date, datetime, timezone
import uuid
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.db import connections
from django.test import TransactionTestCase

from backbone.models import ModuleState
from purchasing.test_orders import PurchaseOrderFixture
from .models import Account, Entry, Ledger, Line, Period


class AssetDisposalAndRegisterTests(PurchaseOrderFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        for name in ("assets", "accounting"):
            ModuleState.objects.update_or_create(module_id=name, defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)

        res = self.post("/api/accounting/periods", {"start": "2026-11-01"})
        self.assertEqual(res.status_code, 201, res.content)
        self.nov_period = Period.objects.get(start=date(2026, 11, 1))
        self.ledger = Ledger.objects.first()
        for code, name, kind in [
            ("FIXED-ASSETS", "Property, Plant & Equipment", "asset"),
            ("ACCUM-DEPR", "Accumulated Depreciation", "asset"),
            ("DEPR-EXP", "Depreciation Expense", "expense"),
            ("BANK", "Operating Bank", "asset"),
        ]:
            Account.objects.get_or_create(
                ledger=self.ledger,
                code=code,
                defaults={"name": name, "kind": kind, "detail": True},
            )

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
            "purchase_cost": Decimal("12000.00"),
            "purchase_currency": self.ledger.currency,
            "exchange_rate": Decimal("1.00000000"),
            "base_purchase_cost": Decimal("12000.00"),
            "depreciation_method": "straight_line",
            "useful_life_months": 12,
            "salvage_value": Decimal("0.00"),
            "depreciation_start_date": date(2026, 11, 1),
        }
        defaults.update(kwargs)
        return Asset.objects.create(**defaults)

    def _post_acquisition_gl(self, amount: Decimal, day: date, memo: str = "Asset acquisition"):
        fixed_acc = Account.objects.get(ledger=self.ledger, code="FIXED-ASSETS")
        bank_acc = Account.objects.get(ledger=self.ledger, code="BANK")
        entry = Entry.objects.create(
            ledger=self.ledger,
            currency=self.ledger.currency,
            date=day,
            description=memo,
            kind="manual",
            created_by="test",
            posted_by="test",
            posted_at=datetime(day.year, day.month, day.day, 12, 0, tzinfo=timezone.utc),
        )
        Line.objects.create(entry=entry, account=fixed_acc, amount=amount, transaction_amount=amount)
        Line.objects.create(entry=entry, account=bank_acc, amount=-amount, transaction_amount=-amount)
        return entry

    def test_sale_at_gain_scrap_at_loss_and_guardrails(self):
        # Asset 1: cost 12,000, 12 months -> 1,000/mo in Nov 2026 -> NBV = 11,000 -> sold for 11,800 (gain = 800)
        a1 = self._create_asset("AST-DISP-1", "CNC Router", self.east)
        # Asset 2: cost 6,000, 12 months -> 500/mo in Nov 2026 -> NBV = 5,500 -> scrapped for 0 (loss = 5,500)
        a2 = self._create_asset(
            "AST-DISP-2",
            "Packaging Unit",
            self.west,
            purchase_cost=Decimal("6000.00"),
            base_purchase_cost=Decimal("6000.00"),
        )

        # Attempting disposal in Dec 2026 before Nov 2026 depreciation is posted must be blocked
        dec_res = self.post("/api/accounting/periods", {"start": "2026-12-01"})
        self.assertEqual(dec_res.status_code, 201, dec_res.content)
        blocked = self.post(
            f"/api/assets/{a1.id}/dispose",
            {
                "disposal_date": "2026-12-10",
                "disposal_type": "sale",
                "proceeds_amount": "11800.00",
                "proceeds_account": "BANK",
                "revision": a1.revision,
            },
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(blocked.status_code, 409, blocked.content)
        self.assertEqual(blocked.json()["error"], "finance_asset_unposted_depreciation_before_disposal")

        # Post Nov 2026 depreciation
        run_res = self.post(
            f"/api/accounting/periods/{self.nov_period.id}/depreciation-run",
            {"expense_account": "DEPR-EXP", "accumulated_account": "ACCUM-DEPR"},
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(run_res.status_code, 201, run_res.content)

        # Dispose Asset 1 by sale at gain (800.00)
        a1.refresh_from_db()
        disp1 = self.post(
            f"/api/assets/{a1.id}/dispose",
            {
                "disposal_date": "2026-12-10",
                "disposal_type": "sale",
                "proceeds_amount": "11800.00",
                "proceeds_account": "BANK",
                "notes": "Sold to external buyer",
                "revision": a1.revision,
            },
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(disp1.status_code, 201, disp1.content)
        body1 = disp1.json()
        self.assertEqual(body1["disposal_gain_loss"], "800.00")
        self.assertEqual(body1["net_book_value"], "11000.00")

        entry1 = Entry.objects.get(id=body1["disposal_entry_id"])
        self.assertEqual(entry1.kind, "asset_disposal")
        lines1 = {line.account.code: line.amount for line in entry1.lines.select_related("account")}
        self.assertEqual(lines1["BANK"], Decimal("11800.00"))
        self.assertEqual(lines1["ACCUM-DEPR"], Decimal("1000.00"))
        self.assertEqual(lines1["FIXED-ASSETS"], Decimal("-12000.00"))
        self.assertEqual(lines1["ASSET-DISPOSAL-GAIN"], Decimal("-800.00"))

        # Verify AssetProfile retired state & guardrails against double disposal / financial edit
        AssetProfile = apps.get_model("assets", "AssetProfile")
        self.assertEqual(AssetProfile.objects.get(asset=a1).state, "retired")

        dup = self.post(
            f"/api/assets/{a1.id}/dispose",
            {
                "disposal_date": "2026-12-12",
                "disposal_type": "scrap",
                "revision": body1["revision"],
            },
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(dup.status_code, 409)
        self.assertEqual(dup.json()["error"], "asset_already_disposed")

        edit_disposed = self.patch(
            f"/api/assets/{a1.id}",
            {"name": a1.name, "revision": body1["revision"], "financial": {"salvage_value": "100.00"}},
        )
        self.assertEqual(edit_disposed.status_code, 409)
        self.assertEqual(edit_disposed.json()["error"], "asset_already_disposed")

        # Dispose Asset 2 by scrap (loss = 5,500.00)
        a2.refresh_from_db()
        disp2 = self.post(
            f"/api/assets/{a2.id}/dispose",
            {
                "disposal_date": "2026-12-15",
                "disposal_type": "scrap",
                "notes": "Damaged beyond repair",
                "revision": a2.revision,
            },
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(disp2.status_code, 201, disp2.content)
        body2 = disp2.json()
        self.assertEqual(body2["disposal_gain_loss"], "-5500.00")
        entry2 = Entry.objects.get(id=body2["disposal_entry_id"])
        lines2 = {line.account.code: line.amount for line in entry2.lines.select_related("account")}
        self.assertEqual(lines2["ACCUM-DEPR"], Decimal("500.00"))
        self.assertEqual(lines2["ASSET-DISPOSAL-LOSS"], Decimal("5500.00"))
        self.assertEqual(lines2["FIXED-ASSETS"], Decimal("-6000.00"))

        # Disposed assets must be excluded from Dec 2026 depreciation preview
        dec_period = Period.objects.get(start=date(2026, 12, 1))
        prev_dec = self.client.get(f"/api/accounting/periods/{dec_period.id}/depreciation-preview").json()
        self.assertEqual(prev_dec["assets_count"], 0)

    def test_fixed_asset_register_roll_forward_gl_reconciliation_and_csv(self):
        # Opening asset acquired before Nov 1, 2026: 12,000.00
        self._post_acquisition_gl(Decimal("12000.00"), date(2026, 10, 15))
        a_open = self._create_asset("AST-REG-1", "Server Rack", self.east, purchased_on=date(2026, 10, 15))

        # Addition during Nov 2026: 6,000.00
        self._post_acquisition_gl(Decimal("6000.00"), date(2026, 11, 2))
        a_add = self._create_asset(
            "AST-REG-2",
            "Backup Generator",
            self.west,
            purchased_on=date(2026, 11, 2),
            purchase_cost=Decimal("6000.00"),
            base_purchase_cost=Decimal("6000.00"),
            depreciation_start_date=date(2026, 11, 1),
        )

        # Post Nov 2026 depreciation: a_open = 1,000.00, a_add = 500.00 -> total 1,500.00
        run_nov = self.post(
            f"/api/accounting/periods/{self.nov_period.id}/depreciation-run",
            {"expense_account": "DEPR-EXP", "accumulated_account": "ACCUM-DEPR"},
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(run_nov.status_code, 201, run_nov.content)

        # Open Dec 2026 period and dispose a_add on Dec 20, 2026 for 5,200.00 (loss = 300.00)
        self.assertEqual(self.post("/api/accounting/periods", {"start": "2026-12-01"}).status_code, 201)
        a_add.refresh_from_db()
        disp = self.post(
            f"/api/assets/{a_add.id}/dispose",
            {
                "disposal_date": "2026-12-20",
                "disposal_type": "sale",
                "proceeds_amount": "5200.00",
                "proceeds_account": "BANK",
                "revision": a_add.revision,
            },
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(disp.status_code, 201, disp.content)

        # Post Dec 2026 depreciation for remaining active asset a_open (1,000.00)
        dec_period = Period.objects.get(start=date(2026, 12, 1))
        run_dec = self.post(
            f"/api/accounting/periods/{dec_period.id}/depreciation-run",
            {"expense_account": "DEPR-EXP", "accumulated_account": "ACCUM-DEPR"},
            HTTP_IDEMPOTENCY_KEY=str(uuid.uuid4()),
        )
        self.assertEqual(run_dec.status_code, 201, run_dec.content)

        # Query Fixed-Asset Register & Roll-Forward from 2026-11-01 to 2026-12-31 grouped by site
        rep_res = self.client.get("/api/accounting/reports/asset-register?date_from=2026-11-01&date_to=2026-12-31&group_by=site")
        self.assertEqual(rep_res.status_code, 200, rep_res.content)
        rep = rep_res.json()

        summary = rep["summary"]
        self.assertEqual(summary["opening_cost"], "12000.00")
        self.assertEqual(summary["additions"], "6000.00")
        self.assertEqual(summary["disposals_cost"], "6000.00")
        self.assertEqual(summary["closing_cost"], "12000.00")
        self.assertEqual(summary["opening_accumulated_depreciation"], "0.00")
        self.assertEqual(summary["period_depreciation"], "2500.00")
        self.assertEqual(summary["disposals_accumulated_depreciation"], "500.00")
        self.assertEqual(summary["closing_accumulated_depreciation"], "2000.00")
        self.assertEqual(summary["closing_net_book_value"], "10000.00")
        self.assertEqual(summary["period_disposal_gain_loss"], "-300.00")

        # Verify GL reconciliation
        recon = rep["reconciliation"]
        self.assertTrue(recon["is_reconciled"], recon)
        self.assertEqual(recon["gl_cost_balance"], "12000.00")
        self.assertEqual(recon["gl_accumulated_balance"], "2000.00")
        self.assertEqual(len(rep["groups"]), 2)

        # Verify CSV export
        csv_res = self.client.get("/api/accounting/reports/asset-register?date_from=2026-11-01&date_to=2026-12-31&format=csv")
        self.assertEqual(csv_res.status_code, 200)
        self.assertTrue(csv_res["Content-Type"].startswith("text/csv"))
        csv_body = csv_res.content.decode("utf-8-sig")
        self.assertIn("AST-REG-1", csv_body)
        self.assertIn("AST-REG-2", csv_body)
        self.assertIn("Closing NBV", csv_body)
