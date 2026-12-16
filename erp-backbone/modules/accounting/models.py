from django.conf import settings
from decimal import Decimal
from django.core.exceptions import ValidationError
from django.db import models

CONTROL_ACCOUNT_CODES = frozenset({
    "1300", "SALES-AR",
    "2200", "AP-CONTROL", "2100",
    "1200", "INV-TRANSIT",
    "1500", "1590",
    "1600", "1650",
    "2600", "EOSB-CONTROL",
})

CONTROL_ACCOUNT_PURPOSES = frozenset({
    "ar_control",
    "ap_control",
    "inventory_asset",
    "fixed_assets_cost",
    "ppe_cost",
    "fixed_assets_accum_depr",
    "accumulated_depreciation",
    "accum_depreciation",
    "eosb_liability",
    "associate_investment",
    "associate_dividend_receivable",
})


class Currency(models.Model):
    code = models.CharField(max_length=3, unique=True)
    name = models.CharField(max_length=64)
    symbol = models.CharField(max_length=8, blank=True)
    decimal_places = models.PositiveSmallIntegerField(default=2)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]


class ExchangeRate(models.Model):
    class RateType(models.TextChoices):
        SPOT = "spot", "Spot"
        AVERAGE = "average", "Average"
        HISTORICAL = "historical", "Historical"
        CLOSING = "closing", "Closing"

    ledger = models.ForeignKey("Ledger", on_delete=models.PROTECT)
    from_currency = models.CharField(max_length=3)
    to_currency = models.CharField(max_length=3)
    effective_date = models.DateField()
    rate_type = models.CharField(max_length=16, choices=RateType.choices, default=RateType.SPOT)
    rate = models.DecimalField(max_digits=18, decimal_places=8)
    source = models.CharField(max_length=24, default="manual")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["ledger", "from_currency", "to_currency", "rate_type", "effective_date"],
                name="rpt_fx_rate_lookup",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["ledger", "from_currency", "to_currency", "effective_date", "rate_type"],
                name="finance_exchange_rate_unique",
            ),
            models.CheckConstraint(
                condition=models.Q(rate__gt=0),
                name="finance_exchange_rate_positive",
            ),
        ]


class Ledger(models.Model):
    currency = models.CharField(max_length=3, default="AED")
    cutoff = models.DateField(null=True)
    activated_at = models.DateTimeField(null=True)
    activated_by = models.CharField(max_length=150, blank=True)
    require_override_reason = models.BooleanField(default=True)
    min_governance_reason_length = models.PositiveSmallIntegerField(default=3)
    enforce_reopen_sod = models.BooleanField(default=False)
    emit_governance_outbox_alerts = models.BooleanField(default=True)


class Period(models.Model):
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT)
    start = models.DateField()
    end = models.DateField()
    closed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ledger", "start"], name="finance_period_start")]


class PeriodCloseAuditLog(models.Model):
    ACTION_CLOSED = "closed"
    ACTION_REOPENED = "reopened"
    ACTION_CHOICES = [
        (ACTION_CLOSED, "Closed"),
        (ACTION_REOPENED, "Reopened"),
    ]

    period = models.ForeignKey(Period, on_delete=models.CASCADE, related_name="close_audit_logs")
    action = models.CharField(max_length=16, choices=ACTION_CHOICES)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    readiness_status = models.CharField(max_length=16, blank=True, default="")
    warnings_count = models.PositiveIntegerField(default=0)
    blocking_count = models.PositiveIntegerField(default=0)
    warnings_acknowledged = models.BooleanField(default=False)
    reason = models.TextField(blank=True, default="")
    readiness_snapshot = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["period", "-created_at"], name="fin_period_audit_idx"),
        ]


class Account(models.Model):
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT)
    code = models.CharField(max_length=24)
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=12)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True)
    detail = models.BooleanField()
    IFRS18_OPERATING = "operating"
    IFRS18_INVESTING = "investing"
    IFRS18_FINANCING = "financing"
    IFRS18_INCOME_TAX = "income_tax"
    IFRS18_CATEGORY_CHOICES = [
        (IFRS18_OPERATING, "Operating"),
        (IFRS18_INVESTING, "Investing"),
        (IFRS18_FINANCING, "Financing"),
        (IFRS18_INCOME_TAX, "Income Tax"),
    ]

    control = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    ifrs18_category = models.CharField(
        max_length=16,
        choices=IFRS18_CATEGORY_CHOICES,
        blank=True,
        default="",
    )

    @property
    def is_effective_control(self) -> bool:
        if self.control or (self.code or "").strip().upper() in CONTROL_ACCOUNT_CODES:
            return True
        if self.pk:
            return self.purpose_mappings.filter(purpose__in=CONTROL_ACCOUNT_PURPOSES).exists()
        return False

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="finance_account_code"),
            models.CheckConstraint(
                condition=models.Q(control=False) | models.Q(detail=True),
                name="fin_account_control_requires_detail",
            ),
        ]


class Rule(models.Model):
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT)
    kind = models.CharField(max_length=24)
    starts = models.DateField()
    inventory = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    offset = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    variance = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", null=True)
    revenue = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", null=True)
    fx_gain_loss = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", null=True)
    created_by = models.CharField(max_length=150)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ledger", "kind", "starts"], name="finance_rule_version")]


class Reference(models.Model):
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12)
    code = models.CharField(max_length=24)
    name = models.CharField(max_length=120)
    rate = models.DecimalField(max_digits=7, decimal_places=4, null=True)
    starts = models.DateField(null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ledger", "kind", "code", "starts"],
                        condition=models.Q(starts__isnull=False), name="finance_reference_version"),
            models.UniqueConstraint(fields=["ledger", "kind", "code"],
                condition=models.Q(starts__isnull=True), name="finance_reference_code")]


class Entry(models.Model):
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT)
    period = models.ForeignKey(Period, on_delete=models.PROTECT, null=True)
    currency = models.CharField(max_length=3, default="AED")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("1.00000000"))
    date = models.DateField()
    source_date = models.DateField(null=True)
    description = models.TextField()
    kind = models.CharField(max_length=16)
    created_by = models.CharField(max_length=150)
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True)
    posting_note = models.CharField(max_length=1000, blank=True)
    revision = models.PositiveIntegerField(default=1)
    rule = models.ForeignKey(Rule, on_delete=models.PROTECT, null=True)
    reversal_of = models.OneToOneField("self", on_delete=models.PROTECT, null=True, related_name="reversed_by")
    original_entry = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="stock_reversals")
    allow_control_accounts = models.BooleanField(default=False)
    opening_balance_source = models.CharField(max_length=255, blank=True, default="")

    def clean(self):
        super().clean()
        normalized_kind = (self.kind or "").strip().lower()
        if normalized_kind == "opening_balance" and not (self.opening_balance_source or "").strip():
            raise ValidationError(
                {"opening_balance_source": "Opening balance entries require a documented opening_balance_source."}
            )
        if self.pk and normalized_kind in ("", "manual") and not self.allow_control_accounts:
            for ln in self.lines.select_related("account").all():
                if ln.account.is_effective_control:
                    raise ValidationError(
                        {"allow_control_accounts": f"Manual posting to control account {ln.account.code} is forbidden."}
                    )

    @property
    def number(self):
        return f"JE-{self.pk:06d}"

    class Meta:
        indexes = [
            models.Index(fields=['ledger', 'date', 'posted_at'], name='rpt_entry_ledger_date'),
            models.Index(fields=["date", "ledger"], name="rpt_entry_date_ledger"),
        ]


class Line(models.Model):
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    amount = models.DecimalField(max_digits=26, decimal_places=2)
    transaction_amount = models.DecimalField(max_digits=26, decimal_places=4, default=Decimal("0.0000"))
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True)
    cost_center = models.ForeignKey(Reference, on_delete=models.PROTECT, null=True)

    class Meta:
        indexes = [
            models.Index(fields=['account', 'site', 'entry'], name='rpt_line_account_site'),
        ]
        constraints = [models.CheckConstraint(condition=~models.Q(amount=0), name="finance_line_nonzero")]


class Posting(models.Model):
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT)
    movement = models.OneToOneField("inventory.Movement", on_delete=models.PROTECT, null=True)
    sale = models.OneToOneField("sales.PostingEvent", on_delete=models.PROTECT, null=True)
    entry = models.OneToOneField(Entry, on_delete=models.PROTECT, null=True)
    state = models.CharField(max_length=12, default="pending")
    error = models.CharField(max_length=80, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['ledger', 'state', 'id'], name='rpt_posting_state'),
        ]
        constraints = [models.CheckConstraint(condition=(
            models.Q(movement__isnull=False, sale__isnull=True) | models.Q(movement__isnull=True, sale__isnull=False)),
            name="finance_posting_one_source")]


class Accrual(models.Model):
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT)
    receipt_movement = models.OneToOneField("inventory.Movement", on_delete=models.PROTECT)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    inventory_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True)
    remaining = models.DecimalField(max_digits=26, decimal_places=2)


class SupplierInvoice(models.Model):
    order = models.ForeignKey("purchasing.PurchaseOrder", on_delete=models.PROTECT)
    supplier = models.ForeignKey("purchasing.Supplier", on_delete=models.PROTECT)
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT)
    supplier_number = models.CharField(max_length=100)
    supplier_number_key = models.CharField(max_length=300)
    invoice_date = models.DateField()
    due_date = models.DateField()
    created_by = models.ForeignKey("auth.User", on_delete=models.PROTECT)
    status = models.CharField(max_length=12, default="draft")
    revision = models.PositiveIntegerField(default=1)
    currency = models.CharField(max_length=3, default="AED")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("1.00000000"))
    draft_lines = models.JSONField()
    declared_total = models.DecimalField(max_digits=26, decimal_places=2)
    snapshot = models.JSONField(default=dict)
    transaction_total = models.DecimalField(max_digits=26, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=26, decimal_places=2, default=0)
    entry = models.OneToOneField(Entry, on_delete=models.PROTECT, null=True, related_name="supplier_invoice")
    reversal_entry = models.OneToOneField(Entry, on_delete=models.PROTECT, null=True, related_name="ap_invoice_reversal")

    @property
    def document_number(self):
        return f"SI-{self.pk:06d}"

    class Meta:
        indexes = [
            models.Index(fields=['site', 'supplier', 'due_date'], name='rpt_ap_party_due'),
            models.Index(fields=['supplier', 'site', 'entry'], name='rpt_ap_party_entry'),
        ]
        constraints = [models.UniqueConstraint(fields=["supplier", "supplier_number_key"],
                                                name="ap_supplier_invoice_number")]


class InvoiceMatch(models.Model):
    invoice = models.ForeignKey(SupplierInvoice, on_delete=models.PROTECT, related_name="matches")
    accrual = models.ForeignKey(Accrual, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=18, decimal_places=3)
    transaction_amount = models.DecimalField(max_digits=26, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=26, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["invoice", "accrual"], name="ap_invoice_receipt_once")]


class SupplierSettlement(models.Model):
    supplier = models.ForeignKey("purchasing.Supplier", on_delete=models.PROTECT)
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT)
    kind = models.CharField(max_length=12)
    reference = models.CharField(max_length=100)
    reason = models.CharField(max_length=1000, blank=True)
    currency = models.CharField(max_length=3, default="AED")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("1.00000000"))
    entry = models.OneToOneField(Entry, on_delete=models.PROTECT, related_name="supplier_settlement")
    transaction_total = models.DecimalField(max_digits=26, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=26, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["supplier", "kind", "reference"],
                                                name="ap_supplier_settlement_reference")]


class SettlementAllocation(models.Model):
    settlement = models.ForeignKey(SupplierSettlement, on_delete=models.PROTECT, related_name="allocations")
    invoice = models.ForeignKey(SupplierInvoice, on_delete=models.PROTECT, related_name="allocations")
    transaction_amount = models.DecimalField(max_digits=26, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=26, decimal_places=2)
    return_movement = models.ForeignKey("inventory.Movement", on_delete=models.PROTECT, null=True)
    match = models.ForeignKey(InvoiceMatch, on_delete=models.PROTECT, null=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["return_movement", "match"],
            condition=models.Q(return_movement__isnull=False), name="ap_return_credit_once")]


class CostCenterScope(models.Model):
    reference = models.OneToOneField(Reference, on_delete=models.PROTECT, related_name="center_scope")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT)
    active = models.BooleanField(default=True)
    revision = models.PositiveIntegerField(default=1)


class BudgetVersion(models.Model):
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT)
    center = models.ForeignKey(Reference, on_delete=models.PROTECT)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    year = models.PositiveSmallIntegerField()
    version = models.PositiveIntegerField()
    state = models.CharField(max_length=12, default="draft")
    current = models.BooleanField(default=False)
    threshold = models.PositiveSmallIntegerField(default=80)
    reason = models.CharField(max_length=1000, blank=True)
    created_by = models.ForeignKey("auth.User", on_delete=models.PROTECT)
    approved_by = models.ForeignKey("auth.User", on_delete=models.PROTECT, null=True, related_name="+")
    approved_at = models.DateTimeField(null=True)
    revision = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "center", "account", "year", "version"], name="budget_version_unique"),
            models.UniqueConstraint(fields=["site", "center", "account", "year"], condition=models.Q(current=True),
                                    name="budget_one_current"),
        ]


class BudgetMonth(models.Model):
    budget = models.ForeignKey(BudgetVersion, on_delete=models.PROTECT, related_name="months")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT)
    center = models.ForeignKey(Reference, on_delete=models.PROTECT)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    year = models.PositiveSmallIntegerField()
    version = models.PositiveIntegerField()
    month = models.PositiveSmallIntegerField()
    amount = models.DecimalField(max_digits=17, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["site", "center", "account", "month", "year", "version"],
                                    name="budget_month_dimensions_unique"),
            models.UniqueConstraint(fields=["budget", "month"], name="budget_header_month_unique"),
            models.CheckConstraint(condition=models.Q(month__gte=1, month__lte=12, amount__gte=0),
                                   name="budget_valid_month_amount"),
        ]


from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender=Ledger)
def ensure_ledger_fx_accounts(sender, instance, created, **kwargs):
    if not created:
        return
    Account.objects.get_or_create(
        ledger=instance,
        code="FX-GAIN",
        defaults={
            "name": "Realized FX Gain",
            "kind": "revenue",
            "detail": True,
            "active": True,
        },
    )
    Account.objects.get_or_create(
        ledger=instance,
        code="FX-LOSS",
        defaults={
            "name": "Realized FX Loss",
            "kind": "expense",
            "detail": True,
            "active": True,
        },
    )
    Account.objects.get_or_create(
        ledger=instance,
        code="SALES-PREPAY",
        defaults={
            "name": "Customer Prepayments",
            "kind": "liability",
            "detail": True,
            "active": True,
            "control": True,
        },
    )
    Account.objects.get_or_create(
        ledger=instance,
        code="AP-PREPAY",
        defaults={
            "name": "Supplier Prepayments",
            "kind": "asset",
            "detail": True,
            "active": True,
            "control": True,
        },
    )
    Account.objects.get_or_create(
        ledger=instance,
        code="SALES-PREPAY",
        defaults={
            "name": "Customer Prepayments",
            "kind": "liability",
            "detail": True,
            "active": True,
            "control": True,
        },
    )
    Account.objects.get_or_create(
        ledger=instance,
        code="AP-PREPAY",
        defaults={
            "name": "Supplier Prepayments",
            "kind": "asset",
            "detail": True,
            "active": True,
            "control": True,
        },
    )


class FxRevaluationRun(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Posted"
        REVERSED = "reversed", "Reversed"

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT)
    period = models.ForeignKey(Period, on_delete=models.PROTECT)
    as_of_date = models.DateField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    auto_reverse_next_period = models.BooleanField(default=True)
    notes = models.CharField(max_length=500, blank=True)
    total_unrealized_gain = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    total_unrealized_loss = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    net_unrealized_delta = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    entry = models.OneToOneField(Entry, on_delete=models.PROTECT, null=True, related_name="fx_revaluation_run")
    reversal_entry = models.OneToOneField(Entry, on_delete=models.PROTECT, null=True, related_name="fx_revaluation_reversal")
    created_by = models.CharField(max_length=150)
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True)
    reversed_by = models.CharField(max_length=150, blank=True)
    reversed_at = models.DateTimeField(null=True)
    revision = models.PositiveIntegerField(default=1)

    @property
    def number(self):
        return f"FXR-{self.pk:06d}"

    class Meta:
        indexes = [
            models.Index(fields=["ledger", "period", "status"], name="rpt_fxr_ledger_period"),
            models.Index(fields=["ledger", "as_of_date"], name="rpt_fxr_ledger_date"),
        ]


class FxRevaluationLine(models.Model):
    class SourceKind(models.TextChoices):
        AR_INVOICE = "ar_invoice", "AR Invoice"
        AP_INVOICE = "ap_invoice", "AP Invoice"
        BANK_ACCOUNT = "bank_account", "Bank Account"
        PAYROLL_LIABILITY = "payroll_liability", "Payroll Liability"
        EXPENSE_CLAIM = "expense_claim", "Expense Claim"

    run = models.ForeignKey(FxRevaluationRun, on_delete=models.CASCADE, related_name="lines")
    source_kind = models.CharField(max_length=20, choices=SourceKind.choices)
    source_id = models.PositiveIntegerField()
    source_reference = models.CharField(max_length=120)
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True)
    account = models.ForeignKey(Account, on_delete=models.PROTECT)
    currency = models.CharField(max_length=3)
    foreign_balance = models.DecimalField(max_digits=26, decimal_places=4)
    book_rate = models.DecimalField(max_digits=18, decimal_places=8)
    closing_rate = models.DecimalField(max_digits=18, decimal_places=8)
    carrying_base_amount = models.DecimalField(max_digits=26, decimal_places=2)
    revalued_base_amount = models.DecimalField(max_digits=26, decimal_places=2)
    unrealized_delta = models.DecimalField(max_digits=26, decimal_places=2)

    class Meta:
        indexes = [
            models.Index(fields=["run", "source_kind"], name="rpt_fxrl_run_kind"),
        ]


class SupplierPrepayment(models.Model):
    supplier = models.ForeignKey("purchasing.Supplier", on_delete=models.PROTECT)
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT)
    purchase_order = models.ForeignKey("purchasing.PurchaseOrder", null=True, blank=True, on_delete=models.PROTECT, related_name="supplier_prepayments")
    reference = models.CharField(max_length=100)
    reason = models.CharField(max_length=1000, blank=True)
    currency = models.CharField(max_length=3, default="AED")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("1.00000000"))
    transaction_amount = models.DecimalField(max_digits=26, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=26, decimal_places=2)
    entry = models.OneToOneField(Entry, on_delete=models.PROTECT, related_name="supplier_prepayment")
    reversed_entry = models.OneToOneField(Entry, null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_supplier_prepayment")

    @property
    def document_number(self):
        return f"VP-{self.pk:06d}"

    class Meta:
        constraints = [models.UniqueConstraint(fields=["supplier", "reference"],
                                                name="ap_supplier_prepayment_reference")]


class SupplierPrepaymentRefund(models.Model):
    prepayment = models.ForeignKey(SupplierPrepayment, on_delete=models.CASCADE, related_name="refunds")
    bank_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="prepayment_refunds")
    reference = models.CharField(max_length=100)
    reason = models.CharField(max_length=1000, blank=True)
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("1.00000000"))
    transaction_amount = models.DecimalField(max_digits=26, decimal_places=2)
    amount = models.DecimalField(max_digits=26, decimal_places=2)
    prepayment_carrying_amount = models.DecimalField(max_digits=26, decimal_places=2, default=0)
    entry = models.OneToOneField(Entry, on_delete=models.PROTECT, related_name="supplier_prepayment_refund")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["prepayment", "reference"],
                name="ap_supplier_prepayment_refund_reference",
            )
        ]


class SupplierPrepaymentApplication(models.Model):
    prepayment = models.ForeignKey(SupplierPrepayment, on_delete=models.PROTECT, related_name="applications")
    invoice = models.ForeignKey(SupplierInvoice, on_delete=models.PROTECT, related_name="prepayment_applications")
    transaction_amount = models.DecimalField(max_digits=26, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=26, decimal_places=2)
    prepayment_carrying_amount = models.DecimalField(max_digits=26, decimal_places=2, default=0)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, related_name="supplier_prepayment_applications")


class SupplierPrepaymentAllocation(models.Model):
    class Status(models.TextChoices):
        RESERVED = "reserved", "Reserved"
        APPLIED = "applied", "Applied"

    prepayment = models.ForeignKey(SupplierPrepayment, on_delete=models.PROTECT, related_name="rate_allocations")
    invoice = models.ForeignKey(SupplierInvoice, on_delete=models.PROTECT, related_name="prepayment_rate_allocations")
    purchase_order = models.ForeignKey(
        "purchasing.PurchaseOrder", null=True, blank=True, on_delete=models.PROTECT, related_name="prepayment_rate_allocations"
    )
    transaction_amount = models.DecimalField(max_digits=26, decimal_places=2)
    consumed_transaction_amount = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("1.00000000"))
    base_amount = models.DecimalField(max_digits=26, decimal_places=2)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RESERVED)
    application = models.ForeignKey(
        SupplierPrepaymentApplication, null=True, blank=True, on_delete=models.SET_NULL, related_name="rate_allocations"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["prepayment", "status"], name="ap_prepay_alloc_status_idx"),
            models.Index(fields=["invoice", "status"], name="ap_inv_prepay_alloc_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["prepayment", "invoice"], name="ap_prepayment_invoice_rate_alloc_uniq"),
            models.CheckConstraint(condition=models.Q(transaction_amount__gt=0), name="ap_prepay_alloc_tx_positive"),
            models.CheckConstraint(
                condition=models.Q(consumed_transaction_amount__gte=0)
                & models.Q(consumed_transaction_amount__lte=models.F("transaction_amount")),
                name="ap_prepay_alloc_consumed_bounds",
            ),
        ]

    @property
    def remaining_reserved_transaction_amount(self):
        if self.status != self.Status.RESERVED:
            return Decimal("0.00")
        return max(Decimal("0.00"), self.transaction_amount - self.consumed_transaction_amount)


class FxAdjustmentLink(models.Model):
    entry = models.OneToOneField(Entry, on_delete=models.PROTECT, related_name="fx_adjustment_link")
    supplier_prepayment = models.ForeignKey(
        SupplierPrepayment, null=True, blank=True, on_delete=models.PROTECT, related_name="fx_adjustment_links"
    )
    supplier_prepayment_application = models.ForeignKey(
        SupplierPrepaymentApplication, null=True, blank=True, on_delete=models.PROTECT, related_name="fx_adjustment_links"
    )
    supplier_prepayment_refund = models.ForeignKey(
        SupplierPrepaymentRefund, null=True, blank=True, on_delete=models.PROTECT, related_name="fx_adjustment_links"
    )
    note = models.CharField(max_length=500, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["supplier_prepayment"], name="fx_adj_link_prepay_idx"),
            models.Index(fields=["supplier_prepayment_refund"], name="fx_adj_link_refund_idx"),
            models.Index(fields=["supplier_prepayment_application"], name="fx_adj_link_app_idx"),
        ]



class DepreciationRun(models.Model):
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="depreciation_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="depreciation_runs")
    run_sequence = models.PositiveIntegerField(default=1)
    run_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_POSTED)
    expense_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    accumulated_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    assets_count = models.PositiveIntegerField(default=0)
    total_amount = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    entry = models.OneToOneField(Entry, on_delete=models.PROTECT, related_name="depreciation_run")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-run_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period", "run_sequence"], name="fin_depr_run_period_seq_uniq"),
            models.CheckConstraint(condition=models.Q(total_amount__gt=0), name="fin_depr_run_total_positive"),
        ]


class DepreciationRunLine(models.Model):
    run = models.ForeignKey(DepreciationRun, on_delete=models.CASCADE, related_name="lines")
    asset_id = models.PositiveIntegerField()
    asset_tag = models.CharField(max_length=60)
    asset_name = models.CharField(max_length=120)
    site_id = models.IntegerField(null=True, blank=True)
    depreciation_amount = models.DecimalField(max_digits=17, decimal_places=2)
    accumulated_after = models.DecimalField(max_digits=17, decimal_places=2)
    net_book_value_after = models.DecimalField(max_digits=17, decimal_places=2)

    class Meta:
        ordering = ["asset_tag", "id"]
        indexes = [
            models.Index(fields=["asset_id"], name="fin_depr_line_asset_idx"),
        ]


class AmortizationSchedule(models.Model):
    TYPE_PREPAID_EXPENSE = "prepaid_expense"
    TYPE_DEFERRED_REVENUE = "deferred_revenue"
    TYPE_CHOICES = [
        (TYPE_PREPAID_EXPENSE, "Prepaid Expense"),
        (TYPE_DEFERRED_REVENUE, "Deferred Revenue"),
    ]

    STATUS_ACTIVE = "active"
    STATUS_COMPLETED = "completed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="amortization_schedules")
    code = models.CharField(max_length=48)
    name = models.CharField(max_length=160)
    schedule_type = models.CharField(max_length=24, choices=TYPE_CHOICES)
    reference_number = models.CharField(max_length=80, blank=True, default="")
    start_date = models.DateField()
    total_months = models.PositiveIntegerField()
    total_amount = models.DecimalField(max_digits=17, decimal_places=2)
    amortized_amount = models.DecimalField(max_digits=17, decimal_places=2, default=Decimal("0.00"))
    months_recognized = models.PositiveIntegerField(default=0)
    deferral_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    recognition_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    site = models.ForeignKey("backbone.Site", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    cost_center = models.ForeignKey(Reference, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    cancelled_on = models.DateField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True, default="")
    notes = models.TextField(blank=True, default="")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_amort_sched_code_uniq"),
            models.CheckConstraint(condition=models.Q(total_amount__gt=0), name="fin_amort_sched_total_pos"),
            models.CheckConstraint(condition=models.Q(total_months__gte=1), name="fin_amort_sched_months_pos"),
        ]
        indexes = [
            models.Index(fields=["ledger", "status", "start_date"], name="fin_amort_sched_status_idx"),
        ]

    @property
    def remaining_amount(self) -> Decimal:
        return (self.total_amount - self.amortized_amount).quantize(Decimal("0.01"))


class AmortizationRun(models.Model):
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="amortization_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="amortization_runs")
    run_sequence = models.PositiveIntegerField(default=1)
    run_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_POSTED)
    schedules_count = models.PositiveIntegerField(default=0)
    prepaid_total = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    deferred_revenue_total = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    total_amount = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    entry = models.OneToOneField(Entry, on_delete=models.PROTECT, related_name="amortization_run")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-run_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period", "run_sequence"], name="fin_amort_run_period_seq_uniq"),
            models.CheckConstraint(condition=models.Q(total_amount__gt=0), name="fin_amort_run_total_pos"),
        ]


class AmortizationRunLine(models.Model):
    run = models.ForeignKey(AmortizationRun, on_delete=models.CASCADE, related_name="lines")
    schedule = models.ForeignKey(AmortizationSchedule, on_delete=models.PROTECT, related_name="run_lines")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="amortization_lines")
    schedule_code = models.CharField(max_length=48)
    schedule_name = models.CharField(max_length=160)
    schedule_type = models.CharField(max_length=24)
    month_number = models.PositiveIntegerField()
    site_id = models.IntegerField(null=True, blank=True)
    cost_center_id = models.IntegerField(null=True, blank=True)
    amount = models.DecimalField(max_digits=17, decimal_places=2)
    amortized_after = models.DecimalField(max_digits=17, decimal_places=2)
    remaining_after = models.DecimalField(max_digits=17, decimal_places=2)

    class Meta:
        ordering = ["schedule_code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["schedule", "period"], name="fin_amort_line_sched_period_uniq"),
        ]
        indexes = [
            models.Index(fields=["schedule"], name="fin_amort_line_sched_idx"),
        ]


class TaxReturnFiling(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_FILED = "filed"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_FILED, "Filed"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="tax_return_filings")
    period = models.ForeignKey(Period, null=True, blank=True, on_delete=models.PROTECT, related_name="tax_return_filings")
    site = models.ForeignKey("backbone.Site", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    date_from = models.DateField()
    date_to = models.DateField()
    tax_authority = models.CharField(max_length=80, blank=True, default="FTA")
    filing_reference = models.CharField(max_length=100, blank=True, default="")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    output_vat = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    input_vat = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    reverse_charge_vat = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    net_vat_payable = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    summary_snapshot = models.JSONField(default=dict)
    notes = models.TextField(blank=True, default="")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    filed_by = models.CharField(max_length=150, blank=True)
    filed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-date_to", "-id"]
        indexes = [
            models.Index(fields=["ledger", "date_from", "date_to", "status"], name="fin_tax_filing_range_idx"),
        ]


class IntercompanyEliminationRule(models.Model):
    KIND_BALANCE_SHEET = "balance_sheet"
    KIND_INCOME_STATEMENT = "income_statement"
    KIND_CHOICES = [
        (KIND_BALANCE_SHEET, "Balance Sheet"),
        (KIND_INCOME_STATEMENT, "Income Statement"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="intercompany_rules")
    code = models.CharField(max_length=48)
    name = models.CharField(max_length=160)
    elimination_kind = models.CharField(max_length=24, choices=KIND_CHOICES, default=KIND_BALANCE_SHEET)
    source_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    reciprocal_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    active = models.BooleanField(default=True)
    notes = models.CharField(max_length=300, blank=True, default="")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_ic_rule_code_uniq"),
        ]


class ECLProvisionRule(models.Model):
    ledger = models.OneToOneField(Ledger, on_delete=models.PROTECT, related_name="ecl_rule")
    rate_current = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0050"))
    rate_1_30 = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0200"))
    rate_31_60 = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0500"))
    rate_61_90 = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.1500"))
    rate_90_plus = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.5000"))
    active = models.BooleanField(default=True)
    updated_by = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class ECLRun(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="ecl_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="ecl_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    gross_receivables_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    required_allowance_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    existing_allowance_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    net_adjustment_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    bucket_breakdown = models.JSONField(default=dict)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_ecl_run_ledger_period_uniq"),
        ]


class LeaseContract(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_ACTIVE = "active"
    STATUS_TERMINATED = "terminated"
    STATUS_COMPLETED = "completed"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_ACTIVE, "Active"),
        (STATUS_TERMINATED, "Terminated"),
        (STATUS_COMPLETED, "Completed"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="lease_contracts")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    code = models.CharField(max_length=40)
    lessor_name = models.CharField(max_length=160)
    asset_description = models.CharField(max_length=240)
    commencement_date = models.DateField()
    term_months = models.PositiveIntegerField()
    monthly_payment = models.DecimalField(max_digits=18, decimal_places=2)
    annual_discount_rate = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0600"))
    initial_direct_costs = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    prepaid_lease_payment = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    initial_lease_liability = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    initial_rou_asset = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    recognition_entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-commencement_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_lease_contract_code_uniq"),
        ]


class LeaseScheduleLine(models.Model):
    contract = models.ForeignKey(LeaseContract, on_delete=models.CASCADE, related_name="schedule_lines")
    installment_no = models.PositiveIntegerField()
    period_month = models.DateField()
    due_date = models.DateField()
    opening_liability = models.DecimalField(max_digits=18, decimal_places=2)
    lease_payment = models.DecimalField(max_digits=18, decimal_places=2)
    interest_expense = models.DecimalField(max_digits=18, decimal_places=2)
    principal_reduction = models.DecimalField(max_digits=18, decimal_places=2)
    closing_liability = models.DecimalField(max_digits=18, decimal_places=2)
    rou_amortization = models.DecimalField(max_digits=18, decimal_places=2)
    closing_rou_carrying = models.DecimalField(max_digits=18, decimal_places=2)
    posted_entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["contract_id", "installment_no"]
        constraints = [
            models.UniqueConstraint(fields=["contract", "installment_no"], name="fin_lease_sched_inst_uniq"),
        ]


class DeferredTaxConfig(models.Model):
    ledger = models.OneToOneField(Ledger, on_delete=models.PROTECT, related_name="deferred_tax_config")
    corporate_tax_rate = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0900"))
    jurisdiction = models.CharField(max_length=40, default="uae_ct")
    active = models.BooleanField(default=True)
    updated_by = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class DeferredTaxItem(models.Model):
    CATEGORY_CHOICES = [
        ("fixed_assets", "Fixed Assets / Depreciation"),
        ("eosb_provision", "IAS 19 EOSB Provision"),
        ("ecl_allowance", "IFRS 9 ECL Allowance"),
        ("lease_rou_net", "IFRS 16 Net Lease ROU/Liability"),
        ("other_temp_diff", "Other Temporary Difference"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="deferred_tax_items")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    category = models.CharField(max_length=32, choices=CATEGORY_CHOICES, default="other_temp_diff")
    carrying_amount = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    tax_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    is_liability_item = models.BooleanField(default=False)
    active = models.BooleanField(default=True)
    updated_by = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_dt_item_code_uniq"),
        ]


class DeferredTaxRun(models.Model):
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="deferred_tax_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="deferred_tax_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    tax_rate = models.DecimalField(max_digits=7, decimal_places=4)
    deductible_temp_diff = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    taxable_temp_diff = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    required_dta_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    required_dtl_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    prior_net_dta_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    net_dta_movement_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    item_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_dt_run_ledger_period_uniq"),
        ]


class ProvisionCase(models.Model):
    """IAS 37 Provisions, Contingent Liabilities & Contingent Assets."""
    CAT_WARRANTY = "warranty"
    CAT_LEGAL = "legal"
    CAT_ONEROUS = "onerous_contract"
    CAT_RESTRUCTURING = "restructuring"
    CATEGORY_CHOICES = [
        (CAT_WARRANTY, "Product / Service Warranty"),
        (CAT_LEGAL, "Legal Claim / Litigation"),
        (CAT_ONEROUS, "Onerous Contract"),
        (CAT_RESTRUCTURING, "Restructuring"),
    ]

    PROB_PROBABLE = "probable"
    PROB_POSSIBLE = "possible"
    PROB_REMOTE = "remote"
    PROBABILITY_CHOICES = [
        (PROB_PROBABLE, "Probable (>50% - Recognize Liability)"),
        (PROB_POSSIBLE, "Possible (Disclose Contingent Liability Only)"),
        (PROB_REMOTE, "Remote (No Recognition or Disclosure)"),
    ]

    STATUS_OPEN = "open"
    STATUS_SETTLED = "settled"
    STATUS_RELEASED = "released"
    STATUS_CHOICES = [
        (STATUS_OPEN, "Open"),
        (STATUS_SETTLED, "Settled / Fully Utilized"),
        (STATUS_RELEASED, "Released / Reversed"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="provision_cases")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    code = models.CharField(max_length=40)
    title = models.CharField(max_length=180)
    category = models.CharField(max_length=24, choices=CATEGORY_CHOICES, default=CAT_LEGAL)
    probability = models.CharField(max_length=16, choices=PROBABILITY_CHOICES, default=PROB_PROBABLE)
    recognized_date = models.DateField()
    estimated_amount_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    utilized_amount_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    released_amount_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_OPEN)
    notes = models.TextField(blank=True)
    initial_entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    last_reviewed_period = models.ForeignKey(Period, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-recognized_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_provision_case_code_uniq"),
        ]

    @property
    def remaining_balance_base(self) -> Decimal:
        rem = self.estimated_amount_base - self.utilized_amount_base - self.released_amount_base
        return rem if rem > Decimal("0.00") else Decimal("0.00")


class ProvisionMovement(models.Model):
    """IAS 37 subsequent measurement: increase, reversal (IAS 37.59), or utilization (IAS 37.61)."""
    TYPE_RECOGNITION = "recognition"
    TYPE_INCREASE = "increase"
    TYPE_REVERSAL = "reversal"
    TYPE_UTILIZATION = "utilization"
    MOVEMENT_CHOICES = [
        (TYPE_RECOGNITION, "Initial Recognition"),
        (TYPE_INCREASE, "Provision Increase"),
        (TYPE_REVERSAL, "Unused Provision Reversal"),
        (TYPE_UTILIZATION, "Actual Claim Utilization"),
    ]

    provision = models.ForeignKey(ProvisionCase, on_delete=models.CASCADE, related_name="movements")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="+")
    movement_date = models.DateField()
    movement_type = models.CharField(max_length=16, choices=MOVEMENT_CHOICES)
    amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    notes = models.CharField(max_length=255, blank=True)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["movement_date", "id"]


class WarrantyProvisionPolicy(models.Model):
    """Automated IAS 37 warranty accrual policy as a percentage of net sales invoices."""
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="warranty_policies")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    name = models.CharField(max_length=140)
    warranty_months = models.PositiveIntegerField(default=12)
    provision_rate_pct = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0250"))
    provision_case = models.ForeignKey(ProvisionCase, on_delete=models.PROTECT, related_name="warranty_policies")
    active = models.BooleanField(default=True)
    updated_by = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]


class WarrantyAccrualRecord(models.Model):
    """Per-invoice IAS 37 warranty accrual tracking with automatic expiry release."""
    STATUS_ACTIVE = "active"
    STATUS_RELEASED = "expired_released"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active Warranty Window"),
        (STATUS_RELEASED, "Expired & Released"),
    ]

    policy = models.ForeignKey(WarrantyProvisionPolicy, on_delete=models.PROTECT, related_name="accrual_records")
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="warranty_accruals")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="+")
    invoice_ref = models.CharField(max_length=64)
    invoice_date = models.DateField()
    expiry_date = models.DateField()
    net_sales_base = models.DecimalField(max_digits=18, decimal_places=2)
    accrued_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    release_entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-invoice_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "invoice_ref"], name="fin_warranty_invoice_ref_uniq"),
        ]


class CorporateTaxAdjustment(models.Model):
    """UAE Corporate Tax (IAS 12) permanent & temporary taxable profit adjustments."""
    TYPE_ADDBACK = "non_deductible_addback"
    TYPE_EXEMPT = "exempt_income"
    TYPE_CHOICES = [
        (TYPE_ADDBACK, "Non-Deductible Expense Add-Back"),
        (TYPE_EXEMPT, "Exempt Income Deduction"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="corporate_tax_adjustments")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="corporate_tax_adjustments")
    code = models.CharField(max_length=40)
    description = models.CharField(max_length=180)
    adjustment_type = models.CharField(max_length=28, choices=TYPE_CHOICES, default=TYPE_ADDBACK)
    amount_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    notes = models.CharField(max_length=255, blank=True)
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period", "code"], name="fin_ct_adj_period_code_uniq"),
        ]


class CorporateTaxReturn(models.Model):
    """UAE Corporate Tax (9% above 375,000 AED threshold) period computation & GL posting."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="corporate_tax_returns")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="corporate_tax_returns")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    accounting_profit_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    non_deductible_addbacks_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    exempt_income_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    taxable_income_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    exempt_threshold_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("375000.00"))
    taxable_above_threshold_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    tax_rate = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0900"))
    current_tax_expense_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    deferred_tax_movement_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_tax_expense_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    adjustment_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_ct_return_ledger_period_uniq"),
        ]


class RevenueContract(models.Model):
    """IFRS 15 Revenue from Contracts with Customers (Multi-Obligation & POC)."""
    STATUS_ACTIVE = "active"
    STATUS_COMPLETED = "completed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_COMPLETED, "Completed"),
        (STATUS_CANCELLED, "Cancelled"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="revenue_contracts")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    project = models.ForeignKey("projects.Project", on_delete=models.PROTECT, null=True, blank=True, related_name="revenue_contracts")
    contract_number = models.CharField(max_length=48)
    customer_name = models.CharField(max_length=160)
    contract_date = models.DateField()
    total_transaction_price_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    billed_to_date_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    recognized_to_date_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    notes = models.TextField(blank=True)
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-contract_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "contract_number"], name="fin_rev_contract_num_uniq"),
        ]

    @property
    def contract_asset_balance_base(self) -> Decimal:
        diff = self.recognized_to_date_base - self.billed_to_date_base
        return diff if diff > Decimal("0.00") else Decimal("0.00")

    @property
    def contract_liability_balance_base(self) -> Decimal:
        diff = self.billed_to_date_base - self.recognized_to_date_base
        return diff if diff > Decimal("0.00") else Decimal("0.00")


class PerformanceObligation(models.Model):
    """IFRS 15 distinct performance obligation with SSP allocation & POC measurement."""
    METHOD_COST = "cost_to_cost"
    METHOD_HOURS = "hours_to_hours"
    METHOD_MILESTONE = "milestone_pct"
    METHOD_CHOICES = [
        (METHOD_COST, "Input Cost-to-Cost POC"),
        (METHOD_HOURS, "Input Hours-to-Hours POC"),
        (METHOD_MILESTONE, "Output Milestone / Direct %"),
    ]

    contract = models.ForeignKey(RevenueContract, on_delete=models.CASCADE, related_name="obligations")
    code = models.CharField(max_length=40)
    description = models.CharField(max_length=180)
    standalone_selling_price_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    allocated_price_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    recognition_method = models.CharField(max_length=20, choices=METHOD_CHOICES, default=METHOD_COST)
    estimated_total_cost_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    actual_cost_to_date_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    estimated_total_hours = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    actual_hours_to_date = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    manual_completion_pct = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0000"))
    recognized_amount_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["contract", "code"], name="fin_perf_obligation_code_uniq"),
        ]


class ContractRevenueScheduleRun(models.Model):
    """Period-end IFRS 15 POC revenue recognition and Contract Asset/Liability posting."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="contract_revenue_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="contract_revenue_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    recognized_delta_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    contract_asset_delta_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    contract_liability_delta_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    contract_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_rev_run_ledger_period_uniq"),
        ]


class CashGeneratingUnit(models.Model):
    """IAS 36 Cash-Generating Unit (CGU) for asset impairment grouping."""
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="cgus")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    discount_rate = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.1000"))
    has_impairment_indicator = models.BooleanField(default=True)
    active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_cgu_ledger_code_uniq"),
        ]


class ImpairmentTestRun(models.Model):
    """IAS 36 Period-end Impairment Testing & Reversal Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="impairment_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="impairment_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total_impairment_loss_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_impairment_reversal_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_impairment_run_ledger_period_uniq"),
        ]


class ImpairmentTestLine(models.Model):
    """IAS 36 Individual Asset or CGU Recoverable Amount vs Carrying Amount line."""
    run = models.ForeignKey(ImpairmentTestRun, on_delete=models.CASCADE, related_name="lines")
    cgu = models.ForeignKey(CashGeneratingUnit, on_delete=models.PROTECT, null=True, blank=True, related_name="test_lines")
    asset = models.ForeignKey("assets.Asset", on_delete=models.PROTECT, null=True, blank=True, related_name="impairment_lines")
    carrying_amount_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    prior_accumulated_impairment_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    fair_value_less_costs_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    value_in_use_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    recoverable_amount_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    impairment_loss_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    impairment_reversal_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    depreciated_historical_cap_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))


class QualifyingAssetProject(models.Model):
    """IAS 23 Qualifying Asset / Capital Project eligible for Borrowing Cost Capitalization."""
    BORROWING_SPECIFIC = "specific"
    BORROWING_GENERAL = "general"
    BORROWING_CHOICES = [
        (BORROWING_SPECIFIC, "Specific Borrowing Facility"),
        (BORROWING_GENERAL, "General Weighted-Average Pool"),
    ]

    STATUS_ACTIVE = "active"
    STATUS_SUSPENDED = "suspended"
    STATUS_COMPLETED = "completed"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active Construction"),
        (STATUS_SUSPENDED, "Suspended"),
        (STATUS_COMPLETED, "Completed / Ready for Use"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="qualifying_assets")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    project = models.ForeignKey("projects.Project", on_delete=models.PROTECT, null=True, blank=True, related_name="qualifying_assets")
    asset = models.ForeignKey("assets.Asset", on_delete=models.PROTECT, null=True, blank=True, related_name="qualifying_projects")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    borrowing_type = models.CharField(max_length=16, choices=BORROWING_CHOICES, default=BORROWING_SPECIFIC)
    annual_interest_rate = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0600"))
    accumulated_expenditure_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    specific_borrowing_principal_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    temporary_investment_income_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    capitalized_to_date_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    commencement_date = models.DateField()
    cessation_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_qual_asset_ledger_code_uniq"),
        ]


class BorrowingCostCapitalizationRun(models.Model):
    """IAS 23 Period-end Borrowing Cost Capitalization batch run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="borrowing_cap_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="borrowing_cap_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total_capitalized_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    project_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_borrowing_cap_ledger_period_uniq"),
        ]


class GovernmentGrant(models.Model):
    """IAS 20 Government Grant (Asset-related deferred income or Income-related)."""
    TYPE_ASSET = "asset_related"
    TYPE_INCOME = "income_related"
    TYPE_CHOICES = [
        (TYPE_ASSET, "Grant Related to Assets (Deferred Income)"),
        (TYPE_INCOME, "Grant Related to Income"),
    ]

    STATUS_ACTIVE = "active"
    STATUS_COMPLETED = "completed"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_COMPLETED, "Fully Recognized"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="government_grants")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    asset = models.ForeignKey("assets.Asset", on_delete=models.PROTECT, null=True, blank=True, related_name="government_grants")
    code = models.CharField(max_length=40)
    title = models.CharField(max_length=160)
    grant_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_ASSET)
    grant_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    recognized_to_date_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    useful_life_months = models.PositiveIntegerField(default=60)
    grant_date = models.DateField()
    conditions_met = models.BooleanField(default=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_gov_grant_ledger_code_uniq"),
        ]


class GovernmentGrantAmortizationRun(models.Model):
    """IAS 20 Period-end Grant Recognition / Deferred Income Amortization Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="grant_amort_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="grant_amort_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total_recognized_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    grant_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_grant_amort_ledger_period_uniq"),
        ]


class InvestmentProperty(models.Model):
    """IAS 40 Investment Property (Fair Value Model or Cost Model)."""
    MODEL_FAIR_VALUE = "fair_value"
    MODEL_COST = "cost"
    MODEL_CHOICES = [
        (MODEL_FAIR_VALUE, "Fair Value Model (IAS 40.33)"),
        (MODEL_COST, "Cost Model (IAS 40.56)"),
    ]

    STATUS_ACTIVE = "active"
    STATUS_DISPOSED = "disposed"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_DISPOSED, "Disposed"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="investment_properties")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    measurement_model = models.CharField(max_length=16, choices=MODEL_CHOICES, default=MODEL_FAIR_VALUE)
    acquisition_date = models.DateField()
    initial_cost_base = models.DecimalField(max_digits=18, decimal_places=2)
    carrying_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    latest_fair_value_base = models.DecimalField(max_digits=18, decimal_places=2)
    useful_life_months = models.PositiveIntegerField(default=240)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_inv_prop_ledger_code_uniq"),
        ]


class InvestmentPropertyValuationRun(models.Model):
    """IAS 40 Period-end Fair Value Remeasurement or Cost Depreciation Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="inv_prop_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="inv_prop_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total_fv_gain_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_fv_loss_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_cost_depreciation_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    property_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_inv_prop_run_ledger_period_uniq"),
        ]


class HeldForSaleAsset(models.Model):
    """IFRS 5 Non-current Asset (or Disposal Group) Held for Sale."""
    STATUS_HELD = "held_for_sale"
    STATUS_SOLD = "sold"
    STATUS_RECLASSIFIED = "reclassified"
    STATUS_CHOICES = [
        (STATUS_HELD, "Held for Sale (Depreciation Ceased)"),
        (STATUS_SOLD, "Disposed / Sold"),
        (STATUS_RECLASSIFIED, "Reclassified Back to Held for Use"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="held_for_sale_assets")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    asset = models.ForeignKey("assets.Asset", on_delete=models.PROTECT, null=True, blank=True, related_name="hfs_classifications")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    classification_date = models.DateField()
    initial_carrying_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    current_carrying_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    fair_value_less_costs_to_sell_base = models.DecimalField(max_digits=18, decimal_places=2)
    cumulative_writedown_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    is_discontinued_operation = models.BooleanField(default=False)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_HELD)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_hfs_asset_ledger_code_uniq"),
        ]


class HeldForSaleValuationRun(models.Model):
    """IFRS 5 Period-end Lower of Carrying Amount or Fair Value Less Costs to Sell Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="hfs_valuation_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="hfs_valuation_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total_writedown_loss_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_reversal_gain_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    asset_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_hfs_val_run_ledger_period_uniq"),
        ]


class HedgingInstrument(models.Model):
    """IFRS 9 Hedge Accounting Relationship & Derivative Instrument."""
    TYPE_FAIR_VALUE = "fair_value_hedge"
    TYPE_CASH_FLOW = "cash_flow_hedge"
    TYPE_CHOICES = [
        (TYPE_FAIR_VALUE, "Fair Value Hedge (IFRS 9.6.5.8)"),
        (TYPE_CASH_FLOW, "Cash Flow Hedge (IFRS 9.6.5.11)"),
    ]

    STATUS_ACTIVE = "active"
    STATUS_SETTLED = "settled"
    STATUS_DISCONTINUED = "discontinued"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active Designated Hedge"),
        (STATUS_SETTLED, "Settled"),
        (STATUS_DISCONTINUED, "Discontinued"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="hedging_instruments")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    hedge_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_CASH_FLOW)
    hedged_item_description = models.CharField(max_length=200)
    notional_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    designation_date = models.DateField()
    maturity_date = models.DateField()
    instrument_fv_change_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    hedged_item_fv_change_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_hedge_inst_ledger_code_uniq"),
        ]


class HedgeEffectivenessRun(models.Model):
    """IFRS 9 Period-end Hedge Effectiveness Testing & MtM Posting Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="hedge_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="hedge_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total_oci_effective_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_pnl_gain_loss_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    instrument_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_hedge_run_ledger_period_uniq"),
        ]


class ShareBasedPaymentPlan(models.Model):
    """IFRS 2 Share-based Payment Plan (Equity-settled or Cash-settled SARs)."""
    SETTLEMENT_EQUITY = "equity_settled"
    SETTLEMENT_CASH = "cash_settled"
    SETTLEMENT_CHOICES = [
        (SETTLEMENT_EQUITY, "Equity-Settled (IFRS 2.10)"),
        (SETTLEMENT_CASH, "Cash-Settled SARs (IFRS 2.30)"),
    ]

    STATUS_ACTIVE = "active"
    STATUS_VESTED = "vested"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active Vesting"),
        (STATUS_VESTED, "Fully Vested"),
        (STATUS_CANCELLED, "Forfeited / Cancelled"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="sbp_plans")
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    settlement_type = models.CharField(max_length=20, choices=SETTLEMENT_CHOICES, default=SETTLEMENT_EQUITY)
    grant_date = models.DateField()
    vesting_months = models.PositiveIntegerField(default=36)
    elapsed_months = models.PositiveIntegerField(default=0)
    granted_units = models.DecimalField(max_digits=18, decimal_places=2)
    expected_forfeiture_rate_pct = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("0.0000"))
    grant_date_fair_value_base = models.DecimalField(max_digits=18, decimal_places=4)
    current_fair_value_base = models.DecimalField(max_digits=18, decimal_places=4)
    cumulative_recognized_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_sbp_plan_ledger_code_uniq"),
        ]


class ShareBasedPaymentRun(models.Model):
    """IFRS 2 Period-end Vesting Expense & Liability/Equity Reserve Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="sbp_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="sbp_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total_equity_settled_expense_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_cash_settled_expense_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    plan_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_sbp_run_ledger_period_uniq"),
        ]


class EquityShareCapital(models.Model):
    """IAS 33 Share Capital & Potential Dilutive Instruments Register."""
    CLASS_ORDINARY = "ordinary"
    CLASS_PREFERENCE = "preference"
    CLASS_DILUTIVE_OPTION = "dilutive_option"
    CLASS_CHOICES = [
        (CLASS_ORDINARY, "Ordinary Shares"),
        (CLASS_PREFERENCE, "Cumulative Preference Shares"),
        (CLASS_DILUTIVE_OPTION, "Dilutive Options / Convertibles"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="share_capital_classes")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    share_class = models.CharField(max_length=20, choices=CLASS_CHOICES, default=CLASS_ORDINARY)
    shares_count = models.DecimalField(max_digits=18, decimal_places=2)
    weighting_factor = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("1.0000"))
    preference_dividend_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    incremental_earnings_effect_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    active = models.BooleanField(default=True)
    effective_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_share_cap_ledger_code_uniq"),
        ]


class EarningsPerShareRun(models.Model):
    """IAS 33 Period-end Basic & Diluted EPS Computation Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="eps_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="eps_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    net_profit_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    preference_dividends_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    attributable_ordinary_earnings_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    weighted_avg_ordinary_shares = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    dilutive_incremental_shares = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    basic_eps = models.DecimalField(max_digits=18, decimal_places=4, default=Decimal("0.0000"))
    diluted_eps = models.DecimalField(max_digits=18, decimal_places=4, default=Decimal("0.0000"))
    eps_breakdown = models.JSONField(default=dict)
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_eps_run_ledger_period_uniq"),
        ]


class AssociateInvestment(models.Model):
    """IAS 28 Investment in Associates & Joint Ventures (Equity Method)."""
    STATUS_ACTIVE = "active"
    STATUS_DISPOSED = "disposed"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_DISPOSED, "Disposed"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="associate_investments")
    code = models.CharField(max_length=40)
    associate_name = models.CharField(max_length=160)
    ownership_pct = models.DecimalField(max_digits=7, decimal_places=4)
    acquisition_date = models.DateField()
    initial_cost_base = models.DecimalField(max_digits=18, decimal_places=2)
    carrying_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    cumulative_share_profit_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    cumulative_dividends_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    unrecognized_losses_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_assoc_inv_ledger_code_uniq"),
        ]


class AssociateEquityMethodRun(models.Model):
    """IAS 28 Period-end Equity Method Share of Profit & Dividends Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="associate_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="associate_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total_share_of_profit_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_dividends_received_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    associate_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    distribution_entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    audit_reason = models.CharField(max_length=240, blank=True)
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_assoc_run_ledger_period_uniq"),
        ]


class AssociateDividendDeclaration(models.Model):
    """IAS 28.10 Declared Dividend Receivable Tracker for Associates & Joint Ventures."""
    STATUS_OPEN = "open"
    STATUS_SETTLED = "settled"
    STATUS_CHOICES = [
        (STATUS_OPEN, "Open"),
        (STATUS_SETTLED, "Settled"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="associate_dividend_declarations")
    associate = models.ForeignKey(AssociateInvestment, on_delete=models.PROTECT, related_name="dividend_declarations")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="associate_dividend_declarations")
    declared_date = models.DateField()
    declared_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    collected_amount_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_OPEN)
    declaration_entry = models.ForeignKey(Entry, on_delete=models.PROTECT, related_name="+", null=True, blank=True)
    receivable_account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        related_name="associate_dividend_declarations",
        null=True,
        blank=True,
    )
    is_opening_balance = models.BooleanField(default=False)
    audit_reason = models.CharField(max_length=240, blank=True)
    notes = models.TextField(blank=True)
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-declared_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(declaration_entry__isnull=False)
                    | (models.Q(is_opening_balance=True) & ~models.Q(audit_reason=""))
                ),
                name="fin_assoc_div_decl_entry_or_opening_reason_chk",
            ),
        ]

    @property
    def open_receivable_base(self) -> Decimal:
        return (self.declared_amount_base - self.collected_amount_base).quantize(Decimal("0.01"))


class AssociateDividendReceipt(models.Model):
    """IAS 28 Cash Settlement Receipt Against a Declared Associate Dividend."""
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="associate_dividend_receipts")
    declaration = models.ForeignKey(AssociateDividendDeclaration, on_delete=models.PROTECT, related_name="receipts")
    associate = models.ForeignKey(AssociateInvestment, on_delete=models.PROTECT, related_name="dividend_receipts")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="associate_dividend_receipts")
    receipt_date = models.DateField()
    amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    receipt_entry = models.ForeignKey(Entry, on_delete=models.PROTECT, related_name="+")
    created_by = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-receipt_date", "-id"]


class BusinessCombination(models.Model):
    """IFRS 3 Business Combinations & Goodwill / Bargain Purchase Register."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="business_combinations")
    code = models.CharField(max_length=40)
    acquiree_name = models.CharField(max_length=160)
    acquisition_date = models.DateField()
    ownership_acquired_pct = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("100.0000"))
    consideration_transferred_base = models.DecimalField(max_digits=18, decimal_places=2)
    non_controlling_interest_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    identifiable_net_assets_fv_base = models.DecimalField(max_digits=18, decimal_places=2)
    goodwill_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    bargain_purchase_gain_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    audit_reason = models.CharField(max_length=240, blank=True)
    notes = models.TextField(blank=True)
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-acquisition_date", "code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_bus_comb_ledger_code_uniq"),
        ]


class OperatingSegment(models.Model):
    """IFRS 8 Operating & Geographical Segment Definition."""
    TYPE_OPERATING = "operating"
    TYPE_GEOGRAPHICAL = "geographical"
    TYPE_CHOICES = [
        (TYPE_OPERATING, "Operating Segment"),
        (TYPE_GEOGRAPHICAL, "Geographical Segment"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="operating_segments")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    segment_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_OPERATING)
    cost_center_prefix = models.CharField(max_length=40, blank=True)
    allocated_assets_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    allocated_liabilities_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_op_seg_ledger_code_uniq"),
        ]


class ActuarialBenefitPlan(models.Model):
    """IAS 19 Defined Benefit & Long-Term Employee Benefit Plan."""
    TYPE_EOSB = "eosb"
    TYPE_PENSION = "pension"
    TYPE_LONG_TERM = "long_term"
    TYPE_CHOICES = [
        (TYPE_EOSB, "End of Service Benefit (EOSB)"),
        (TYPE_PENSION, "Defined Benefit Pension"),
        (TYPE_LONG_TERM, "Other Long-Term Benefit"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="benefit_plans")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    plan_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_EOSB)
    discount_rate_pct = models.DecimalField(max_digits=7, decimal_places=4, default=Decimal("4.5000"))
    present_value_obligation_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    plan_assets_fv_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    current_service_cost_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    actuarial_gain_loss_oci_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_ias19_plan_ledger_code_uniq"),
        ]


class EmployeeBenefitValuationRun(models.Model):
    """IAS 19 Period-end Defined Benefit & HR EOSB Reconciliation Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="benefit_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="benefit_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    hr_eosb_liability_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_service_and_interest_cost_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    total_actuarial_oci_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    net_defined_benefit_liability_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    plan_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    audit_reason = models.CharField(max_length=240, blank=True)
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_ias19_run_ledger_period_uniq"),
        ]


class RelatedParty(models.Model):
    """IAS 24 Related Party Register."""
    REL_PARENT = "parent"
    REL_SUBSIDIARY = "subsidiary"
    REL_ASSOCIATE = "associate"
    REL_KMP = "kmp"
    REL_SHAREHOLDER = "shareholder"
    REL_CHOICES = [
        (REL_PARENT, "Parent Entity"),
        (REL_SUBSIDIARY, "Subsidiary"),
        (REL_ASSOCIATE, "Associate / JV"),
        (REL_KMP, "Key Management Personnel (KMP)"),
        (REL_SHAREHOLDER, "Major Shareholder"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="related_parties")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    relationship_type = models.CharField(max_length=20, choices=REL_CHOICES, default=REL_KMP)
    tax_id = models.CharField(max_length=64, blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_rel_party_ledger_code_uniq"),
        ]


class RelatedPartyTransaction(models.Model):
    """IAS 24 Disclosable Related Party Transaction & Outstanding Balance."""
    NATURE_GOODS_SERVICES = "goods_services"
    NATURE_COMPENSATION = "kmp_compensation"
    NATURE_FINANCING = "loan_financing"
    NATURE_DIVIDEND = "dividend"
    NATURE_CHOICES = [
        (NATURE_GOODS_SERVICES, "Goods & Services"),
        (NATURE_COMPENSATION, "KMP Compensation"),
        (NATURE_FINANCING, "Loan / Financing"),
        (NATURE_DIVIDEND, "Dividend Distribution"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="related_party_transactions")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="related_party_transactions")
    related_party = models.ForeignKey(RelatedParty, on_delete=models.PROTECT, related_name="transactions")
    transaction_date = models.DateField()
    nature = models.CharField(max_length=24, choices=NATURE_CHOICES, default=NATURE_GOODS_SERVICES)
    description = models.CharField(max_length=240)
    transaction_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    outstanding_balance_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    arms_length = models.BooleanField(default=True)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-transaction_date", "-id"]


class SubsequentEvent(models.Model):
    """IAS 10 Events After the Reporting Period Register."""
    TYPE_ADJUSTING = "adjusting"
    TYPE_NON_ADJUSTING = "non_adjusting"
    TYPE_CHOICES = [
        (TYPE_ADJUSTING, "Adjusting Event"),
        (TYPE_NON_ADJUSTING, "Non-Adjusting Event (Disclosure Only)"),
    ]
    STATUS_OPEN = "open"
    STATUS_RESOLVED = "resolved"
    STATUS_CHOICES = [
        (STATUS_OPEN, "Open / Pending"),
        (STATUS_RESOLVED, "Resolved / Disclosed"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="subsequent_events")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="subsequent_events")
    code = models.CharField(max_length=40)
    title = models.CharField(max_length=160)
    event_date = models.DateField()
    event_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_NON_ADJUSTING)
    financial_impact_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_OPEN)
    description = models.TextField(blank=True)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    resolved_by = models.CharField(max_length=150, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-event_date", "code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_sub_evt_ledger_code_uniq"),
        ]


class BiologicalAsset(models.Model):
    """IAS 41 Agriculture & Biological Assets Register."""
    CATEGORY_BEARER_PRODUCE = "agricultural_produce"
    CATEGORY_LIVESTOCK = "livestock"
    CATEGORY_CROPS = "consumable_crops"
    CATEGORY_CHOICES = [
        (CATEGORY_LIVESTOCK, "Livestock / Herd"),
        (CATEGORY_CROPS, "Consumable Crops / Plantations"),
        (CATEGORY_BEARER_PRODUCE, "Agricultural Produce at Harvest"),
    ]
    STATUS_ACTIVE = "active"
    STATUS_HARVESTED = "harvested"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "Active"),
        (STATUS_HARVESTED, "Harvested / Sold"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="biological_assets")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    category = models.CharField(max_length=24, choices=CATEGORY_CHOICES, default=CATEGORY_CROPS)
    acquisition_date = models.DateField()
    quantity = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("1.00"))
    carrying_amount_base = models.DecimalField(max_digits=18, decimal_places=2)
    fair_value_less_costs_to_sell_base = models.DecimalField(max_digits=18, decimal_places=2)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_bio_asset_ledger_code_uniq"),
        ]


class BiologicalAssetValuationRun(models.Model):
    """IAS 41 Period-end Fair Value Less Costs to Sell Re-measurement Run."""
    STATUS_DRAFT = "draft"
    STATUS_POSTED = "posted"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Draft"),
        (STATUS_POSTED, "Posted"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="biological_runs")
    period = models.ForeignKey(Period, on_delete=models.PROTECT, related_name="biological_runs")
    as_of_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    total_fv_gain_loss_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    asset_breakdown = models.JSONField(default=list)
    entry = models.ForeignKey(Entry, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    audit_reason = models.CharField(max_length=240, blank=True)
    posted_by = models.CharField(max_length=150, blank=True)
    posted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-as_of_date", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "period"], name="fin_bio_run_ledger_period_uniq"),
        ]


class ManagementPerformanceMeasure(models.Model):
    """IFRS 18 Management-Defined Performance Measures (MPMs) & Reconciliation Register."""
    CATEGORY_OPERATING = "operating"
    CATEGORY_INVESTING = "investing"
    CATEGORY_FINANCING = "financing"
    CATEGORY_CHOICES = [
        (CATEGORY_OPERATING, "Operating Category"),
        (CATEGORY_INVESTING, "Investing Category"),
        (CATEGORY_FINANCING, "Financing Category"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="ifrs18_mpms")
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    subtotal_category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default=CATEGORY_OPERATING)
    adjustment_amount_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    tax_effect_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    nci_effect_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    rationale = models.TextField(blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["code", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "code"], name="fin_ifrs18_mpm_ledger_code_uniq"),
        ]


class AccountPurposeMapping(models.Model):
    """Explicit per-ledger mapping of semantic accounting purposes to validated detail accounts."""
    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="account_purpose_mappings")
    purpose = models.CharField(max_length=80)
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="purpose_mappings")
    notes = models.CharField(max_length=240, blank=True)
    updated_by = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["purpose", "id"]
        constraints = [
            models.UniqueConstraint(fields=["ledger", "purpose"], name="fin_acc_purpose_map_ledger_purpose_uniq"),
        ]

    def clean(self) -> None:
        super().clean()
        purpose_norm = (self.purpose or "").strip()
        if self.account_id and self.ledger_id and self.account.ledger_id != self.ledger_id:
            raise ValidationError({"account": "Mapped account must belong to the same ledger."})
        if purpose_norm in CONTROL_ACCOUNT_PURPOSES and self.account_id:
            if not self.account.active:
                raise ValidationError({"account": f"Control purpose '{purpose_norm}' requires an active account."})
            if not self.account.detail:
                raise ValidationError({"account": f"Control purpose '{purpose_norm}' requires a postable detail account."})

    def save(self, *args, **kwargs):
        self.purpose = (self.purpose or "").strip()
        self.full_clean()
        super().save(*args, **kwargs)
        if self.purpose in CONTROL_ACCOUNT_PURPOSES and self.account_id and not self.account.control:
            Account.objects.filter(pk=self.account_id, control=False).update(control=True)
            self.account.control = True

    def __str__(self) -> str:
        return f"{self.ledger_id}:{self.purpose} -> {self.account.code}"




class FairValueMeasurement(models.Model):
    """IFRS 13 Fair Value Hierarchy Measurement & Level 3 Reconciliation Register."""
    LEVEL_1 = "level_1"
    LEVEL_2 = "level_2"
    LEVEL_3 = "level_3"
    LEVEL_CHOICES = [
        (LEVEL_1, "Level 1 — Quoted Prices in Active Markets"),
        (LEVEL_2, "Level 2 — Observable Inputs"),
        (LEVEL_3, "Level 3 — Significant Unobservable Inputs"),
    ]

    ledger = models.ForeignKey(Ledger, on_delete=models.PROTECT, related_name="fair_value_measurements")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, null=True, blank=True, related_name="fair_value_measurements")
    code = models.CharField(max_length=40)
    instrument_name = models.CharField(max_length=160)
    hierarchy_level = models.CharField(max_length=16, choices=LEVEL_CHOICES, default=LEVEL_1)
    measurement_date = models.DateField()
    valuation_technique = models.CharField(max_length=80, default="market_approach")
    unobservable_inputs_note = models.TextField(blank=True)
    opening_fair_value_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    unrealized_gain_loss_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    additions_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    disposals_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    transfers_in_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    transfers_out_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    closing_fair_value_base = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    recurring = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["hierarchy_level", "code", "-measurement_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["ledger", "code", "measurement_date"],
                name="fin_fv_meas_ledger_code_date_uniq",
            ),
        ]


from . import signals as _accounting_signals  # noqa: E402,F401


class CustomReportTemplate(models.Model):
    FORMAT_CHOICES = [
        ("json", "JSON"),
        ("csv", "CSV"),
        ("xlsx", "Excel XLSX"),
        ("pdf", "PDF"),
    ]

    name_en = models.CharField(max_length=160)
    name_ar = models.CharField(max_length=160, blank=True, default="")
    description = models.TextField(blank=True, default="")
    currency = models.CharField(max_length=3, default="AED")
    account_kinds = models.JSONField(default=list, blank=True)
    account_code_prefixes = models.JSONField(default=list, blank=True)
    cost_center_code = models.CharField(max_length=24, blank=True, default="")
    default_format = models.CharField(max_length=8, choices=FORMAT_CHOICES, default="xlsx")
    is_active = models.BooleanField(default=True)
    created_by = models.CharField(max_length=150, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.name_en
