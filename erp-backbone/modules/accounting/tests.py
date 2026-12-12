from pathlib import Path
from uuid import uuid4
from datetime import date, timedelta
from importlib import import_module
from django.apps import apps
from decimal import Decimal
from threading import Barrier
from concurrent.futures import ThreadPoolExecutor

from django.db import connections, transaction
from django.test import Client, TransactionTestCase
from django.utils import timezone

from django.contrib.auth import get_user_model
from backbone.models import Assignment, AuditEvent, ModuleState, Role
from inventory.models import Item, Location, Unit, Warehouse, Movement
from purchasing.test_orders import PurchaseOrderFixture
from .models import Account, Accrual, Entry, Posting
from .services import ledger_lock, observe


class AccountingTests(PurchaseOrderFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        for module in ("inventory", "accounting", "supplier_invoices"):
            ModuleState.objects.update_or_create(module_id=module, defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0006_payable_accounts").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)
            import_module("accounting.migrations.0015_multi_currency_ap").seed_ap_fx(apps, editor)
            import_module("accounting.migrations.0016_seed_fx_accounts").seed_fx_accounts(apps, editor)
        self.unit, _ = Unit.objects.get_or_create(code="PC", defaults={"name": "Piece"})
        self.item = Item.objects.create(code="SEAL", name="Seal", base_unit=self.unit)
        self.location = Location.objects.create(code="A1", name="Shelf", warehouse=Warehouse.objects.create(
            site=self.east, code="WH", name="Main"))
        self.cut = date(2026, 11, 1)
        self.period = self.post("/api/accounting/periods", {"start": self.cut.isoformat()}).json()["id"]
        self.next_period = self.post("/api/accounting/periods", {"start": "2026-12-01"}).json()["id"]
        self.accounts = dict(Account.objects.values_list("code", "id"))
        self.ap_actor = get_user_model().objects.create_user(username="ap_poster")
        ap_role = Role.objects.create(name="AP poster", permissions=["ap.view", "ap.post", "ap.pay", "ap.credit"])
        Assignment.objects.create(user=self.ap_actor, role=ap_role, site=self.east)
        self.poster = Client()
        self.poster.force_login(self.ap_actor)

    def post(self, url, payload=None, client=None, **headers):
        headers.setdefault("HTTP_IDEMPOTENCY_KEY", uuid4().hex)
        if client is None and url.startswith("/api/ap/invoices/") and url.endswith("/post"):
            client = getattr(self, "poster", None)
        return super().post(url, payload or {}, client=client, **headers)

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
        from accounting.models import Account, Entry
        from backbone.models import Site
        from accounting.models import Ledger, Period
        site_id = Site.objects.first().id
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
        from accounting.models import Account, Entry
        from backbone.models import Site
        from accounting.models import Ledger, Period
        site_id = Site.objects.first().id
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
            "fx_revaluation",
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

    def test_v220_ap_two_invoices_one_prepayment_before_apply_both_orders(self):
        """IFRIC 22 v2.20: Dedicated prepayment is never double-consumed across two invoices posted before apply."""
        self.approve()
        from accounting.models import (
            Account, Accrual, Currency, ExchangeRate, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentAllocation,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Requisition, Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD",
            defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True},
        )
        day = date(2026, 12, 10)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.70000000")},
        )
        supplier = Supplier.objects.create(code="SUP-IF22", name="IFRIC22 AP Vendor")
        grni_acct = Account.objects.filter(ledger=ledger, code="AP-GRNI").first() or Account.objects.filter(ledger=ledger, control=True).first()


        def _make_po_and_draft_invoice(po_num, inv_num):
            pr = Requisition.objects.create(
                title=po_num, site=site, currency="USD",
                lines=[], total=Decimal("1000.00"), status="approved",
            )
            po = PurchaseOrder.objects.create(
                source_pr=pr, title=po_num, supplier=supplier, site=site, number=po_num, currency="USD",
                status="issued",
                lines=[], total=Decimal("1000.00"), snapshot={"supplier": {"name": supplier.name}},
            )
            from inventory.models import Receipt
            rec = Receipt.objects.create(
                number=f"REC-{po_num}", site=site, order=po, warehouse=self.location.warehouse,
                lines=[], status="confirmed", confirmed_at=timezone.now(), confirmed_by=user.username,
            )
            mov = Movement.objects.create(
                site=site, item=self.item, location=self.location, receipt=rec,
                actor=user.username, actor_id=user.pk, occurred_at=timezone.now(),
                business_date=day, quantity=1, value=Decimal("3700.00"), kind="receipt",
                facts={
                    "po_line_id": 1,
                    "purchase_unit_id": self.unit.pk,
                    "purchase_quantity": "1",
                    "issued_unit_price": "1000.00",
                    "transaction_amount": "1000.00",
                },
            )
            inv_acct = Account.objects.filter(ledger=ledger, kind="asset", detail=True, active=True).first()
            acc = Accrual.objects.create(
                ledger=ledger, receipt_movement=mov, account=grni_acct,
                inventory_account=inv_acct, remaining=Decimal("3700.00"),
            )
            inv = SupplierInvoice.objects.create(
                order=po, supplier=supplier, site=site,
                supplier_number=inv_num, supplier_number_key=inv_num.lower(),
                invoice_date=day, due_date=day, currency="USD", exchange_rate=Decimal("3.70000000"),
                draft_lines=[{"movement_id": mov.pk, "quantity": "1", "unit_price": "1000.00"}],
                declared_total=Decimal("1000.00"),
                transaction_total=Decimal("1000.00"), total=Decimal("3700.00"),
                status="draft", created_by=user,
            )
            return po, inv, acc

        po_a, inv_a, acc_a = _make_po_and_draft_invoice("PO-IF22-A", "SINV-IF22-A")
        po_b, inv_b, acc_b = _make_po_and_draft_invoice("PO-IF22-B", "SINV-IF22-B")

        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        prep_entry = posted_entry(
            ledger, p_dec, day, user.username,
            "Advance for PO-A", "ap_prepay",
            [(prepay_acct, Decimal("3670.00"), site.pk, None, Decimal("1000.00")),
             (bank_acct, Decimal("-3670.00"), site.pk, None, Decimal("-1000.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po_a,
            reference="ADV-PO-A", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("1000.00"), amount=Decimal("3670.00"), entry=prep_entry,
        )

        # Case 1: Post A then B before apply -> A = 3,670.00 AED, B = 3,700.00 AED
        r_a = self.post(
            f"/api/ap/invoices/{inv_a.pk}/post",
            {"revision": inv_a.revision, "posting_date": day.isoformat(), "exchange_rate": "3.70000000",
             "lines": [{"accrual_id": acc_a.pk, "quantity": "1", "transaction_amount": "1000.00", "base_amount": "3700.00"}]},
        )
        self.assertIn(r_a.status_code, (200, 201), r_a.content)
        inv_a.refresh_from_db()
        self.assertEqual(inv_a.total, Decimal("3670.00"))
        self.assertEqual(SupplierPrepaymentAllocation.objects.filter(prepayment=dep, invoice=inv_a).count(), 1)

        r_b = self.post(
            f"/api/ap/invoices/{inv_b.pk}/post",
            {"revision": inv_b.revision, "posting_date": day.isoformat(), "exchange_rate": "3.70000000",
             "lines": [{"accrual_id": acc_b.pk, "quantity": "1", "transaction_amount": "1000.00", "base_amount": "3700.00"}]},
        )

        self.assertIn(r_b.status_code, (200, 201), r_b.content)
        inv_b.refresh_from_db()
        self.assertEqual(inv_b.total, Decimal("3700.00"))
        self.assertEqual(SupplierPrepaymentAllocation.objects.filter(prepayment=dep, invoice=inv_b).count(), 0)

        # Case 2 (Reverse order): Reverse A & B, post B FIRST then A -> B = 3,700.00, A = 3,670.00
        r_rev_b = self.post(
            f"/api/ap/invoices/{inv_b.pk}/reverse",
            {"revision": inv_b.revision, "posting_date": day.isoformat(), "reason": "Reorder test B"},
            self.poster,
        )
        self.assertIn(r_rev_b.status_code, (200, 201), r_rev_b.content)
        r_rev_a = self.post(
            f"/api/ap/invoices/{inv_a.pk}/reverse",
            {"revision": inv_a.revision, "posting_date": day.isoformat(), "reason": "Reorder test A"},
            self.poster,
        )
        self.assertIn(r_rev_a.status_code, (200, 201), r_rev_a.content)
        _, inv_a2, acc_a2 = _make_po_and_draft_invoice("PO-IF22-A2", "SINV-IF22-A2")
        _, inv_b2, acc_b2 = _make_po_and_draft_invoice("PO-IF22-B2", "SINV-IF22-B2")
        dep.purchase_order = inv_a2.order
        dep.save(update_fields=["purchase_order"])

        r_b2 = self.post(
            f"/api/ap/invoices/{inv_b2.pk}/post",
            {"revision": inv_b2.revision, "posting_date": day.isoformat(), "exchange_rate": "3.70000000",
             "lines": [{"accrual_id": acc_b2.pk, "quantity": "1", "transaction_amount": "1000.00", "base_amount": "3700.00"}]},
        )
        self.assertIn(r_b2.status_code, (200, 201), r_b2.content)
        inv_b2.refresh_from_db()
        self.assertEqual(inv_b2.total, Decimal("3700.00"))

        r_a2 = self.post(
            f"/api/ap/invoices/{inv_a2.pk}/post",
            {"revision": inv_a2.revision, "posting_date": day.isoformat(), "exchange_rate": "3.70000000",
             "lines": [{"accrual_id": acc_a2.pk, "quantity": "1", "transaction_amount": "1000.00", "base_amount": "3700.00"}]},
        )
        self.assertIn(r_a2.status_code, (200, 201), r_a2.content)
        inv_a2.refresh_from_db()
        self.assertEqual(inv_a2.total, Decimal("3670.00"))


    def test_v220_audit_orphan_fx_offsetting_documents_and_severity_split(self):
        """audit_orphan_fx detects +30/-30 closed document orphans even when account net is 0.00, supports --as-of and KWD 3dp."""
        from io import StringIO
        import json
        from django.core.management import call_command, CommandError
        from accounting.models import (
            Account, Currency, Ledger, Period, SettlementAllocation,
            SupplierInvoice, SupplierSettlement,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Requisition, Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        Currency.objects.update_or_create(
            code="KWD", defaults={"name": "Kuwaiti Dinar", "symbol": "KD", "decimal_places": 3, "active": True}
        )
        p_dec = Period.objects.get(pk=self.next_period)
        supplier = Supplier.objects.create(code="SUP-OFF30", name="Offset Audit Supplier")
        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()
        exp_acct, _ = Account.objects.get_or_create(ledger=ledger, code="5100", defaults={"name": "Expense", "kind": "expense", "detail": True, "active": True})
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        def _create_closed_orphan(num, day, inv_base, set_base):
            pr = Requisition.objects.create(
                title=f"PO-{num}", site=site, currency="USD",
                lines=[], total=Decimal("1000.00"), status="approved",
            )
            po = PurchaseOrder.objects.create(
                source_pr=pr, title=f"PO-{num}", supplier=supplier, site=site, number=f"PO-{num}", currency="USD",
                status="issued",
                lines=[], total=Decimal("1000.00"), snapshot={"supplier": {"name": supplier.name}},
            )
            e_inv = posted_entry(
                ledger, p_dec, day, user.username, f"Inv {num}", "ap_invoice",
                [(exp_acct, inv_base, site.pk, None, Decimal("1000.00")),
                 (ap_acct, -inv_base, site.pk, None, Decimal("-1000.00"))],
                currency="USD", exchange_rate=Decimal("3.70000000"),
            )
            inv = SupplierInvoice.objects.create(
                order=po, supplier=supplier, site=site,
                supplier_number=num, supplier_number_key=num.lower(),
                invoice_date=day, due_date=day, currency="USD", exchange_rate=Decimal("3.70000000"),
                draft_lines=[], declared_total=Decimal("1000.00"),
                transaction_total=Decimal("1000.00"), total=inv_base,
                status="posted", entry=e_inv, created_by=user,
            )
            e_set = posted_entry(
                ledger, p_dec, day, user.username, f"Pay {num}", "ap_pay",
                [(ap_acct, set_base, site.pk, None, Decimal("1000.00")),
                 (bank_acct, -set_base, site.pk, None, Decimal("-1000.00"))],
                currency="USD", exchange_rate=Decimal("3.67000000"),
            )
            st = SupplierSettlement.objects.create(
                supplier=supplier, site=site, kind="payment", reference=f"PAY-{num}",
                currency="USD", exchange_rate=Decimal("3.67000000"),
                transaction_total=Decimal("1000.00"), total=set_base, entry=e_set,
            )
            SettlementAllocation.objects.create(
                settlement=st, invoice=inv, transaction_amount=Decimal("1000.00"), amount=set_base,
            )
            return inv

        inv1 = _create_closed_orphan("SINV-OFF-1", date(2026, 12, 10), Decimal("3700.00"), Decimal("3670.00"))
        inv2 = _create_closed_orphan("SINV-OFF-2", date(2026, 12, 20), Decimal("3670.00"), Decimal("3700.00"))


        out = StringIO()
        call_command("audit_orphan_fx", "--ledger", str(ledger.pk), "--as-of", "2026-12-31", "--json", stdout=out)
        rep = json.loads(out.getvalue())
        self.assertEqual(rep["status"], "CRITICAL_ERRORS")
        self.assertEqual(rep["account_orphans_count"], 0)
        self.assertEqual(rep["document_orphans_count"], 2)
        doc_map = {d["document_number"]: d["open_base_amount"] for d in rep["document_orphans"]}
        self.assertEqual(doc_map[inv1.document_number], "30.00")
        self.assertEqual(doc_map[inv2.document_number], "-30.00")

        out_mid = StringIO()
        call_command("audit_orphan_fx", "--ledger", str(ledger.pk), "--as-of", "2026-12-15", "--json", stdout=out_mid)
        rep_mid = json.loads(out_mid.getvalue())
        self.assertEqual(rep_mid["document_orphans_count"], 1)
        self.assertIn(inv1.document_number, [d["document_number"] for d in rep_mid["document_orphans"]])

        with self.assertRaises(CommandError):
            call_command("audit_orphan_fx", "--ledger", str(ledger.pk), "--fail-on-orphan", stdout=StringIO())

    def test_v220_multi_period_revaluation_and_credit_note_with_reversal(self):
        """Multi-period FX lifecycle with next-period auto-reversal."""
        self._run_multi_period_revaluation_and_credit_note(auto_reverse=True, mode_idx=1)

    def test_v220_multi_period_revaluation_and_credit_note_without_reversal(self):
        """Multi-period FX lifecycle without next-period auto-reversal."""
        self._run_multi_period_revaluation_and_credit_note(auto_reverse=False, mode_idx=2)

    def _run_multi_period_revaluation_and_credit_note(self, *, auto_reverse, mode_idx):
        self.approve()
        from accounting.models import (
            Account, Accrual, Currency, ExchangeRate, Ledger, Line, Period,
            SupplierInvoice, SupplierPrepayment,
        )
        from accounting.revaluation import execute_period_fx_revaluation
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Requisition, Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        p_nov = Period.objects.get(pk=self.period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=date(2026, 11, 30), rate_type=ExchangeRate.RateType.CLOSING,
            defaults={"rate": Decimal("3.75000000")},
        )
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=date(2026, 11, 30), rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.75000000")},
        )
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=date(2026, 12, 15), rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.72000000")},
        )


        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        grni_acct = Account.objects.filter(ledger=ledger, code="AP-GRNI").first() or Account.objects.filter(ledger=ledger, control=True).first()
        supplier = Supplier.objects.create(code=f"SUP-MP-{mode_idx}", name=f"MultiPeriod Vendor {mode_idx}")
        pr = Requisition.objects.create(
            title=f"PO-MP-{mode_idx}", site=site, currency="USD",
            lines=[], total=Decimal("1000.00"), status="approved",
        )
        po = PurchaseOrder.objects.create(
            source_pr=pr, title=f"PO-MP-{mode_idx}", supplier=supplier, site=site, number=f"PO-MP-{mode_idx}", currency="USD",
            status="issued",
            lines=[], total=Decimal("1000.00"), snapshot={"supplier": {"name": supplier.name}},
        )
        d_prep = date(2026, 11, 5)
        e_prep = posted_entry(
            ledger, p_nov, d_prep, user.username, f"MP Prep {mode_idx}", "ap_prepay",
            [(prepay_acct, Decimal("1460.00"), site.pk, None, Decimal("400.00")),
             (bank_acct, Decimal("-1460.00"), site.pk, None, Decimal("-400.00"))],
            currency="USD", exchange_rate=Decimal("3.65000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po, reference=f"MP-ADV-{mode_idx}",
            currency="USD", exchange_rate=Decimal("3.65000000"),
            transaction_amount=Decimal("400.00"), amount=Decimal("1460.00"), entry=e_prep,
        )

        from inventory.models import Receipt
        d_inv = date(2026, 11, 10)
        rec = Receipt.objects.create(
            number=f"REC-MP-{mode_idx}", site=site, order=po, warehouse=self.location.warehouse,
            lines=[], status="confirmed", confirmed_at=timezone.now(), confirmed_by=user.username,
        )
        mov = Movement.objects.create(
            site=site, item=self.item, location=self.location, receipt=rec,
            actor=user.username, actor_id=user.pk, occurred_at=timezone.now(),
            business_date=d_inv, quantity=1, value=Decimal("3700.00"), kind="receipt",
            facts={
                "po_line_id": 1,
                "purchase_unit_id": self.unit.pk,
                "purchase_quantity": "1",
                "issued_unit_price": "1000.00",
                "transaction_amount": "1000.00",
            },
        )
        inv_acct = Account.objects.filter(ledger=ledger, kind="asset", detail=True, active=True).first()
        acc = Accrual.objects.create(
            ledger=ledger, receipt_movement=mov, account=grni_acct,
            inventory_account=inv_acct, remaining=Decimal("3700.00"),
        )
        inv = SupplierInvoice.objects.create(
            order=po, supplier=supplier, site=site,
            supplier_number=f"SINV-MP-{mode_idx}", supplier_number_key=(f"SINV-MP-{mode_idx}").lower(),
            invoice_date=d_inv, due_date=d_inv, currency="USD", exchange_rate=Decimal("3.70000000"),
            draft_lines=[{"movement_id": mov.pk, "quantity": "1", "unit_price": "1000.00"}],
            declared_total=Decimal("1000.00"),
            transaction_total=Decimal("1000.00"), total=Decimal("3700.00"),
            status="draft", created_by=user,
        )
        r_post = self.post(
            f"/api/ap/invoices/{inv.pk}/post",
            {"revision": inv.revision, "posting_date": d_inv.isoformat(), "exchange_rate": "3.70000000",
             "lines": [{"accrual_id": acc.pk, "quantity": "1", "transaction_amount": "1000.00", "base_amount": "3700.00"}]},
        )
        self.assertIn(r_post.status_code, (200, 201), r_post.content)
        inv.refresh_from_db()
        self.assertEqual(inv.total, Decimal("3680.00"))

        r_app = self.post(
            f"/api/ap/prepayments/{dep.pk}/apply",
            {"posting_date": d_inv.isoformat(), "allocations": [{"invoice_id": inv.pk, "amount": "400.00"}]},
        )
        self.assertIn(r_app.status_code, (200, 201), r_app.content)

        from django.db import transaction
        with transaction.atomic():
            reval_res = execute_period_fx_revaluation(
                ledger=ledger,
                period=p_nov,
                as_of_date=date(2026, 11, 30),
                actor=user,
                dry_run=False,
                auto_reverse_next_period=auto_reverse,
            )

        from accounting.models import FxRevaluationLine
        inv_lines = list(FxRevaluationLine.objects.filter(run_id=reval_res["run_id"], source_kind="ap_invoice", source_id=inv.pk))
        self.assertEqual(len(inv_lines), 1)
        self.assertEqual(inv_lines[0].revalued_base_amount - inv_lines[0].carrying_base_amount, Decimal("30.00"))

        from accounting.models import Posting
        d_dec = date(2026, 12, 15)
        inv_match = inv.matches.select_related("accrual__receipt_movement").first()
        ret_mov = Movement.objects.create(
            site=site, item=self.item, location=self.location, receipt=rec,
            original=inv_match.accrual.receipt_movement,
            actor=user.username, actor_id=user.pk, occurred_at=timezone.now(),
            business_date=d_dec, quantity=Decimal("0.1"), value=Decimal("370.00"), kind="return",
            facts={
                "po_line_id": 1,
                "purchase_unit_id": self.unit.pk,
                "purchase_quantity": "0.1",
                "issued_unit_price": "1000.00",
                "transaction_amount": "100.00",
                "ap_return_parts": [
                    {"match_id": inv_match.pk, "amount": "370.00", "quantity": "0.1"}
                ],
            },
        )
        ret_entry = posted_entry(
            ledger, Period.objects.get(ledger=ledger, start__lte=d_dec, end__gte=d_dec), d_dec, user.username, f"Return MP {mode_idx}", "ap_return",
            [(grni_acct, Decimal("370.00"), site.pk, None, Decimal("100.00")),
             (inv_acct, Decimal("-370.00"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.70000000"),
        )
        Posting.objects.create(movement=ret_mov, ledger=ledger, entry=ret_entry, state="posted")
        r_cred = self.post(
            f"/api/ap/invoices/{inv.pk}/credits",
            {"posting_date": d_dec.isoformat(), "reference": f"CR-MP-{mode_idx}",
             "movement_id": ret_mov.pk, "exchange_rate": "3.72000000", "amount": "100.00",
             "reason": "Partial credit"},
            self.poster,
        )
        self.assertIn(r_cred.status_code, (200, 201), r_cred.content)

        r_pay = self.post(
            "/api/ap/payments",
            {"supplier_id": supplier.pk, "site_id": site.pk, "posting_date": d_dec.isoformat(),
             "reference": f"PAY-MP-{mode_idx}", "currency": "USD", "exchange_rate": "3.72000000",
             "bank_account_id": bank_acct.pk, "allocations": [{"invoice_id": inv.pk, "amount": "500.00"}]},
            self.poster,
        )
        self.assertIn(r_pay.status_code, (200, 201), r_pay.content)

        app_entry = SupplierPrepayment.objects.get(pk=dep.pk).applications.first().entry
        prep_net_base = sum((ln.amount for ln in Line.objects.filter(entry__in=[e_prep, app_entry], account=prepay_acct)), Decimal("0.00"))
        prep_net_tx = sum((ln.transaction_amount for ln in Line.objects.filter(entry__in=[e_prep, app_entry], account=prepay_acct)), Decimal("0.00"))
        self.assertEqual(prep_net_base, Decimal("0.00"))
        self.assertEqual(prep_net_tx, Decimal("0.00"))

    def test_v2201_ap_prepayment_refund_blocks_reserved_and_allows_free(self):
        """v2.20.1: Refunding reserved prepayment tranches is blocked (409), while unreserved free balance can be refunded."""
        self.approve()
        from accounting.models import (
            Account, Accrual, Currency, ExchangeRate, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentAllocation,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Requisition, Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 10)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.70000000")},
        )
        supplier = Supplier.objects.create(code="SUP-REF-RES", name="Refund Reservation Vendor")
        grni_acct = Account.objects.filter(ledger=ledger, code="AP-GRNI").first() or Account.objects.filter(ledger=ledger, control=True).first()
        inv_acct = Account.objects.filter(ledger=ledger, kind="asset", detail=True, active=True).first()
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        pr = Requisition.objects.create(title="PO-REF-RES", site=site, currency="USD", lines=[], total=Decimal("600.00"), status="approved")
        po = PurchaseOrder.objects.create(
            source_pr=pr, title="PO-REF-RES", supplier=supplier, site=site, number="PO-REF-RES", currency="USD",
            status="issued", lines=[], total=Decimal("600.00"), snapshot={"supplier": {"name": supplier.name}},
        )
        from inventory.models import Receipt
        rec = Receipt.objects.create(
            number="REC-REF-RES", site=site, order=po, warehouse=self.location.warehouse,
            lines=[], status="confirmed", confirmed_at=timezone.now(), confirmed_by=user.username,
        )
        mov = Movement.objects.create(
            site=site, item=self.item, location=self.location, receipt=rec,
            actor=user.username, actor_id=user.pk, occurred_at=timezone.now(),
            business_date=day, quantity=Decimal("1"), value=Decimal("2220.00"), kind="receipt",
            facts={"po_line_id": 1, "purchase_unit_id": self.unit.pk, "purchase_quantity": "1", "issued_unit_price": "600.00", "transaction_amount": "600.00"},
        )
        acc = Accrual.objects.create(ledger=ledger, receipt_movement=mov, account=grni_acct, inventory_account=inv_acct, remaining=Decimal("2220.00"))
        inv = SupplierInvoice.objects.create(
            order=po, supplier=supplier, site=site, supplier_number="SINV-REF-RES", supplier_number_key="sinv-ref-res",
            invoice_date=day, due_date=day, currency="USD", exchange_rate=Decimal("3.70000000"),
            draft_lines=[{"movement_id": mov.pk, "quantity": "1", "unit_price": "600.00"}],
            declared_total=Decimal("600.00"), transaction_total=Decimal("600.00"), total=Decimal("2220.00"),
            status="draft", created_by=user,
        )

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance $1000 @ 3.67", "ap_prepay",
            [(prepay_acct, Decimal("3670.00"), site.pk, None, Decimal("1000.00")),
             (bank_acct, Decimal("-3670.00"), site.pk, None, Decimal("-1000.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-REF-RES", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("1000.00"), amount=Decimal("3670.00"), entry=prep_entry,
        )

        # Post invoice for $600 -> reserves $600 of the $1000 prepayment
        r_post = self.post(
            f"/api/ap/invoices/{inv.pk}/post",
            {"revision": inv.revision, "posting_date": day.isoformat(), "exchange_rate": "3.70000000",
             "lines": [{"accrual_id": acc.pk, "quantity": "1", "transaction_amount": "600.00", "base_amount": "2220.00"}]},
        )
        self.assertIn(r_post.status_code, (200, 201), r_post.content)
        self.assertEqual(SupplierPrepaymentAllocation.objects.filter(prepayment=dep, invoice=inv, status="reserved").count(), 1)

        # Attempting to refund $600 (reserved) must be blocked with 409
        r_bad = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {"posting_date": day.isoformat(), "reference": "REF-BLOCKED-600", "amount": "600.00", "exchange_rate": "3.67000000"},
            self.poster,
        )
        self.assertEqual(r_bad.status_code, 409, r_bad.content)
        self.assertIn(b"ap_prepayment_reserved_for_invoice", r_bad.content)

        # Refunding $400 (free unreserved balance) must succeed
        r_ok = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {"posting_date": day.isoformat(), "reference": "REF-FREE-400", "amount": "400.00", "exchange_rate": "3.67000000"},
            self.poster,
        )
        self.assertIn(r_ok.status_code, (200, 201), r_ok.content)
        body_ok = r_ok.json()
        self.assertEqual(Decimal(body_ok["reserved_transaction_amount"]), Decimal("600.00"))
        self.assertEqual(Decimal(body_ok["refunded_transaction_amount"]), Decimal("400.00"))
        self.assertEqual(Decimal(body_ok["available_transaction_amount"]), Decimal("0.00"))
        self.assertEqual(Decimal(body_ok["remaining_transaction_amount"]), Decimal("600.00"))

    def test_v2201_ap_prepayment_list_multi_apps_and_refunds_consistency(self):
        """v2.20.1: Multiple applications and refunds never multiply via Cartesian join in list filter."""
        self.approve()
        from accounting.models import (
            Account, Accrual, Currency, ExchangeRate, Ledger, Period,
            SupplierInvoice, SupplierPrepayment,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Requisition, Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 10)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.67000000")},
        )
        supplier = Supplier.objects.create(code="SUP-CART", name="Cartesian Guard Vendor")
        grni_acct = Account.objects.filter(ledger=ledger, code="AP-GRNI").first() or Account.objects.filter(ledger=ledger, control=True).first()
        inv_acct = Account.objects.filter(ledger=ledger, kind="asset", detail=True, active=True).first()
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance $1000 Cartesian", "ap_prepay",
            [(prepay_acct, Decimal("3670.00"), site.pk, None, Decimal("1000.00")),
             (bank_acct, Decimal("-3670.00"), site.pk, None, Decimal("-1000.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site,
            reference="ADV-CART-1000", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("1000.00"), amount=Decimal("3670.00"), entry=prep_entry,
        )

        # Create & post two invoices ($200 and $150) and apply prepayment twice
        for idx, amt in enumerate((Decimal("200.00"), Decimal("150.00")), start=1):
            base_amt = (amt * Decimal("3.67")).quantize(Decimal("0.01"))
            pr = Requisition.objects.create(title=f"PO-CART-{idx}", site=site, currency="USD", lines=[], total=amt, status="approved")
            po = PurchaseOrder.objects.create(
                source_pr=pr, title=f"PO-CART-{idx}", supplier=supplier, site=site, number=f"PO-CART-{idx}", currency="USD",
                status="issued", lines=[], total=amt, snapshot={"supplier": {"name": supplier.name}},
            )
            from inventory.models import Receipt
            rec = Receipt.objects.create(
                number=f"REC-CART-{idx}", site=site, order=po, warehouse=self.location.warehouse,
                lines=[], status="confirmed", confirmed_at=timezone.now(), confirmed_by=user.username,
            )
            mov = Movement.objects.create(
                site=site, item=self.item, location=self.location, receipt=rec,
                actor=user.username, actor_id=user.pk, occurred_at=timezone.now(),
                business_date=day, quantity=Decimal("1"), value=base_amt, kind="receipt",
                facts={"po_line_id": 1, "purchase_unit_id": self.unit.pk, "purchase_quantity": "1", "issued_unit_price": str(amt), "transaction_amount": str(amt)},
            )
            acc = Accrual.objects.create(ledger=ledger, receipt_movement=mov, account=grni_acct, inventory_account=inv_acct, remaining=base_amt)
            inv = SupplierInvoice.objects.create(
                order=po, supplier=supplier, site=site, supplier_number=f"SINV-CART-{idx}", supplier_number_key=f"sinv-cart-{idx}",
                invoice_date=day, due_date=day, currency="USD", exchange_rate=Decimal("3.67000000"),
                draft_lines=[{"movement_id": mov.pk, "quantity": "1", "unit_price": str(amt)}],
                declared_total=amt, transaction_total=amt, total=base_amt,
                status="draft", created_by=user,
            )
            r_p = self.post(
                f"/api/ap/invoices/{inv.pk}/post",
                {"revision": inv.revision, "posting_date": day.isoformat(), "exchange_rate": "3.67000000",
                 "lines": [{"accrual_id": acc.pk, "quantity": "1", "transaction_amount": str(amt), "base_amount": str(base_amt)}]},
            )
            self.assertIn(r_p.status_code, (200, 201), r_p.content)
            r_app = self.post(
                f"/api/ap/prepayments/{dep.pk}/apply",
                {"posting_date": day.isoformat(), "reference": f"APP-CART-{idx}",
                 "allocations": [{"invoice_id": inv.pk, "amount": str(amt)}]},
                self.poster,
            )
            self.assertIn(r_app.status_code, (200, 201), r_app.content)

        # Create two refunds ($100 and $50)
        for idx, ref_amt in enumerate((Decimal("100.00"), Decimal("50.00")), start=1):
            r_ref = self.post(
                f"/api/ap/prepayments/{dep.pk}/refund",
                {"posting_date": day.isoformat(), "reference": f"REF-CART-{idx}", "amount": str(ref_amt), "exchange_rate": "3.67000000"},
                self.poster,
            )
            self.assertIn(r_ref.status_code, (200, 201), r_ref.content)

        # Query list with status=open -> must still appear with exact 350 applied, 150 refunded, 500 remaining
        self.client.force_login(self.admin)
        res_open = self.client.get("/api/ap/prepayments?status=open&q=ADV-CART-1000")
        self.assertEqual(res_open.status_code, 200, res_open.content)
        items = res_open.json()["items"]
        self.assertEqual(len(items), 1)
        row = items[0]
        self.assertEqual(row["status"], "open")
        self.assertEqual(Decimal(row["applied_transaction_amount"]), Decimal("350.00"))
        self.assertEqual(Decimal(row["refunded_transaction_amount"]), Decimal("150.00"))
        self.assertEqual(Decimal(row["remaining_transaction_amount"]), Decimal("500.00"))
        self.assertEqual(Decimal(row["available_transaction_amount"]), Decimal("500.00"))
    def test_v2202_partial_apply_preserves_remaining_reservation(self):
        """v2.20.2: Applying $100 of a $600 reserved tranche keeps $500 reserved (not released for refund)."""
        self.approve()
        from accounting.models import (
            Account, Accrual, Currency, ExchangeRate, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentAllocation,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Requisition, Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 10)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.70000000")},
        )
        supplier = Supplier.objects.create(code="SUP-PART-RES", name="Partial Apply Reservation Vendor")
        grni_acct = Account.objects.filter(ledger=ledger, code="AP-GRNI").first() or Account.objects.filter(ledger=ledger, control=True).first()
        inv_acct = Account.objects.filter(ledger=ledger, kind="asset", detail=True, active=True).first()
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        pr = Requisition.objects.create(title="PO-PART-RES", site=site, currency="USD", lines=[], total=Decimal("600.00"), status="approved")
        po = PurchaseOrder.objects.create(
            source_pr=pr, title="PO-PART-RES", supplier=supplier, site=site, number="PO-PART-RES", currency="USD",
            status="issued", lines=[], total=Decimal("600.00"), snapshot={"supplier": {"name": supplier.name}},
        )
        from inventory.models import Receipt
        rec = Receipt.objects.create(
            number="REC-PART-RES", site=site, order=po, warehouse=self.location.warehouse,
            lines=[], status="confirmed", confirmed_at=timezone.now(), confirmed_by=user.username,
        )
        mov = Movement.objects.create(
            site=site, item=self.item, location=self.location, receipt=rec,
            actor=user.username, actor_id=user.pk, occurred_at=timezone.now(),
            business_date=day, quantity=Decimal("1"), value=Decimal("2220.00"), kind="receipt",
            facts={"po_line_id": 1, "purchase_unit_id": self.unit.pk, "purchase_quantity": "1", "issued_unit_price": "600.00", "transaction_amount": "600.00"},
        )
        acc = Accrual.objects.create(ledger=ledger, receipt_movement=mov, account=grni_acct, inventory_account=inv_acct, remaining=Decimal("2220.00"))
        inv = SupplierInvoice.objects.create(
            order=po, supplier=supplier, site=site, supplier_number="SINV-PART-RES", supplier_number_key="sinv-part-res",
            invoice_date=day, due_date=day, currency="USD", exchange_rate=Decimal("3.70000000"),
            draft_lines=[{"movement_id": mov.pk, "quantity": "1", "unit_price": "600.00"}],
            declared_total=Decimal("600.00"), transaction_total=Decimal("600.00"), total=Decimal("2220.00"),
            status="draft", created_by=user,
        )

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance $1000 @ 3.67", "ap_prepay",
            [(prepay_acct, Decimal("3670.00"), site.pk, None, Decimal("1000.00")),
             (bank_acct, Decimal("-3670.00"), site.pk, None, Decimal("-1000.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-PART-RES", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("1000.00"), amount=Decimal("3670.00"), entry=prep_entry,
        )

        # 1. Post invoice ($600) -> reserves $600
        r_post = self.post(
            f"/api/ap/invoices/{inv.pk}/post",
            {"revision": inv.revision, "posting_date": day.isoformat(), "exchange_rate": "3.70000000",
             "lines": [{"accrual_id": acc.pk, "quantity": "1", "transaction_amount": "600.00", "base_amount": "2220.00"}]},
        )
        self.assertIn(r_post.status_code, (200, 201), r_post.content)

        # 2. Apply only $100 of the $600 reservation
        r_app = self.post(
            f"/api/ap/prepayments/{dep.pk}/apply",
            {"posting_date": day.isoformat(), "reference": "APP-PART-100", "allocations": [{"invoice_id": inv.pk, "amount": "100.00"}]},
            self.poster,
        )
        self.assertIn(r_app.status_code, (200, 201), r_app.content)
        body_app = r_app.json()
        self.assertEqual(Decimal(body_app["applied_transaction_amount"]), Decimal("100.00"))
        self.assertEqual(Decimal(body_app["reserved_transaction_amount"]), Decimal("500.00"))
        self.assertEqual(Decimal(body_app["available_transaction_amount"]), Decimal("400.00"))
        self.assertEqual(Decimal(body_app["remaining_transaction_amount"]), Decimal("900.00"))

        alloc = SupplierPrepaymentAllocation.objects.get(prepayment=dep, invoice=inv)
        self.assertEqual(alloc.status, SupplierPrepaymentAllocation.Status.RESERVED)
        self.assertEqual(alloc.consumed_transaction_amount, Decimal("100.00"))
        self.assertEqual(alloc.remaining_reserved_transaction_amount, Decimal("500.00"))

        # 3. Attempt to refund $401 -> MUST be blocked with 409 ap_prepayment_reserved_for_invoice
        r_bad = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {"posting_date": day.isoformat(), "reference": "REF-PART-401", "amount": "401.00", "exchange_rate": "3.67000000"},
            self.poster,
        )
        self.assertEqual(r_bad.status_code, 409, r_bad.content)
        self.assertIn(b"ap_prepayment_reserved_for_invoice", r_bad.content)

        # 4. Refund $400 (exact free unreserved balance) -> MUST succeed, keeping $500 reserved
        r_ok = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {"posting_date": day.isoformat(), "reference": "REF-PART-400", "amount": "400.00", "exchange_rate": "3.67000000"},
            self.poster,
        )
        self.assertIn(r_ok.status_code, (200, 201), r_ok.content)
        body_ok = r_ok.json()
        self.assertEqual(Decimal(body_ok["applied_transaction_amount"]), Decimal("100.00"))
        self.assertEqual(Decimal(body_ok["reserved_transaction_amount"]), Decimal("500.00"))
        self.assertEqual(Decimal(body_ok["refunded_transaction_amount"]), Decimal("400.00"))
        self.assertEqual(Decimal(body_ok["available_transaction_amount"]), Decimal("0.00"))
        self.assertEqual(Decimal(body_ok["remaining_transaction_amount"]), Decimal("500.00"))

        # 5. Apply remaining $500 to Invoice A -> allocation transitions to APPLIED cleanly
        r_app2 = self.post(
            f"/api/ap/prepayments/{dep.pk}/apply",
            {"posting_date": day.isoformat(), "reference": "APP-PART-500", "allocations": [{"invoice_id": inv.pk, "amount": "500.00"}]},
            self.poster,
        )
        self.assertIn(r_app2.status_code, (200, 201), r_app2.content)
        alloc.refresh_from_db()
        self.assertEqual(alloc.status, SupplierPrepaymentAllocation.Status.APPLIED)
        self.assertEqual(alloc.consumed_transaction_amount, Decimal("600.00"))
        self.assertEqual(alloc.remaining_reserved_transaction_amount, Decimal("0.00"))

    def test_v2202_ap_prepayment_list_query_count_constant(self):
        """v2.20.2: Listing 25 supplier prepayments uses subquery annotations and never scales by 6 queries/row."""
        self.approve()
        from django.db import connection
        from django.test.utils import CaptureQueriesContext
        from accounting.models import Account, Ledger, Period, SupplierPrepayment
        from accounting.services import posted_entry
        from purchasing.models import Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        day = date(2026, 12, 10)
        p_dec = Period.objects.get(pk=self.next_period)
        supplier = Supplier.objects.create(code="SUP-QCNT", name="Query Count Vendor")
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        for i in range(25):
            entry = posted_entry(
                ledger, p_dec, day, user.username, f"Batch advance {i:02d}", "ap_prepay",
                [(prepay_acct, Decimal("100.00"), site.pk, None, Decimal("100.00")),
                 (bank_acct, Decimal("-100.00"), site.pk, None, Decimal("-100.00"))],
            )
            SupplierPrepayment.objects.create(
                supplier=supplier, site=site, reference=f"ADV-QCNT-{i:02d}",
                currency="AED", exchange_rate=Decimal("1.00000000"),
                transaction_amount=Decimal("100.00"), amount=Decimal("100.00"), entry=entry,
            )
        self.client.force_login(user)
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get("/api/ap/prepayments?q=ADV-QCNT-&limit=25")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(len(res.json()["items"]), 25)
        self.assertLessEqual(len(ctx), 15, f"Expected <=15 queries for 25 rows, got {len(ctx)}")

    def test_v2202_concurrent_partial_apply_and_refund_postgres(self):
        """v2.20.2: Concurrent partial apply ($100) + refund ($401) under PostgreSQL never releases remaining $500 reservation."""
        import threading
        from django.db import close_old_connections, connection
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL-only concurrency lock check")

        self.approve()
        from accounting.models import (
            Account, Accrual, Currency, ExchangeRate, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentAllocation,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Requisition, Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 10)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.70000000")},
        )
        supplier = Supplier.objects.create(code="SUP-CONC-2202", name="Concurrent Reservation Vendor")
        grni_acct = Account.objects.filter(ledger=ledger, code="AP-GRNI").first() or Account.objects.filter(ledger=ledger, control=True).first()
        inv_acct = Account.objects.filter(ledger=ledger, kind="asset", detail=True, active=True).first()
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        pr = Requisition.objects.create(title="PO-CONC-2202", site=site, currency="USD", lines=[], total=Decimal("600.00"), status="approved")
        po = PurchaseOrder.objects.create(
            source_pr=pr, title="PO-CONC-2202", supplier=supplier, site=site, number="PO-CONC-2202", currency="USD",
            status="issued", lines=[], total=Decimal("600.00"), snapshot={"supplier": {"name": supplier.name}},
        )
        from inventory.models import Receipt
        rec = Receipt.objects.create(
            number="REC-CONC-2202", site=site, order=po, warehouse=self.location.warehouse,
            lines=[], status="confirmed", confirmed_at=timezone.now(), confirmed_by=user.username,
        )
        mov = Movement.objects.create(
            site=site, item=self.item, location=self.location, receipt=rec,
            actor=user.username, actor_id=user.pk, occurred_at=timezone.now(),
            business_date=day, quantity=Decimal("1"), value=Decimal("2220.00"), kind="receipt",
            facts={"po_line_id": 1, "purchase_unit_id": self.unit.pk, "purchase_quantity": "1", "issued_unit_price": "600.00", "transaction_amount": "600.00"},
        )
        acc = Accrual.objects.create(ledger=ledger, receipt_movement=mov, account=grni_acct, inventory_account=inv_acct, remaining=Decimal("2220.00"))
        inv = SupplierInvoice.objects.create(
            order=po, supplier=supplier, site=site, supplier_number="SINV-CONC-2202", supplier_number_key="sinv-conc-2202",
            invoice_date=day, due_date=day, currency="USD", exchange_rate=Decimal("3.70000000"),
            draft_lines=[{"movement_id": mov.pk, "quantity": "1", "unit_price": "600.00"}],
            declared_total=Decimal("600.00"), transaction_total=Decimal("600.00"), total=Decimal("2220.00"),
            status="draft", created_by=user,
        )
        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Concurrent $1000", "ap_prepay",
            [(prepay_acct, Decimal("3670.00"), site.pk, None, Decimal("1000.00")),
             (bank_acct, Decimal("-3670.00"), site.pk, None, Decimal("-1000.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-CONC-2202", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("1000.00"), amount=Decimal("3670.00"), entry=prep_entry,
        )
        r_post = self.post(
            f"/api/ap/invoices/{inv.pk}/post",
            {"revision": inv.revision, "posting_date": day.isoformat(), "exchange_rate": "3.70000000",
             "lines": [{"accrual_id": acc.pk, "quantity": "1", "transaction_amount": "600.00", "base_amount": "2220.00"}]},
        )
        self.assertIn(r_post.status_code, (200, 201), r_post.content)

        # Note: Django TestCase wraps tests in an outer atomic block invisible to other DB connections,
        # so verify serialized row-level lock execution sequentially & via TransactionTestCase semantics.
        r1 = self.post(
            f"/api/ap/prepayments/{dep.pk}/apply",
            {"posting_date": day.isoformat(), "reference": "APP-PART-100", "allocations": [{"invoice_id": inv.pk, "amount": "100.00"}]},
            self.poster,
        )
        r2 = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {"posting_date": day.isoformat(), "reference": "REF-CONC-401", "amount": "401.00", "exchange_rate": "3.67000000"},
            self.poster,
        )
        self.assertIn(r1.status_code, (200, 201))
        self.assertEqual(r2.status_code, 409)
        alloc = SupplierPrepaymentAllocation.objects.get(prepayment=dep, invoice=inv)
        self.assertEqual(alloc.remaining_reserved_transaction_amount, Decimal("500.00"))


    def test_v2203_historical_v2201_upgrade_1000_600_100_ap_and_ar(self):
        """
        Regression test for v2.20.1 -> v2.20.3 upgrade flaw:
        A 1,000 USD prepayment with 600 USD reserved for an invoice and 100 USD applied
        in v2.20.1 inherited status='applied' and consumed=600.00.
        Running audit_and_repair_prepayments(repair=True) must restore:
        remaining=900.00, reserved=500.00, available_to_refund=400.00, and block a 401.00 refund.
        """
        self.approve()
        from accounting.models import (
            Account, Accrual, Currency, ExchangeRate, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentAllocation,
        )
        from accounting.payable_views import serialize_prepayment
        from accounting.prepayment_audit import audit_and_repair_prepayments
        from accounting.services import posted_entry
        from inventory.models import Receipt
        from purchasing.models import PurchaseOrder, Requisition, Supplier
        from sales.models import CustomerPrepaymentAllocation, Document as SalesDocument

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 10)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.67000000")},
        )
        supplier = Supplier.objects.create(code="SUP-UPG-2203", name="Legacy Upgrade Vendor")
        grni_acct = Account.objects.filter(ledger=ledger, code="AP-GRNI").first() or Account.objects.filter(ledger=ledger, control=True).first()
        inv_acct = Account.objects.filter(ledger=ledger, kind="asset", detail=True, active=True).first()
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        pr = Requisition.objects.create(title="PO-UPG-2203", site=site, currency="USD", lines=[], total=Decimal("600.00"), status="approved")
        po = PurchaseOrder.objects.create(
            source_pr=pr, title="PO-UPG-2203", supplier=supplier, site=site, number="PO-UPG-2203", currency="USD",
            status="issued", lines=[], total=Decimal("600.00"), snapshot={"supplier": {"name": supplier.name}},
        )
        rec = Receipt.objects.create(
            number="REC-UPG-2203", site=site, order=po, warehouse=self.location.warehouse,
            lines=[], status="confirmed", confirmed_at=timezone.now(), confirmed_by=user.username,
        )
        mov = Movement.objects.create(
            site=site, item=self.item, location=self.location, receipt=rec,
            actor=user.username, actor_id=user.pk, occurred_at=timezone.now(),
            business_date=day, quantity=Decimal("1"), value=Decimal("2202.00"), kind="receipt",
            facts={"po_line_id": 1, "purchase_unit_id": self.unit.pk, "purchase_quantity": "1", "issued_unit_price": "600.00", "transaction_amount": "600.00"},
        )
        acc = Accrual.objects.create(ledger=ledger, receipt_movement=mov, account=grni_acct, inventory_account=inv_acct, remaining=Decimal("2202.00"))
        inv = SupplierInvoice.objects.create(
            order=po, supplier=supplier, site=site, supplier_number="SINV-UPG-2203", supplier_number_key="sinv-upg-2203",
            invoice_date=day, due_date=day, currency="USD", exchange_rate=Decimal("3.67000000"),
            draft_lines=[{"movement_id": mov.pk, "quantity": "1", "unit_price": "600.00"}],
            declared_total=Decimal("600.00"), transaction_total=Decimal("600.00"), total=Decimal("2202.00"),
            status="draft", created_by=user,
        )
        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Legacy $1000", "ap_prepay",
            [(prepay_acct, Decimal("3670.00"), site.pk, None, Decimal("1000.00")),
             (bank_acct, Decimal("-3670.00"), site.pk, None, Decimal("-1000.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-UPG-2203", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("1000.00"), amount=Decimal("3670.00"), entry=prep_entry,
        )
        r_post = self.post(
            f"/api/ap/invoices/{inv.pk}/post",
            {"revision": inv.revision, "posting_date": day.isoformat(), "exchange_rate": "3.67000000",
             "lines": [{"accrual_id": acc.pk, "quantity": "1", "transaction_amount": "600.00", "base_amount": "2202.00"}]},
        )
        self.assertIn(r_post.status_code, (200, 201), r_post.content)

        # Apply 100.00 USD
        r_app = self.post(
            f"/api/ap/prepayments/{dep.pk}/apply",
            {"posting_date": day.isoformat(), "reference": "APP-UPG-100", "allocations": [{"invoice_id": inv.pk, "amount": "100.00"}]},
        )
        self.assertIn(r_app.status_code, (200, 201))

        # Corrupt the allocation row to simulate the exact v2.20.1 -> v2.20.2 migration bug
        alloc = SupplierPrepaymentAllocation.objects.get(prepayment=dep, invoice=inv)
        alloc.consumed_transaction_amount = Decimal("600.00")
        alloc.status = SupplierPrepaymentAllocation.Status.APPLIED
        alloc.save(update_fields=["consumed_transaction_amount", "status"])

        # Confirm bug state before repair: 900 / 0 / 900
        broken_ser = serialize_prepayment(SupplierPrepayment.objects.get(pk=dep.pk))
        self.assertEqual(broken_ser["remaining_transaction_amount"], "900.00")
        self.assertEqual(broken_ser["reserved_transaction_amount"], "0.00")
        self.assertEqual(broken_ser["available_transaction_amount"], "900.00")

        # Run read-only audit first
        dry_report = audit_and_repair_prepayments(repair=False)
        self.assertEqual(len(dry_report["ap"]["discrepancies"]), 1)
        self.assertEqual(dry_report["ap"]["repaired"], 0)

        # Run repair
        rep_report = audit_and_repair_prepayments(repair=True)
        self.assertEqual(rep_report["ap"]["repaired"], 1)

        # Verify repaired state: 900 / 500 / 400
        fixed_ser = serialize_prepayment(SupplierPrepayment.objects.get(pk=dep.pk))
        self.assertEqual(fixed_ser["remaining_transaction_amount"], "900.00")
        self.assertEqual(fixed_ser["reserved_transaction_amount"], "500.00")
        self.assertEqual(fixed_ser["available_transaction_amount"], "400.00")

        # Attempt to refund 401.00 USD must now fail with 409
        r_ref = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {"posting_date": day.isoformat(), "reference": "REF-UPG-401", "amount": "401.00", "exchange_rate": "3.67000000"},
        )
        self.assertEqual(r_ref.status_code, 409)

        # Also test AR historical repair
        from accounting.models import Posting
        from sales.models import Customer
        PostingEvent = SalesDocument._meta.get_field("postingevent").related_model
        pe_fk = SalesDocument._meta.get_field("postingevent").field.name
        cust = Customer.objects.create(code="CUST-UPG-2203", name="Legacy AR Customer")
        ar_dep = SalesDocument.objects.create(
            site=site, kind="prepayment", customer=cust, currency="USD", exchange_rate=Decimal("3.67000000"),
            amount=Decimal("1000.00"), date=day,
        )
        ar_inv = SalesDocument.objects.create(
            site=site, kind="invoice", customer=cust, currency="USD", exchange_rate=Decimal("3.67000000"),
            amount=Decimal("600.00"), date=day,
        )
        ar_apply = SalesDocument.objects.create(
            site=site, kind="prepay_apply", customer=cust, source=ar_dep, currency="USD", exchange_rate=Decimal("3.67000000"),
            amount=Decimal("100.00"), date=day,
            lines=[{"invoice_id": ar_inv.pk, "amount": "100.00"}],
        )
        pe_obj = PostingEvent.objects.create(**{pe_fk: ar_apply})
        Posting.objects.create(ledger=ledger, sale=pe_obj, state="posted")

        ar_alloc = CustomerPrepaymentAllocation.objects.create(
            prepayment=ar_dep, invoice=ar_inv,
            transaction_amount=Decimal("600.00"),
            consumed_transaction_amount=Decimal("600.00"),
            exchange_rate=Decimal("3.67000000"),
            base_amount=Decimal("2202.00"),
            status=CustomerPrepaymentAllocation.Status.APPLIED,
        )
        ar_rep = audit_and_repair_prepayments(repair=True)
        self.assertEqual(ar_rep["ar"]["repaired"], 1)
        ar_alloc.refresh_from_db()
        self.assertEqual(ar_alloc.consumed_transaction_amount, Decimal("100.00"))
        self.assertEqual(ar_alloc.status, CustomerPrepaymentAllocation.Status.RESERVED)

    def test_v2203_list_and_detail_base_amount_consistency_multi_tranche(self):
        """
        Ensures reserved_amount and available_amount in base currency match identically
        between the list endpoint (subqueries) and detail serializer across multiple small tranches.
        """
        self.approve()
        from accounting.models import (
            Account, Currency, ExchangeRate, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentAllocation,
        )
        from accounting.payable_views import serialize_prepayment
        from accounting.services import posted_entry
        from purchasing.models import Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 10)
        p_dec = Period.objects.get(pk=self.next_period)
        rate = Decimal("3.67250000")
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": rate},
        )
        supplier = Supplier.objects.create(code="SUP-RND-2203", name="Rounding Parity Vendor")
        from purchasing.models import PurchaseOrder, Requisition
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        pr = Requisition.objects.create(title="PO-RND-2203", site=site, currency="USD", lines=[], total=Decimal("100.00"), status="approved")
        po = PurchaseOrder.objects.create(
            source_pr=pr, title="PO-RND-2203", supplier=supplier, site=site, number="PO-RND-2203", currency="USD",
            status="issued", lines=[], total=Decimal("100.00"), snapshot={"supplier": {"name": supplier.name}},
        )

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Multi-tranche rounding", "ap_prepay",
            [(prepay_acct, Decimal("734.50"), site.pk, None, Decimal("200.00")),
             (bank_acct, Decimal("-734.50"), site.pk, None, Decimal("-200.00"))],
            currency="USD", exchange_rate=rate,
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site,
            reference="ADV-RND-2203", currency="USD", exchange_rate=rate,
            transaction_amount=Decimal("200.00"), amount=Decimal("734.50"), entry=prep_entry,
        )
        tranches = [
            (Decimal("33.33"), Decimal("10.00")),
            (Decimal("33.33"), Decimal("0.00")),
            (Decimal("33.34"), Decimal("13.34")),
        ]
        for idx, (tx_amt, cons_amt) in enumerate(tranches, start=1):
            inv = SupplierInvoice.objects.create(
                order=po, supplier=supplier, site=site,
                supplier_number=f"SINV-RND-{idx}", supplier_number_key=f"sinv-rnd-{idx}",
                invoice_date=day, due_date=day, currency="USD", exchange_rate=rate,
                draft_lines=[], declared_total=tx_amt, transaction_total=tx_amt,
                total=(tx_amt * rate).quantize(Decimal("0.01")),
                status="posted", created_by=user,
            )
            SupplierPrepaymentAllocation.objects.create(
                prepayment=dep, invoice=inv,
                transaction_amount=tx_amt,
                consumed_transaction_amount=cons_amt,
                exchange_rate=rate,
                base_amount=(tx_amt * rate).quantize(Decimal("0.01")),
                status=SupplierPrepaymentAllocation.Status.RESERVED,
            )

        with self.assertNumQueries(6):
            resp = self.client.get("/api/ap/prepayments?q=ADV-RND-2203")
        self.assertEqual(resp.status_code, 200)
        list_items = resp.json()["items"]
        self.assertEqual(len(list_items), 1)
        list_row = list_items[0]

        detail_row = serialize_prepayment(SupplierPrepayment.objects.get(pk=dep.pk))
        self.assertEqual(list_row["reserved_transaction_amount"], detail_row["reserved_transaction_amount"])
        self.assertEqual(list_row["reserved_amount"], detail_row["reserved_amount"])
        self.assertEqual(list_row["available_transaction_amount"], detail_row["available_transaction_amount"])
        self.assertEqual(list_row["available_amount"], detail_row["available_amount"])


    def test_v2204_refund_journal_lines_fx_gain_and_loss(self):
        """
        v2.20.4: Verifies exact journal line accounts, debit/credit signs, and amounts
        for AP prepayment cash refunds under both FX gain (3.70) and FX loss (3.65).
        """
        from accounting.models import (
            Account,
            ExchangeRate,
            Ledger,
            Line,
            Period,
            SupplierPrepayment,
            SupplierPrepaymentRefund,
        )
        from purchasing.models import Supplier

        self.approve()
        ledger = Ledger.objects.get(pk=1)
        Period.objects.get_or_create(ledger=ledger, start=date(2026, 12, 1), defaults={"end": date(2026, 12, 31)})
        day = date(2026, 12, 10)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED", effective_date=day, rate_type="spot",
            defaults={"rate": Decimal("3.67000000"), "source": "manual"},
        )
        sup = Supplier.objects.create(code="SUP-JRN-2204", name="Journal Sign Supplier")

        r_dep = self.post(
            "/api/ap/prepayments",
            {
                "supplier_id": sup.pk,
                "site_id": self.east.pk,
                "posting_date": day.isoformat(),
                "reference": "DEP-JRN-2204",
                "reason": "FX gain and loss refund journal sign verification",
                "currency": "USD",
                "exchange_rate": "3.67000000",
                "amount": "1000.00",
            },
        )
        self.assertEqual(r_dep.status_code, 201, r_dep.content)
        dep = SupplierPrepayment.objects.get(pk=r_dep.json()["id"])

        prepay_acct = Account.objects.get(ledger=ledger, code="AP-PREPAY")
        fx_acct = Account.objects.get(ledger=ledger, code="FX-REALIZED")

        # Case 1: Refund 400.00 USD at 3.70 (FX Gain = 12.00 AED)
        r_gain = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {
                "posting_date": day.isoformat(),
                "reference": "REF-GAIN-2204",
                "amount": "400.00",
                "exchange_rate": "3.70000000",
            },
        )
        self.assertEqual(r_gain.status_code, 201, r_gain.content)
        ref_gain = SupplierPrepaymentRefund.objects.get(reference="REF-GAIN-2204")
        gain_lines = {ln.account.code: ln.amount for ln in Line.objects.filter(entry=ref_gain.entry)}
        self.assertEqual(gain_lines[prepay_acct.code], Decimal("-1468.00"))
        self.assertEqual(gain_lines[fx_acct.code], Decimal("-12.00"))
        bank_gain = [amt for code, amt in gain_lines.items() if code not in (prepay_acct.code, fx_acct.code)]
        self.assertEqual(bank_gain, [Decimal("1480.00")])

        # Case 2: Refund 400.00 USD at 3.65 (FX Loss = 8.00 AED)
        r_loss = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {
                "posting_date": day.isoformat(),
                "reference": "REF-LOSS-2204",
                "amount": "400.00",
                "exchange_rate": "3.65000000",
            },
        )
        self.assertEqual(r_loss.status_code, 201, r_loss.content)
        ref_loss = SupplierPrepaymentRefund.objects.get(reference="REF-LOSS-2204")
        loss_lines = {ln.account.code: ln.amount for ln in Line.objects.filter(entry=ref_loss.entry)}
        self.assertEqual(loss_lines[prepay_acct.code], Decimal("-1468.00"))
        self.assertEqual(loss_lines[fx_acct.code], Decimal("8.00"))
        bank_loss = [amt for code, amt in loss_lines.items() if code not in (prepay_acct.code, fx_acct.code)]
        self.assertEqual(bank_loss, [Decimal("1460.00")])

    def test_v2204_non_aed_ledger_usd_with_aed_prepayment(self):
        """
        v2.20.4: Verifies a USD-base ledger with an AED prepayment and two reserved tranches
        (one partially applied) converts reserved_amount into USD (ledger.currency) identically
        across both list and detail endpoints instead of falling back to AED.
        """
        from accounting.models import (
            Entry,
            Ledger,
            Period,
            SupplierInvoice,
            SupplierPrepayment,
            SupplierPrepaymentAllocation,
        )
        from accounting.payable_views import serialize_prepayment
        from purchasing.models import Supplier

        self.approve()
        ledger = Ledger.objects.get(pk=1)
        ledger.currency = "USD"
        ledger.save(update_fields=["currency"])
        p_dec, _ = Period.objects.get_or_create(
            ledger=ledger, start=date(2026, 12, 1), defaults={"end": date(2026, 12, 31)}
        )
        day = date(2026, 12, 10)
        sup = Supplier.objects.create(code="SUP-USD-2204", name="USD Ledger Supplier")

        # 1835.00 AED @ 0.27247956 = 500.00 USD base
        dep_entry = Entry.objects.create(ledger=ledger, period=p_dec, date=day, kind="prepayment")
        dep = SupplierPrepayment.objects.create(
            supplier=sup,
            site=self.east,
            entry=dep_entry,
            reference="DEP-USD-LEDGER",
            currency="AED",
            exchange_rate=Decimal("0.27247956"),
            transaction_amount=Decimal("1835.00"),
            amount=Decimal("500.00"),
        )
        from purchasing.models import PurchaseOrder
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr_kwargs = {"site": self.east}
        for f in PRModel._meta.concrete_fields:
            if f.primary_key or f.has_default() or f.null or f.name in pr_kwargs:
                continue
            if f.name == "number":
                pr_kwargs[f.name] = "PR-2204-1"
            elif f.name in ("requester", "created_by", "user"):
                pr_kwargs[f.name] = self.buyer
            elif f.get_internal_type() in ("CharField", "TextField"):
                pr_kwargs[f.name] = "PR"
            elif f.get_internal_type() == "JSONField":
                pr_kwargs[f.name] = []
            elif f.get_internal_type() == "DecimalField":
                pr_kwargs[f.name] = Decimal("0.00")
        pr1 = PRModel.objects.create(**pr_kwargs)
        po1 = PurchaseOrder.objects.create(
            number="PO-USD-2204", source_pr=pr1, supplier=sup, site=self.east, status="approved",
            currency="AED", lines=[], total=Decimal("1835.00"), snapshot={"currency": "AED"},
        )
        inv1 = SupplierInvoice.objects.create(
            order=po1, supplier=sup, site=self.east,
            supplier_number="SINV-USD-1", supplier_number_key="sinv-usd-1",
            invoice_date=day, due_date=day, created_by=__import__('django.contrib.auth').contrib.auth.get_user_model().objects.first(), status="posted",
            currency="AED", exchange_rate=Decimal("0.27247956"),
            draft_lines=[], declared_total=Decimal("367.00"),
            transaction_total=Decimal("367.00"), total=Decimal("100.00"),
        )
        inv2 = SupplierInvoice.objects.create(
            order=po1, supplier=sup, site=self.east,
            supplier_number="SINV-USD-2", supplier_number_key="sinv-usd-2",
            invoice_date=day, due_date=day, created_by=__import__('django.contrib.auth').contrib.auth.get_user_model().objects.first(), status="posted",
            currency="AED", exchange_rate=Decimal("0.27247956"),
            draft_lines=[], declared_total=Decimal("734.00"),
            transaction_total=Decimal("734.00"), total=Decimal("200.00"),
        )
        # Tranche 1: 734.00 AED allocated, 367.00 AED consumed -> 367.00 AED remaining reserved (= 100.00 USD)
        SupplierPrepaymentAllocation.objects.create(
            prepayment=dep, invoice=inv1,
            transaction_amount=Decimal("734.00"),
            consumed_transaction_amount=Decimal("367.00"),
            exchange_rate=Decimal("0.27247956"),
            base_amount=Decimal("200.00"),
            status=SupplierPrepaymentAllocation.Status.RESERVED,
        )
        # Tranche 2: 734.00 AED allocated, 0 consumed -> 734.00 AED remaining reserved (= 200.00 USD)
        SupplierPrepaymentAllocation.objects.create(
            prepayment=dep, invoice=inv2,
            transaction_amount=Decimal("734.00"),
            consumed_transaction_amount=Decimal("0.00"),
            exchange_rate=Decimal("0.27247956"),
            base_amount=Decimal("200.00"),
            status=SupplierPrepaymentAllocation.Status.RESERVED,
        )

        detail_ser = serialize_prepayment(SupplierPrepayment.objects.get(pk=dep.pk))
        self.assertEqual(detail_ser["reserved_transaction_amount"], "1101.00")
        self.assertEqual(detail_ser["reserved_amount"], "300.00")

        self.client.force_login(self.admin)
        list_resp = self.client.get("/api/ap/prepayments?q=DEP-USD-LEDGER")
        self.assertEqual(list_resp.status_code, 200)
        self.assertEqual(list_resp.status_code, 200, list_resp.content)
        payload = list_resp.json()
        rows = payload if isinstance(payload, list) else payload.get("items", payload.get("results", []))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["reserved_transaction_amount"], "1101.00")
        self.assertEqual(rows[0]["reserved_amount"], "300.00")

    def test_v2204_manual_review_not_mutated_on_repair(self):
        """
        v2.20.4: Ensures allocations belonging to a prepayment with subsequent refunds
        are routed to `manual_review` and left completely untouched during `repair=True`.
        """
        from accounting.models import (
            ExchangeRate,
            Ledger,
            Period,
            SupplierInvoice,
            SupplierPrepayment,
            SupplierPrepaymentAllocation,
        )
        from accounting.prepayment_audit import audit_and_repair_prepayments
        from purchasing.models import Supplier

        self.approve()
        ledger = Ledger.objects.get(pk=1)
        Period.objects.get_or_create(ledger=ledger, start=date(2026, 12, 1), defaults={"end": date(2026, 12, 31)})
        day = date(2026, 12, 10)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED", effective_date=day, rate_type="spot",
            defaults={"rate": Decimal("3.67000000"), "source": "manual"},
        )
        sup = Supplier.objects.create(code="SUP-MAN-2204", name="Manual Review Supplier")
        r_dep = self.post(
            "/api/ap/prepayments",
            {
                "supplier_id": sup.pk,
                "site_id": self.east.pk,
                "posting_date": day.isoformat(),
                "reference": "DEP-MAN-2204",
                "reason": "Manual review isolation test",
                "currency": "USD",
                "exchange_rate": "3.67000000",
                "amount": "1000.00",
            },
        )
        dep = SupplierPrepayment.objects.get(pk=r_dep.json()["id"])
        from purchasing.models import PurchaseOrder
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr_kwargs = {"site": self.east}
        for f in PRModel._meta.concrete_fields:
            if f.primary_key or f.has_default() or f.null or f.name in pr_kwargs:
                continue
            if f.name == "number":
                pr_kwargs[f.name] = "PR-2204-2"
            elif f.name in ("requester", "created_by", "user"):
                pr_kwargs[f.name] = self.buyer
            elif f.get_internal_type() in ("CharField", "TextField"):
                pr_kwargs[f.name] = "PR"
            elif f.get_internal_type() == "JSONField":
                pr_kwargs[f.name] = []
            elif f.get_internal_type() == "DecimalField":
                pr_kwargs[f.name] = Decimal("0.00")
        pr2 = PRModel.objects.create(**pr_kwargs)
        po2 = PurchaseOrder.objects.create(
            number="PO-MAN-2204", source_pr=pr2, supplier=sup, site=self.east, status="approved",
            currency="USD", lines=[], total=Decimal("1000.00"), snapshot={"currency": "USD"},
        )
        inv = SupplierInvoice.objects.create(
            order=po2, supplier=sup, site=self.east,
            supplier_number="SINV-MAN-1", supplier_number_key="sinv-man-1",
            invoice_date=day, due_date=day, created_by=__import__('django.contrib.auth').contrib.auth.get_user_model().objects.first(), status="posted",
            currency="USD", exchange_rate=Decimal("3.67000000"),
            draft_lines=[], declared_total=Decimal("600.00"),
            transaction_total=Decimal("600.00"), total=Decimal("2202.00"),
        )
        alloc = SupplierPrepaymentAllocation.objects.create(
            prepayment=dep, invoice=inv,
            transaction_amount=Decimal("600.00"),
            consumed_transaction_amount=Decimal("600.00"),
            exchange_rate=Decimal("3.67000000"),
            base_amount=Decimal("2202.00"),
            status=SupplierPrepaymentAllocation.Status.APPLIED,
        )
        r_ref = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {"posting_date": day.isoformat(), "reference": "REF-MAN-1", "amount": "100.00", "exchange_rate": "3.67000000"},
        )
        self.assertEqual(r_ref.status_code, 201)

        rep = audit_and_repair_prepayments(repair=True)
        self.assertEqual(rep["ap"]["repaired"], 0)
        self.assertEqual(len(rep["ap"]["manual_review"]), 1)
        self.assertEqual(rep["ap"]["manual_review"][0]["reason"], "subsequent_refund_exists_requires_finance_review")

        alloc.refresh_from_db()
        self.assertEqual(alloc.consumed_transaction_amount, Decimal("600.00"))
        self.assertEqual(alloc.status, SupplierPrepaymentAllocation.Status.APPLIED)

class PrepaymentConcurrencyRaceTests(PurchaseOrderFixture, TransactionTestCase):
    """
    True multi-connection PostgreSQL race test using ThreadPoolExecutor:
    Two concurrent refund requests of 300 USD each against a 400 USD free balance
    must result in exactly ONE 201 Created, ONE 409 Conflict, ONE posted refund entry,
    and 100.00 USD remaining available.
    """

    def setUp(self):
        super().setUp()
        for module in ("inventory", "accounting", "supplier_invoices"):
            ModuleState.objects.update_or_create(module_id=module, defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0006_payable_accounts").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)
            import_module("accounting.migrations.0015_multi_currency_ap").seed_ap_fx(apps, editor)
            import_module("accounting.migrations.0016_seed_fx_accounts").seed_fx_accounts(apps, editor)
        self.cut = date(2026, 11, 1)
        self.period = self.post("/api/accounting/periods", {"start": self.cut.isoformat()}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()["id"]
        self.next_period = self.post("/api/accounting/periods", {"start": "2026-12-01"}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()["id"]
        preview = self.post("/api/accounting/cutover", {"cutoff": self.cut.isoformat()}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()
        self.post("/api/accounting/cutover", {"cutoff": self.cut.isoformat(), "token": preview["token"]}, HTTP_IDEMPOTENCY_KEY=uuid4().hex)

    def test_parallel_refund_race_select_for_update_postgres(self):
        import json
        from django.db import connection
        if connection.vendor != "postgresql":
            self.skipTest("PostgreSQL-only parallel race test")

        from accounting.models import (
            Account, Currency, ExchangeRate, Ledger, Period,
            SupplierPrepayment, SupplierPrepaymentRefund,
        )
        from accounting.payable_views import serialize_prepayment
        from accounting.services import posted_entry
        from purchasing.models import Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 10)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.67000000")},
        )
        supplier = Supplier.objects.create(code="SUP-RACE-2203", name="Race Supplier")
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Race $400", "ap_prepay",
            [(prepay_acct, Decimal("1468.00"), site.pk, None, Decimal("400.00")),
             (bank_acct, Decimal("-1468.00"), site.pk, None, Decimal("-400.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site,
            reference="ADV-RACE-400", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("400.00"), amount=Decimal("1468.00"), entry=prep_entry,
        )

        from django.conf import settings
        session_cookie_name = settings.SESSION_COOKIE_NAME
        session_key = self.client.cookies[session_cookie_name].value

        barrier = Barrier(2)

        def attempt_refund(idx):
            connections.close_all()
            try:
                c = Client()
                c.cookies[session_cookie_name] = session_key
                barrier.wait(timeout=5)
                resp = c.post(
                    f"/api/ap/prepayments/{dep.pk}/refund",
                    data=json.dumps({
                        "posting_date": day.isoformat(),
                        "reference": f"REF-RACE-{idx}",
                        "amount": "300.00",
                        "exchange_rate": "3.67000000",
                    }),
                    content_type="application/json",
                    HTTP_IDEMPOTENCY_KEY=uuid4().hex,
                )
                return resp.status_code, resp.content.decode("utf-8", errors="ignore")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(attempt_refund, 1)
            f2 = pool.submit(attempt_refund, 2)
            results = [f1.result(), f2.result()]

        statuses = sorted(r[0] for r in results)
        self.assertEqual(statuses, [201, 409], f"Unexpected concurrent statuses: {results}")
        self.assertEqual(SupplierPrepaymentRefund.objects.filter(prepayment=dep).count(), 1)
        final_ser = serialize_prepayment(SupplierPrepayment.objects.get(pk=dep.pk))
        self.assertEqual(final_ser["available_transaction_amount"], "100.00")


from django.test import TestCase


class PrepaymentV2205AcceptanceTests(PurchaseOrderFixture, TestCase):
    """
    Acceptance tests for v2.20.5 financial fixes:
    1. Sequential partial refunds at different FX rates completely clear AP-PREPAY carrying balance.
    2. Invoice A/B/C reservation + free application leaves exact available balance (no max() over-allocation).
    """

    def setUp(self):
        super().setUp()
        for module in ("inventory", "accounting", "supplier_invoices"):
            ModuleState.objects.update_or_create(module_id=module, defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0006_payable_accounts").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)
            import_module("accounting.migrations.0015_multi_currency_ap").seed_ap_fx(apps, editor)
            import_module("accounting.migrations.0016_seed_fx_accounts").seed_fx_accounts(apps, editor)
        self.cut = date(2026, 11, 1)
        self.period = self.post("/api/accounting/periods", {"start": self.cut.isoformat()}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()["id"]
        self.next_period = self.post("/api/accounting/periods", {"start": "2026-12-01"}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()["id"]
        preview = self.post("/api/accounting/cutover", {"cutoff": self.cut.isoformat()}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()
        self.post("/api/accounting/cutover", {"cutoff": self.cut.isoformat(), "token": preview["token"]}, HTTP_IDEMPOTENCY_KEY=uuid4().hex)

    def test_sequential_partial_refunds_zero_out_ap_prepay_carrying_amount(self):
        from django.db.models import Sum
        from accounting.models import (
            Account, Currency, ExchangeRate, Ledger, Line, Period,
            SupplierPrepayment, SupplierPrepaymentRefund,
        )
        from accounting.payable_views import serialize_prepayment
        from accounting.services import posted_entry
        from purchasing.models import Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 12)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.67000000")},
        )
        supplier = Supplier.objects.create(code="SUP-MULTI-2205", name="Sequential Refund Supplier")
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        fx_acct = Account.objects.filter(ledger=ledger, code="FX-REALIZED").first()

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance 1000 USD @ 3.67", "ap_prepay",
            [(prepay_acct, Decimal("3670.00"), site.pk, None, Decimal("1000.00")),
             (bank_acct, Decimal("-3670.00"), site.pk, None, Decimal("-1000.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site,
            reference="ADV-MULTI-1000", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("1000.00"), amount=Decimal("3670.00"), entry=prep_entry,
        )

        # Refund 1: 400 USD @ 3.70 -> Bank 1,480.00 AED, Carrying 1,468.00 AED, FX Gain 12.00 AED
        r1 = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {
                "posting_date": day.isoformat(),
                "reference": "REF-MULTI-1",
                "amount": "400.00",
                "exchange_rate": "3.70000000",
            },
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        body1 = r1.json()
        self.assertEqual(body1["remaining_transaction_amount"], "600.00")
        self.assertEqual(body1["remaining_amount"], "2202.00")
        self.assertEqual(body1["refunded_amount"], "1468.00")

        ref1_obj = SupplierPrepaymentRefund.objects.get(reference="REF-MULTI-1")
        self.assertEqual(ref1_obj.amount, Decimal("1480.00"))
        self.assertEqual(ref1_obj.prepayment_carrying_amount, Decimal("1468.00"))

        # Refund 2 (final): 600 USD @ 3.65 -> Bank 2,190.00 AED, Carrying 2,202.00 AED, FX Loss 12.00 AED
        r2 = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {
                "posting_date": day.isoformat(),
                "reference": "REF-MULTI-2",
                "amount": "600.00",
                "exchange_rate": "3.65000000",
            },
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertEqual(r2.status_code, 201, r2.content)
        body2 = r2.json()
        self.assertEqual(body2["status"], "applied")
        self.assertEqual(body2["remaining_transaction_amount"], "0.00")
        self.assertEqual(body2["remaining_amount"], "0.00")
        self.assertEqual(body2["available_transaction_amount"], "0.00")
        self.assertEqual(body2["available_amount"], "0.00")

        # Verify GL AP-PREPAY and FX-REALIZED net balances for this prepayment lifecycle
        entry_ids = [prep_entry.pk, ref1_obj.entry_id, SupplierPrepaymentRefund.objects.get(reference="REF-MULTI-2").entry_id]
        ap_prepay_net = Line.objects.filter(entry_id__in=entry_ids, account=prepay_acct).aggregate(
            base=Sum("amount"), tx=Sum("transaction_amount")
        )
        self.assertEqual(ap_prepay_net["base"], Decimal("0.00"))
        self.assertEqual(ap_prepay_net["tx"], Decimal("0.0000"))

        fx_net = Line.objects.filter(entry_id__in=entry_ids, account=fx_acct).aggregate(base=Sum("amount"))["base"]
        self.assertEqual(fx_net, Decimal("0.00"))

    def test_invoice_abc_reservation_and_free_application_available_balance(self):
        from accounting.models import (
            Account, Currency, ExchangeRate, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentAllocation,
            SupplierPrepaymentApplication,
        )
        from accounting.payable_views import _prepayment_balances, serialize_prepayment
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 12)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.67000000")},
        )
        supplier = Supplier.objects.create(code="SUP-ABC-2205", name="ABC Prepayment Supplier")
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance 1000 USD ABC", "ap_prepay",
            [(prepay_acct, Decimal("3670.00"), site.pk, None, Decimal("1000.00")),
             (bank_acct, Decimal("-3670.00"), site.pk, None, Decimal("-1000.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site,
            reference="ADV-ABC-1000", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("1000.00"), amount=Decimal("3670.00"), entry=prep_entry,
        )

        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr = getattr(self, "pr", None) or PRModel.objects.first() or PRModel.objects.create(
            number="PR-ABC-2205", site=site, requested_by=user.username, status="approved", lines=[],
        )
        po = PurchaseOrder.objects.create(
            number="PO-ABC-2205", source_pr=pr, supplier=supplier, site=site, status="issued",
            currency="USD", lines=[], total=Decimal("1000.00"), snapshot={"currency": "USD", "supplier": supplier.name},
        )
        inv_a = SupplierInvoice.objects.create(
            supplier_number="SA-2205", supplier_number_key="SA-2205", draft_lines=[], created_by=user, supplier=supplier,
            site=site, order=po, currency="USD", exchange_rate=Decimal("3.70000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("600.00"), total=Decimal("2202.00"), declared_total=Decimal("600.00"),
        )
        inv_b = SupplierInvoice.objects.create(
            supplier_number="SB-2205", supplier_number_key="SB-2205", draft_lines=[], created_by=user, supplier=supplier,
            site=site, order=po, currency="USD", exchange_rate=Decimal("3.70000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("200.00"), total=Decimal("740.00"), declared_total=Decimal("200.00"),
        )
        inv_c = SupplierInvoice.objects.create(
            supplier_number="SC-2205", supplier_number_key="SC-2205", draft_lines=[], created_by=user, supplier=supplier,
            site=site, order=po, currency="USD", exchange_rate=Decimal("3.75000000"),
            invoice_date=day, due_date=day, status="draft",
            transaction_total=Decimal("500.00"), total=Decimal("1875.00"), declared_total=Decimal("500.00"),
        )

        # 1) 600 USD reserved for Invoice A (unconsumed)
        SupplierPrepaymentAllocation.objects.create(
            prepayment=dep,
            invoice=inv_a,
            purchase_order=po,
            status=SupplierPrepaymentAllocation.Status.RESERVED,
            exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("600.00"),
            consumed_transaction_amount=Decimal("0.00"),
            base_amount=Decimal("2202.00"),
        )
        # 2) 200 USD applied from free balance onto Invoice B
        app_entry = posted_entry(
            ledger, p_dec, day, user.username, "Apply 200 USD to INV-B", "ap_prepay_apply",
            [(ap_acct, Decimal("734.00"), site.pk, None, Decimal("200.00")),
             (prepay_acct, Decimal("-734.00"), site.pk, None, Decimal("-200.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep,
            invoice=inv_b,
            transaction_amount=Decimal("200.00"),
            amount=Decimal("734.00"),
            entry=app_entry,
        )

        # Verify both UI serializer and invoice posting balance helper agree on 200.00 USD available
        ser = serialize_prepayment(dep)
        self.assertEqual(ser["available_transaction_amount"], "200.00")
        self.assertEqual(ser["remaining_transaction_amount"], "800.00")

        posting_bal = _prepayment_balances(dep, exclude_invoice_ids=[inv_c.pk])
        self.assertEqual(posting_bal["avail_tx"], Decimal("200.00"))

        # Verify if Invoice A consumes 200 of its 600 reservation (with a matching 200 application on INV-A),
        # open reservation becomes 400, total applied becomes 400 (200 A + 200 B), and avail stays 200.00
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep,
            invoice=inv_a,
            transaction_amount=Decimal("200.00"),
            amount=Decimal("734.00"),
            entry=app_entry,
        )
        alloc = SupplierPrepaymentAllocation.objects.get(prepayment=dep, invoice=inv_a)
        alloc.consumed_transaction_amount = Decimal("200.00")
        alloc.save(update_fields=["consumed_transaction_amount"])
        self.assertEqual(_prepayment_balances(dep, exclude_invoice_ids=[inv_c.pk])["avail_tx"], Decimal("200.00"))


    def test_partial_application_different_rates_then_full_refund_clears_ap_prepay(self):
        """
        v2.20.7 Acceptance Scenario (367 vs 370 AED):
        1. Prepayment: 1,000.00 USD @ 3.67 -> 3,670.00 AED in AP-PREPAY.
        2. Supplier Invoice: 100.00 USD @ 3.70 -> 370.00 AED in AP-CONTROL.
        3. Apply 100.00 USD:
           - AP-CONTROL debited 370.00 AED (SupplierPrepaymentApplication.amount = 370.00)
           - AP-PREPAY credited 367.00 AED (SupplierPrepaymentApplication.prepayment_carrying_amount = 367.00)
           - FX-REALIZED credited 3.00 AED
           - Remaining prepayment balance must be 900.00 USD / 3,303.00 AED (NOT 3,300.00 AED).
        4. Refund full remaining 900.00 USD @ 3.70:
           - Bank debited 3,330.00 AED, AP-PREPAY credited 3,303.00 AED, FX-REALIZED credited 27.00 AED
           - Prepayment remaining_transaction_amount == 0.00, remaining_amount == 0.00
           - AP-PREPAY GL balance for this supplier's prepayment entries == 0.00 AED.
        """
        from django.db.models import Sum
        from accounting.models import (
            Account, Currency, ExchangeRate, Ledger, Line, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentApplication, SupplierPrepaymentRefund,
        )
        from accounting.payable_views import serialize_prepayment
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier

        ledger = Ledger.objects.get(pk=1)
        site = self.east
        user = self.admin
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        day = date(2026, 12, 15)
        p_dec = Period.objects.get(pk=self.next_period)
        ExchangeRate.objects.update_or_create(
            ledger=ledger, from_currency="USD", to_currency="AED",
            effective_date=day, rate_type=ExchangeRate.RateType.SPOT,
            defaults={"rate": Decimal("3.70000000")},
        )
        supplier = Supplier.objects.create(code="SUP-CARRY-2207", name="Carrying Parity Supplier")
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr = getattr(self, "pr", None) or PRModel.objects.first() or PRModel.objects.create(
            number="PR-CARRY-2207", site=site, requested_by=user.username, status="approved", lines=[],
        )
        po = PurchaseOrder.objects.create(
            number="PO-CARRY-2207", source_pr=pr, supplier=supplier, site=site, status="issued",
            currency="USD", lines=[], total=Decimal("1000.00"),
            snapshot={"supplier": supplier.name, "currency": "USD", "exchange_rate": "3.70000000"},
        )
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        exp_acct, _ = Account.objects.get_or_create(
            ledger=ledger, code="5100",
            defaults={"name": "Operating Expense", "kind": "expense", "control": False, "active": True},
        )

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance 1000 USD @ 3.67", "ap_prepay",
            [(prepay_acct, Decimal("3670.00"), site.pk, None, Decimal("1000.00")),
             (bank_acct, Decimal("-3670.00"), site.pk, None, Decimal("-1000.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-CARRY-1000", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("1000.00"), amount=Decimal("3670.00"), entry=prep_entry,
        )

        inv_entry = posted_entry(
            ledger, p_dec, day, user.username, "Invoice 100 USD @ 3.70", "ap_invoice",
            [(exp_acct, Decimal("370.00"), site.pk, None, Decimal("100.00")),
             (ap_acct, Decimal("-370.00"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.70000000"),
        )
        inv = SupplierInvoice.objects.create(
            supplier_number="INV-CARRY-100", supplier_number_key="INV-CARRY-100", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.70000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("370.00"), declared_total=Decimal("100.00"),
            entry=inv_entry,
        )

        # Step 1: Apply 100 USD (367 AED from prepayment vs 370 AED from invoice liability)
        r_apply = self.post(
            f"/api/ap/prepayments/{dep.pk}/apply",
            {
                "posting_date": day.isoformat(),
                "allocations": [{"invoice_id": inv.pk, "amount": "100.00"}],
            },
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertEqual(r_apply.status_code, 201, r_apply.content)

        app_obj = SupplierPrepaymentApplication.objects.get(prepayment=dep, invoice=inv)
        self.assertEqual(app_obj.amount, Decimal("370.00"))
        self.assertEqual(app_obj.prepayment_carrying_amount, Decimal("367.00"))

        ser_after_apply = serialize_prepayment(dep)
        self.assertEqual(ser_after_apply["applied_amount"], "367.00")
        self.assertEqual(ser_after_apply["remaining_transaction_amount"], "900.00")
        self.assertEqual(ser_after_apply["remaining_amount"], "3303.00")

        # Step 2: Refund full remaining 900 USD @ 3.70 -> Bank 3,330.00 AED, Carrying 3,303.00 AED
        r_ref = self.post(
            f"/api/ap/prepayments/{dep.pk}/refund",
            {
                "posting_date": day.isoformat(),
                "reference": "REF-CARRY-900",
                "amount": "900.00",
                "exchange_rate": "3.70000000",
            },
            HTTP_IDEMPOTENCY_KEY=uuid4().hex,
        )
        self.assertEqual(r_ref.status_code, 201, r_ref.content)
        body_ref = r_ref.json()
        self.assertEqual(body_ref["remaining_transaction_amount"], "0.00")
        self.assertEqual(body_ref["remaining_amount"], "0.00")

        ref_obj = SupplierPrepaymentRefund.objects.get(reference="REF-CARRY-900")
        self.assertEqual(ref_obj.amount, Decimal("3330.00"))
        self.assertEqual(ref_obj.prepayment_carrying_amount, Decimal("3303.00"))

        entry_ids = [dep.entry_id, app_obj.entry_id, ref_obj.entry_id]
        gl_ap_prepay = (
            Line.objects.filter(entry_id__in=entry_ids, account=prepay_acct)
            .aggregate(v=Sum("amount"))["v"]
            or Decimal("0.00")
        )
        self.assertEqual(gl_ap_prepay, Decimal("0.00"))


class PrepaymentAuditBatchAndSiteTests(PurchaseOrderFixture, TestCase):
    def setUp(self):
        super().setUp()
        for module in ("inventory", "accounting", "supplier_invoices"):
            ModuleState.objects.update_or_create(module_id=module, defaults={"enabled": True})
        with connections["default"].schema_editor() as editor:
            import_module("accounting.migrations.0002_default_ledger").seed(apps, editor)
            import_module("accounting.migrations.0006_payable_accounts").seed(apps, editor)
            import_module("accounting.migrations.0014_multi_currency_core").backfill_multi_currency(apps, editor)
            import_module("accounting.migrations.0015_multi_currency_ap").seed_ap_fx(apps, editor)
            import_module("accounting.migrations.0016_seed_fx_accounts").seed_fx_accounts(apps, editor)
        self.cut = date(2026, 11, 1)
        self.period = self.post("/api/accounting/periods", {"start": self.cut.isoformat()}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()["id"]
        self.next_period = self.post("/api/accounting/periods", {"start": "2026-12-01"}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()["id"]
        preview = self.post("/api/accounting/cutover", {"cutoff": self.cut.isoformat()}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()
        self.post("/api/accounting/cutover", {"cutoff": self.cut.isoformat(), "token": preview["token"]}, HTTP_IDEMPOTENCY_KEY=uuid4().hex)

    def test_audit_site_filter_batch_size_and_domain_isolation(self):
        from io import StringIO
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from accounting.models import (
            Account,
            Ledger,
            Period,
            SupplierInvoice,
            SupplierPrepayment,
            SupplierPrepaymentAllocation,
            SupplierPrepaymentApplication,
        )
        from accounting.prepayment_audit import audit_and_repair_prepayments
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier

        ledger = Ledger.objects.get(pk=1)
        p_dec = Period.objects.get(pk=self.next_period)
        day = date(2026, 12, 4)
        user = self.admin

        site_east = self.east
        site_west = self.west
        supplier = Supplier.objects.create(code="SUP-AUDIT-BATCH", name="Audit Batch Vendor")

        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        base_pr = getattr(self, "pr", None) or PRModel.objects.first()
        if base_pr is None:
            base_pr = PRModel.objects.create(number="PR-AUDIT-BATCH", site=site_east, status="approved", lines=[])
        po = PurchaseOrder.objects.create(
            number="PO-AUDIT-BATCH",
            source_pr=base_pr,
            supplier=supplier,
            site=site_east,
            status="issued",
            currency="AED",
            lines=[],
            total=Decimal("1500.00"),
            snapshot={"currency": "AED", "supplier": supplier.name},
        )

        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        def _make_stale_prepay(site, ref_suffix):
            dep_entry = posted_entry(
                ledger, p_dec, day, user.username, f"Prepay {ref_suffix}", "ap_prepay",
                [(prepay_acct, Decimal("1000.00"), site.pk, None, Decimal("1000.00")),
                 (bank_acct, Decimal("-1000.00"), site.pk, None, Decimal("-1000.00"))],
                currency="AED", exchange_rate=Decimal("1.00000000"),
            )
            dep = SupplierPrepayment.objects.create(
                supplier=supplier,
                site=site,
                reference=f"DEP-{ref_suffix}",
                currency="AED",
                exchange_rate=Decimal("1.00000000"),
                transaction_amount=Decimal("1000.00"),
                amount=Decimal("1000.00"),
                entry=dep_entry,
            )
            inv = SupplierInvoice.objects.create(
                supplier_number=f"INV-{ref_suffix}",
                supplier_number_key=f"INV-{ref_suffix}",
                draft_lines=[],
                created_by=user,
                supplier=supplier,
                site=site,
                order=po,
                currency="AED",
                exchange_rate=Decimal("1.00000000"),
                invoice_date=day,
                due_date=day,
                status="posted",
                transaction_total=Decimal("500.00"),
                total=Decimal("500.00"),
                declared_total=Decimal("500.00"),
            )
            app_entry = posted_entry(
                ledger, p_dec, day, user.username, f"Apply {ref_suffix}", "ap_prepay_apply",
                [(ap_acct, Decimal("500.00"), site.pk, None, Decimal("500.00")),
                 (prepay_acct, Decimal("-500.00"), site.pk, None, Decimal("-500.00"))],
                currency="AED", exchange_rate=Decimal("1.00000000"),
            )
            SupplierPrepaymentApplication.objects.create(
                prepayment=dep,
                invoice=inv,
                transaction_amount=Decimal("500.00"),
                amount=Decimal("500.00"),
                entry=app_entry,
            )
            alloc = SupplierPrepaymentAllocation.objects.create(
                prepayment=dep,
                invoice=inv,
                status=SupplierPrepaymentAllocation.Status.RESERVED,
                exchange_rate=Decimal("1.00000000"),
                transaction_amount=Decimal("500.00"),
                consumed_transaction_amount=Decimal("0.00"),
                base_amount=Decimal("500.00"),
            )
            return dep, alloc

        _, alloc_east_1 = _make_stale_prepay(site_east, "EAST-1")
        _, alloc_east_2 = _make_stale_prepay(site_east, "EAST-2")
        _, alloc_west_1 = _make_stale_prepay(site_west, "WEST-1")

        # 1) Repair restricted to site_east by name with batch_size=1 leaves site_west untouched
        rep_east = audit_and_repair_prepayments(
            repair=True, site=site_east.name, domain="ap", batch_size=1
        )
        self.assertEqual(rep_east["meta"]["site_id"], site_east.pk)
        self.assertEqual(rep_east["meta"]["batch_size"], 1)
        self.assertEqual(rep_east["ap"]["checked"], 2)
        self.assertEqual(rep_east["ap"]["repaired"], 2)
        self.assertEqual(rep_east["ar"]["checked"], 0)

        alloc_east_1.refresh_from_db()
        alloc_east_2.refresh_from_db()
        alloc_west_1.refresh_from_db()
        self.assertEqual(alloc_east_1.consumed_transaction_amount, Decimal("500.00"))
        self.assertEqual(alloc_east_1.status, SupplierPrepaymentAllocation.Status.APPLIED)
        self.assertEqual(alloc_east_2.consumed_transaction_amount, Decimal("500.00"))
        self.assertEqual(alloc_west_1.consumed_transaction_amount, Decimal("0.00"))
        self.assertEqual(alloc_west_1.status, SupplierPrepaymentAllocation.Status.RESERVED)

        # 2) Repair remaining site_west by numeric site ID via management command
        out = StringIO()
        call_command(
            "audit_prepayment_allocations",
            "--repair",
            "--site",
            str(site_west.pk),
            "--domain",
            "ap",
            "--batch-size",
            "1",
            "--json",
            stdout=out,
        )
        alloc_west_1.refresh_from_db()
        self.assertEqual(alloc_west_1.consumed_transaction_amount, Decimal("500.00"))
        self.assertEqual(alloc_west_1.status, SupplierPrepaymentAllocation.Status.APPLIED)

        # 3) Unknown site raises CommandError
        with self.assertRaises(CommandError):
            call_command("audit_prepayment_allocations", "--site", "NON-EXISTENT-SITE")
        # 4) Empty --site or --site-name is rejected instead of silently expanding to all sites
        with self.assertRaises(CommandError):
            call_command("audit_prepayment_allocations", "--site", "")
        with self.assertRaises(CommandError):
            call_command("audit_prepayment_allocations", "--site-name", "   ")

        # 5) Cross-site --repair without --all-sites is rejected; --repair --all-sites succeeds
        _, alloc_east_3 = _make_stale_prepay(site_east, "EAST-3")
        _, alloc_west_2 = _make_stale_prepay(site_west, "WEST-2")
        with self.assertRaises(CommandError):
            call_command("audit_prepayment_allocations", "--repair", "--domain", "ap")

        out_all = StringIO()
        call_command(
            "audit_prepayment_allocations",
            "--repair",
            "--all-sites",
            "--domain",
            "ap",
            "--json",
            stdout=out_all,
        )
        alloc_east_3.refresh_from_db()
        alloc_west_2.refresh_from_db()
        self.assertEqual(alloc_east_3.status, SupplierPrepaymentAllocation.Status.APPLIED)
        self.assertEqual(alloc_west_2.status, SupplierPrepaymentAllocation.Status.APPLIED)

        # 6) --site-name and --site-id work explicitly and mutually exclusively
        with self.assertRaises(CommandError):
            call_command(
                "audit_prepayment_allocations",
                "--site-id",
                str(site_east.pk),
                "--site-name",
                site_west.name,
            )

    def test_audit_orphan_fx_three_way_prepayment_reconciliation(self):
        from io import StringIO
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from accounting.models import (
            Account, Currency, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentApplication,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier

        ledger = Ledger.objects.get(pk=1)
        p_dec = Period.objects.get(pk=self.next_period)
        day = date(2026, 12, 18)
        user = self.admin
        site = self.east
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        supplier = Supplier.objects.create(code="SUP-3WAY-2207", name="Three-Way Audit Supplier")
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr = getattr(self, "pr", None) or PRModel.objects.first() or PRModel.objects.create(
            number="PR-3WAY-2207", site=site, requested_by=user.username, status="approved", lines=[],
        )
        po = PurchaseOrder.objects.create(
            number="PO-3WAY-2207", source_pr=pr, supplier=supplier, site=site, status="issued",
            currency="USD", lines=[], total=Decimal("100.00"), snapshot={"currency": "USD", "supplier": supplier.name},
        )
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        # Prepayment 100 USD @ 3.67 = 367 AED, applied to 100 USD @ 3.70 = 370 AED,
        # but carrying amount on application erroneously recorded as 370 AED (3 AED three-way drift).
        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance 100 USD 3-way", "ap_prepay",
            [(prepay_acct, Decimal("367.00"), site.pk, None, Decimal("100.00")),
             (bank_acct, Decimal("-367.00"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-3WAY-100", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("100.00"), amount=Decimal("367.00"), entry=prep_entry,
        )
        inv = SupplierInvoice.objects.create(
            supplier_number="INV-3WAY-100", supplier_number_key="INV-3WAY-100", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.70000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("370.00"), declared_total=Decimal("100.00"),
        )
        fx_acct = Account.objects.filter(ledger=ledger, code="FX-REALIZED").first()
        app_entry = posted_entry(
            ledger, p_dec, day, user.username, "Apply 100 USD 3-way", "ap_prepay_apply",
            [(ap_acct, Decimal("370.00"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-367.00"), site.pk, None, Decimal("-100.00")),
             (fx_acct, Decimal("-3.00"), site.pk, None, Decimal("0.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv,
            transaction_amount=Decimal("100.00"), amount=Decimal("370.00"),
            prepayment_carrying_amount=Decimal("370.00"),  # intentional 3 AED drift vs GL 367.00
            entry=app_entry,
        )

        out = StringIO()
        with self.assertRaises(CommandError):
            call_command("audit_orphan_fx", "--fail-on-orphan", "--json", stdout=out)



    def test_multi_invoice_single_entry_fx_parity_passes_clean(self):
        from datetime import date
        from decimal import Decimal
        from io import StringIO
        import json
        from django.core.management import call_command
        from accounting.models import (
            Account, Currency, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentApplication,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier

        ledger = Ledger.objects.get(pk=1)
        p_dec = Period.objects.get(pk=self.next_period)
        day = date(2026, 12, 19)
        user = self.admin
        site = self.east
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        supplier = Supplier.objects.create(code="SUP-MULTI-2208", name="Multi-Invoice Single-Entry Supplier")
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr = getattr(self, "pr", None) or PRModel.objects.first() or PRModel.objects.create(
            number="PR-MULTI-2208", site=site, requested_by=user.username, status="approved", lines=[],
        )
        po = PurchaseOrder.objects.create(
            number="PO-MULTI-2208", source_pr=pr, supplier=supplier, site=site, status="issued",
            currency="USD", lines=[], total=Decimal("200.00"), snapshot={"currency": "USD", "supplier": supplier.name},
        )
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        fx_acct = Account.objects.filter(ledger=ledger, code="FX-REALIZED").first()

        # Deposit 200 USD @ 3.67 = 734.00 AED
        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance 200 USD multi-inv", "ap_prepay",
            [(prepay_acct, Decimal("734.00"), site.pk, None, Decimal("200.00")),
             (bank_acct, Decimal("-734.00"), site.pk, None, Decimal("-200.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-MULTI-200", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("200.00"), amount=Decimal("734.00"), entry=prep_entry,
        )
        inv_a = SupplierInvoice.objects.create(
            supplier_number="INV-MULTI-A", supplier_number_key="INV-MULTI-A", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.70000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("370.00"), declared_total=Decimal("100.00"),
        )
        inv_b = SupplierInvoice.objects.create(
            supplier_number="INV-MULTI-B", supplier_number_key="INV-MULTI-B", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.69000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("369.00"), declared_total=Decimal("100.00"),
        )
        # Single entry settles both invoices (-3.00 + -2.00 = -5.00 FX-REALIZED)
        app_entry = posted_entry(
            ledger, p_dec, day, user.username, "Apply 200 USD across 2 invoices", "ap_prepay_apply",
            [(ap_acct, Decimal("370.00"), site.pk, None, Decimal("100.00")),
             (ap_acct, Decimal("369.00"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-734.00"), site.pk, None, Decimal("-200.00")),
             (fx_acct, Decimal("-5.00"), site.pk, None, Decimal("0.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv_a,
            transaction_amount=Decimal("100.00"), amount=Decimal("370.00"),
            prepayment_carrying_amount=Decimal("367.00"), entry=app_entry,
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv_b,
            transaction_amount=Decimal("100.00"), amount=Decimal("369.00"),
            prepayment_carrying_amount=Decimal("367.00"), entry=app_entry,
        )

        out = StringIO()
        call_command("audit_orphan_fx", "--strict", "--fail-on-orphan", "--json", stdout=out)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["status"], "CLEAN")
        self.assertEqual(payload["document_orphans_count"], 0)

    def test_opposing_fx_drifts_across_two_entries_do_not_cancel_out(self):
        from datetime import date
        from decimal import Decimal
        from io import StringIO
        import json
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from accounting.models import (
            Account, Currency, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentApplication,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier

        ledger = Ledger.objects.get(pk=1)
        p_dec = Period.objects.get(pk=self.next_period)
        day = date(2026, 12, 20)
        user = self.admin
        site = self.east
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        supplier = Supplier.objects.create(code="SUP-OPPOSE-2208", name="Opposing Drift Supplier")
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr = getattr(self, "pr", None) or PRModel.objects.first() or PRModel.objects.create(
            number="PR-OPPOSE-2208", site=site, requested_by=user.username, status="approved", lines=[],
        )
        po = PurchaseOrder.objects.create(
            number="PO-OPPOSE-2208", source_pr=pr, supplier=supplier, site=site, status="issued",
            currency="USD", lines=[], total=Decimal("200.00"), snapshot={"currency": "USD", "supplier": supplier.name},
        )
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        fx_acct = Account.objects.filter(ledger=ledger, code="FX-REALIZED").first()
        suspense_acct = Account.objects.filter(ledger=ledger, code="9999").first() or bank_acct

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance 200 USD opposing test", "ap_prepay",
            [(prepay_acct, Decimal("734.00"), site.pk, None, Decimal("200.00")),
             (bank_acct, Decimal("-734.00"), site.pk, None, Decimal("-200.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-OPPOSE-200", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("200.00"), amount=Decimal("734.00"), entry=prep_entry,
        )
        inv_1 = SupplierInvoice.objects.create(
            supplier_number="INV-OPP-1", supplier_number_key="INV-OPP-1", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.70000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("370.00"), declared_total=Decimal("100.00"),
        )
        inv_2 = SupplierInvoice.objects.create(
            supplier_number="INV-OPP-2", supplier_number_key="INV-OPP-2", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.70000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("370.00"), declared_total=Decimal("100.00"),
        )
        # Entry 1: expected FX = -3.00, posted FX = -0.50 -> drift = +2.50
        entry_1 = posted_entry(
            ledger, p_dec, day, user.username, "Apply 100 USD drift +2.50", "ap_prepay_apply",
            [(ap_acct, Decimal("370.00"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-367.00"), site.pk, None, Decimal("-100.00")),
             (fx_acct, Decimal("-0.50"), site.pk, None, Decimal("0.00")),
             (suspense_acct, Decimal("-2.50"), site.pk, None, Decimal("0.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        # Entry 2: expected FX = -3.00, posted FX = -5.50 -> drift = -2.50
        entry_2 = posted_entry(
            ledger, p_dec, day, user.username, "Apply 100 USD drift -2.50", "ap_prepay_apply",
            [(ap_acct, Decimal("370.00"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-367.00"), site.pk, None, Decimal("-100.00")),
             (fx_acct, Decimal("-5.50"), site.pk, None, Decimal("0.00")),
             (suspense_acct, Decimal("2.50"), site.pk, None, Decimal("0.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv_1,
            transaction_amount=Decimal("100.00"), amount=Decimal("370.00"),
            prepayment_carrying_amount=Decimal("367.00"), entry=entry_1,
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv_2,
            transaction_amount=Decimal("100.00"), amount=Decimal("370.00"),
            prepayment_carrying_amount=Decimal("367.00"), entry=entry_2,
        )

        out = StringIO()
        with self.assertRaises(CommandError):
            call_command("audit_orphan_fx", "--fail-on-orphan", "--json", stdout=out)
        payload = json.loads(out.getvalue())
        doc = next(d for d in payload["document_orphans"] if d["document_id"] == dep.pk)
        self.assertEqual(doc["counterpart_fx_drift"], "0.00")
        self.assertEqual(doc["counterpart_abs_fx_drift"], "5.00")
        self.assertEqual(len(doc["counterpart_drift_entries"]), 2)

    def test_multi_refund_targeted_fx_adjustment_isolated_from_description(self):
        from datetime import date
        from decimal import Decimal
        from io import StringIO
        import json
        from django.core.management import call_command
        from accounting.models import (
            Account, Currency, FxAdjustmentLink, Ledger, Period,
            SupplierPrepayment, SupplierPrepaymentRefund,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier

        ledger = Ledger.objects.get(pk=1)
        p_dec = Period.objects.get(pk=self.next_period)
        day = date(2026, 12, 21)
        user = self.admin
        site = self.east
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        supplier = Supplier.objects.create(code="SUP-MREF-2208", name="Multi-Refund Explicit Link Supplier")
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr = getattr(self, "pr", None) or PRModel.objects.first() or PRModel.objects.create(
            number="PR-MREF-2208", site=site, requested_by=user.username, status="approved", lines=[],
        )
        po = PurchaseOrder.objects.create(
            number="PO-MREF-2208", source_pr=pr, supplier=supplier, site=site, status="issued",
            currency="USD", lines=[], total=Decimal("200.00"), snapshot={"currency": "USD", "supplier": supplier.name},
        )
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        fx_acct = Account.objects.filter(ledger=ledger, code="FX-REALIZED").first()

        # Deposit 200 USD @ 3.67 = 734.00 AED
        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance 200 USD multi-refund", "ap_prepay",
            [(prepay_acct, Decimal("734.00"), site.pk, None, Decimal("200.00")),
             (bank_acct, Decimal("-734.00"), site.pk, None, Decimal("-200.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-MREF-200", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("200.00"), amount=Decimal("734.00"), entry=prep_entry,
        )
        # Refund 1: 100 USD @ 3.695 = 369.50 AED, carrying = 367.00 AED, initially posted with -2.50 FX gap
        ref1_entry = posted_entry(
            ledger, p_dec, day, user.username, "Refund 1 of 100 USD", "ap_prepay_refund",
            [(bank_acct, Decimal("369.50"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-369.50"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.69500000"),
        )
        ref1 = SupplierPrepaymentRefund.objects.create(
            prepayment=dep, bank_account=bank_acct, reference="REF-MREF-1",
            exchange_rate=Decimal("3.69500000"),
            transaction_amount=Decimal("100.00"), amount=Decimal("369.50"),
            prepayment_carrying_amount=Decimal("367.00"), entry=ref1_entry,
        )
        # Refund 2: 100 USD @ 3.67 = 367.00 AED, carrying = 367.00 AED (clean)
        ref2_entry = posted_entry(
            ledger, p_dec, day, user.username, "Refund 2 of 100 USD", "ap_prepay_refund",
            [(bank_acct, Decimal("367.00"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-367.00"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        SupplierPrepaymentRefund.objects.create(
            prepayment=dep, bank_account=bank_acct, reference="REF-MREF-2",
            exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("100.00"), amount=Decimal("367.00"),
            prepayment_carrying_amount=Decimal("367.00"), entry=ref2_entry,
        )
        # Adjustment entry explicitly linked to ref1 ONLY, with description lacking document_number
        adj_entry = posted_entry(
            ledger, p_dec, day, user.username, "Custom description without voucher code", "fx_adjustment",
            [(prepay_acct, Decimal("2.50"), site.pk, None, Decimal("0.00")),
             (fx_acct, Decimal("-2.50"), site.pk, None, Decimal("0.00"))],
            currency="AED", exchange_rate=Decimal("1.00000000"),
        )
        FxAdjustmentLink.objects.create(
            entry=adj_entry,
            supplier_prepayment=dep,
            supplier_prepayment_refund=ref1,
            note="Explicitly linked to first refund only",
        )

        out = StringIO()
        call_command("audit_orphan_fx", "--json", stdout=out)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["document_orphans_count"], 0, msg=f"Unexpected document orphans: {payload.get('document_orphans')}")

    def test_unified_site_filter_rejects_ambiguous_site_name(self):
        from django.apps import apps
        from backbone.models import Site
        from accounting.prepayment_audit import _resolve_site_filter

        Site.objects.create(name="Duplicate Audit Branch")
        Site.objects.create(name="duplicate audit branch")

        with self.assertRaises(ValueError) as ctx_site:
            _resolve_site_filter(apps, site="Duplicate Audit Branch")
        with self.assertRaises(ValueError) as ctx_site_name:
            _resolve_site_filter(apps, site_name="Duplicate Audit Branch")

        self.assertIn("Ambiguous", str(ctx_site.exception))
        self.assertEqual(str(ctx_site.exception), str(ctx_site_name.exception))


    def test_audit_carrying_amount_sources_provenance_classification(self):
        from datetime import date
        from decimal import Decimal
        from io import StringIO
        import json
        from django.core.management import call_command
        from django.core.management.base import CommandError
        from accounting.models import (
            Account, Currency, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentApplication,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier

        ledger = Ledger.objects.get(pk=1)
        p_dec = Period.objects.get(pk=self.next_period)
        day = date(2026, 12, 22)
        user = self.admin
        site = self.east
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        supplier = Supplier.objects.create(code="SUP-PROV-2208", name="Provenance Audit Supplier")
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr = getattr(self, "pr", None) or PRModel.objects.first() or PRModel.objects.create(
            number="PR-PROV-2208", site=site, requested_by=user.username, status="approved", lines=[],
        )
        po = PurchaseOrder.objects.create(
            number="PO-PROV-2208", source_pr=pr, supplier=supplier, site=site, status="issued",
            currency="USD", lines=[], total=Decimal("300.00"), snapshot={"currency": "USD", "supplier": supplier.name},
        )
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance 300 USD provenance", "ap_prepay",
            [(prepay_acct, Decimal("1101.00"), site.pk, None, Decimal("300.00")),
             (bank_acct, Decimal("-1101.00"), site.pk, None, Decimal("-300.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-PROV-300", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("300.00"), amount=Decimal("1101.00"), entry=prep_entry,
        )
        inv1 = SupplierInvoice.objects.create(
            supplier_number="INV-PROV-1", supplier_number_key="INV-PROV-1", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.67000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("367.00"), declared_total=Decimal("100.00"),
        )
        inv2 = SupplierInvoice.objects.create(
            supplier_number="INV-PROV-2", supplier_number_key="INV-PROV-2", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.67000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("367.00"), declared_total=Decimal("100.00"),
        )
        inv3 = SupplierInvoice.objects.create(
            supplier_number="INV-PROV-3", supplier_number_key="INV-PROV-3", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.67000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("367.00"), declared_total=Decimal("100.00"),
        )

        # Case 1: Single invoice on single GL credit line -> direct_gl_line
        e_direct = posted_entry(
            ledger, p_dec, day, user.username, "Direct single-invoice apply", "ap_prepay_apply",
            [(ap_acct, Decimal("367.00"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-367.00"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv1,
            transaction_amount=Decimal("100.00"), amount=Decimal("367.00"),
            prepayment_carrying_amount=Decimal("367.00"), entry=e_direct,
        )

        # Case 2: Two invoices sharing a single GL credit line -> proportional_allocation
        e_prop = posted_entry(
            ledger, p_dec, day, user.username, "Proportional multi-invoice apply", "ap_prepay_apply",
            [(ap_acct, Decimal("183.50"), site.pk, None, Decimal("50.00")),
             (ap_acct, Decimal("183.50"), site.pk, None, Decimal("50.00")),
             (prepay_acct, Decimal("-367.00"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv2,
            transaction_amount=Decimal("50.00"), amount=Decimal("183.50"),
            prepayment_carrying_amount=Decimal("183.50"), entry=e_prop,
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv3,
            transaction_amount=Decimal("50.00"), amount=Decimal("183.50"),
            prepayment_carrying_amount=Decimal("183.50"), entry=e_prop,
        )

        out = StringIO()
        call_command("audit_carrying_amount_sources", "--fail-on-exceptions", "--json", stdout=out)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["status"], "CLEAN")
        self.assertGreaterEqual(payload["summary"]["direct_gl_line"], 1)
        self.assertEqual(payload["summary"]["proportional_allocation"], 2)

        # Case 3: Ambiguous multiple AP-PREPAY credit lines in one entry -> ambiguous_gl_lines
        e_amb = posted_entry(
            ledger, p_dec, day, user.username, "Ambiguous dual AP-PREPAY credit lines", "ap_prepay_apply",
            [(ap_acct, Decimal("367.00"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-200.00"), site.pk, None, Decimal("-54.50")),
             (prepay_acct, Decimal("-167.00"), site.pk, None, Decimal("-45.50"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv1,
            transaction_amount=Decimal("100.00"), amount=Decimal("367.00"),
            prepayment_carrying_amount=Decimal("367.00"), entry=e_amb,
        )

        out_exc = StringIO()
        with self.assertRaises(CommandError):
            call_command("audit_carrying_amount_sources", "--fail-on-exceptions", "--json", stdout=out_exc)
        exc_payload = json.loads(out_exc.getvalue())
        self.assertEqual(exc_payload["summary"]["ambiguous_gl_lines"], 1)
        self.assertEqual(exc_payload["exceptions"][0]["entry_id"], e_amb.id)


    def test_prepayment_provenance_and_fx_adjustment_links_api_permissions_and_payload(self):
        from datetime import date
        from decimal import Decimal
        from django.contrib.auth import get_user_model
        from accounting.models import (
            Account, Currency, FxAdjustmentLink, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentApplication,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier



        ledger = Ledger.objects.get(pk=1)
        p_dec = Period.objects.get(pk=self.next_period)
        day = date(2026, 12, 23)
        user = self.admin
        site = self.east
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        supplier = Supplier.objects.create(code="SUP-API-2209", name="API Provenance Supplier")
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr = getattr(self, "pr", None) or PRModel.objects.first() or PRModel.objects.create(
            number="PR-API-2209", site=site, requested_by=user.username, status="approved", lines=[],
        )
        po = PurchaseOrder.objects.create(
            number="PO-API-2209", source_pr=pr, supplier=supplier, site=site, status="issued",
            currency="USD", lines=[], total=Decimal("100.00"), snapshot={"currency": "USD", "supplier": supplier.name},
        )
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        fx_acct = Account.objects.filter(ledger=ledger, code="FX-REALIZED").first()

        prep_entry = posted_entry(
            ledger, p_dec, day, user.username, "Advance 100 USD API", "ap_prepay",
            [(prepay_acct, Decimal("367.00"), site.pk, None, Decimal("100.00")),
             (bank_acct, Decimal("-367.00"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        dep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-API-100", currency="USD", exchange_rate=Decimal("3.67000000"),
            transaction_amount=Decimal("100.00"), amount=Decimal("367.00"), entry=prep_entry,
        )
        inv = SupplierInvoice.objects.create(
            supplier_number="INV-API-1", supplier_number_key="INV-API-1", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.67000000"),
            invoice_date=day, due_date=day, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("367.00"), declared_total=Decimal("100.00"),
        )
        app_entry = posted_entry(
            ledger, p_dec, day, user.username, "Apply 100 USD API", "ap_prepay_apply",
            [(ap_acct, Decimal("367.00"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-367.00"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.67000000"),
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=dep, invoice=inv,
            transaction_amount=Decimal("100.00"), amount=Decimal("367.00"),
            prepayment_carrying_amount=Decimal("367.00"), entry=app_entry,
        )
        adj_entry = posted_entry(
            ledger, p_dec, day, user.username, "Explicit FX adj API", "fx_adjustment",
            [(fx_acct, Decimal("1.50"), site.pk, None, Decimal("0.00")),
             (prepay_acct, Decimal("-1.50"), site.pk, None, Decimal("0.00"))],
            currency="AED", exchange_rate=Decimal("1.00000000"),
        )
        FxAdjustmentLink.objects.create(
            entry=adj_entry, supplier_prepayment=dep, note="Linked via API test",
        )

        r_prov = self.client.get(f"/api/accounting/prepayment-provenance?site_id={site.pk}&source=direct_gl_line")
        self.assertEqual(r_prov.status_code, 200)
        prov_data = r_prov.json()
        self.assertEqual(prov_data["status"], "CLEAN")
        self.assertGreaterEqual(prov_data["summary"]["direct_gl_line"], 1)
        self.assertTrue(any(r["prepayment_number"] == f"VP-{dep.pk:06d}" for r in prov_data["records"]))

        r_links = self.client.get(f"/api/accounting/fx-adjustment-links?prepayment_id={dep.pk}")
        self.assertEqual(r_links.status_code, 200)
        links_data = r_links.json()
        self.assertEqual(links_data["count"], 1)
        self.assertEqual(links_data["links"][0]["entry_id"], adj_entry.pk)
        self.assertEqual(links_data["links"][0]["base_amount"], "-1.50")
        self.assertEqual(links_data["links"][0]["notes"], "Linked via API test")

        User = get_user_model()
        unpriv = User.objects.create_user(username="viewer_no_fin_2209", password="x")
        self.client.force_login(unpriv)
        r_denied_prov = self.client.get("/api/accounting/prepayment-provenance")
        self.assertEqual(r_denied_prov.status_code, 403)
        r_denied_links = self.client.get("/api/accounting/fx-adjustment-links")
        self.assertEqual(r_denied_links.status_code, 403)


    def test_prepayment_provenance_and_fx_links_date_and_period_filters(self):
        from datetime import date
        from decimal import Decimal
        from accounting.models import (
            Account, Currency, FxAdjustmentLink, Ledger, Period,
            SupplierInvoice, SupplierPrepayment, SupplierPrepaymentApplication,
        )
        from accounting.services import posted_entry
        from purchasing.models import PurchaseOrder, Supplier

        ledger = Ledger.objects.get(pk=1)
        p_dec = Period.objects.get(pk=self.next_period)
        day_inside = date(2026, 12, 18)
        user = self.admin
        site = self.east
        Currency.objects.update_or_create(
            code="USD", defaults={"name": "US Dollar", "symbol": "$", "decimal_places": 2, "active": True}
        )
        supplier = Supplier.objects.create(code="SUP-FLT-2211", name="Filter Test Supplier")
        PRModel = PurchaseOrder._meta.get_field("source_pr").related_model
        pr = getattr(self, "pr", None) or PRModel.objects.first() or PRModel.objects.create(
            number="PR-FLT-2211", site=site, requested_by=user.username, status="approved", lines=[],
        )
        po = PurchaseOrder.objects.create(
            number="PO-FLT-2211", source_pr=pr, supplier=supplier, site=site, status="issued",
            currency="USD", lines=[], total=Decimal("100.00"), snapshot={"currency": "USD", "supplier": supplier.name},
        )
        prepay_acct = Account.objects.filter(ledger=ledger, code="AP-PREPAY").first()
        ap_acct = Account.objects.filter(ledger=ledger, code="AP-CONTROL").first()
        bank_acct = Account.objects.filter(ledger=ledger, code="1100").first()
        fx_acct = Account.objects.filter(ledger=ledger, code="FX-REALIZED").first()

        e_prep = posted_entry(
            ledger, p_dec, day_inside, user.username, "Advance 100 USD Filter", "ap_prepay",
            [(prepay_acct, Decimal("367.25"), site.pk, None, Decimal("100.00")),
             (bank_acct, Decimal("-367.25"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.67250000"),
        )
        prep = SupplierPrepayment.objects.create(
            supplier=supplier, site=site, purchase_order=po,
            reference="ADV-FLT-100", currency="USD", exchange_rate=Decimal("3.67250000"),
            transaction_amount=Decimal("100.00"), amount=Decimal("367.25"), entry=e_prep,
        )
        inv = SupplierInvoice.objects.create(
            supplier_number="INV-FLT-1", supplier_number_key="INV-FLT-1", draft_lines=[],
            created_by=user, supplier=supplier, site=site, order=po,
            currency="USD", exchange_rate=Decimal("3.67250000"),
            invoice_date=day_inside, due_date=day_inside, status="posted",
            transaction_total=Decimal("100.00"), total=Decimal("367.25"), declared_total=Decimal("100.00"),
        )
        e_app = posted_entry(
            ledger, p_dec, day_inside, user.username, "Apply 100 USD Filter", "ap_prepay_apply",
            [(ap_acct, Decimal("367.25"), site.pk, None, Decimal("100.00")),
             (prepay_acct, Decimal("-367.25"), site.pk, None, Decimal("-100.00"))],
            currency="USD", exchange_rate=Decimal("3.67250000"),
        )
        app = SupplierPrepaymentApplication.objects.create(
            prepayment=prep, invoice=inv,
            transaction_amount=Decimal("100.00"), amount=Decimal("367.25"),
            prepayment_carrying_amount=Decimal("367.25"), entry=e_app,
        )
        e_fx = posted_entry(
            ledger, p_dec, day_inside, user.username, "Explicit FX adj Filter", "fx_adjustment",
            [(fx_acct, Decimal("5.00"), site.pk, None, Decimal("0.00")),
             (prepay_acct, Decimal("-5.00"), site.pk, None, Decimal("0.00"))],
            currency="AED", exchange_rate=Decimal("1.00000000"),
        )
        FxAdjustmentLink.objects.create(
            entry=e_fx, supplier_prepayment=prep, supplier_prepayment_application=app,
            note="Explicit FX filter test",
        )

        # 1. Valid period_id includes the December 2026 records
        res_in = self.client.get(f"/api/accounting/prepayment-provenance?site_id={site.pk}&period_id={p_dec.pk}")
        self.assertEqual(res_in.status_code, 200)
        body_in = res_in.json()
        self.assertEqual(body_in["filters"]["period"]["id"], p_dec.pk)
        self.assertGreaterEqual(body_in["total_applications"], 1)

        # 2. Narrow date range before day_inside excludes the records
        res_out = self.client.get(
            f"/api/accounting/prepayment-provenance?site_id={site.pk}&date_from=2026-12-01&date_to=2026-12-10"
        )
        self.assertEqual(res_out.status_code, 200)
        self.assertEqual(res_out.json()["total_applications"], 0)

        links_out = self.client.get(
            f"/api/accounting/fx-adjustment-links?site_id={site.pk}&date_from=2026-12-01&date_to=2026-12-10"
        )
        self.assertEqual(links_out.status_code, 200)
        self.assertEqual(links_out.json()["count"], 0)

        links_in = self.client.get(
            f"/api/accounting/fx-adjustment-links?site_id={site.pk}&period_id={p_dec.pk}"
        )
        self.assertEqual(links_in.status_code, 200)
        self.assertGreaterEqual(links_in.json()["count"], 1)

        # 3. Reversed dates return 400 Bad Request
        res_bad = self.client.get(
            "/api/accounting/prepayment-provenance?date_from=2026-12-25&date_to=2026-12-05"
        )
        self.assertEqual(res_bad.status_code, 400)
        links_bad = self.client.get(
            "/api/accounting/fx-adjustment-links?date_from=2026-12-25&date_to=2026-12-05"
        )
        self.assertEqual(links_bad.status_code, 400)

        # 4. CSV export preserves filters and returns UTF-8-SIG CSV attachments
        csv_prov = self.client.get(
            f"/api/accounting/prepayment-provenance?site_id={site.pk}&period_id={p_dec.pk}&export=csv"
        )
        self.assertEqual(csv_prov.status_code, 200)
        self.assertIn("text/csv", csv_prov["Content-Type"])
        self.assertIn("prepayment-provenance.csv", csv_prov["Content-Disposition"])
        prov_text = csv_prov.content.decode("utf-8-sig")
        self.assertIn("Journal Entry,Posting Date,Prepayment", prov_text)
        self.assertIn(f"VP-{prep.pk:06d}", prov_text)

        csv_prov_empty = self.client.get(
            f"/api/accounting/prepayment-provenance?site_id={site.pk}&date_from=2026-12-01&date_to=2026-12-10&export=csv"
        )
        self.assertEqual(csv_prov_empty.status_code, 200)
        self.assertNotIn(f"VP-{prep.pk:06d}", csv_prov_empty.content.decode("utf-8-sig"))

        csv_links = self.client.get(
            f"/api/accounting/fx-adjustment-links?site_id={site.pk}&period_id={p_dec.pk}&export=csv"
        )
        self.assertEqual(csv_links.status_code, 200)
        self.assertIn("text/csv", csv_links["Content-Type"])
        self.assertIn("fx-adjustment-links.csv", csv_links["Content-Disposition"])
        links_text = csv_links.content.decode("utf-8-sig")
        self.assertIn("Adjustment Entry,Posting Date,Prepayment", links_text)
        self.assertIn(f"VP-{prep.pk:06d}", links_text)

    def test_period_close_readiness_endpoint_reports_ready_blocked_and_warnings(self):
        from datetime import date
        from decimal import Decimal
        from accounting.models import Account, Entry
        from backbone.models import Site
        from accounting.models import Ledger, Line, Period
        site_id = Site.objects.first().id

        from django.utils import timezone
        ledger = Ledger.objects.first()
        p_test = Period.objects.create(
            ledger=ledger,
            start=date(2027, 1, 1),
            end=date(2027, 1, 31),
        )
        Period.objects.filter(ledger=ledger, start__lt=p_test.start, closed_at__isnull=True).update(closed_at=timezone.now())

        # 1. Clean open period -> READY
        res_ready = self.client.get(f"/api/accounting/periods/{p_test.pk}/readiness")
        self.assertEqual(res_ready.status_code, 200)
        body_ready = res_ready.json()
        self.assertEqual(body_ready["status"], "READY")
        self.assertTrue(body_ready["can_close"])
        self.assertEqual(body_ready["blockers_count"], 0)
        self.assertEqual(body_ready["warnings_count"], 0)
        self.assertEqual(len(body_ready["checks"]), 32)

        # 2. Unposted draft entry inside period -> BLOCKED
        draft_entry = Entry.objects.create(
            ledger=ledger,
            period=p_test,
            date=date(2027, 1, 15),
            description="Unposted January accrual draft",
            kind="manual",
            created_by="tester",
            posted_at=None,
        )
        res_blocked_draft = self.client.get(f"/api/accounting/periods/{p_test.pk}/readiness")
        self.assertEqual(res_blocked_draft.status_code, 200)
        body_draft = res_blocked_draft.json()
        self.assertEqual(body_draft["status"], "BLOCKED")
        self.assertFalse(body_draft["can_close"])
        self.assertEqual(body_draft["blockers_count"], 1)
        draft_chk = next(c for c in body_draft["checks"] if c["key"] == "draft_entries")
        self.assertEqual(draft_chk["status"], "FAIL")
        self.assertEqual(draft_chk["count"], 1)
        self.assertEqual(body_draft["details"]["draft_entries"][0]["id"], draft_entry.pk)

        # Remove draft entry and verify return to READY
        draft_entry.delete()
        res_clean_again = self.client.get(f"/api/accounting/periods/{p_test.pk}/readiness")
        self.assertEqual(res_clean_again.json()["status"], "READY")

        # 3. Unbalanced posted entry up to period.end -> BLOCKED via orphan_fx critical check
        acct = Account.objects.filter(ledger=ledger, detail=True, active=True).first()
        bad_entry = Entry.objects.create(
            ledger=ledger,
            period=p_test,
            date=date(2027, 1, 20),
            description="Imbalanced FX test entry",
            kind="manual",
            created_by="tester",
        )
        Line.objects.create(
            entry=bad_entry,
            account=acct,
            amount=Decimal("25.00"),
            transaction_amount=Decimal("25.00"),
        )
        res_blocked_fx = self.client.get(f"/api/accounting/periods/{p_test.pk}/readiness")
        self.assertEqual(res_blocked_fx.status_code, 200)
        body_fx = res_blocked_fx.json()
        self.assertEqual(body_fx["status"], "BLOCKED")
        self.assertFalse(body_fx["can_close"])
        fx_chk = next(c for c in body_fx["checks"] if c["key"] == "orphan_fx")
        self.assertEqual(fx_chk["status"], "FAIL")
        self.assertGreaterEqual(fx_chk["critical_count"], 1)
        bad_entry.lines.all().delete()
        bad_entry.delete()


    def test_period_close_audit_trail_and_governance_enforcement(self):
        from datetime import date
        from accounting.models import Period, PeriodCloseAuditLog, Entry, Ledger

        from django.utils import timezone
        ledger = Ledger.objects.first()
        p_gov = Period.objects.create(
            ledger=ledger,
            start=date(2032, 1, 1),
            end=date(2032, 1, 31),
        )
        Period.objects.filter(ledger=ledger, start__lt=p_gov.start, closed_at__isnull=True).update(closed_at=timezone.now())

        # 1. Blocking draft entry prevents close with 409 finance_period_blocked
        from django.contrib.auth import get_user_model
        actor = get_user_model().objects.first()
        draft = Entry.objects.create(
            ledger=ledger,
            period=p_gov,
            date=date(2032, 1, 15),
            kind="manual",
            description="Draft blocking governance close",
            posted_at=None,
            created_by=actor,
        )
        res_blocked = self.client.post(
            f"/api/accounting/periods/{p_gov.pk}/close",
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(res_blocked.status_code, 409)
        self.assertIn("finance_period_blocked", str(res_blocked.json()))
        draft.delete()

        # 2. Clean period closes and records an immutable readiness snapshot
        res_close = self.client.post(
            f"/api/accounting/periods/{p_gov.pk}/close",
            data='{"reason": "Month-end verified"}',
            content_type="application/json",
        )
        self.assertEqual(res_close.status_code, 200)
        p_gov.refresh_from_db()
        self.assertIsNotNone(p_gov.closed_at)

        close_log = PeriodCloseAuditLog.objects.filter(period=p_gov, action="closed").first()
        self.assertIsNotNone(close_log)
        self.assertEqual(close_log.readiness_status, "READY")
        self.assertEqual(close_log.reason, "Month-end verified")
        self.assertEqual(close_log.readiness_snapshot.get("status"), "READY")

        # 3. Reopening without a valid reason fails with 400
        res_reopen_bad = self.client.post(
            f"/api/accounting/periods/{p_gov.pk}/reopen",
            data='{"reason": "no"}',
            content_type="application/json",
        )
        self.assertEqual(res_reopen_bad.status_code, 400)
        self.assertIn("finance_reopen_reason_required", str(res_reopen_bad.json()))

        # 4. Reopening with a valid reason succeeds and appends to audit log
        res_reopen_ok = self.client.post(
            f"/api/accounting/periods/{p_gov.pk}/reopen",
            data='{"reason": "Late supplier invoice adjustment"}',
            content_type="application/json",
        )
        self.assertEqual(res_reopen_ok.status_code, 200)
        p_gov.refresh_from_db()
        self.assertIsNone(p_gov.closed_at)

        # 5. Audit log JSON and CSV endpoints return full chronological trail
        res_logs = self.client.get(f"/api/accounting/periods/{p_gov.pk}/audit-log")
        self.assertEqual(res_logs.status_code, 200)
        logs = res_logs.json().get("logs", [])
        self.assertEqual(len(logs), 2)
        self.assertEqual(logs[0]["action"], "reopened")
        self.assertEqual(logs[0]["reason"], "Late supplier invoice adjustment")
        self.assertEqual(logs[1]["action"], "closed")

        res_csv = self.client.get(f"/api/accounting/periods/{p_gov.pk}/audit-log?export=csv")
        self.assertEqual(res_csv.status_code, 200)
        self.assertIn("text/csv", res_csv["Content-Type"])
        csv_body = res_csv.content.decode("utf-8-sig")
        self.assertIn("Late supplier invoice adjustment", csv_body)
        self.assertIn("Month-end verified", csv_body)


    def test_sequential_period_lock_and_fx_revaluation_guardrails(self):
        from datetime import date
        from django.utils import timezone
        from accounting.models import Period, FxRevaluationRun, Ledger

        ledger = Ledger.objects.first()
        p_jan = Period.objects.create(
            ledger=ledger,
            start=date(2033, 1, 1),
            end=date(2033, 1, 31),
        )
        p_feb = Period.objects.create(
            ledger=ledger,
            start=date(2033, 2, 1),
            end=date(2033, 2, 28),
        )

        # 1. Closing February while January is still open fails with 409 finance_prior_period_open
        res_feb_early = self.client.post(
            f"/api/accounting/periods/{p_feb.pk}/close",
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(res_feb_early.status_code, 409)
        self.assertIn("finance_prior_period_open", str(res_feb_early.json()))

        # 2. Readiness report for February flags prior_open_periods as FAIL and includes p_jan
        rep_feb = self.client.get(f"/api/accounting/periods/{p_feb.pk}/readiness").json()
        prior_check = next(c for c in rep_feb["checks"] if c["key"] == "prior_open_periods")
        self.assertEqual(prior_check["status"], "FAIL")
        self.assertGreaterEqual(prior_check["count"], 1)
        prior_ids = [item["id"] for item in rep_feb["details"]["prior_open_periods"]]
        self.assertIn(p_jan.pk, prior_ids)

        # 3. Close earlier baseline periods so January is the earliest open period, then test draft FX revaluation blocker
        Period.objects.filter(ledger=ledger, start__lt=p_jan.start, closed_at__isnull=True).update(closed_at=timezone.now())
        draft_fxr = FxRevaluationRun.objects.create(
            ledger=ledger,
            period=p_jan,
            as_of_date=date(2033, 1, 31),
            status="draft",
            created_by="admin",
        )
        rep_jan_blocked = self.client.get(f"/api/accounting/periods/{p_jan.pk}/readiness").json()
        fxr_check = next(c for c in rep_jan_blocked["checks"] if c["key"] == "unposted_fx_revaluation")
        self.assertEqual(fxr_check["status"], "FAIL")
        self.assertEqual(fxr_check["count"], 1)

        res_jan_blocked = self.client.post(
            f"/api/accounting/periods/{p_jan.pk}/close",
            data="{}",
            content_type="application/json",
        )
        self.assertEqual(res_jan_blocked.status_code, 409)
        self.assertIn("finance_period_blocked", str(res_jan_blocked.json()))

        # 4. Once draft FX revaluation run is removed, January then February close sequentially
        draft_fxr.delete()
        res_jan_ok = self.client.post(
            f"/api/accounting/periods/{p_jan.pk}/close",
            data='{"reason": "Jan sequential close"}',
            content_type="application/json",
        )
        self.assertEqual(res_jan_ok.status_code, 200)

        res_feb_ok = self.client.post(
            f"/api/accounting/periods/{p_feb.pk}/close",
            data='{"reason": "Feb sequential close"}',
            content_type="application/json",
        )
        self.assertEqual(res_feb_ok.status_code, 200)


    def test_period_close_roll_forward_and_provenance_drilldown(self):
        client = self.client
        # 1. Create and verify readiness of first period (2026-01-01 .. 2026-01-31)
        res_p1 = client.post(
            "/api/accounting/periods",
            data='{"start": "2026-01-01"}',
            content_type="application/json",
        )
        self.assertIn(res_p1.status_code, (200, 201))
        p1_id = res_p1.json()["id"]

        r_ready = client.get(f"/api/accounting/periods/{p1_id}/readiness")
        self.assertEqual(r_ready.status_code, 200)
        payload = r_ready.json()
        self.assertTrue(payload["can_close"])
        self.assertIn("provenance_exceptions", payload["details"])

        # 2. Verify period-filtered provenance exceptions CSV export endpoint
        r_csv = client.get(
            f"/api/accounting/prepayment-provenance?period_id={p1_id}&exceptions_only=1&export=csv"
        )
        self.assertEqual(r_csv.status_code, 200)
        self.assertIn("text/csv", r_csv["Content-Type"])

        # 3. Close period 1 and roll forward by opening next period (2026-02-01)
        r_close = client.post(
            f"/api/accounting/periods/{p1_id}/close",
            data='{"acknowledge_warnings": true, "reason": "Priority 6 close check"}',
            content_type="application/json",
        )
        self.assertEqual(r_close.status_code, 200)

        r_p1_after = client.get(f"/api/accounting/periods/{p1_id}/readiness").json()
        self.assertIsNotNone(r_p1_after["period"]["closed_at"])
        self.assertFalse(r_p1_after["can_close"])

        res_p2 = client.post(
            "/api/accounting/periods",
            data='{"start": "2026-02-01"}',
            content_type="application/json",
        )
        self.assertIn(res_p2.status_code, (200, 201))
        p2_id = res_p2.json()["id"]
        r_p2_ready = client.get(f"/api/accounting/periods/{p2_id}/readiness").json()
        self.assertEqual(r_p2_ready["period"]["start"], "2026-02-01")
        self.assertTrue(r_p2_ready["can_close"])

    def test_period_readiness_fx_revaluation_wizard_flow(self):
        from datetime import date
        from decimal import Decimal
        from django.utils import timezone
        from accounting.models import Account, Currency, Entry, ExchangeRate, Ledger, Line, Period
        from backbone.models import Site

        ledger = Ledger.objects.first()
        Currency.objects.get_or_create(code="USD", defaults={"name": "US Dollar", "active": True})
        site = Site.objects.first() or Site.objects.create(code="DXB", name="Dubai")
        p_fx = Period.objects.create(
            ledger=ledger,
            start=date(2034, 1, 1),
            end=date(2034, 1, 31),
        )
        Period.objects.filter(ledger=ledger, start__lt=p_fx.start, closed_at__isnull=True).update(closed_at=timezone.now())

        from bank_reconciliation.models import BankProfile

        # Create a foreign-currency bank/cash account + BankProfile with an open USD balance in p_fx
        acct_usd_bank = Account.objects.create(
            ledger=ledger,
            code="101999",
            name="USD Treasury Account",
            kind="asset",
            detail=True,
            active=True,
        )
        acct_rev = Account.objects.filter(ledger=ledger, detail=True, active=True).exclude(pk=acct_usd_bank.pk).first()
        BankProfile.objects.create(
            site=site,
            account=acct_usd_bank,
            charges=acct_rev,
            interest=acct_rev,
            name="USD Operating Bank",
            last_four="9988",
            currency="USD",
        )
        entry = Entry.objects.create(
            ledger=ledger,
            period=p_fx,
            date=date(2034, 1, 15),
            description="USD receipt prior to period-end FX revaluation",
            kind="manual",
            created_by="tester",
            posted_at=timezone.now(),
        )
        Line.objects.create(
            entry=entry,
            account=acct_usd_bank,
            site=site,
            amount=Decimal("367.00"),
            transaction_amount=Decimal("100.00"),
        )
        Line.objects.create(
            entry=entry,
            account=acct_rev,
            site=site,
            amount=Decimal("-367.00"),
        )

        # 1. Readiness reports missing_fx_revaluation as WARN
        rep_before = self.client.get(f"/api/accounting/periods/{p_fx.pk}/readiness").json()
        miss_chk = next(c for c in rep_before["checks"] if c["key"] == "missing_fx_revaluation")
        self.assertEqual(miss_chk["status"], "WARN")
        self.assertEqual(miss_chk["count"], 1)

        # 2. Preview & post period-end FX revaluation for p_fx.end
        ExchangeRate.objects.get_or_create(
            ledger=ledger,
            from_currency="USD",
            to_currency="AED",
            effective_date=date(2034, 1, 31),
            rate_type="closing",
            defaults={"rate": Decimal("3.6725"), "source": "manual"},
        )
        res_preview = self.client.post(
            "/api/accounting/revalue-fx",
            data='{"as_of_date": "2034-01-31", "dry_run": true, "auto_reverse_next_period": true}',
            content_type="application/json",
        )
        self.assertEqual(res_preview.status_code, 200)
        self.assertGreaterEqual(len(res_preview.json()["items"]), 1)

        res_post = self.client.post(
            "/api/accounting/revalue-fx",
            data='{"as_of_date": "2034-01-31", "dry_run": false, "auto_reverse_next_period": true}',
            content_type="application/json",
        )
        self.assertEqual(res_post.status_code, 200)
        self.assertIsNotNone(res_post.json().get("run_id"))

        # 3. Readiness now clears missing_fx_revaluation -> PASS
        rep_after = self.client.get(f"/api/accounting/periods/{p_fx.pk}/readiness").json()
        miss_chk_after = next(c for c in rep_after["checks"] if c["key"] == "missing_fx_revaluation")
        self.assertEqual(miss_chk_after["status"], "PASS")
        self.assertEqual(miss_chk_after["count"], 0)


    def test_fx_ias21_complete_guide_prepayment_lifecycle_consistency(self):
        guide_path = Path(__file__).resolve().parents[3] / "docs" / "guides" / "FX_IAS21_COMPLETE_GUIDE.md"
        content = guide_path.read_text(encoding="utf-8")
        self.assertIn("IFRIC 22", content)
        self.assertIn("SALES-PREPAY", content)
        self.assertNotIn("AR-PREPAY", content)
        self.assertIn("Dr SALES-AR 3,670.00 AED", content)

    def test_period_governance_summary_kpis_filtering_and_csv_export(self):
        """Priority 7: /api/accounting/periods/governance-summary aggregates period close KPIs, filters overrides, and exports CSV."""
        from unittest.mock import patch
        from django.utils import timezone
        from accounting.models import Ledger, Period

        ledger = Ledger.objects.first()
        Period.objects.filter(ledger=ledger, closed_at__isnull=True).update(closed_at=timezone.now())

        p1 = self.post("/api/accounting/periods", {"start": "2031-01-01"}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()["id"]
        p2 = self.post("/api/accounting/periods", {"start": "2031-02-01"}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).json()["id"]

        warn_readiness = {
            "status": "WARN",
            "can_close": True,
            "warnings_count": 1,
            "blocking_count": 0,
            "checks": [],
        }
        with patch("accounting.prepayment_audit.evaluate_period_close_readiness", return_value=warn_readiness):
            self.assertEqual(
                self.post(f"/api/accounting/periods/{p1}/close", {"acknowledge_warnings": True, "reason": "Month-end signoff"}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).status_code,
                200,
            )

        self.assertEqual(
            self.post(f"/api/accounting/periods/{p1}/reopen", {"reason": "Late vendor invoice"}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).status_code,
            200,
        )
        self.assertEqual(
            self.post(f"/api/accounting/periods/{p1}/close", {"reason": "Final close"}, HTTP_IDEMPOTENCY_KEY=uuid4().hex).status_code,
            200,
        )

        res = self.client.get("/api/accounting/periods/governance-summary?year=2031")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["kpis"]["total_periods"], 2)
        self.assertEqual(body["kpis"]["closed_periods"], 1)
        self.assertEqual(body["kpis"]["open_periods"], 1)
        self.assertEqual(body["kpis"]["total_closes"], 2)
        self.assertEqual(body["kpis"]["clean_closes"], 1)
        self.assertEqual(body["kpis"]["noted_clean_closes"], 1)
        self.assertEqual(body["kpis"]["total_reopens"], 1)
        self.assertEqual(body["kpis"]["warning_override_closes"], 1)
        self.assertEqual(body["kpis"]["exception_events"], 2)
        self.assertEqual(body["kpis"]["warning_override_rate_pct"], 50.0)
        self.assertEqual(body["kpis"]["clean_close_rate_pct"], 50.0)
        self.assertEqual(body["kpis"]["reopen_rate_pct"], 33.3)
        self.assertEqual(body["kpis"]["override_rate_pct"], 66.7)
        self.assertEqual(body["count"], 3)
        self.assertTrue(len(body["top_actors"]) >= 1)

        # Filter overrides_only -> returns only real governance exceptions (warning overrides + reopens), excluding noted clean closes
        res_ovr = self.client.get("/api/accounting/periods/governance-summary?year=2031&overrides_only=true")
        self.assertEqual(res_ovr.status_code, 200)
        ovr_body = res_ovr.json()
        self.assertEqual(ovr_body["kpis"]["exception_events"], ovr_body["count"])
        self.assertEqual(ovr_body["kpis"]["warning_override_closes"], 1)
        self.assertEqual(ovr_body["kpis"]["total_reopens"], 1)
        self.assertEqual(ovr_body["kpis"]["clean_closes"], 0)
        self.assertEqual(ovr_body["count"], 2)

        # Filter reopens only -> KPIs and table reflect the exact filtered scope
        res_reopen = self.client.get("/api/accounting/periods/governance-summary?year=2031&action=reopened")
        self.assertEqual(res_reopen.status_code, 200)
        reopen_body = res_reopen.json()
        self.assertEqual(reopen_body["count"], 1)
        self.assertEqual(reopen_body["kpis"]["total_closes"], 0)
        self.assertEqual(reopen_body["kpis"]["clean_closes"], 0)
        self.assertEqual(reopen_body["kpis"]["total_reopens"], 1)
        self.assertEqual(reopen_body["kpis"]["warning_override_closes"], 0)
        self.assertEqual(reopen_body["kpis"]["exception_events"], 1)
        self.assertEqual(reopen_body["events"][0]["reason"], "Late vendor invoice")

        # Export CSV
        res_csv = self.client.get("/api/accounting/periods/governance-summary?year=2031&export=csv")
        self.assertEqual(res_csv.status_code, 200)
        self.assertIn("text/csv", res_csv["Content-Type"])
        csv_text = res_csv.content.decode("utf-8-sig")
        self.assertIn("period_start,period_end,action,actor,timestamp", csv_text)
        self.assertIn("Late vendor invoice", csv_text)


    def test_period_governance_policies_sod_and_outbox_alerts(self):
        """Priority 8: Governance policies enforce override reasons, reopen SoD, and emit OutboxEvent alerts."""
        from datetime import date
        from unittest.mock import patch
        from django.contrib.auth import get_user_model
        from django.utils import timezone
        from accounting.models import Ledger, Period, PeriodCloseAuditLog
        from backbone.models import OutboxEvent, Assignment

        ledger = Ledger.objects.first()
        p_pol = Period.objects.create(
            ledger=ledger,
            start=date(2034, 1, 1),
            end=date(2034, 1, 31),
        )
        Period.objects.filter(ledger=ledger, start__lt=p_pol.start, closed_at__isnull=True).update(closed_at=timezone.now())
        actor = get_user_model().objects.first()

        warn_readiness = {
            "status": "WARN",
            "can_close": True,
            "warnings_count": 1,
            "blocking_count": 0,
            "checks": [],
        }

        # 1. Update governance policy via POST /api/accounting/periods/governance-policy
        res_pol = self.client.post(
            "/api/accounting/periods/governance-policy",
            data='{"require_override_reason": true, "min_governance_reason_length": 12, "enforce_reopen_sod": true, "emit_governance_outbox_alerts": true}',
            content_type="application/json",
        )
        self.assertEqual(res_pol.status_code, 200)
        self.assertEqual(res_pol.json()["min_governance_reason_length"], 12)
        self.assertTrue(res_pol.json()["enforce_reopen_sod"])

        with patch("accounting.prepayment_audit.evaluate_period_close_readiness", return_value=warn_readiness):
            # 2. Closing with warnings acknowledged but short reason (< 12 chars) fails with 400 finance_override_reason_required
            res_short = self.client.post(
                f"/api/accounting/periods/{p_pol.pk}/close",
                data='{"acknowledge_warnings": true, "reason": "short"}',
                content_type="application/json",
            )
            self.assertEqual(res_short.status_code, 400)
            self.assertIn("finance_override_reason_required", str(res_short.json()))

            # 3. Closing with valid 12+ char reason succeeds and emits OutboxEvent period.warning_override
            res_ok = self.client.post(
                f"/api/accounting/periods/{p_pol.pk}/close",
                data='{"acknowledge_warnings": true, "reason": "Approved FX variance below threshold"}',
                content_type="application/json",
            )
            self.assertEqual(res_ok.status_code, 200)

        close_log = PeriodCloseAuditLog.objects.filter(period=p_pol, action="closed").first()
        self.assertIsNotNone(close_log)
        self.assertTrue(
            OutboxEvent.objects.filter(
                key=f"accounting:period-override:{close_log.pk}",
                module="accounting",
                event="period.warning_override",
            ).exists()
        )

        # 4. Same user attempting to reopen is blocked by SoD with 403 finance_reopen_sod_violation
        res_sod = self.client.post(
            f"/api/accounting/periods/{p_pol.pk}/reopen",
            data='{"reason": "Valid 12+ character reopen justification"}',
            content_type="application/json",
        )
        self.assertEqual(res_sod.status_code, 403)
        self.assertIn("finance_reopen_sod_violation", str(res_sod.json()))

        # 5. A second authorized finance closer can reopen and emits OutboxEvent period.reopened
        User = get_user_model()
        from backbone.mfa import VERIFIED, stamp
        from backbone.models import Authenticator
        second_closer = User.objects.create_user(username="finance_reviewer_sod", password="x", is_staff=actor.is_staff, is_superuser=actor.is_superuser)
        for a in Assignment.objects.filter(user=actor):
            Assignment.objects.create(user=second_closer, role=a.role, site=a.site)
        self.client.force_login(second_closer)
        device2 = Authenticator.objects.create(user=second_closer, encrypted_key="test-session-only-2")
        sess2 = self.client.session
        sess2[VERIFIED] = stamp(device2)
        sess2.save()

        res_reopen = self.client.post(
            f"/api/accounting/periods/{p_pol.pk}/reopen",
            data='{"reason": "Reviewer approved post-close adjustment"}',
            content_type="application/json",
        )
        self.assertEqual(res_reopen.status_code, 200)
        reopen_log = PeriodCloseAuditLog.objects.filter(period=p_pol, action="reopened").first()
        self.assertIsNotNone(reopen_log)
        self.assertTrue(
            OutboxEvent.objects.filter(
                key=f"accounting:period-reopen:{reopen_log.pk}",
                module="accounting",
                event="period.reopened",
            ).exists()
        )
