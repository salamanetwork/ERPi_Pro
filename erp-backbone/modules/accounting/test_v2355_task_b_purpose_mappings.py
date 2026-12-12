from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase

from accounting.models import Account, AccountPurposeMapping, Ledger, Period
from accounting.services import posted_entry, sync_control_account_mappings
from backbone.http import Problem


class TaskBPurposeMappingHardeningTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username="taskb_auditor", password="x")
        self.ledger, _ = Ledger.objects.get_or_create(pk=1, defaults={"currency": "AED"})
        self.period = Period.objects.create(
            ledger=self.ledger,
            start=date(2026, 1, 1),
            end=date(2026, 12, 31),
        )
        self.acc_bank = Account.objects.create(
            ledger=self.ledger, code="1110", name="Bank AED", kind="asset", detail=True, control=False
        )
        self.acc_ar = Account.objects.create(
            ledger=self.ledger, code="1300", name="Accounts Receivable", kind="asset", detail=True, control=False
        )
        self.acc_prepaid = Account.objects.create(
            ledger=self.ledger, code="1400", name="Prepaid Expenses & Deposits", kind="asset", detail=True, control=False
        )
        self.acc_ap = Account.objects.create(
            ledger=self.ledger, code="2200", name="Accounts Payable", kind="liability", detail=True, control=False
        )
        self.acc_custom_ctrl = Account.objects.create(
            ledger=self.ledger, code="1395", name="Special Trade Receivables", kind="asset", detail=True, control=False
        )

    def test_prepaid_1400_is_not_control_and_allows_manual_posting(self):
        self.assertFalse(self.acc_prepaid.is_effective_control)
        entry = posted_entry(
            self.ledger,
            self.period,
            date(2026, 4, 1),
            self.user.username,
            "Annual software insurance prepayment",
            "manual",
            [
                (self.acc_prepaid, Decimal("6000.00"), None, None),
                (self.acc_bank, Decimal("-6000.00"), None, None),
            ],
        )
        self.assertIsNotNone(entry.posted_at)

    def test_sync_and_mapping_auto_promote_control_flag_and_block_manual_bypass(self):
        synced = sync_control_account_mappings(self.ledger, actor=self.user.username)
        self.assertEqual(synced["ar_control"], "1300")
        self.assertEqual(synced["ap_control"], "2200")
        self.acc_ar.refresh_from_db()
        self.acc_ap.refresh_from_db()
        self.assertTrue(self.acc_ar.control)
        self.assertTrue(self.acc_ap.control)

        # Mapping a custom account to a control purpose promotes control=True & blocks manual posting
        AccountPurposeMapping.objects.update_or_create(
            ledger=self.ledger,
            purpose="ar_control",
            defaults={"account": self.acc_custom_ctrl, "updated_by": self.user.username},
        )
        self.acc_custom_ctrl.refresh_from_db()
        self.assertTrue(self.acc_custom_ctrl.control)
        self.assertTrue(self.acc_custom_ctrl.is_effective_control)

        with self.assertRaises(Problem) as ctx:
            posted_entry(
                self.ledger,
                self.period,
                date(2026, 4, 2),
                self.user.username,
                "Attempt manual bypass on mapped custom AR account",
                "manual",
                [
                    (self.acc_custom_ctrl, Decimal("1000.00"), None, None),
                    (self.acc_bank, Decimal("-1000.00"), None, None),
                ],
            )
        self.assertEqual(ctx.exception.code, "finance_control_account_manual_posting_forbidden")

    def test_cross_ledger_purpose_mapping_rejected(self):
        other_ledger, _ = Ledger.objects.get_or_create(pk=2, defaults={"currency": "USD"})
        with self.assertRaises(ValidationError):
            AccountPurposeMapping.objects.create(
                ledger=other_ledger,
                purpose="ar_control",
                account=self.acc_ar,
            )
