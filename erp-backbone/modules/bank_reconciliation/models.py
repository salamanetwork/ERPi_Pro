from decimal import Decimal
from django.db import models

PROTECT = models.PROTECT


class BankProfile(models.Model):
    site = models.ForeignKey("backbone.Site", on_delete=PROTECT)
    account = models.ForeignKey("accounting.Account", on_delete=PROTECT)
    charges = models.ForeignKey("accounting.Account", on_delete=PROTECT, related_name="+")
    interest = models.ForeignKey("accounting.Account", on_delete=PROTECT, related_name="+")
    name = models.CharField(max_length=100)
    last_four = models.CharField(max_length=4)
    currency = models.CharField(max_length=3)
    tolerance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    last_balance = models.DecimalField(max_digits=24, decimal_places=2, null=True)
    last_date = models.DateField(null=True)
    revision = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["site", "account"], name="bank_profile_per_site_gl")]


class BankStatement(models.Model):
    profile = models.ForeignKey(BankProfile, on_delete=PROTECT)
    start = models.DateField()
    end = models.DateField()
    opening_balance = models.DecimalField(max_digits=24, decimal_places=2)
    statement_ending_balance = models.DecimalField(max_digits=24, decimal_places=2)
    status = models.CharField(max_length=16, default="draft")
    revision = models.PositiveIntegerField(default=1)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["profile"], condition=~models.Q(status="reconciled"), name="bank_one_open_statement")]


class BankMatch(models.Model):
    statement = models.ForeignKey(BankStatement, on_delete=PROTECT)
    actor = models.ForeignKey("auth.User", on_delete=PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    realized_fx_gain_loss = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    fx_posting_entry = models.ForeignKey("accounting.Entry", on_delete=PROTECT, null=True, blank=True, related_name="+")


class BankStatementLine(models.Model):
    statement = models.ForeignKey(BankStatement, on_delete=PROTECT, related_name="lines")
    date = models.DateField()
    description = models.CharField(max_length=300)
    reference = models.CharField(max_length=150, blank=True)
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, default=Decimal("1.00000000"))
    amount = models.DecimalField(max_digits=22, decimal_places=2)
    base_amount = models.DecimalField(max_digits=22, decimal_places=2, null=True)
    running_balance = models.DecimalField(max_digits=24, decimal_places=2, null=True)
    match = models.ForeignKey(BankMatch, null=True, on_delete=PROTECT)

    @property
    def fx_diff_to_gl(self):
        from accounting.models import ExchangeRate
        ledger = self.statement.profile.account.ledger
        currency = self.statement.profile.currency
        if not currency or currency == ledger.currency:
            return Decimal("0.00")
        spot = (
            ExchangeRate.objects.filter(
                ledger=ledger,
                from_currency=currency,
                to_currency=ledger.currency,
                rate_type="SPOT",
                effective_date__lte=self.date,
            )
            .order_by("-effective_date", "-id")
            .values_list("rate", flat=True)
            .first()
        )
        if not spot:
            return Decimal("0.00")
        bank_base = self.base_amount if self.base_amount is not None else (self.amount * self.exchange_rate).quantize(Decimal("0.01"))
        gl_spot_base = (self.amount * spot).quantize(Decimal("0.01"))
        return (bank_base - gl_spot_base).quantize(Decimal("0.01"))


class ClearedLine(models.Model):
    match = models.ForeignKey(BankMatch, on_delete=PROTECT)
    line = models.OneToOneField("accounting.Line", on_delete=PROTECT)


class StatementImport(models.Model):
    statement = models.ForeignKey(BankStatement, on_delete=PROTECT)
    digest = models.CharField(max_length=64)
    attachment = models.ForeignKey("media_service.InternalReceipt", null=True, on_delete=PROTECT)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["statement","digest"], name="bank_unique_csv_import")]
