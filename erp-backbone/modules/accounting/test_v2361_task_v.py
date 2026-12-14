from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.apps import apps
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounting.amortization import run_period_amortization
from accounting.grants import create_government_grant, execute_period_government_grants_run
from accounting.investment_property import execute_period_investment_properties_run, upsert_investment_property
from accounting.leases import create_and_activate_lease, execute_period_lease_run
from accounting.models import (
    Account,
    AccountPurposeMapping,
    Accrual,
    AmortizationSchedule,
    Ledger,
    Period,
    SupplierInvoice,
    SupplierPrepayment,
    SupplierPrepaymentApplication,
    SupplierPrepaymentRefund,
)
from accounting.services import posted_entry
from accounting.subledger_reconciliation import (
    reconcile_deferred_revenue,
    reconcile_grni_accruals,
    reconcile_ias20_deferred_grants,
    reconcile_ias40_investment_property,
    reconcile_ifrs16_lease_liability,
    reconcile_ifrs16_rou_asset,
    reconcile_prepaid_expenses,
    reconcile_sales_vat,
    reconcile_supplier_prepayments,
)

User = get_user_model()
Q2 = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return val.quantize(Q2, rounding=ROUND_HALF_UP)


class TaskVInvariants10To18ScenarioTests(TestCase):
    """v2.36.1 Task V: 18 explicit scenario tests (2 per invariant #10-#18) with FX & boundary edge cases."""

    @classmethod
    def setUpTestData(cls):
        Site = apps.get_model("backbone", "Site")
        cls.user = User.objects.create_superuser(
            username="v2361_task_v_auditor",
            email="taskv@example.com",
            password="StrongPassword!2361",
        )
        cls.site_main = Site.objects.create(name="Dubai Main Site", active=True)
        cls.site_branch = Site.objects.create(name="Sharjah Branch Site", active=True)

        cls.ledger, _ = Ledger.objects.get_or_create(
            pk=1,
            defaults={"currency": "AED", "name": "Main Ledger"},
        )
        cls.ledger.currency = "AED"
        if not cls.ledger.activated_at:
            cls.ledger.activated_at = timezone.now()
        cls.ledger.save(update_fields=["currency", "activated_at"])

        cls.period_jan, _ = Period.objects.get_or_create(
            ledger=cls.ledger,
            start=date(2026, 1, 1),
            end=date(2026, 1, 31),
        )
        cls.period_feb, _ = Period.objects.get_or_create(
            ledger=cls.ledger,
            start=date(2026, 2, 1),
            end=date(2026, 2, 28),
        )

        account_specs = [
            ("1100", "Cash and Bank", "asset", False),
            ("1200", "Accounts Receivable", "asset", True),
            ("1300", "Inventory Asset", "asset", True),
            ("1350", "Supplier Prepayments", "asset", False),
            ("1400", "Prepaid Expenses", "asset", False),
            ("2000-AP", "Accounts Payable", "liability", True),
            ("2100", "GRNI Accrual Liability", "liability", False),
            ("2300", "VAT Output Liability", "liability", False),
            ("2400", "Deferred Revenue Liability", "liability", False),
            ("4000", "Sales Revenue", "revenue", False),
            ("5000", "Cost of Goods Sold", "expense", False),
            ("6100", "Operating Expense", "expense", False),
            ("AMORT-EXP", "Amortization Expense", "expense", False),
            ("RECOGNIZED-REV", "Recognized Revenue", "revenue", False),
            ("LEASE-LIABILITY", "IFRS 16 Lease Liabilities", "liability", False),
            ("ROU-ASSET", "Right-of-Use Lease Assets", "asset", False),
            ("ROU-ACCUM-AMORT", "Accumulated Amortization - ROU Assets", "asset", False),
            ("DEFERRED-GRANT-INCOME", "Deferred Government Grant Income (IAS 20)", "liability", False),
            ("GRANT-INCOME", "Government Grant Income Recognized (IAS 20)", "income", False),
            ("INVESTMENT-PROPERTY", "Investment Property (IAS 40)", "asset", False),
            ("INV-PROP-ACCUM-DEPR", "Accumulated Depreciation - Investment Property", "asset", False),
            ("INV-PROP-FV-GAIN", "Fair Value Gain on Investment Property", "income", False),
        ]
        cls.accounts: dict[str, Account] = {}
        for code, name, kind, is_ctrl in account_specs:
            acc, _ = Account.objects.update_or_create(
                ledger=cls.ledger,
                code=code,
                defaults={
                    "name": name,
                    "kind": kind,
                    "detail": True,
                    "control": is_ctrl,
                    "active": True,
                },
            )
            cls.accounts[code] = acc

        purpose_pairs = {
            "vat_output": "2300",
            "prepaid_expenses": "1400",
            "deferred_revenue": "2400",
            "grni_accrual": "2100",
            "supplier_prepayments": "1350",
            "ifrs16_lease_liability": "LEASE-LIABILITY",
            "ifrs16_rou_asset": "ROU-ASSET",
            "ias20_deferred_grant": "DEFERRED-GRANT-INCOME",
            "ias40_investment_property": "INVESTMENT-PROPERTY",
        }
        for purpose, code in purpose_pairs.items():
            AccountPurposeMapping.objects.update_or_create(
                ledger=cls.ledger,
                purpose=purpose,
                defaults={"account": cls.accounts[code], "notes": "Task V explicit mapping"},
            )

    def _post(self, day: date, description: str, values: list, kind: str = "manual"):
        period = self.period_feb if day.month == 2 else self.period_jan
        norm_values = []
        for v in values:
            site_val = v[2].id if hasattr(v[2], "id") else v[2]
            if len(v) == 3:
                norm_values.append((v[0], v[1], site_val, None))
            elif len(v) == 4:
                norm_values.append((v[0], v[1], site_val, v[3]))
            else:
                norm_values.append((v[0], v[1], site_val, v[3], v[4]))
        return posted_entry(
            self.ledger,
            period,
            day,
            self.user,
            description,
            kind,
            norm_values,
            allow_control_accounts=True,
        )

    def _create_supplier_and_po(self, suffix: str):
        Supplier = apps.get_model("purchasing", "Supplier")
        Requisition = apps.get_model("purchasing", "Requisition")
        PurchaseOrder = apps.get_model("purchasing", "PurchaseOrder")
        sup = Supplier.objects.create(code=f"SUP-{suffix}", name=f"Supplier {suffix}")
        req = Requisition.objects.create(
            number=f"REQ-{suffix}",
            title=f"Requisition {suffix}",
            site=self.site_main,
            lines=[],
            total=Decimal("0.00"),
            status="approved",
        )
        po = PurchaseOrder.objects.create(
            number=f"PO-{suffix}",
            source_pr=req,
            site=self.site_main,
            supplier=sup,
            title=f"PO {suffix}",
            lines=[],
            total=Decimal("0.00"),
            price_changes=[],
            status="approved",
        )
        return sup, po

    # ------------------------------------------------------------------
    # Invariant #10: Sales & POS Output VAT Subledger vs VAT Output GL
    # ------------------------------------------------------------------
    def test_inv10_fx_sales_invoice_and_partial_credit_note_vat_output_clean(self):
        Customer = apps.get_model("sales", "Customer")
        Document = apps.get_model("sales", "Document")
        PostingEvent = apps.get_model("sales", "PostingEvent")
        Posting = apps.get_model("accounting", "Posting")

        cust = Customer.objects.create(code="CUST-FX10", name="EuroTech GmbH")
        fx_rate = Decimal("4.12500000")
        inv_doc = Document.objects.create(
            kind="invoice",
            site=self.site_main,
            customer=cust,
            date=date(2026, 1, 12),
            status="posted",
            currency="EUR",
            exchange_rate=fx_rate,
            amount=Decimal("2000.00"),
            snapshot={"vat_amount": "100.00"},
            lines=[{"amount": "2000.00", "tax_amount": "100.00"}],
        )
        inv_entry = self._post(
            date(2026, 1, 12),
            "FX Sales Invoice EUR 2000 + EUR 100 VAT",
            [
                (self.accounts["1200"], _q2(Decimal("2100.00") * fx_rate), self.site_main),
                (self.accounts["4000"], -_q2(Decimal("2000.00") * fx_rate), self.site_main),
                (self.accounts["2300"], -_q2(Decimal("100.00") * fx_rate), self.site_main),
            ],
            kind="sale",
        )
        pe_inv = PostingEvent.objects.create(document=inv_doc)
        Posting.objects.create(ledger=self.ledger, sale=pe_inv, entry=inv_entry, state="posted")

        cn_doc = Document.objects.create(
            kind="credit",
            site=self.site_main,
            customer=cust,
            source=inv_doc,
            date=date(2026, 1, 20),
            status="posted",
            currency="EUR",
            exchange_rate=Decimal("4.20000000"),
            amount=Decimal("500.00"),
            snapshot={"vat_amount": "25.00"},
            lines=[{"amount": "500.00", "tax_amount": "25.00"}],
        )
        cn_entry = self._post(
            date(2026, 1, 20),
            "FX Partial Credit Note EUR 500 + EUR 25 VAT",
            [
                (self.accounts["4000"], _q2(Decimal("500.00") * fx_rate), self.site_main),
                (self.accounts["2300"], _q2(Decimal("25.00") * fx_rate), self.site_main),
                (self.accounts["1200"], -_q2(Decimal("525.00") * fx_rate), self.site_main),
            ],
            kind="sale",
        )
        pe_cn = PostingEvent.objects.create(document=cn_doc)
        Posting.objects.create(ledger=self.ledger, sale=pe_cn, entry=cn_entry, state="posted")

        res = reconcile_sales_vat(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_main.id)
        expected_vat = _q2(Decimal("100.00") * fx_rate) - _q2(Decimal("25.00") * fx_rate)  # 309.37 AED
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, str(expected_vat))
        self.assertEqual(res.gl_balance_base, str(expected_vat))
        self.assertEqual(res.variance_base, "0.00")

    def test_inv10_pos_sale_reversal_and_unposted_vat_divergence_detected(self):
        PosTerminal = apps.get_model("pos", "PosTerminal")
        PosSale = apps.get_model("pos", "PosSale")

        term = PosTerminal.objects.create(
            site=self.site_branch,
            code="POS-SHJ-01",
            name="Sharjah Counter 1",
            cash_account=self.accounts["1100"],
            revenue_account=self.accounts["4000"],
            tax_account=self.accounts["2300"],
            tax_rate=Decimal("0.0500"),
        )
        sale_entry = self._post(
            date(2026, 1, 15),
            "POS Sale #1",
            [
                (self.accounts["1100"], Decimal("1050.00"), self.site_branch),
                (self.accounts["4000"], Decimal("-1000.00"), self.site_branch),
                (self.accounts["2300"], Decimal("-50.00"), self.site_branch),
            ],
            kind="pos",
        )
        rev_entry = self._post(
            date(2026, 1, 16),
            "POS Sale #1 Reversal",
            [
                (self.accounts["4000"], Decimal("1000.00"), self.site_branch),
                (self.accounts["2300"], Decimal("50.00"), self.site_branch),
                (self.accounts["1100"], Decimal("-1050.00"), self.site_branch),
            ],
            kind="pos",
        )
        PosShift = apps.get_model("pos", "PosShift")
        shift = PosShift.objects.create(
            terminal=term,
            cashier=self.user,
            opened_at=timezone.now(),
            opening_balance=Decimal("0.00"),
            expected_closing=Decimal("0.00"),
            cash_variance=Decimal("0.00"),
        )
        PosSale.objects.create(
            terminal=term,
            shift=shift,
            cashier=self.user,
            subtotal=Decimal("1000.00"),
            discount=Decimal("0.00"),
            tax=Decimal("50.00"),
            total=Decimal("1050.00"),
            gl_entry=sale_entry,
            reversal_entry=rev_entry,
        )
        self._post(
            date(2026, 1, 25),
            "Unbacked manual VAT adjustment",
            [
                (self.accounts["1100"], Decimal("75.00"), self.site_branch),
                (self.accounts["2300"], Decimal("-75.00"), self.site_branch),
            ],
        )

        res = reconcile_sales_vat(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_branch.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "75.00")
        self.assertEqual(res.variance_base, "-75.00")

    # ------------------------------------------------------------------
    # Invariant #11: Prepaid Expenses Schedule vs Prepaid Asset GL
    # ------------------------------------------------------------------
    def test_inv11_fx_prepaid_insurance_amortization_as_of_cutoff_clean(self):
        fx_rate = Decimal("3.67250000")
        base_total = _q2(Decimal("3000.00") * fx_rate)

        self._post(
            date(2026, 1, 2),
            "FX Prepaid Annual Policy USD 3000",
            [
                (self.accounts["1400"], base_total, self.site_main),
                (self.accounts["1100"], -base_total, self.site_main),
            ],
        )
        sched = AmortizationSchedule.objects.create(
            ledger=self.ledger,
            site=self.site_main,
            code="PREP-FX-01",
            name="USD Cyber Insurance Policy",
            schedule_type=AmortizationSchedule.TYPE_PREPAID_EXPENSE,
            start_date=date(2026, 1, 1),
            total_months=6,
            total_amount=base_total,
            deferral_account=self.accounts["1400"],
            recognition_account=self.accounts["AMORT-EXP"],
        )

        run_period_amortization(self.ledger, self.period_jan, self.user)
        sched.refresh_from_db()

        res_jan = reconcile_prepaid_expenses(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_main.id)
        self.assertEqual(res_jan.status, "PASS")
        self.assertEqual(res_jan.subledger_balance_base, "9181.25")
        self.assertEqual(res_jan.gl_balance_base, "9181.25")
        self.assertEqual(res_jan.variance_base, "0.00")

    def test_inv11_cancelled_prepaid_schedule_with_unreversed_gl_fails(self):
        self._post(
            date(2026, 1, 5),
            "Prepaid Software Subscription",
            [
                (self.accounts["1400"], Decimal("2400.00"), self.site_branch),
                (self.accounts["1100"], Decimal("-2400.00"), self.site_branch),
            ],
        )
        AmortizationSchedule.objects.create(
            ledger=self.ledger,
            site=self.site_branch,
            code="PREP-CANCEL-01",
            name="Cancelled SaaS License",
            schedule_type=AmortizationSchedule.TYPE_PREPAID_EXPENSE,
            status=AmortizationSchedule.STATUS_CANCELLED,
            cancelled_on=date(2026, 1, 15),
            start_date=date(2026, 1, 1),
            total_months=12,
            total_amount=Decimal("2400.00"),
            deferral_account=self.accounts["1400"],
            recognition_account=self.accounts["AMORT-EXP"],
        )

        res = reconcile_prepaid_expenses(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_branch.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "2400.00")
        self.assertEqual(res.variance_base, "-2400.00")

    # ------------------------------------------------------------------
    # Invariant #12: Deferred Revenue Schedule vs Unearned Revenue GL
    # ------------------------------------------------------------------
    def test_inv12_fx_deferred_subscription_revenue_multi_period_clean(self):
        fx_rate = Decimal("4.65000000")
        base_total = _q2(Decimal("2000.00") * fx_rate)

        self._post(
            date(2026, 1, 3),
            "FX Advance Retainer GBP 2000",
            [
                (self.accounts["1100"], base_total, self.site_main),
                (self.accounts["2400"], -base_total, self.site_main),
            ],
        )
        AmortizationSchedule.objects.create(
            ledger=self.ledger,
            site=self.site_main,
            code="DEFREV-FX-01",
            name="UK Support Retainer Q1",
            schedule_type=AmortizationSchedule.TYPE_DEFERRED_REVENUE,
            start_date=date(2026, 1, 1),
            total_months=3,
            total_amount=base_total,
            deferral_account=self.accounts["2400"],
            recognition_account=self.accounts["RECOGNIZED-REV"],
        )

        run_period_amortization(self.ledger, self.period_jan, self.user)
        run_period_amortization(self.ledger, self.period_feb, self.user)

        res_jan = reconcile_deferred_revenue(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_main.id)
        self.assertEqual(res_jan.status, "PASS")
        self.assertEqual(res_jan.subledger_balance_base, "6200.00")
        self.assertEqual(res_jan.gl_balance_base, "6200.00")

        res_feb = reconcile_deferred_revenue(self.ledger, as_of=date(2026, 2, 28), site_id=self.site_main.id)
        self.assertEqual(res_feb.status, "PASS")
        self.assertEqual(res_feb.subledger_balance_base, "3100.00")
        self.assertEqual(res_feb.gl_balance_base, "3100.00")

    def test_inv12_deferred_revenue_manual_gl_overstatement_fails(self):
        self._post(
            date(2026, 1, 10),
            "Unscheduled Deferred Revenue GL Credit",
            [
                (self.accounts["1100"], Decimal("1500.00"), self.site_branch),
                (self.accounts["2400"], Decimal("-1500.00"), self.site_branch),
            ],
        )
        res = reconcile_deferred_revenue(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_branch.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "1500.00")
        self.assertEqual(res.variance_base, "-1500.00")

    # ------------------------------------------------------------------
    # Invariant #13: GRNI Accruals Subledger vs GRNI Liability GL
    # ------------------------------------------------------------------
    def test_inv13_fx_grni_accrual_partial_invoice_match_as_of_clean(self):
        Movement = apps.get_model("inventory", "Movement")
        Item = apps.get_model("inventory", "Item")
        Unit = apps.get_model("inventory", "Unit")
        Warehouse = apps.get_model("inventory", "Warehouse")
        Location = apps.get_model("inventory", "Location")
        InvoiceMatch = apps.get_model("accounting", "InvoiceMatch")

        unit, _ = Unit.objects.get_or_create(code="PCS-V", defaults={"name": "Pieces"})
        item = Item.objects.create(code="ITEM-GRNI-FX", name="Imported Valve", base_unit=unit)
        wh = Warehouse.objects.create(site=self.site_main, code="WH-V1", name="Main WH")
        loc = Location.objects.create(warehouse=wh, code="LOC-V1", name="Bin 1")
        sup, po = self._create_supplier_and_po("GRNI1")

        fx_rate = Decimal("3.67250000")
        rcpt_base = _q2(Decimal("4000.00") * fx_rate)
        Item = apps.get_model("inventory", "Item")
        Location = apps.get_model("inventory", "Location")
        Warehouse = apps.get_model("inventory", "Warehouse")
        wh, _ = Warehouse.objects.get_or_create(site=self.site_main, code="WH-GRNI", defaults={"name": "GRNI Warehouse"})
        loc, _ = Location.objects.get_or_create(warehouse=wh, code="LOC-GRNI", defaults={"name": "GRNI Dock"})
        Unit = apps.get_model("inventory", "Unit")
        unit = Unit.objects.first() or Unit.objects.create(code="PCS", name="Pieces")
        item, _ = Item.objects.get_or_create(code="SKU-GRNI-1", defaults={"name": "GRNI Valve", "base_unit": unit})
        mov = Movement.objects.create(
            site=self.site_main,
            item=item,
            location=loc,
            kind="receipt",
            quantity=Decimal("10.0000"),
            value=Decimal("1836.25"),
            occurred_at=timezone.now(),
            actor=self.user.username,
            actor_id=self.user.id,
            business_date=date(2026, 1, 12),
            facts={},
        )
        rcpt_entry = self._post(
            date(2026, 1, 10),
            "FX Goods Receipt USD 4000",
            [
                (self.accounts["1300"], rcpt_base, self.site_main),
                (self.accounts["2100"], -rcpt_base, self.site_main),
            ],
            kind="receipt",
        )
        accrual = Accrual.objects.create(
            ledger=self.ledger,
            receipt_movement=mov,
            account=self.accounts["2100"],
            inventory_account=self.accounts["1300"],
            entry=rcpt_entry,
            remaining=Decimal("8814.00"),
        )

        matched_base = _q2(Decimal("1600.00") * fx_rate)
        inv_entry = self._post(
            date(2026, 2, 5),
            "Partial Supplier Invoice Match GRNI",
            [
                (self.accounts["2100"], matched_base, self.site_main),
                (self.accounts["2000-AP"], -matched_base, self.site_main),
            ],
            kind="payable",
        )
        sup_inv = SupplierInvoice.objects.create(
            order=po,
            draft_lines=[],
            declared_total=Decimal("0.00"),
            supplier=sup,
            site=self.site_main,
            supplier_number="INV-GRNI-01",
            supplier_number_key="inv-grni-01",
            invoice_date=date(2026, 2, 5),
            due_date=date(2026, 3, 5),
            created_by=self.user,
            status="posted",
            entry=inv_entry,
        )
        InvoiceMatch.objects.create(invoice=sup_inv, accrual=accrual, quantity=Decimal("10.000"), amount=matched_base)

        res_jan = reconcile_grni_accruals(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_main.id)
        self.assertEqual(res_jan.status, "PASS")
        self.assertEqual(res_jan.subledger_balance_base, "14690.00")
        self.assertEqual(res_jan.gl_balance_base, "14690.00")

        res_feb = reconcile_grni_accruals(self.ledger, as_of=date(2026, 2, 28), site_id=self.site_main.id)
        self.assertEqual(res_feb.status, "PASS")
        self.assertEqual(res_feb.subledger_balance_base, "8814.00")
        self.assertEqual(res_feb.gl_balance_base, "8814.00")

    def test_inv13_grni_unmatched_manual_gl_debit_leak_fails(self):
        self._post(
            date(2026, 1, 18),
            "Direct manual debit to GRNI without accrual",
            [
                (self.accounts["2100"], Decimal("420.00"), self.site_branch),
                (self.accounts["1100"], Decimal("-420.00"), self.site_branch),
            ],
        )
        res = reconcile_grni_accruals(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_branch.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "-420.00")
        self.assertEqual(res.variance_base, "420.00")

    # ------------------------------------------------------------------
    # Invariant #14: Supplier Prepayments Subledger vs Prepayment GL
    # ------------------------------------------------------------------
    def test_inv14_fx_supplier_prepayment_partial_application_and_refund_clean(self):
        sup, po = self._create_supplier_and_po("PREP14")
        hist_rate = Decimal("4.10000000")
        prep_base = _q2(Decimal("1000.00") * hist_rate)

        prep_entry = self._post(
            date(2026, 1, 4),
            "FX Supplier Prepayment EUR 1000",
            [
                (self.accounts["1350"], prep_base, self.site_main),
                (self.accounts["1100"], -prep_base, self.site_main),
            ],
            kind="payable",
        )
        sp = SupplierPrepayment.objects.create(
            supplier=sup,
            site=self.site_main,
            purchase_order=po,
            reference="VP-FX-100",
            currency="EUR",
            exchange_rate=hist_rate,
            transaction_amount=Decimal("1000.00"),
            amount=prep_base,
            entry=prep_entry,
        )

        inv_entry = self._post(
            date(2026, 1, 14),
            "FX Supplier Invoice EUR 400",
            [
                (self.accounts["6100"], Decimal("1700.00"), self.site_main),
                (self.accounts["2000-AP"], Decimal("-1700.00"), self.site_main),
            ],
            kind="payable",
        )
        sup_inv = SupplierInvoice.objects.create(
            order=po,
            draft_lines=[],
            declared_total=Decimal("0.00"),
            supplier=sup,
            site=self.site_main,
            supplier_number="INV-PREP-01",
            supplier_number_key="inv-prep-01",
            invoice_date=date(2026, 1, 14),
            due_date=date(2026, 2, 14),
            created_by=self.user,
            status="paid",
            entry=inv_entry,
        )
        app_carry = _q2(Decimal("400.00") * hist_rate)
        app_entry = self._post(
            date(2026, 1, 15),
            "Apply EUR 400 Supplier Prepayment at IAS 21 Historical Rate",
            [
                (self.accounts["2000-AP"], Decimal("1700.00"), self.site_main),
                (self.accounts["1350"], -app_carry, self.site_main),
                (self.accounts["4000"], Decimal("-60.00"), self.site_main),
            ],
            kind="payable",
        )
        SupplierPrepaymentApplication.objects.create(
            prepayment=sp,
            invoice=sup_inv,
            transaction_amount=Decimal("400.00"),
            amount=Decimal("1700.00"),
            prepayment_carrying_amount=app_carry,
            entry=app_entry,
        )

        ref_carry = _q2(Decimal("250.00") * hist_rate)
        ref_entry = self._post(
            date(2026, 1, 22),
            "Refund EUR 250 Supplier Prepayment",
            [
                (self.accounts["1100"], ref_carry, self.site_main),
                (self.accounts["1350"], -ref_carry, self.site_main),
            ],
            kind="payable",
        )
        SupplierPrepaymentRefund.objects.create(
            prepayment=sp,
            bank_account=self.accounts["1100"],
            reference="VPR-FX-100",
            exchange_rate=hist_rate,
            transaction_amount=Decimal("250.00"),
            amount=ref_carry,
            prepayment_carrying_amount=ref_carry,
            entry=ref_entry,
        )

        res = reconcile_supplier_prepayments(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_main.id)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "1435.00")
        self.assertEqual(res.gl_balance_base, "1435.00")
        self.assertEqual(res.variance_base, "0.00")

    def test_inv14_reversed_supplier_prepayment_with_stale_gl_balance_fails(self):
        sup, po = self._create_supplier_and_po("PREP14B")
        orig_entry = self._post(
            date(2026, 1, 6),
            "Supplier Prepayment to be Reversed",
            [
                (self.accounts["1350"], Decimal("900.00"), self.site_branch),
                (self.accounts["1100"], Decimal("-900.00"), self.site_branch),
            ],
            kind="payable",
        )
        rev_entry = self._post(
            date(2026, 1, 8),
            "Broken Reversal Missing 1350 Credit",
            [
                (self.accounts["6100"], Decimal("900.00"), self.site_branch),
                (self.accounts["1100"], Decimal("-900.00"), self.site_branch),
            ],
            kind="payable",
        )
        SupplierPrepayment.objects.create(
            supplier=sup,
            site=self.site_branch,
            purchase_order=po,
            reference="VP-REV-01",
            amount=Decimal("900.00"),
            entry=orig_entry,
            reversed_entry=rev_entry,
        )

        res = reconcile_supplier_prepayments(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_branch.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "900.00")
        self.assertEqual(res.variance_base, "-900.00")

    # ------------------------------------------------------------------
    # Invariant #15: IFRS 16 Lease Schedule Liability vs Lease Liability GL
    # ------------------------------------------------------------------
    def test_inv15_fx_converted_ifrs16_lease_liability_installment_as_of_clean(self):
        fx_rate = Decimal("3.67250000")
        monthly_aed = _q2(Decimal("1000.00") * fx_rate)

        lease = create_and_activate_lease(
            self.ledger.id,
            {
                "code": "LEASE-FX-15",
                "lessor_name": "EuroLift Equipment Leasing",
                "asset_description": "USD Warehouse Forklift Fleet",
                "site_id": self.site_main.id,
                "commencement_date": date(2026, 1, 1),
                "term_months": 12,
                "monthly_payment": str(monthly_aed),
                "annual_discount_rate": "0.06",
            },
            self.user,
            activate=True,
        )

        res_init = reconcile_ifrs16_lease_liability(self.ledger, as_of=date(2026, 1, 1), site_id=self.site_main.id)
        self.assertEqual(res_init.status, "PASS")
        self.assertEqual(res_init.subledger_balance_base, str(lease.initial_lease_liability))
        self.assertEqual(res_init.gl_balance_base, str(lease.initial_lease_liability))

        execute_period_lease_run(self.ledger.id, self.period_jan, self.user)
        first_line = lease.schedule_lines.get(installment_no=1)

        res_jan = reconcile_ifrs16_lease_liability(self.ledger, as_of=date(2026, 1, 31), site_id=None)
        self.assertEqual(res_jan.status, "PASS")
        self.assertEqual(res_jan.subledger_balance_base, str(first_line.closing_liability))
        self.assertEqual(res_jan.gl_balance_base, str(first_line.closing_liability))
        self.assertEqual(res_jan.variance_base, "0.00")

    def test_inv15_terminated_lease_with_residual_gl_liability_fails(self):
        lease = create_and_activate_lease(
            self.ledger.id,
            {
                "code": "LEASE-TERM-15",
                "lessor_name": "Sharjah Retail Mall",
                "asset_description": "Branch Kiosk Space",
                "site_id": self.site_branch.id,
                "commencement_date": date(2026, 1, 1),
                "term_months": 6,
                "monthly_payment": "1000.00",
                "annual_discount_rate": "0.00",
            },
            self.user,
            activate=True,
        )
        lease.status = "terminated"
        lease.save(update_fields=["status"])

        res = reconcile_ifrs16_lease_liability(self.ledger, as_of=None, site_id=self.site_branch.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "6000.00")
        self.assertEqual(res.variance_base, "-6000.00")

    # ------------------------------------------------------------------
    # Invariant #16: IFRS 16 ROU Asset Net Carrying Value vs ROU GL
    # ------------------------------------------------------------------
    def test_inv16_fx_ifrs16_rou_asset_with_initial_direct_costs_net_carrying_clean(self):
        fx_rate = Decimal("3.67250000")
        monthly_aed = _q2(Decimal("2000.00") * fx_rate)
        idc_aed = _q2(Decimal("600.00") * fx_rate)

        lease = create_and_activate_lease(
            self.ledger.id,
            {
                "code": "LEASE-ROU-16",
                "lessor_name": "Precision Lab Leasing",
                "asset_description": "USD Calibration Rig Lease",
                "site_id": self.site_main.id,
                "commencement_date": date(2026, 1, 1),
                "term_months": 10,
                "monthly_payment": str(monthly_aed),
                "annual_discount_rate": "0.04",
                "initial_direct_costs": str(idc_aed),
            },
            self.user,
            activate=True,
        )
        execute_period_lease_run(self.ledger.id, self.period_jan, self.user)
        first_line = lease.schedule_lines.get(installment_no=1)

        res = reconcile_ifrs16_rou_asset(self.ledger, as_of=date(2026, 1, 31), site_id=None)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, str(first_line.closing_rou_carrying))
        self.assertEqual(res.gl_balance_base, str(first_line.closing_rou_carrying))
        self.assertEqual(res.variance_base, "0.00")

    def test_inv16_rou_accumulated_amortization_gl_omission_fails(self):
        create_and_activate_lease(
            self.ledger.id,
            {
                "code": "LEASE-ROU-FAIL",
                "lessor_name": "OfficeTech Rentals",
                "asset_description": "Branch Printer Lease",
                "site_id": self.site_branch.id,
                "commencement_date": date(2026, 1, 1),
                "term_months": 4,
                "monthly_payment": "500.00",
                "annual_discount_rate": "0.00",
            },
            self.user,
            activate=True,
        )
        execute_period_lease_run(self.ledger.id, self.period_jan, self.user)
        self._post(
            date(2026, 1, 31),
            "Erroneous ROU asset capitalization adjustment",
            [
                (self.accounts["ROU-ASSET"], Decimal("500.00"), self.site_branch),
                (self.accounts["1100"], Decimal("-500.00"), self.site_branch),
            ],
        )

        res = reconcile_ifrs16_rou_asset(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_branch.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "1500.00")
        self.assertEqual(res.gl_balance_base, "2500.00")
        self.assertEqual(res.variance_base, "-1000.00")

    # ------------------------------------------------------------------
    # Invariant #17: IAS 20 Deferred Government Grants vs Deferred Grant GL
    # ------------------------------------------------------------------
    def test_inv17_fx_translated_ias20_asset_grant_amortization_as_of_clean(self):
        fx_rate = Decimal("4.10000000")
        grant_aed = _q2(Decimal("10000.00") * fx_rate)

        self._post(
            date(2026, 1, 3),
            "FX Government Grant Receipt EUR 10,000",
            [
                (self.accounts["1100"], grant_aed, self.site_main),
                (self.accounts["DEFERRED-GRANT-INCOME"], -grant_aed, self.site_main),
            ],
        )
        create_government_grant(
            ledger_id=self.ledger.id,
            code="GRANT-FX-17",
            title="Solar Telemetry Upgrade Grant",
            grant_amount_base=grant_aed,
            grant_date=date(2026, 1, 3),
            user=self.user,
            site_id=self.site_main.id,
            useful_life_months=20,
            conditions_met=True,
        )

        execute_period_government_grants_run(self.ledger.id, self.period_jan, self.user)

        res = reconcile_ias20_deferred_grants(self.ledger, as_of=date(2026, 1, 31), site_id=None)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "38950.00")
        self.assertEqual(res.gl_balance_base, "38950.00")
        self.assertEqual(res.variance_base, "0.00")

    def test_inv17_cancelled_government_grant_with_unreversed_deferred_gl_fails(self):
        self._post(
            date(2026, 1, 4),
            "Grant Receipt Later Clawed Back",
            [
                (self.accounts["1100"], Decimal("12000.00"), self.site_branch),
                (self.accounts["DEFERRED-GRANT-INCOME"], Decimal("-12000.00"), self.site_branch),
            ],
        )
        grant = create_government_grant(
            ledger_id=self.ledger.id,
            code="GRANT-CANCEL-17",
            title="Cancelled Training Subsidy",
            grant_amount_base=Decimal("12000.00"),
            grant_date=date(2026, 1, 4),
            user=self.user,
            site_id=self.site_branch.id,
            useful_life_months=12,
            conditions_met=False,
        )
        grant.status = "cancelled"
        grant.save(update_fields=["status"])

        res = reconcile_ias20_deferred_grants(self.ledger, as_of=date(2026, 1, 31), site_id=self.site_branch.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "12000.00")
        self.assertEqual(res.variance_base, "-12000.00")

    # ------------------------------------------------------------------
    # Invariant #18: IAS 40 Investment Property Carrying Value vs GL
    # ------------------------------------------------------------------
    def test_inv18_fx_acquired_ias40_fair_value_and_cost_model_properties_clean(self):
        fx_rate = Decimal("3.67250000")
        cost_aed = _q2(Decimal("100000.00") * fx_rate)

        self._post(
            date(2026, 1, 5),
            "FX Investment Property Acquisition USD 100,000",
            [
                (self.accounts["INVESTMENT-PROPERTY"], cost_aed, self.site_main),
                (self.accounts["1100"], -cost_aed, self.site_main),
            ],
        )
        upsert_investment_property(
            ledger_id=self.ledger.id,
            code="IP-FX-FV-01",
            name="DIFC Commercial Suite",
            acquisition_date=date(2026, 1, 5),
            initial_cost_base=cost_aed,
            latest_fair_value_base=Decimal("380000.00"),
            user=self.user,
            site_id=self.site_main.id,
            measurement_model="fair_value",
        )
        execute_period_investment_properties_run(self.ledger.id, self.period_jan, self.user)

        res = reconcile_ias40_investment_property(self.ledger, as_of=date(2026, 1, 31), site_id=None)
        self.assertEqual(res.status, "PASS")
        self.assertEqual(res.subledger_balance_base, "380000.00")
        self.assertEqual(res.gl_balance_base, "380000.00")
        self.assertEqual(res.variance_base, "0.00")

    def test_inv18_disposed_investment_property_with_remaining_gl_carrying_fails(self):
        self._post(
            date(2026, 1, 7),
            "Branch Investment Warehouse Acquisition",
            [
                (self.accounts["INVESTMENT-PROPERTY"], Decimal("250000.00"), self.site_branch),
                (self.accounts["1100"], Decimal("-250000.00"), self.site_branch),
            ],
        )
        prop = upsert_investment_property(
            ledger_id=self.ledger.id,
            code="IP-DISP-18",
            name="Sharjah Industrial Plot",
            acquisition_date=date(2026, 1, 7),
            initial_cost_base=Decimal("250000.00"),
            latest_fair_value_base=Decimal("250000.00"),
            user=self.user,
            site_id=self.site_branch.id,
            measurement_model="fair_value",
        )
        prop.status = "disposed"
        prop.save(update_fields=["status"])

        res = reconcile_ias40_investment_property(self.ledger, as_of=None, site_id=self.site_branch.id)
        self.assertEqual(res.status, "FAIL")
        self.assertEqual(res.subledger_balance_base, "0.00")
        self.assertEqual(res.gl_balance_base, "250000.00")
        self.assertEqual(res.variance_base, "-250000.00")
