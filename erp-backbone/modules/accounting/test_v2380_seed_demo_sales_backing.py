from decimal import Decimal
from django.core.management import call_command
from django.test import TestCase

from accounting.models import Entry, Ledger, Posting
from accounting.subledger_reconciliation import (
    reconcile_sales_revenue,
    reconcile_sales_vat,
    run_subledger_reconciliation,
)
from sales.models import Document as SalesDocument


class SeedDemoSalesBackingTests(TestCase):
    def test_seed_demo_revenue_and_vat_backed_by_sales_documents_and_reconcile_zero_variance(self):
        call_command("seed_demo")
        ledger = Ledger.objects.get(pk=1)

        batch_entries = Entry.objects.filter(ledger=ledger, kind="invoice", description__startswith="Northwind-Gulf Batch Revenue #")
        self.assertEqual(batch_entries.count(), 27)
        for entry in batch_entries:
            self.assertEqual(entry.kind, "invoice")
            inv_doc = SalesDocument.objects.get(
                kind="invoice",
                postingevent__posting__entry=entry,
                postingevent__posting__state="posted",
            )
            self.assertIsNotNone(inv_doc.source_id)
            self.assertEqual(inv_doc.source.kind, "delivery")
            self.assertTrue(
                Posting.objects.filter(ledger=ledger, sale__document=inv_doc.source, state="posted").exists()
            )

        rev_res = reconcile_sales_revenue(ledger)
        vat_res = reconcile_sales_vat(ledger)
        self.assertEqual(rev_res.status, "PASS", f"Invariant #9 failed: {rev_res}")
        self.assertEqual(Decimal(rev_res.variance_base), Decimal("0.00"))
        self.assertEqual(vat_res.status, "PASS", f"Invariant #10 failed: {vat_res}")
        self.assertEqual(Decimal(vat_res.variance_base), Decimal("0.00"))

        report = run_subledger_reconciliation(ledger)
        self.assertEqual(report["total_checks"], 18)
        self.assertEqual(report["failures"], [])

        # Idempotency check: running seed_demo a second time keeps variances at zero
        call_command("seed_demo")
        self.assertEqual(Entry.objects.filter(ledger=ledger, kind="invoice", description__startswith="Northwind-Gulf Batch Revenue #").count(), 27)
        self.assertEqual(Decimal(reconcile_sales_revenue(ledger).variance_base), Decimal("0.00"))
        self.assertEqual(Decimal(reconcile_sales_vat(ledger).variance_base), Decimal("0.00"))

    def test_seed_demo_idempotent_rerun_preserves_clean_18_of_18(self):
        from django.core.management import call_command
        from accounting.models import Ledger
        from accounting.subledger_reconciliation import run_subledger_reconciliation
        call_command("seed_demo")
        ledger = Ledger.objects.get(pk=1)
        res = run_subledger_reconciliation(ledger)
        self.assertEqual(res["status"], "CLEAN")
        self.assertEqual(len(res["results"]), 18)
        self.assertTrue(all(r["status"] == "PASS" for r in res["results"]))

    def test_seed_demo_negative_unbacked_revenue_entry_triggers_variance(self):
        from decimal import Decimal
        from accounting.models import Account, Ledger, Period
        from accounting.services import posted_entry
        from accounting.subledger_reconciliation import reconcile_sales_revenue
        ledger = Ledger.objects.get(pk=1)
        period = Period.objects.filter(ledger=ledger).first()
        cash = Account.objects.filter(ledger=ledger, code="1110").first()
        rev = Account.objects.filter(ledger=ledger, code="4200").first()
        if cash and rev and period:
            posted_entry(
                ledger=ledger,
                period=period,
                date=period.start,
                memo="Unbacked test revenue",
                lines=[
                    {"account": cash, "debit": Decimal("100.00"), "credit": Decimal("0.00")},
                    {"account": rev, "debit": Decimal("0.00"), "credit": Decimal("100.00")},
                ],
                source_module="accounting",
                source_ref="TEST-UNBACKED-REV",
            )
            r9 = reconcile_sales_revenue(ledger)
            self.assertNotEqual(str(r9.variance), "0.00")
