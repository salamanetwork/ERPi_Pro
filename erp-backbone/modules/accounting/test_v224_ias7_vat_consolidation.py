from datetime import date
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.db import connections
from django.test import TransactionTestCase
from django.utils import timezone

from accounting.models import Account, Entry, Ledger, Line, Period
from backbone.models import ModuleState
from purchasing.test_orders import PurchaseOrderFixture


class V224CashFlowVatConsolidationTests(PurchaseOrderFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        ModuleState.objects.update_or_create(module_id="accounting", defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)

        self.site_hq = self.east
        self.site_branch = self.west
        self.ledger = Ledger.objects.first()
        self.ledger.currency = "AED"
        self.ledger.save(update_fields=["currency"])

        for start_str in ("2026-01-01", "2026-02-01"):
            r = self.post("/api/accounting/periods", {"start": start_str})
            self.assertEqual(r.status_code, 201, r.content)

        preview = self.post("/api/accounting/cutover", {"cutoff": "2026-01-01"}).json()
        act = self.post("/api/accounting/cutover", {"cutoff": preview["cutoff"], "token": preview["token"]})
        self.assertEqual(act.status_code, 201, act.content)

        self.period_jan = Period.objects.get(ledger=self.ledger, start=date(2026, 1, 1))
        self.period_feb = Period.objects.get(ledger=self.ledger, start=date(2026, 2, 1))

        self.acc_bank = Account.objects.get_or_create(ledger=self.ledger, code="BANK-MAIN", defaults={"name": "Main Bank", "kind": "asset", "detail": True})[0]
        self.acc_ar = Account.objects.get_or_create(ledger=self.ledger, code="AR-TRADE", defaults={"name": "Trade Receivables", "kind": "asset", "detail": True})[0]
        self.acc_equip = Account.objects.get_or_create(ledger=self.ledger, code="FIXED-ASSETS", defaults={"name": "Equipment", "kind": "asset", "detail": True})[0]
        self.acc_accum_depr = Account.objects.get_or_create(ledger=self.ledger, code="ACCUM-DEPR", defaults={"name": "Accumulated Depreciation", "kind": "asset", "detail": True})[0]
        self.acc_vat_out = Account.objects.get_or_create(ledger=self.ledger, code="VAT-OUT", defaults={"name": "Output VAT Payable", "kind": "liability", "detail": True})[0]
        self.acc_vat_in = Account.objects.get_or_create(ledger=self.ledger, code="VAT-IN", defaults={"name": "Recoverable Input VAT", "kind": "asset", "detail": True})[0]
        self.acc_capital = Account.objects.get_or_create(ledger=self.ledger, code="CAPITAL", defaults={"name": "Share Capital", "kind": "equity", "detail": True})[0]
        self.acc_rev = Account.objects.get_or_create(ledger=self.ledger, code="REV-SALES", defaults={"name": "Service Revenue", "kind": "revenue", "detail": True})[0]
        self.acc_depr_exp = Account.objects.get_or_create(ledger=self.ledger, code="DEPR-EXP", defaults={"name": "Depreciation Expense", "kind": "expense", "detail": True})[0]
        self.acc_ic_due_from = Account.objects.get_or_create(ledger=self.ledger, code="IC-DUE-FROM", defaults={"name": "Due From Branch", "kind": "asset", "detail": True})[0]
        self.acc_ic_due_to = Account.objects.get_or_create(ledger=self.ledger, code="IC-DUE-TO", defaults={"name": "Due To HQ", "kind": "liability", "detail": True})[0]
        self.acc_ic_rev = Account.objects.get_or_create(ledger=self.ledger, code="IC-REV", defaults={"name": "Intercompany Revenue", "kind": "revenue", "detail": True})[0]
        self.acc_ic_exp = Account.objects.get_or_create(ledger=self.ledger, code="IC-EXP", defaults={"name": "Intercompany Expense", "kind": "expense", "detail": True})[0]

    def _post_entry(self, dt: date, period: Period, desc: str, lines_spec: list, kind: str = "manual"):
        entry = Entry.objects.create(
            ledger=self.ledger,
            period=period,
            date=dt,
            description=desc,
            kind=kind,
            created_by="fin_v224",
            posted_by="fin_v224",
            posted_at=timezone.now(),
        )
        for acc, amt, site in lines_spec:
            Line.objects.create(entry=entry, account=acc, amount=amt, site=site)
        return entry

    def test_cash_flow_ias7_indirect_reconciles_cash(self):
        self._post_entry(date(2026, 1, 2), self.period_jan, "Capital", [
            (self.acc_bank, Decimal("100000.00"), self.site_hq),
            (self.acc_capital, Decimal("-100000.00"), self.site_hq),
        ])
        self._post_entry(date(2026, 1, 5), self.period_jan, "Equipment", [
            (self.acc_equip, Decimal("30000.00"), self.site_hq),
            (self.acc_bank, Decimal("-30000.00"), self.site_hq),
        ])
        self._post_entry(date(2026, 1, 15), self.period_jan, "Invoice 1", [
            (self.acc_ar, Decimal("21000.00"), self.site_hq),
            (self.acc_rev, Decimal("-20000.00"), self.site_hq),
            (self.acc_vat_out, Decimal("-1000.00"), self.site_hq),
        ])
        self._post_entry(date(2026, 1, 31), self.period_jan, "Depreciation", [
            (self.acc_depr_exp, Decimal("2500.00"), self.site_hq),
            (self.acc_accum_depr, Decimal("-2500.00"), self.site_hq),
        ], kind="depreciation")

        res = self.client.get("/api/accounting/reports/cash-flow?start=2026-01-01&end=2026-01-31")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        summ = body["current"]["summary"]
        self.assertTrue(summ["is_reconciled"])
        self.assertEqual(summ["reconciliation_variance"], "0.00")
        self.assertEqual(summ["closing_cash"], "70000.00")
        self.assertEqual(summ["financing_cash_flow"], "100000.00")
        self.assertEqual(summ["investing_cash_flow"], "-30000.00")
        self.assertEqual(summ["operating_cash_flow"], "0.00")

        csv_res = self.client.get("/api/accounting/reports/cash-flow?start=2026-01-01&end=2026-01-31&format=csv")
        self.assertEqual(csv_res.status_code, 200)
        self.assertIn("OPERATING_TOTAL", csv_res.content.decode("utf-8-sig"))

    def test_vat_return_filing_and_close_readiness_gate(self):
        self._post_entry(date(2026, 1, 10), self.period_jan, "Taxable Sale", [
            (self.acc_bank, Decimal("31500.00"), self.site_hq),
            (self.acc_rev, Decimal("-30000.00"), self.site_hq),
            (self.acc_vat_out, Decimal("-1500.00"), self.site_hq),
        ])
        self._post_entry(date(2026, 1, 12), self.period_jan, "Taxable Purchase", [
            (self.acc_ic_exp, Decimal("8000.00"), self.site_hq),
            (self.acc_vat_in, Decimal("400.00"), self.site_hq),
            (self.acc_bank, Decimal("-8400.00"), self.site_hq),
        ])

        rep = self.client.get("/api/accounting/reports/vat-return?start=2026-01-01&end=2026-01-31")
        self.assertEqual(rep.status_code, 200, rep.content)
        data = rep.json()
        self.assertEqual(data["summary"]["output_vat"], "1500.00")
        self.assertEqual(data["summary"]["input_vat"], "400.00")
        self.assertEqual(data["summary"]["net_vat_payable"], "1100.00")

        readiness_before = self.client.get(f"/api/accounting/periods/{self.period_jan.id}/readiness").json()
        vat_check = next(c for c in readiness_before["checks"] if c["key"] == "unfiled_period_vat_return")
        self.assertEqual(vat_check["status"], "WARN")

        create_res = self.post("/api/accounting/vat-filings", {
            "date_from": "2026-01-01",
            "date_to": "2026-01-31",
            "period_id": self.period_jan.id,
            "mark_filed": True,
        })
        self.assertEqual(create_res.status_code, 201, create_res.content)

        dup_res = self.post("/api/accounting/vat-filings", {
            "date_from": "2026-01-01",
            "date_to": "2026-01-31",
            "mark_filed": True,
        })
        self.assertEqual(dup_res.status_code, 409)

        readiness_after = self.client.get(f"/api/accounting/periods/{self.period_jan.id}/readiness").json()
        vat_check_after = next(c for c in readiness_after["checks"] if c["key"] == "unfiled_period_vat_return")
        self.assertEqual(vat_check_after["status"], "PASS")

    def test_ifrs10_consolidation_and_intercompany_eliminations(self):
        self._post_entry(date(2026, 1, 20), self.period_jan, "HQ External Sale", [
            (self.acc_bank, Decimal("50000.00"), self.site_hq),
            (self.acc_rev, Decimal("-50000.00"), self.site_hq),
        ])
        self._post_entry(date(2026, 1, 21), self.period_jan, "HQ Intercompany Charge", [
            (self.acc_ic_due_from, Decimal("12000.00"), self.site_hq),
            (self.acc_ic_rev, Decimal("-12000.00"), self.site_hq),
        ])
        self._post_entry(date(2026, 1, 21), self.period_jan, "Branch Intercompany Cost", [
            (self.acc_ic_exp, Decimal("12000.00"), self.site_branch),
            (self.acc_ic_due_to, Decimal("-12000.00"), self.site_branch),
        ])

        r1 = self.post("/api/accounting/intercompany-rules", {
            "code": "IC-BS-01",
            "name": "Intercompany Current Accounts",
            "elimination_kind": "balance_sheet",
            "source_account_id": self.acc_ic_due_from.id,
            "reciprocal_account_id": self.acc_ic_due_to.id,
        })
        self.assertEqual(r1.status_code, 201, r1.content)

        r2 = self.post("/api/accounting/intercompany-rules", {
            "code": "IC-IS-01",
            "name": "Intercompany Management Fees",
            "elimination_kind": "income_statement",
            "source_account_id": self.acc_ic_rev.id,
            "reciprocal_account_id": self.acc_ic_exp.id,
        })
        self.assertEqual(r2.status_code, 201, r2.content)

        is_res = self.client.get("/api/accounting/reports/consolidated-statements?statement=income_statement&start=2026-01-01&end=2026-01-31")
        self.assertEqual(is_res.status_code, 200, is_res.content)
        is_data = is_res.json()
        self.assertTrue(is_data["is_intercompany_reconciled"])
        self.assertEqual(is_data["totals"]["revenue"]["combined"], "62000.00")
        self.assertEqual(is_data["totals"]["revenue"]["eliminations"], "-12000.00")
        self.assertEqual(is_data["totals"]["revenue"]["consolidated"], "50000.00")
        self.assertEqual(is_data["totals"]["net_income"]["consolidated"], "50000.00")

        bs_res = self.client.get("/api/accounting/reports/consolidated-statements?statement=balance_sheet&end=2026-01-31")
        self.assertEqual(bs_res.status_code, 200, bs_res.content)
        bs_data = bs_res.json()
        self.assertTrue(bs_data["is_intercompany_reconciled"])
        ic_asset_row = next(r for r in bs_data["sections"]["asset"] if r["code"] == "IC-DUE-FROM")
        self.assertEqual(ic_asset_row["combined"], "12000.00")
        self.assertEqual(ic_asset_row["consolidated"], "0.00")
