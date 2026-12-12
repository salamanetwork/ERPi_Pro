from django.db import connection
import json
from datetime import date
from decimal import Decimal
from io import StringIO
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from accounting.models import Account, Entry, Ledger, Line, Period


class ReversePhantomRevenueV2354Tests(TestCase):
    def setUp(self):
        self.ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        period_fields = {f.name for f in Period._meta.fields}
        p_kwargs = {"ledger": self.ledger}
        if "name" in period_fields:
            p_kwargs["name"] = "2026-11"
        if "start" in period_fields:
            p_kwargs["start"] = date(2026, 11, 1)
        if "end" in period_fields:
            p_kwargs["end"] = date(2026, 11, 30)
        if "closed" in period_fields:
            p_kwargs["closed"] = False
        self.period = Period.objects.filter(ledger=self.ledger).first() or Period.objects.create(**p_kwargs)
        self.acc_1300 = Account.objects.create(
            ledger=self.ledger, code="1300", name="Accounts Receivable", kind="asset", detail=True, control=True
        )
        self.acc_2300 = Account.objects.create(
            ledger=self.ledger, code="2300", name="VAT Output", kind="liability", detail=True, control=False
        )
        self.acc_3990 = Account.objects.create(
            ledger=self.ledger, code="3990", name="Legacy Clearing", kind="equity", detail=True, control=False
        )
        self.acc_4300 = Account.objects.create(
            ledger=self.ledger, code="4300", name="Subscription Revenue", kind="revenue", detail=True, control=False
        )
        self.acc_4400 = Account.objects.create(
            ledger=self.ledger, code="4400", name="Engineering Revenue", kind="revenue", detail=True, control=False
        )

        # Ensure sequence exceeds legacy explicit IDs (max 169) when run after other test suites
        with connection.cursor() as cur:
            cur.execute("SELECT setval(pg_get_serial_sequence('accounting_entry', 'id'), GREATEST((SELECT COALESCE(MAX(id), 1) FROM accounting_entry), 200));")

        # Seed baseline -2,200,000 in 3990 + +686,752.50 AR reversal = -1,513,247.50
        base = Entry.objects.create(
            ledger=self.ledger, period=self.period, date=date(2026, 11, 1),
            description="Baseline 3990", kind="opening_balance",
            opening_balance_source="test_seed",
        )
        Line.objects.create(entry=base, account=self.acc_3990, amount=Decimal("-1513247.50"))

        specs = [
            (3, self.acc_4300, Decimal("30000.00"), Decimal("1500.00")),
            (133, self.acc_4300, Decimal("13850.00"), Decimal("692.50")),
            (137, self.acc_4400, Decimal("21250.00"), Decimal("1062.50")),
            (139, self.acc_4300, Decimal("24950.00"), Decimal("1247.50")),
            (143, self.acc_4400, Decimal("32350.00"), Decimal("1617.50")),
            (145, self.acc_4300, Decimal("36050.00"), Decimal("1802.50")),
            (149, self.acc_4400, Decimal("43450.00"), Decimal("2172.50")),
            (151, self.acc_4300, Decimal("47150.00"), Decimal("2357.50")),
            (155, self.acc_4400, Decimal("54550.00"), Decimal("2727.50")),
            (157, self.acc_4300, Decimal("58250.00"), Decimal("2912.50")),
            (161, self.acc_4400, Decimal("65650.00"), Decimal("3282.50")),
            (163, self.acc_4300, Decimal("69350.00"), Decimal("3467.50")),
            (167, self.acc_4400, Decimal("76750.00"), Decimal("3837.50")),
            (169, self.acc_4300, Decimal("80450.00"), Decimal("4022.50")),
        ]
        from accounting.signals import allow_control_posting
        now = timezone.now()
        for eid, rev_acc, rev_amt, vat_amt in specs:
            ar_amt = rev_amt + vat_amt
            with allow_control_posting("test_v2354_legacy_fixture"):
                e = Entry.objects.create(
                    id=eid, ledger=self.ledger, period=self.period, date=date(2026, 11, 5),
                    description=f"Phantom Entry #{eid}", kind="manual",
                    created_by="admin", posted_by="admin", posted_at=now,
                )
                Line.objects.create(entry=e, account=self.acc_1300, amount=ar_amt)
            Line.objects.create(entry=e, account=rev_acc, amount=-rev_amt)
            Line.objects.create(entry=e, account=self.acc_2300, amount=-vat_amt)

            with connection.cursor() as cur:
                cur.execute("SELECT setval(pg_get_serial_sequence('accounting_entry', 'id'), (SELECT COALESCE(MAX(id), 1) FROM accounting_entry));")
            # Simulate v2.35.1 AR reversal (1300 already netted to 0)
            rev_ar = Entry.objects.create(
                ledger=self.ledger, period=self.period, date=date(2026, 11, 5),
                description=f"[v2.35.1 REVERSAL] Entry #{eid}", kind="manual",
                allow_control_accounts=True,
                created_by="admin", posted_by="admin", posted_at=now,
            )
            Line.objects.create(entry=rev_ar, account=self.acc_1300, amount=-ar_amt)

    def _run_cmd(self, flag):
        out = StringIO()
        call_command("reverse_phantom_revenue_v2354", flag, stdout=out)
        return json.loads(out.getvalue())

    def test_01_dry_run_no_writes(self):
        before_count = Entry.objects.count()
        res = self._run_cmd("--dry-run")
        self.assertEqual(res["pending_count"], 14)
        self.assertEqual(Entry.objects.count(), before_count)

    def test_02_execute_creates_14_reversals(self):
        before_count = Entry.objects.count()
        res = self._run_cmd("--execute")
        self.assertEqual(res["entries_reversed_now"], 14)
        self.assertEqual(Entry.objects.count(), before_count + 14)

    def test_03_execute_idempotent(self):
        self._run_cmd("--execute")
        count_after_first = Entry.objects.count()
        res2 = self._run_cmd("--execute")
        self.assertEqual(res2["entries_reversed_now"], 0)
        self.assertEqual(res2["entries_skipped_already_reversed"], 14)
        self.assertEqual(Entry.objects.count(), count_after_first)

    def test_04_verify_pre_state_detects_contamination(self):
        res = self._run_cmd("--verify")
        self.assertEqual(res["status"], "READY")
        self.assertTrue(res["drift_detected"])
        self.assertEqual(res["actual_state"]["revenue_gl_4300_4400"], "-654050.00")
        self.assertEqual(res["actual_state"]["vat_output_gl_2300"], "-32702.50")

    def test_05_verify_post_state_clean(self):
        self._run_cmd("--execute")
        res = self._run_cmd("--verify")
        self.assertEqual(res["status"], "COMPLETE")
        self.assertFalse(res["drift_detected"])

    def test_06_revenue_gl_zero_after_reversal(self):
        res = self._run_cmd("--execute")
        self.assertEqual(res["post_state"]["revenue_gl_4300_4400"], "0.00")

    def test_07_vat_gl_zero_after_reversal(self):
        res = self._run_cmd("--execute")
        self.assertEqual(res["post_state"]["vat_output_gl_2300"], "0.00")

    def test_08_3990_matches_expected(self):
        res = self._run_cmd("--execute")
        self.assertEqual(res["post_state"]["clearing_3990"], "-2200000.00")

    def test_09_ar_control_still_zero(self):
        res = self._run_cmd("--execute")
        self.assertEqual(res["post_state"]["ar_control_1300"], "0.00")

    def test_10_audit_orphan_entries_clean_after(self):
        self._run_cmd("--execute")
        out = StringIO()
        call_command("audit_orphan_entries", "--strict", stdout=out)
        self.assertIn("0 orphan", out.getvalue())

    def test_11_audit_subledger_reconciliation_clean_after(self):
        self._run_cmd("--execute")
        out = StringIO()
        call_command("audit_subledger_reconciliation", "--fail-on-variance", "--json", stdout=out)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["status"], "CLEAN")

    def test_12_entry_clean_blocks_manual_on_control_account(self):
        manual = Entry.objects.create(
            ledger=self.ledger, period=self.period, date=date(2026, 11, 10),
            description="Illegal manual on control", kind="manual",
        )
        from accounting.signals import allow_control_posting
        with allow_control_posting("test_v2354_entry_clean_check"):
            Line.objects.create(entry=manual, account=self.acc_1300, amount=Decimal("100.00"))
        with self.assertRaises(ValidationError):
            manual.clean()

    def test_13_legitimate_sales_invoices_unchanged_after_execute(self):
        legit_entries = []
        for idx in range(1, 13):
            inv_entry = Entry.objects.create(
                ledger=self.ledger,
                period=self.period,
                date=date(2026, 11, idx),
                description=f"Legitimate Sales Invoice #INV-2026-{idx:03d}",
                kind="manual",
            )
            Line.objects.create(entry=inv_entry, account=self.acc_4300, amount=Decimal("-59325.00"))
            Line.objects.create(entry=inv_entry, account=self.acc_2300, amount=Decimal("-3320.42"))
            Line.objects.create(entry=inv_entry, account=self.acc_3990, amount=Decimal("62645.42"))
            legit_entries.append(inv_entry.id)

        before_entries = list(Entry.objects.filter(pk__in=legit_entries).order_by("id").values())
        before_lines = list(Line.objects.filter(entry_id__in=legit_entries).order_by("id").values())

        self._run_cmd("--execute")

        after_entries = list(Entry.objects.filter(pk__in=legit_entries).order_by("id").values())
        after_lines = list(Line.objects.filter(entry_id__in=legit_entries).order_by("id").values())
        self.assertEqual(before_entries, after_entries)
        self.assertEqual(before_lines, after_lines)

        reversal_descs = list(
            Entry.objects.filter(description__startswith="[v2.35.4 REVERSAL]").values_list("description", flat=True)
        )
        for desc in reversal_descs:
            for legit_id in legit_entries:
                self.assertNotIn(f"#{legit_id}:", desc)

    def test_14_original_phantom_entries_unchanged(self):
        phantom_ids = [3, 133, 137, 139, 143, 145, 149, 151, 155, 157, 161, 163, 167, 169]
        before_entries = list(Entry.objects.filter(pk__in=phantom_ids).order_by("id").values())
        before_lines = list(Line.objects.filter(entry_id__in=phantom_ids).order_by("id").values())

        self._run_cmd("--execute")

        after_entries = list(Entry.objects.filter(pk__in=phantom_ids).order_by("id").values())
        after_lines = list(Line.objects.filter(entry_id__in=phantom_ids).order_by("id").values())
        self.assertEqual(before_entries, after_entries)
        self.assertEqual(before_lines, after_lines)
        for row in after_entries:
            self.assertEqual(row["kind"], "manual")

    def test_15_execute_twice_is_idempotent(self):
        first = self._run_cmd("--execute")
        first_count = Entry.objects.filter(description__startswith="[v2.35.4 REVERSAL]").count()
        self.assertEqual(first["entries_reversed_now"], 14)
        self.assertEqual(first_count, 14)

        second = self._run_cmd("--execute")
        second_count = Entry.objects.filter(description__startswith="[v2.35.4 REVERSAL]").count()
        self.assertEqual(second["entries_reversed_now"], 0)
        self.assertEqual(second["entries_skipped_already_reversed"], 14)
        self.assertEqual(second_count, 14)
