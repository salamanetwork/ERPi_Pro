from decimal import Decimal
from types import SimpleNamespace
from unittest import TestCase

from .business import LIVE_INVOICES, currency_summary, party_name, statement_row, transaction_value


class PortalSummary(TestCase):
    party = SimpleNamespace(name_ar="أحمد", name_en="Ahmed")

    def test_arabic(self):
        self.assertEqual(party_name(self.party, "ar-AE"), "أحمد")

    def test_english(self):
        self.assertEqual(party_name(self.party, "en"), "Ahmed")

    def test_name_fallback(self):
        self.assertEqual(party_name(SimpleNamespace(name_ar="", name_en="Joe"), "ar"), "Joe")

    def test_void_excluded(self):
        self.assertNotIn("void", LIVE_INVOICES)

    def test_draft_excluded(self):
        self.assertNotIn("draft", LIVE_INVOICES)

    def test_partial(self):
        row = statement_row("AED", Decimal("10000"), Decimal("3000"))
        self.assertEqual(row["open_receivable_balance"], "7000.00")

    def test_one_currency(self):
        row = statement_row("AED", Decimal("100"), Decimal("0"))
        self.assertEqual(currency_summary([row], ("invoiced_total",))["invoiced_total"], "100.00")

    def test_mixed_currencies(self):
        rows = [statement_row(code, Decimal("1"), Decimal("0")) for code in ("AED", "USD")]
        summary = currency_summary(rows, ("invoiced_total",))
        self.assertIsNone(summary["invoiced_total"])
        self.assertEqual(len(summary["by_currency"]), 2)

    def test_legacy_transaction(self):
        self.assertEqual(transaction_value(0, Decimal("367.25"), Decimal("3.6725")), Decimal("100.00"))

    def test_original_transaction(self):
        self.assertEqual(transaction_value(Decimal("42.01"), 0, 0), Decimal("42.01"))
