from datetime import date
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.db.models import Sum
from django.test import TestCase
from backbone.http import Problem
from .business_combinations import create_business_combination, post_business_combination
from .employee_benefits import execute_period_employee_benefits_run, upsert_benefit_plan
from .ifrs18_presentation import generate_ifrs18_income_statement, upsert_ifrs18_mpm
from .migrations import __path__ as _mig_path
import importlib
from .models import Account, AccountPurposeMapping, Ledger, Period, SubsequentEvent
from .subsequent_events import resolve_subsequent_event, upsert_subsequent_event

User = get_user_model()


class TaskAD1ToD4Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="task_a_auditor", password="Pass!2026")
        self.ledger = Ledger.objects.first() or Ledger.objects.create(currency="AED")
        self.period = Period.objects.create(
            ledger=self.ledger,
            start=date(2026, 8, 1),
            end=date(2026, 8, 31),
        )

    def _acc(self, code: str, name: str, kind: str, purpose: str | None = None, ifrs18_category: str = "") -> Account:
        acc, _ = Account.objects.get_or_create(
            ledger=self.ledger,
            code=code,
            defaults={
                "name": name,
                "kind": kind,
                "detail": True,
                "active": True,
                "ifrs18_category": ifrs18_category,
            },
        )
        if ifrs18_category and acc.ifrs18_category != ifrs18_category:
            acc.ifrs18_category = ifrs18_category
            acc.save(update_fields=["ifrs18_category"])
        if purpose:
            AccountPurposeMapping.objects.update_or_create(
                ledger=self.ledger,
                purpose=purpose,
                defaults={"account": acc, "notes": f"Test mapping {purpose}"},
            )
        return acc

    # ------------------------------------------------------------------
    # A1 — IFRS 3: Per-component AccountPurposeMapping (Goodwill, NCI, Bargain)
    # ------------------------------------------------------------------
    def test_01_ifrs3_goodwill_and_nci_use_distinct_purpose_mappings(self):
        na_acc = self._acc("1810", "Identifiable Net Assets", "asset", "business_combination_net_assets")
        gw_acc = self._acc("1820", "Acquisition Goodwill", "asset", "business_combination_goodwill")
        consid_acc = self._acc("2810", "Acquisition Consideration Payable", "liability", "business_combination_consideration")
        nci_acc = self._acc("3200", "Non-Controlling Interest", "equity", "business_combination_nci")

        comb = create_business_combination(
            ledger_id=self.ledger.id,
            code="IFRS3-A1-01",
            acquiree_name="Gulf Automation LLC",
            acquisition_date=date(2026, 8, 10),
            ownership_acquired_pct="80.0000",
            consideration_transferred_base=Decimal("300000.00"),
            non_controlling_interest_base=Decimal("60000.00"),
            identifiable_net_assets_fv_base=Decimal("280000.00"),
            user=self.user,
        )
        self.assertEqual(comb.goodwill_base, Decimal("80000.00"))
        self.assertEqual(comb.bargain_purchase_gain_base, Decimal("0.00"))

        posted = post_business_combination(comb.id, self.period, self.user)
        self.assertIsNotNone(posted.entry_id)
        lines_by_code = {ln.account.code: ln.amount for ln in posted.entry.lines.select_related("account")}
        self.assertEqual(lines_by_code[na_acc.code], Decimal("280000.00"))
        self.assertEqual(lines_by_code[gw_acc.code], Decimal("80000.00"))
        self.assertEqual(lines_by_code[consid_acc.code], Decimal("-300000.00"))
        self.assertEqual(lines_by_code[nci_acc.code], Decimal("-60000.00"))
        self.assertEqual(posted.entry.lines.aggregate(s=Sum("amount"))["s"], Decimal("0.00"))

    def test_02_ifrs3_bargain_purchase_gain_posts_to_mapped_gain_account(self):
        na_acc = self._acc("1810", "Identifiable Net Assets", "asset", "business_combination_net_assets")
        consid_acc = self._acc("2810", "Acquisition Consideration Payable", "liability", "business_combination_consideration")
        gain_acc = self._acc("7190", "Bargain Purchase Gain", "income", "business_combination_bargain_gain")

        comb = create_business_combination(
            ledger_id=self.ledger.id,
            code="IFRS3-A1-02",
            acquiree_name="Distressed Plant Co",
            acquisition_date=date(2026, 8, 15),
            consideration_transferred_base=Decimal("150000.00"),
            identifiable_net_assets_fv_base=Decimal("190000.00"),
            user=self.user,
        )
        self.assertEqual(comb.goodwill_base, Decimal("0.00"))
        self.assertEqual(comb.bargain_purchase_gain_base, Decimal("40000.00"))

        posted = post_business_combination(comb.id, self.period, self.user)
        lines_by_code = {ln.account.code: ln.amount for ln in posted.entry.lines.select_related("account")}
        self.assertEqual(lines_by_code[na_acc.code], Decimal("190000.00"))
        self.assertEqual(lines_by_code[consid_acc.code], Decimal("-150000.00"))
        self.assertEqual(lines_by_code[gain_acc.code], Decimal("-40000.00"))

    # ------------------------------------------------------------------
    # A2 — IFRS 18: Explicit Account.ifrs18_category + Idempotent Backfill
    # ------------------------------------------------------------------
    def test_03_ifrs18_explicit_category_overrides_keyword_heuristics(self):
        # Account name contains "interest" & "investment" words, yet explicit category is "operating"
        rev_acc = self._acc("4100", "Core Operating Revenue", "revenue", ifrs18_category=Account.IFRS18_OPERATING)
        custom_op_exp = self._acc(
            "6210",
            "Interest-Bearing Customer Rebate Expense",
            "expense",
            ifrs18_category=Account.IFRS18_OPERATING,
        )
        fin_exp = self._acc("7510", "Term Loan Cost", "expense", ifrs18_category=Account.IFRS18_FINANCING)
        inv_inc = self._acc("7110", "Associate Share Result", "income", ifrs18_category=Account.IFRS18_INVESTING)
        tax_exp = self._acc("8910", "Corporate Levy", "expense", ifrs18_category=Account.IFRS18_INCOME_TAX)
        cash = self._acc("1010", "Operating Bank", "asset")

        from .engine_base import FinancialEngine

        FinancialEngine.post_journal(
            self.ledger,
            self.period,
            date(2026, 8, 20),
            self.user,
            "IFRS 18 Explicit Category Test",
            "adjustment",
            [
                (cash, Decimal("67000.00")),
                (rev_acc, Decimal("-100000.00")),
                (custom_op_exp, Decimal("15000.00")),
                (inv_inc, Decimal("-10000.00")),
                (fin_exp, Decimal("20000.00")),
                (tax_exp, Decimal("8000.00")),
            ],
        )
        upsert_ifrs18_mpm(
            ledger_id=self.ledger.id,
            code="ADJ-OP-EBITDA",
            name="Adjusted Operating Profit",
            user=self.user,
            subtotal_category="operating",
            adjustment_amount_base=Decimal("5000.00"),
        )

        rep = generate_ifrs18_income_statement(self.ledger, self.period)
        self.assertEqual(rep["operating_profit_base"], "85000.00")
        self.assertEqual(rep["investing_category_base"], "10000.00")
        self.assertEqual(rep["profit_before_financing_and_tax_base"], "95000.00")
        self.assertEqual(rep["financing_category_base"], "-20000.00")
        self.assertEqual(rep["profit_before_tax_base"], "75000.00")
        self.assertEqual(rep["income_tax_category_base"], "-8000.00")
        self.assertEqual(rep["net_profit_base"], "67000.00")
        self.assertEqual(rep["mpm_reconciliations"][0]["adjusted_mpm_base"], "90000.00")

    def test_04_ifrs18_migration_backfill_is_idempotent_and_rejects_invalid_category(self):
        mig0052 = importlib.import_module("modules.accounting.migrations.0052_v2361_task_a_ifrs18_category_and_mappings")
        from django.apps import apps

        acc_tax = self._acc("8950", "Deferred Tax Expense", "expense")
        Account.objects.filter(pk=acc_tax.pk).update(ifrs18_category="")

        # Run forwards twice -> idempotent
        mig0052.forwards(apps, None)
        count_after_first = AccountPurposeMapping.objects.filter(ledger=self.ledger).count()
        mig0052.forwards(apps, None)
        count_after_second = AccountPurposeMapping.objects.filter(ledger=self.ledger).count()

        acc_tax.refresh_from_db()
        self.assertEqual(acc_tax.ifrs18_category, Account.IFRS18_INCOME_TAX)
        self.assertEqual(count_after_first, count_after_second)

        # Invalid explicit category raises Problem 409
        rev = self._acc("4199", "Sales", "revenue")
        cash = self._acc("1011", "Cash", "asset")
        from .engine_base import FinancialEngine

        FinancialEngine.post_journal(
            self.ledger,
            self.period,
            date(2026, 8, 21),
            self.user,
            "Invalid Cat Entry",
            "adjustment",
            [(cash, Decimal("100.00")), (rev, Decimal("-100.00"))],
        )
        Account.objects.filter(pk=rev.pk).update(ifrs18_category="bogus_cat")
        with self.assertRaises(Problem) as ctx:
            generate_ifrs18_income_statement(self.ledger, self.period)
        self.assertEqual(ctx.exception.status, 409)

    # ------------------------------------------------------------------
    # A3 — IAS 10: Event-Type -> Entry-Template Mapping
    # ------------------------------------------------------------------
    def test_05_ias10_event_templates_route_to_distinct_mapped_accounts(self):
        legal_exp = self._acc("5310", "Legal Claims Expense", "expense", "subsequent_event_legal_expense")
        legal_liab = self._acc("2310", "Legal Provisions Payable", "liability", "subsequent_event_legal_liability")
        bd_exp = self._acc("5320", "Bad Debt Write-Off", "expense", "subsequent_event_bad_debt_expense")
        ar_allow = self._acc("1290", "Allowance for Doubtful Accounts", "asset", "subsequent_event_ar_allowance")

        ev_legal = upsert_subsequent_event(
            ledger_id=self.ledger.id,
            period=self.period,
            code="IAS10-LEGAL-1",
            title="Arbitration Award",
            event_date=date(2026, 9, 4),
            user=self.user,
            event_type=SubsequentEvent.TYPE_ADJUSTING,
            financial_impact_base=Decimal("18000.00"),
            template_key="legal_settlement",
        )
        ev_bankrupt = upsert_subsequent_event(
            ledger_id=self.ledger.id,
            period=self.period,
            code="IAS10-CUST-1",
            title="Major Customer Liquidation",
            event_date=date(2026, 9, 6),
            user=self.user,
            event_type=SubsequentEvent.TYPE_ADJUSTING,
            financial_impact_base=Decimal("9500.00"),
            template_key="customer_bankruptcy",
        )

        res_legal = resolve_subsequent_event(ev_legal.id, self.user)
        res_bankrupt = resolve_subsequent_event(ev_bankrupt.id, self.user)

        legal_lines = {ln.account.code: ln.amount for ln in res_legal.entry.lines.select_related("account")}
        bankrupt_lines = {ln.account.code: ln.amount for ln in res_bankrupt.entry.lines.select_related("account")}

        self.assertEqual(legal_lines, {legal_exp.code: Decimal("18000.00"), legal_liab.code: Decimal("-18000.00")})
        self.assertEqual(bankrupt_lines, {bd_exp.code: Decimal("9500.00"), ar_allow.code: Decimal("-9500.00")})

    def test_06_ias10_non_adjusting_event_discloses_without_posting_gl_entry(self):
        ev = upsert_subsequent_event(
            ledger_id=self.ledger.id,
            period=self.period,
            code="IAS10-NONADJ-1",
            title="Post-Period Warehouse Expansion Announcement",
            event_date=date(2026, 9, 10),
            user=self.user,
            event_type=SubsequentEvent.TYPE_NON_ADJUSTING,
            financial_impact_base=Decimal("500000.00"),
            description="Material capital commitment after reporting date.",
        )
        resolved = resolve_subsequent_event(ev.id, self.user)
        self.assertEqual(resolved.status, SubsequentEvent.STATUS_RESOLVED)
        self.assertIsNone(resolved.entry_id)

    # ------------------------------------------------------------------
    # A4 — IAS 19: OCI Reconciliation (service=0, interest=0, actuarial!=0)
    # ------------------------------------------------------------------
    def test_07_ias19_zero_service_and_interest_posts_actuarial_oci_remeasurement(self):
        oci_acc = self._acc("3410", "Actuarial Remeasurement OCI Reserve", "equity", "employee_benefit_actuarial_oci_reserve")
        dbo_acc = self._acc("2610", "Defined Benefit Obligation Liability", "liability", "defined_benefit_obligation_liability")

        upsert_benefit_plan(
            ledger_id=self.ledger.id,
            code="IAS19-OCI-ONLY",
            name="Frozen Pension Plan",
            user=self.user,
            plan_type="pension",
            discount_rate_pct="0.0000",
            present_value_obligation_base=Decimal("100000.00"),
            plan_assets_fv_base=Decimal("100000.00"),  # net liability = 0 -> interest_cost = 0
            current_service_cost_base=Decimal("0.00"),     # service_cost = 0
            actuarial_gain_loss_oci_base=Decimal("14250.00"),  # actuarial loss != 0
        )

        run = execute_period_employee_benefits_run(self.ledger.id, self.period, self.user)
        self.assertEqual(run.total_service_and_interest_cost_base, Decimal("0.00"))
        self.assertEqual(run.total_actuarial_oci_base, Decimal("14250.00"))
        self.assertIsNotNone(run.entry_id)

        lines = {ln.account.code: ln.amount for ln in run.entry.lines.select_related("account")}
        self.assertEqual(lines, {oci_acc.code: Decimal("14250.00"), dbo_acc.code: Decimal("-14250.00")})
        self.assertEqual(run.entry.lines.aggregate(s=Sum("amount"))["s"], Decimal("0.00"))

    def test_08_ias19_combined_service_interest_and_oci_gain_reconciliation(self):
        exp_acc = self._acc("5610", "Actuarial Service & Interest Expense", "expense", "employee_benefit_service_and_interest_expense")
        oci_acc = self._acc("3410", "Actuarial Remeasurement OCI Reserve", "equity", "employee_benefit_actuarial_oci_reserve")
        dbo_acc = self._acc("2610", "Defined Benefit Obligation Liability", "liability", "defined_benefit_obligation_liability")

        # PVO=240,000, discount=6% -> monthly interest = 240,000 * 0.06 / 12 = 1,200.00
        # service = 3,800.00 -> total_cost = 5,000.00; actuarial gain in OCI = -2,000.00 -> net DBO credit = 3,000.00
        upsert_benefit_plan(
            ledger_id=self.ledger.id,
            code="IAS19-FULL-1",
            name="Executive Defined Benefit Plan",
            user=self.user,
            plan_type="pension",
            discount_rate_pct="6.0000",
            present_value_obligation_base=Decimal("240000.00"),
            plan_assets_fv_base=Decimal("0.00"),
            current_service_cost_base=Decimal("3800.00"),
            actuarial_gain_loss_oci_base=Decimal("-2000.00"),
        )

        run = execute_period_employee_benefits_run(self.ledger.id, self.period, self.user)
        self.assertEqual(run.total_service_and_interest_cost_base, Decimal("5000.00"))
        self.assertEqual(run.total_actuarial_oci_base, Decimal("-2000.00"))
        self.assertIsNotNone(run.entry_id)

        lines = {ln.account.code: ln.amount for ln in run.entry.lines.select_related("account")}
        self.assertEqual(
            lines,
            {
                exp_acc.code: Decimal("5000.00"),
                oci_acc.code: Decimal("-2000.00"),
                dbo_acc.code: Decimal("-3000.00"),
            },
        )
        self.assertEqual(run.entry.lines.aggregate(s=Sum("amount"))["s"], Decimal("0.00"))

    def test_ifrs3_acquisition_fresh_install_correct_accounts(self):
        from accounting.models import AccountPurposeMapping, Line
        from accounting.subledger_reconciliation import run_subledger_reconciliation

        expected = {
            "business_combination_net_assets": ("1860", "asset"),
            "business_combination_goodwill": ("1800", "asset"),
            "business_combination_bargain_gain": ("BC-BARGAIN-GAIN", "revenue"),
            "business_combination_consideration": ("BC-CONSIDERATION", "liability"),
            "business_combination_nci": ("NCI-EQUITY", "equity"),
        }
        for purpose, (exp_code, exp_kind) in expected.items():
            mapping = AccountPurposeMapping.objects.filter(ledger=self.ledger, purpose=purpose).select_related("account").first()
            self.assertIsNotNone(mapping, f"Missing fresh-install mapping for {purpose}")
            self.assertEqual(mapping.account.code, exp_code)
            self.assertEqual(mapping.account.kind, exp_kind)
            self.assertFalse(mapping.account.control, f"{purpose} must NOT map to a control account")
            self.assertNotIn(mapping.account.code, ("1100", "2100", "3100"))

        bc = create_business_combination(
            ledger_id=self.ledger.id,
            code="BC-FRESH-001",
            acquiree_name="Gulf Automation LLC",
            acquisition_date=date(2026, 12, 10),
            consideration_transferred_base=Decimal("800000.00"),
            identifiable_net_assets_fv_base=Decimal("700000.00"),
            non_controlling_interest_base=Decimal("150000.00"),
            ownership_acquired_pct="80.0000",
            user=self.user,
        )
        post_business_combination(bc.id, self.period, self.user)
        bc.refresh_from_db()
        self.assertIsNotNone(bc.entry_id)

        lines_by_code = {
            ln.account.code: ln.amount
            for ln in Line.objects.filter(entry_id=bc.entry_id).select_related("account")
        }
        self.assertEqual(lines_by_code.get("1860"), Decimal("700000.00"))
        self.assertEqual(lines_by_code.get("1800"), Decimal("250000.00"))
        self.assertEqual(lines_by_code.get("BC-CONSIDERATION"), Decimal("-800000.00"))
        self.assertEqual(lines_by_code.get("NCI-EQUITY"), Decimal("-150000.00"))

        recon = run_subledger_reconciliation(self.ledger)
        self.assertEqual(recon["status"], "CLEAN")
        self.assertEqual(recon["passed_count"], 18)
