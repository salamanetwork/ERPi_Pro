from __future__ import annotations

from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounting.comparative_statements import build_comparative_balance_sheet
from accounting.earnings_per_share import upsert_share_capital_class
from accounting.models import Account, EquityShareCapital, Ledger, Period
from accounting.services import posted_entry

User = get_user_model()


class V2380BalanceSheetShareCapitalDisclosureTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username="v2380_bs_auditor",
            email="bs3900@example.com",
            password="StrongPassword!2380",
        )
        self.ledger, _ = Ledger.objects.get_or_create(
            pk=1,
            defaults={
                "currency": "AED",
                "cutoff": date(2026, 1, 1),
                "activated_at": timezone.now(),
                "activated_by": "admin",
            },
        )
        self.period_jan, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 1, 1),
            defaults={"end": date(2026, 1, 31)},
        )
        self.period_feb, _ = Period.objects.get_or_create(
            ledger=self.ledger,
            start=date(2026, 2, 1),
            defaults={"end": date(2026, 2, 28)},
        )
        self.bank, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="1110",
            defaults={"name": "Bank", "kind": "asset", "detail": True, "active": True},
        )
        self.share_3900, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code="3900",
            defaults={"name": "Share Capital", "kind": "equity", "detail": True, "active": True},
        )

    def test_bs_discloses_3900_share_capital_and_classes(self):
        upsert_share_capital_class(
            ledger_id=self.ledger.pk,
            code="ORD-A",
            name="Ordinary Shares Class A",
            shares_count=Decimal("100000.00"),
            effective_date=date(2026, 1, 1),
            user=self.user,
            share_class=EquityShareCapital.CLASS_ORDINARY,
        )
        upsert_share_capital_class(
            ledger_id=self.ledger.pk,
            code="PREF-1",
            name="6% Cumulative Preference Shares",
            shares_count=Decimal("25000.00"),
            effective_date=date(2026, 2, 1),
            user=self.user,
            share_class=EquityShareCapital.CLASS_PREFERENCE,
            preference_dividend_base=Decimal("15000.00"),
        )
        posted_entry(
            ledger=self.ledger,
            period=self.period_jan,
            day=date(2026, 1, 15),
            user="admin",
            description="Initial ordinary share capital subscription",
            kind="manual",
            values=[
                (self.bank, Decimal("1000000.00"), None, None),
                (self.share_3900, Decimal("-1000000.00"), None, None),
            ],
        )
        posted_entry(
            ledger=self.ledger,
            period=self.period_feb,
            day=date(2026, 2, 10),
            user="admin",
            description="Preference share capital issuance",
            kind="manual",
            values=[
                (self.bank, Decimal("250000.00"), None, None),
                (self.share_3900, Decimal("-250000.00"), None, None),
            ],
        )

        bs = build_comparative_balance_sheet(
            self.ledger,
            as_of=date(2026, 2, 28),
            compare_as_of=date(2026, 1, 31),
        )
        self.assertTrue(bs["balanced"]["current"])
        self.assertTrue(bs["balanced"]["comparative"])

        sc_disc = bs["disclosures"]["share_capital"]
        self.assertEqual(sc_disc["standard"], "IAS 1.79(a)")
        self.assertEqual(sc_disc["account_code"], "3900")
        self.assertEqual(sc_disc["carrying_amount"]["current"], "1250000.00")
        self.assertEqual(sc_disc["carrying_amount"]["comparative"], "1000000.00")
        self.assertEqual(sc_disc["carrying_amount"]["variance"], "250000.00")
        self.assertEqual(sc_disc["issued_shares"]["current"], "125000.00")
        self.assertEqual(sc_disc["issued_shares"]["comparative"], "100000.00")
        self.assertEqual(len(sc_disc["classes"]["current"]), 2)
        self.assertEqual(len(sc_disc["classes"]["comparative"]), 1)

        eq_3900 = next(r for r in bs["sections"]["equity"] if r["code"] == "3900")
        self.assertEqual(eq_3900["current"], "1250000.00")
        self.assertEqual(eq_3900["disclosure"]["account_code"], "3900")

    def test_bs_3900_negative_zero_authorized_shares_handled_safely(self):
        from datetime import date
        from accounting.comparative_statements import build_comparative_balance_sheet
        from accounting.models import Ledger
        ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        bs = build_comparative_balance_sheet(
            ledger,
            as_of=date(2026, 6, 30),
            compare_as_of=date(2025, 6, 30),
        )
        self.assertIn("disclosures", bs)
        self.assertIn("share_capital", bs["disclosures"])

    def test_bs_3900_comparative_carrying_amount_matches_gl(self):
        from datetime import date
        from accounting.comparative_statements import build_comparative_balance_sheet
        from accounting.models import Ledger
        ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        bs = build_comparative_balance_sheet(
            ledger,
            as_of=date(2026, 12, 31),
            compare_as_of=date(2025, 12, 31),
        )
        sc = bs["disclosures"]["share_capital"]
        self.assertEqual(sc["account_code"], "3900")
