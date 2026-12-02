from datetime import date, timedelta
from importlib import import_module
from django.apps import apps
from decimal import Decimal
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor

from django.db import connections, transaction
from django.test import Client, TransactionTestCase
from django.utils import timezone

from backbone.models import AuditEvent, ModuleState
from inventory.models import Item, Location, Unit, Warehouse, Movement
from purchasing.test_orders import PurchaseOrderFixture
from .models import Account, Accrual, Entry, Posting
from .services import ledger_lock, observe


class AccountingTests(PurchaseOrderFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        for module in ("inventory", "accounting"):
            ModuleState.objects.create(module_id=module, enabled=True)
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)
            import_module("accounting.migrations.0015_multi_currency_ap").seed_ap_fx(apps, editor)
        self.unit, _ = Unit.objects.get_or_create(code="PC", defaults={"name": "Piece"})
        self.item = Item.objects.create(code="SEAL", name="Seal", base_unit=self.unit)
        self.location = Location.objects.create(code="A1", name="Shelf", warehouse=Warehouse.objects.create(
            site=self.east, code="WH", name="Main"))
        self.cut = date(2026, 11, 1)
        self.period = self.post("/api/accounting/periods", {"start": self.cut.isoformat()}).json()["id"]
        self.next_period = self.post("/api/accounting/periods", {"start": "2026-12-01"}).json()["id"]
        self.accounts = dict(Account.objects.values_list("code", "id"))

    def movement(self, kind, value, day=None, original=None, historical=None):
        with transaction.atomic():
            ledger = ledger_lock()
            row = Movement.objects.create(site=self.east, item=self.item, location=self.location,
                actor="admin", actor_id=self.admin.pk, occurred_at=timezone.now(), business_date=day or self.cut,
                quantity=1 if kind in ("opening", "receipt") else -1, value=Decimal(value), kind=kind,
                original=original, facts={"currency": "AED", "original_receipt_value": historical})
            observe(ledger, row)
            return row

    def approve(self):
        path = "/api/accounting/cutover"
        preview = self.post(path, {"cutoff": self.cut.isoformat()}).json()
        response = self.post(path, {"cutoff": self.cut.isoformat(), "token": preview["token"]})
        self.assertEqual(response.status_code, 201, response.content)
        return preview

    def journal_amounts(self, movement):
        row = Posting.objects.get(movement=movement)
        return dict(row.entry.lines.values_list("account__code", "amount"))

    def test_cutover_grni_return_variance_correction_and_trial(self):
        old = self.cut - timedelta(days=1)
        self.movement("opening", "50", old)
        first = self.movement("receipt", "100", old)
        preview = self.approve()
        self.assertEqual(preview["inventory"][0]["value"], "150.00")
        self.assertEqual(preview["grni"][0]["movement_id"], first.pk)
        self.assertEqual(Posting.objects.get(movement=first).state, "opening")
        new = self.movement("receipt", "200")
        returned = self.movement("return", "-110", original=first, historical="100.00")
        credit = self.movement("return", "-90", original=new, historical="100.00")
        corrected = self.movement("correction", "-50", original=new, historical="50.00")
        self.assertEqual(self.journal_amounts(returned), {"1200": -110, "2100": 100, "5100": 10})
        self.assertEqual(self.journal_amounts(credit), {"1200": -90, "2100": 100, "5100": -10})
        self.assertEqual(self.journal_amounts(corrected), {"1200": -50, "2100": 50})
        self.assertEqual(Accrual.objects.get(receipt_movement=new).remaining, Decimal("50"))
        rows = self.client.get("/api/accounting/reports/trial?start=2026-11-01&end=2026-11-30").json()["items"]
        self.assertEqual(sum(Decimal(row["closing"]) for row in rows), 0)
        self.assertEqual(next(row["closing"] for row in rows if row["code"] == "1200"), "100.00")
        self.assertEqual(next(row["closing"] for row in rows if row["code"] == "2100"), "-50.00")
        self.assertEqual(self.client.get("/api/accounting/reports/grni").json()["items"][0]["value"], "50.00")

    def test_manual_reason_audit_controls_permissions_and_reversal(self):
        self.approve()
        path = "/api/accounting/journals"
        payload = {"date": "2026-11-01", "description": "  ",
                   "lines": [{"account_id": self.accounts["1100"], "debit": "15.00", "credit": "0"},
                             {"account_id": self.accounts["4100"], "debit": "0", "credit": "15.00"}]}
        self.assertEqual(self.post(path, payload, HTTP_IDEMPOTENCY_KEY="manual").json()["error"], "invalid_description")
        payload["description"] = "Approved test journal " + "x" * 180
        created = self.post(path, payload, HTTP_IDEMPOTENCY_KEY="manual")
        self.assertEqual(created.status_code, 201, created.content)
        row = created.json()
        self.assertTrue(AuditEvent.objects.filter(action="accounting.journal.create", target__endswith=payload["description"]).exists())
        self.assertEqual(self.post(path, payload, HTTP_IDEMPOTENCY_KEY="manual").json(), row)
        self.assertEqual(self.post(f"{path}/{row['id']}/post", {"revision": 1}, self.buyer).status_code, 403)
        posted = self.post(f"{path}/{row['id']}/post", {"revision": 1})
        self.assertEqual(posted.status_code, 200, posted.content)
        self.assertEqual(self.patch(f"{path}/{row['id']}", {**payload, "revision": 2}).status_code, 404)
        reversal = self.post(f"{path}/{row['id']}/reverse", {"date": "2026-11-02", "description": "Reverse fixture"},
                             HTTP_IDEMPOTENCY_KEY="reverse").json()
        self.assertEqual(reversal["lines"][0]["credit"], "15.00")
        self.assertEqual(self.post(f"{path}/{reversal['id']}/post", {"revision": 1}).status_code, 200)
        payload["lines"][0]["account_id"] = self.accounts["1200"]
        self.assertEqual(self.post(path, payload, HTTP_IDEMPOTENCY_KEY="control").status_code, 404)

    def test_pending_period_and_concurrent_retry(self):
        self.approve()
        self.assertEqual(self.post(f"/api/accounting/periods/{self.period}/close", {}).status_code, 200)
        move = self.movement("receipt", "10")
        row = Posting.objects.get(movement=move)
        self.assertEqual(row.error, "finance_period_closed")
        self.assertEqual(self.post(f"/api/accounting/periods/{self.next_period}/close", {}).json()["error"], "finance_pending_postings")
        url = f"/api/accounting/postings/{row.pk}/retry"
        self.assertEqual(self.post(url, {"date": "2026-12-01"}).json()["error"], "invalid_reason")
        barrier = Barrier(2)

        def retry(_):
            try:
                client = Client()
                client.cookies = self.client.cookies.copy()
                barrier.wait(timeout=8)
                return self.post(url, {"date": "2026-12-01", "reason": "Late stock"}, client).json()["entry_id"]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(retry, (1, 2))
        self.assertEqual(first, second)
        self.assertEqual(Entry.objects.filter(kind="receipt").count(), 1)
        self.assertEqual(Entry.objects.get(pk=first).source_date, self.cut)

    def test_rule_versions_and_stale_cutover(self):
        path = "/api/accounting/cutover"
        preview = self.post(path, {"cutoff": self.cut.isoformat()}).json()
        self.movement("opening", "10", self.cut - timedelta(days=1))
        self.assertEqual(self.post(path, {"cutoff": self.cut.isoformat(), "token": preview["token"]}).json()["error"],
                         "finance_preview_changed")
        self.approve()
        move = self.movement("receipt", "10")
        old_rule = Posting.objects.get(movement=move).entry.rule_id
        self.assertEqual(self.post("/api/accounting/rules", {
            "kind": "receipt", "starts": "2026-12-01", "inventory_id": self.accounts["1200"],
            "offset_id": self.accounts["2100"]}).status_code, 201)
        later = self.movement("receipt", "11", date(2026, 12, 1))
        self.assertNotEqual(Posting.objects.get(movement=later).entry.rule_id, old_rule)
        self.assertEqual(Posting.objects.get(movement=move).entry.rule_id, old_rule)

    def test_open_financial_month_validates_first_day_and_reuses_period(self):
        path = "/api/accounting/periods"
        for value in ("2028-02", "02/2028", "2028-02-30", "2028-02-02"):
            result = self.post(path, {"start": value})
            self.assertEqual(result.status_code, 400)
            self.assertEqual(result.json()["error"], "invalid_period_start")
        created = self.post(path, {"start": "2028-02-01"})
        self.assertEqual(created.status_code, 201)
        repeated = self.post(path, {"start": "2028-02-01"})
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json(), created.json())
        periods = self.client.get("/api/accounting/setup").json()["periods"]
        self.assertEqual(next(p["end"] for p in periods if p["id"] == created.json()["id"]), "2028-02-29")

    def test_audit_period_overlap_and_report_site_filter(self):
        from accounting.models import Period, Ledger
        from backbone.models import Site
        ledger = Ledger.objects.get(pk=1)
        Period.objects.create(ledger=ledger, start=date(2029, 3, 1), end=date(2029, 3, 15))
        res = self.post("/api/accounting/periods", {"start": "2029-03-01"})
        self.assertEqual(res.status_code, 200)
        # Overlapping custom period
        Period.objects.create(ledger=ledger, start=date(2029, 4, 10), end=date(2029, 5, 10))
        res_overlap = self.post("/api/accounting/periods", {"start": "2029-05-01"})
        self.assertEqual(res_overlap.status_code, 409)
        self.assertEqual(res_overlap.json()["error"], "finance_period_overlap")

        # Trial balance site filter
        self.approve()
        other_site = Site.objects.create(name="Secondary Branch")
        trial = self.client.get(f"/api/accounting/reports/trial?start={self.cut.isoformat()}&end={self.cut.isoformat()}&site_id={other_site.id}")
        self.assertEqual(trial.status_code, 200)
        self.assertEqual(trial.json()["items"], [])

    def test_unbalanced_journal_entry_rejected(self):
        from decimal import Decimal
        from django.contrib.auth import get_user_model
        from accounting.models import Account, Entry, Ledger, Period
        from accounting.services import write_lines
        from backbone.http import Problem

        User = get_user_model()
        actor = getattr(self, "user", None) or User.objects.filter(is_active=True).first()
        self.assertIsNotNone(actor)

        ledger = Ledger.objects.get(pk=1)
        period = Period.objects.filter(ledger=ledger).order_by("-start").first()
        accts = list(Account.objects.filter(ledger=ledger, active=True, detail=True)[:2])
        self.assertEqual(len(accts), 2)

        entry = Entry.objects.create(
            ledger=ledger,
            period=period,
            date=period.start if period else self.cut,
            description="Unbalanced check",
            kind="manual",
            created_by=actor,
            posted_by=actor,
        )
        with self.assertRaises(Problem) as ctx:
            write_lines(entry, [
                (accts[0], Decimal("100.00"), None, None),
                (accts[1], Decimal("-60.00"), None, None),
            ])
        self.assertEqual(ctx.exception.code, "finance_unbalanced")

    def test_non_detail_or_inactive_account_rejected(self):
        from decimal import Decimal
        from django.contrib.auth import get_user_model
        from accounting.models import Account, Entry, Ledger, Period
        from accounting.services import write_lines
        from backbone.http import Problem

        User = get_user_model()
        actor = getattr(self, "user", None) or User.objects.filter(is_active=True).first()
        self.assertIsNotNone(actor)

        ledger = Ledger.objects.get(pk=1)
        period = Period.objects.filter(ledger=ledger).order_by("-start").first()
        detail_acc = Account.objects.filter(ledger=ledger, active=True, detail=True).first()
        header_acc = Account.objects.filter(ledger=ledger, detail=False).first()
        self.assertIsNotNone(detail_acc)
        self.assertIsNotNone(header_acc)

        entry = Entry.objects.create(
            ledger=ledger,
            period=period,
            date=period.start if period else self.cut,
            description="Header account check",
            kind="manual",
            created_by=actor,
            posted_by=actor,
        )
        with self.assertRaises(Problem) as ctx:
            write_lines(entry, [
                (header_acc, Decimal("100.00"), None, None),
                (detail_acc, Decimal("-100.00"), None, None),
            ])
        self.assertEqual(ctx.exception.code, "finance_account_unavailable")

    def test_backfill_all_existing_entries_aed(self):
        from accounting.models import Currency, Line
        self.approve()
        self.movement("receipt", "125.50")
        codes = set(Currency.objects.values_list("code", flat=True))
        self.assertTrue({"AED", "USD", "EUR", "SAR", "GBP", "EGP"}.issubset(codes))
        for line in Line.objects.all():
            self.assertEqual(line.entry.currency, "AED")
            self.assertEqual(line.entry.exchange_rate, Decimal("1.00000000"))
            self.assertEqual(line.transaction_amount, line.amount)

    def test_currency_and_exchange_rate_api_and_resolution(self):
        from accounting.models import ExchangeRate, Ledger
        from accounting.services import resolve_rate
        from backbone.http import Problem

        ledger = Ledger.objects.get(pk=1)
        self.assertEqual(resolve_rate(ledger, "AED", date(2026, 11, 15)), Decimal("1.00000000"))

        with self.assertRaises(Problem) as missing_ctx:
            resolve_rate(ledger, "USD", date(2026, 11, 15))
        self.assertEqual(missing_ctx.exception.code, "finance_exchange_rate_missing")

        res_spot = self.post("/api/accounting/exchange-rates", {
            "from_currency": "USD", "to_currency": "AED",
            "effective_date": "2026-11-01", "rate_type": "spot", "rate": "3.67250000",
        })
        self.assertEqual(res_spot.status_code, 201, res_spot.content)

        res_closing = self.post("/api/accounting/exchange-rates", {
            "from_currency": "USD", "to_currency": "AED",
            "effective_date": "2026-11-30", "rate_type": "closing", "rate": "3.68000000",
        })
        self.assertEqual(res_closing.status_code, 201, res_closing.content)

        self.assertEqual(resolve_rate(ledger, "USD", date(2026, 11, 30), ExchangeRate.RateType.SPOT), Decimal("3.67250000"))
        self.assertEqual(resolve_rate(ledger, "USD", date(2026, 11, 30), ExchangeRate.RateType.CLOSING), Decimal("3.68000000"))

        deact = self.post("/api/accounting/currencies", {
            "code": "EGP", "name": "Egyptian Pound", "symbol": "EGP", "decimal_places": 2, "active": False,
        })
        self.assertEqual(deact.status_code, 200)
        with self.assertRaises(Problem) as inactive_ctx:
            resolve_rate(ledger, "EGP", date(2026, 11, 15))
        self.assertEqual(inactive_ctx.exception.code, "finance_currency_inactive")

    def test_dual_currency_journal_entry_balance(self):
        from accounting.models import Account, Ledger, Line, Period
        from accounting.services import convert_to_base, posted_entry, resolve_rate
        from backbone.http import Problem

        ledger = Ledger.objects.get(pk=1)
        period = Period.objects.get(pk=self.period)
        self.post("/api/accounting/exchange-rates", {
            "from_currency": "USD", "effective_date": "2026-11-01", "rate_type": "spot", "rate": "3.6725",
        })
        rate = resolve_rate(ledger, "USD", date(2026, 11, 10))
        tx_amt = Decimal("100.00")
        base_amt = convert_to_base(tx_amt, rate)
        self.assertEqual(base_amt, Decimal("367.25"))

        acc_debit = Account.objects.get(pk=self.accounts["1100"])
        acc_credit = Account.objects.get(pk=self.accounts["4100"])
        entry = posted_entry(
            ledger, period, date(2026, 11, 10), "admin", "USD Dual Currency Entry", "manual",
            [(acc_debit, base_amt, None, None, tx_amt), (acc_credit, -base_amt, None, None, -tx_amt)],
            currency="USD", exchange_rate=rate,
        )
        lines = list(Line.objects.filter(entry=entry).order_by("pk"))
        self.assertEqual(lines[0].amount, Decimal("367.25"))
        self.assertEqual(lines[0].transaction_amount, Decimal("100.0000"))
        self.assertEqual(lines[1].amount, Decimal("-367.25"))
        self.assertEqual(lines[1].transaction_amount, Decimal("-100.0000"))

        with self.assertRaises(Problem) as unbal_ctx:
            posted_entry(
                ledger, period, date(2026, 11, 10), "admin", "Unbalanced Tx", "manual",
                [(acc_debit, base_amt, None, None, Decimal("100.00")), (acc_credit, -base_amt, None, None, Decimal("-90.00"))],
                currency="USD", exchange_rate=rate,
            )
        self.assertEqual(unbal_ctx.exception.code, "finance_unbalanced")


    def test_new_ledger_auto_seeds_fx_accounts(self):
        from accounting.models import Ledger
        new_ledger = Ledger.objects.create(pk=99, currency="USD")
        self.assertTrue(
            Account.objects.filter(ledger=new_ledger, code="FX-GAIN", kind="revenue", detail=True, active=True).exists()
        )
        self.assertTrue(
            Account.objects.filter(ledger=new_ledger, code="FX-LOSS", kind="expense", detail=True, active=True).exists()
        )

    def test_fx_exposure_report_summarizes_open_positions_and_realized_fx(self):
        from datetime import date
        from decimal import Decimal
        from accounting.models import Account, Currency, ExchangeRate, Ledger, Period, Posting
        from accounting.services import posted_entry
        from backbone.models import Site
        from sales.models import Customer, Document as SalesDocument, PostingEvent

        ledger = Ledger.objects.get(pk=1)
        site = Site.objects.first() or Site.objects.create(name="FX Exposure Site")
        as_of = date(2031, 6, 15)
        period, _ = Period.objects.get_or_create(
            ledger=ledger,
            start=date(2031, 6, 1),
            end=date(2031, 6, 30),
        )
        Currency.objects.update_or_create(code="USD", defaults={"name": "US Dollar", "active": True})
        ExchangeRate.objects.update_or_create(
            ledger=ledger,
            from_currency="USD",
            to_currency=ledger.currency,
            effective_date=as_of,
            rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.700000")},
        )

        # Post a realized FX gain entry to FX-GAIN
        gain_acct = Account.objects.get(ledger=ledger, code="FX-GAIN")
        bank_acct = Account.objects.filter(ledger=ledger, kind="asset", detail=True).first()
        posted_entry(
            ledger,
            period,
            as_of,
            "tester",
            "Test realized FX gain",
            "manual",
            [(bank_acct, Decimal("15.00"), site.pk, None), (gain_acct, Decimal("-15.00"), site.pk, None)],
        )

        # Create & post an open USD Sales Invoice at 3.67 (revalued at 3.70 -> +3.00 unrealized gain on 100 USD)
        customer = Customer.objects.create(name="USD Client")
        inv = SalesDocument.objects.create(
            site=site,
            kind="invoice",
            customer=customer,
            currency="USD",
            exchange_rate=Decimal("3.670000"),
            date=as_of,
            amount=Decimal("100.00"),
            status="issued",
            actor="tester",
            lines=[{"description": "Consulting", "quantity": "1", "unit_price": "100.00", "tax_rate": "0"}],
        )
        ar_acct, _ = Account.objects.get_or_create(
            ledger=ledger, code="AR-CONTROL",
            defaults={"name": "Accounts Receivable Control", "kind": "asset", "detail": True, "control": True, "active": True},
        )
        rev_acct = Account.objects.filter(ledger=ledger, kind="revenue", detail=True).exclude(code="FX-GAIN").first()
        inv_entry = posted_entry(
            ledger,
            period,
            as_of,
            "tester",
            "Post USD Sales Invoice",
            "sales_invoice",
            [(ar_acct, Decimal("367.00"), site.pk, None), (rev_acct, Decimal("-367.00"), site.pk, None)],
            currency="USD",
            exchange_rate=Decimal("3.670000"),
        )
        pe = PostingEvent.objects.create(document=inv)
        Posting.objects.create(ledger=ledger, sale=pe, entry=inv_entry, state="posted")

        res = self.client.get(f"/api/accounting/reports/fx_exposure?as_of={as_of.isoformat()}&start={as_of.isoformat()}")
        self.assertEqual(res.status_code, 200, res.content)
        payload = res.json()
        self.assertEqual(payload["base_currency"], ledger.currency)
        usd_row = next(r for r in payload["by_currency"] if r["currency"] == "USD")
        self.assertEqual(usd_row["ar_open_tx"], "100.00")
        self.assertEqual(usd_row["ar_carrying_base"], "367.00")
        self.assertEqual(usd_row["ar_revalued_base"], "370.00")
        self.assertEqual(usd_row["unrealized_fx_gain_loss"], "3.00")
        self.assertEqual(payload["fx_summary"]["realized_gain"], "15.00")
        self.assertEqual(payload["fx_summary"]["net_realized_fx"], "15.00")


    def test_period_end_unrealized_fx_revaluation_run_and_auto_reversal(self):
        from datetime import date
        from decimal import Decimal
        from accounting.models import (
            Account,
            Currency,
            ExchangeRate,
            FxRevaluationLine,
            FxRevaluationRun,
            Ledger,
            Period,
            Posting,
        )
        from accounting.services import posted_entry
        from backbone.models import Site
        from bank_reconciliation.models import BankProfile
        from sales.models import Customer, Document as SalesDocument, PostingEvent

        ledger = Ledger.objects.get(pk=1)
        site = Site.objects.first() or Site.objects.create(name="Reval Site")
        Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar", "active": True})

        p_nov, _ = Period.objects.get_or_create(
            ledger=ledger, start=date(2032, 11, 1), end=date(2032, 11, 30)
        )
        p_dec, _ = Period.objects.get_or_create(
            ledger=ledger, start=date(2032, 12, 1), end=date(2032, 12, 31)
        )
        as_of = date(2032, 11, 30)

        ExchangeRate.objects.update_or_create(
            ledger=ledger,
            from_currency="USD",
            to_currency=ledger.currency,
            effective_date=as_of,
            rate_type=ExchangeRate.RateType.CLOSING,
            defaults={"rate": Decimal("3.70000000"), "source": "manual"},
        )

        # 1. Open AR Invoice: 100 USD @ 3.67 (carrying 367.00 -> revalued 370.00, gain +3.00)
        cust = Customer.objects.create(name="Reval Customer", active=True)
        ar_inv = SalesDocument.objects.create(
            kind="invoice",
            site=site,
            customer=cust,
            date=date(2032, 11, 10),
            status="posted",
            currency="USD",
            exchange_rate=Decimal("3.67000000"),
            amount=Decimal("100.00"),
            actor="tester",
        )
        ar_acct, _ = Account.objects.get_or_create(
            ledger=ledger, code="AR-CONTROL",
            defaults={"name": "Accounts Receivable Control", "kind": "asset", "detail": True, "control": True, "active": True},
        )
        rev_acct = Account.objects.filter(ledger=ledger, kind="revenue", detail=True).exclude(code__startswith="FX-").first()
        inv_entry = posted_entry(
            ledger, p_nov, date(2032, 11, 10), "tester", "USD AR Invoice", "sales_invoice",
            [(ar_acct, Decimal("367.00"), site.pk, None), (rev_acct, Decimal("-367.00"), site.pk, None)],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        pe = PostingEvent.objects.create(document=ar_inv)
        Posting.objects.create(ledger=ledger, sale=pe, entry=inv_entry, state="posted")

        # 2. Foreign Bank Account: 200 USD @ 3.65 (carrying 730.00 -> revalued 740.00, gain +10.00)
        bank_acct, _ = Account.objects.get_or_create(
            ledger=ledger, code="BANK-USD-32",
            defaults={"name": "USD Bank 32", "kind": "asset", "detail": True, "active": True},
        )
        charges_acct, _ = Account.objects.get_or_create(
            ledger=ledger, code="BANK-CHG-32",
            defaults={"name": "Bank Charges 32", "kind": "expense", "detail": True, "active": True},
        )
        interest_acct, _ = Account.objects.get_or_create(
            ledger=ledger, code="BANK-INT-32",
            defaults={"name": "Bank Interest 32", "kind": "revenue", "detail": True, "active": True},
        )
        BankProfile.objects.create(
            site=site, account=bank_acct, charges=charges_acct, interest=interest_acct,
            name="Emirates USD", last_four="8832", currency="USD",
        )
        posted_entry(
            ledger, p_nov, date(2032, 11, 12), "tester", "USD Bank Deposit", "manual",
            [
                (bank_acct, Decimal("730.00"), site.pk, None, Decimal("200.0000")),
                (rev_acct, Decimal("-730.00"), site.pk, None, Decimal("-200.0000")),
            ],
            currency="USD", exchange_rate=Decimal("3.65000000"),
        )

        # Dry run preview first
        dry = self.client.post(
            "/api/accounting/revalue-fx",
            data={"as_of_date": as_of.isoformat(), "dry_run": True},
            content_type="application/json",
        )
        self.assertEqual(dry.status_code, 200, dry.content)
        dry_data = dry.json()
        self.assertIsNone(dry_data["run_id"])
        self.assertEqual(dry_data["net_unrealized_delta"], "13.00")

        # Actual posting with auto-reversal into Dec 2032
        post_res = self.client.post(
            "/api/accounting/revalue-fx",
            data={"as_of_date": as_of.isoformat(), "dry_run": False, "auto_reverse_next_period": True},
            content_type="application/json",
        )
        self.assertEqual(post_res.status_code, 200, post_res.content)
        payload = post_res.json()
        self.assertIsNotNone(payload["run_id"])
        self.assertEqual(payload["net_unrealized_delta"], "13.00")
        self.assertIsNotNone(payload["entry_id"])
        self.assertIsNotNone(payload["reversal_entry_id"])

        run = FxRevaluationRun.objects.get(pk=payload["run_id"])
        self.assertEqual(run.status, FxRevaluationRun.Status.POSTED)
        self.assertEqual(run.reversal_entry.date, date(2032, 12, 1))
        self.assertEqual(FxRevaluationLine.objects.filter(run=run).count(), 2)

        # Duplicate run in same period must be blocked (409)
        dup_res = self.client.post(
            "/api/accounting/revalue-fx",
            data={"as_of_date": as_of.isoformat(), "dry_run": False},
            content_type="application/json",
        )
        self.assertEqual(dup_res.status_code, 409)

    def test_period_end_fx_revaluation_payroll_and_expenses(self):
        from datetime import date
        from decimal import Decimal
        from accounting.models import Account, ExchangeRate, FxRevaluationLine, FxRevaluationRun, Ledger, Period
        from accounting.services import posted_entry
        from expenses.models import ExpenseClaim, ExpenseLine, Settlement as ExpenseSettlement
        from django.contrib.auth import get_user_model
        from backbone.models import Site
        from hr.models import Employee, Payment as PayrollPayment, PayrollRun, Payslip

        site = Site.objects.first()
        user = get_user_model().objects.first()
        ledger = Ledger.objects.get(pk=1)
        period = Period.objects.filter(ledger=ledger, closed_at__isnull=True).order_by("start").first()
        as_of = period.end

        # Ensure required control/detail accounts exist
        pay_net, _ = Account.objects.get_or_create(
            ledger=ledger, code="PAY-NET",
            defaults={"name": "Payroll Net Payable", "kind": "liability", "detail": True, "control": True, "active": True},
        )
        emp_pay, _ = Account.objects.get_or_create(
            ledger=ledger, code="EMP-PAY",
            defaults={"name": "Employee Expense Payable", "kind": "liability", "detail": True, "active": True},
        )
        emp_exp, _ = Account.objects.get_or_create(
            ledger=ledger, code="EMP-EXP",
            defaults={"name": "Employee Expenses", "kind": "expense", "detail": True, "active": True},
        )
        bank_acc, _ = Account.objects.get_or_create(
            ledger=ledger, code="1100",
            defaults={"name": "Operating Bank", "kind": "asset", "detail": True, "active": True},
        )

        # Closing rates as of period end
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency=ledger.currency,
            effective_date=as_of, rate_type=ExchangeRate.RateType.CLOSING,
            defaults={"rate": Decimal("3.70000000")},
        )
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="EUR", to_currency=ledger.currency,
            effective_date=as_of, rate_type=ExchangeRate.RateType.CLOSING,
            defaults={"rate": Decimal("4.00000000")},
        )

        emp = Employee.objects.create(
            number="EMP-FX-01",
            name="FX Test Employee",
            site=site,
            department="Engineering",
            title="Engineer",
            joined=period.start,
            user=user,
        )
        center = ledger.reference_set.filter(kind="center").first()
        if center is None:
            from accounting.models import Reference
            center = Reference.objects.create(ledger=ledger, kind="center", code="CC-FX", name="FX Center")

        # 1. Posted PayrollRun with 1,000 USD net @ 3.65 = 3,650 AED; 50% paid (1,825 AED) => 500 USD / 1,825 AED open
        pr_entry = posted_entry(
            ledger, period, period.start, user.username, "Payroll FX test", "hr_payroll",
            [(emp_exp, Decimal("3650.00"), site.pk, center), (pay_net, Decimal("-3650.00"), site.pk, None)],
        )
        prun = PayrollRun.objects.create(
            site=site,
            month=period.start.replace(day=1),
            state="posted",
            prepared_by=user,
            approved_by=user,
            fx_rates={"USD": "3.65000000"},
            entry=pr_entry,
        )
        Payslip.objects.create(
            run=prun,
            employee=emp,
            month=prun.month,
            center=center,
            gross=Decimal("3650.00"),
            deduction=Decimal("0.00"),
            net=Decimal("3650.00"),
            snapshot={"currency": "USD", "tx_net": "1000.00", "exchange_rate": "3.65000000"},
        )
        pay_entry = posted_entry(
            ledger, period, period.start, user.username, "Payroll partial pay", "hr_pay",
            [(pay_net, Decimal("1825.00"), site.pk, None), (bank_acc, Decimal("-1825.00"), site.pk, None)],
        )
        PayrollPayment.objects.create(run=prun, entry=pay_entry, amount=Decimal("1825.00"), reference="PAY-FX-PART1")

        # 2. Posted ExpenseClaim with 1,000 EUR @ 4.10 = 4,100 AED; 400 EUR reimbursed => 600 EUR / 2,460 AED open
        ec_entry = posted_entry(
            ledger, period, period.start, user.username, "Expense FX test", "employee_expense",
            [(emp_exp, Decimal("4100.00"), site.pk, center), (emp_pay, Decimal("-4100.00"), site.pk, None)],
        )
        claim = ExpenseClaim.objects.create(
            employee=emp,
            site=site,
            cost_center=center,
            creator=user,
            currency="EUR",
            method="out_of_pocket",
            status="partially_reimbursed",
            exchange_rate=Decimal("4.10000000"),
            gross=Decimal("1000.00"),
            base_gross=Decimal("4100.00"),
            amount_paid=Decimal("400.00"),
            entry=ec_entry,
        )
        ExpenseLine.objects.create(
            claim=claim, category="travel", date=period.start,
            description="Flight", net=Decimal("1000.00"), tax=Decimal("0.00"),
        )
        settle_entry = posted_entry(
            ledger, period, period.start, user.username, "Expense partial settle", "expense_payment",
            [(emp_pay, Decimal("1640.00"), site.pk, None), (bank_acc, Decimal("-1640.00"), site.pk, None)],
        )
        ExpenseSettlement.objects.create(
            claim=claim, date=period.start, reference="EC-FX-S1",
            exchange_rate=Decimal("4.10000000"), amount=Decimal("400.00"),
            base_amount=Decimal("1640.00"), entry=settle_entry, actor=user,
        )

        # Execute revaluation:
        # - Payroll: 500 USD * 3.70 = 1,850 vs 1,825 carrying => +25.00 liability increase => 25.00 unrealized loss
        # - Expense: 600 EUR * 4.00 = 2,400 vs 2,460 carrying => -60.00 liability decrease => 60.00 unrealized gain
        # - Net delta = +35.00 unrealized gain
        resp = self.client.post(
            "/api/accounting/revalue-fx",
            data={"as_of_date": as_of.isoformat(), "dry_run": False, "auto_reverse_next_period": True},
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        payload = resp.json()
        self.assertEqual(payload["total_unrealized_loss"], "25.00")
        self.assertEqual(payload["total_unrealized_gain"], "60.00")
        self.assertEqual(payload["net_unrealized_delta"], "35.00")

        run_obj = FxRevaluationRun.objects.get(pk=payload["run_id"])
        self.assertEqual(
            run_obj.lines.filter(source_kind=FxRevaluationLine.SourceKind.PAYROLL_LIABILITY).count(), 1
        )
        self.assertEqual(
            run_obj.lines.filter(source_kind=FxRevaluationLine.SourceKind.EXPENSE_CLAIM).count(), 1
        )


    def test_fx_revaluation_runs_history_endpoint(self):
        from datetime import date
        from decimal import Decimal
        from django.db import models
        from accounting.models import Account, Currency, FxRevaluationLine, FxRevaluationRun, Ledger, Period

        ledger = Ledger.objects.get(pk=1)
        Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2})
        p, _ = Period.objects.get_or_create(ledger=ledger, start=date(2026, 12, 1), defaults={"end": date(2026, 12, 31)})
        run_kwargs = {"ledger": ledger, "period": p, "as_of_date": date(2026, 12, 31)}
        if any(f.name == "status" for f in FxRevaluationRun._meta.fields):
            run_kwargs["status"] = FxRevaluationRun.Status.POSTED
        run = FxRevaluationRun.objects.create(**run_kwargs)

        line_kwargs = {"run": run}
        presets = {
            "account": Account.objects.filter(ledger=ledger).first(),
            "source_type": "supplier_invoice",
            "source_id": 1,
            "document_number": "INV-FX-001",
            "currency": "USD",
            "foreign_amount": Decimal("100.00"),
            "historical_rate": Decimal("3.67000000"),
            "closing_rate": Decimal("3.70000000"),
            "historical_base_amount": Decimal("367.00"),
            "revalued_base_amount": Decimal("370.00"),
            "unrealized_gain_loss": Decimal("3.00"),
        }
        for f in FxRevaluationLine._meta.fields:
            if f.primary_key or f.name in line_kwargs:
                continue
            if f.name in presets:
                line_kwargs[f.name] = presets[f.name]
            elif not f.null and not f.has_default():
                if isinstance(f, (models.IntegerField, models.PositiveIntegerField, models.BigIntegerField)):
                    line_kwargs[f.name] = 1
                elif isinstance(f, models.DecimalField):
                    line_kwargs[f.name] = Decimal("1.00")
                elif isinstance(f, (models.CharField, models.TextField)):
                    line_kwargs[f.name] = "TEST"
        FxRevaluationLine.objects.create(**line_kwargs)

        resp = self.client.get("/api/accounting/fx-revaluation-runs")
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertGreaterEqual(len(body["runs"]), 1)
        self.assertEqual(body["runs"][0]["id"], run.pk)
        self.assertEqual(len(body["runs"][0]["lines"]), 1)
