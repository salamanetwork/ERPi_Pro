from decimal import Decimal
from django.db import models


class Customer(models.Model):
    party = models.ForeignKey("parties.Party", on_delete=models.PROTECT, null=True, blank=True)

    def save(self,*args,**kwargs):
        if self._state.adding and self.party_id is None:
            from parties.models import Party
            from parties.matching import match
            self.party_id = match(self,Party.objects)
        return super().save(*args,**kwargs)

    code = models.CharField(max_length=24, unique=True)
    name = models.CharField(max_length=120)
    legal_name = models.CharField(max_length=120, blank=True)
    contact = models.CharField(max_length=120, blank=True)
    billing = models.CharField(max_length=240, blank=True)
    shipping = models.CharField(max_length=240, blank=True)
    tax_id = models.CharField(max_length=60, blank=True)
    terms = models.PositiveSmallIntegerField(default=30)
    active = models.BooleanField(default=True)
    is_deleted = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)
    revision = models.PositiveIntegerField(default=1)


class Document(models.Model):
    kind = models.CharField(max_length=12)
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT)
    source = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="children")
    order = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="documents")
    date = models.DateField()
    expires = models.DateField(null=True)
    due = models.DateField(null=True)
    status = models.CharField(max_length=16)
    revision = models.PositiveIntegerField(default=1)
    lines = models.JSONField(default=list)
    snapshot = models.JSONField(default=dict)
    currency = models.CharField(max_length=3, default="AED")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("1"))
    amount = models.DecimalField(max_digits=22, decimal_places=2, default=0)
    reason = models.CharField(max_length=1000, blank=True)
    actor = models.CharField(max_length=150)

    class Meta:
        indexes = [
            models.Index(fields=['kind', 'site', 'date'], name='rpt_sale_site_date'),
            models.Index(fields=['customer', 'kind', 'date'], name='rpt_sale_party_date'),
            models.Index(fields=['site', 'kind', 'due'], name='rpt_sale_site_due'),
            models.Index(fields=["date", "site"], condition=models.Q(kind="receipt"), name="rpt_receipt_date_site"),
        ]
        constraints = [models.UniqueConstraint(fields=["source"], condition=models.Q(kind="order"),
                                               name="sales_one_order_per_quote")]

    @property
    def number(self):
        prefix = {"quote": "QT", "order": "SO", "delivery": "DN", "invoice": "SI",
                  "receipt": "SR", "return": "RT", "credit": "CN",
                  "prepayment": "DP", "prepay_apply": "PA"}
        return f"{prefix[self.kind]}-{self.pk:06d}"


class PostingEvent(models.Model):
    document = models.OneToOneField(Document, on_delete=models.PROTECT)
    prerequisites = models.ManyToManyField("self", symmetrical=False, blank=True)
    # Immutable economic amounts are stored on the document and its lines.


class CustomerPrepaymentAllocation(models.Model):
    class Status(models.TextChoices):
        RESERVED = "reserved", "Reserved"
        APPLIED = "applied", "Applied"

    prepayment = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="customer_rate_allocations")
    invoice = models.ForeignKey(Document, on_delete=models.PROTECT, related_name="invoice_rate_allocations")
    order = models.ForeignKey(
        Document, null=True, blank=True, on_delete=models.PROTECT, related_name="order_rate_allocations"
    )
    transaction_amount = models.DecimalField(max_digits=26, decimal_places=2)
    consumed_transaction_amount = models.DecimalField(max_digits=26, decimal_places=2, default=Decimal("0.00"))
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("1.00000000"))
    base_amount = models.DecimalField(max_digits=26, decimal_places=2)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.RESERVED)
    apply_document = models.ForeignKey(
        Document, null=True, blank=True, on_delete=models.SET_NULL, related_name="applied_rate_allocations"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=["prepayment", "status"], name="ar_prepay_alloc_status_idx"),
            models.Index(fields=["invoice", "status"], name="ar_inv_prepay_alloc_idx"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["prepayment", "invoice"], name="ar_prepayment_invoice_rate_alloc_uniq"),
            models.CheckConstraint(condition=models.Q(transaction_amount__gt=0), name="ar_prepay_alloc_tx_positive"),
            models.CheckConstraint(
                condition=models.Q(consumed_transaction_amount__gte=0)
                & models.Q(consumed_transaction_amount__lte=models.F("transaction_amount")),
                name="ar_prepay_alloc_consumed_bounds",
            ),
        ]

    @property
    def remaining_reserved_transaction_amount(self):
        if self.status != self.Status.RESERVED:
            return Decimal("0.00")
        return max(Decimal("0.00"), self.transaction_amount - self.consumed_transaction_amount)
