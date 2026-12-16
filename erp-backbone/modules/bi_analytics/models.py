from decimal import Decimal
from django.conf import settings
from django.db import models
from backbone.models import Site


class ExecutiveSnapshot(models.Model):
    site = models.ForeignKey(Site, on_delete=models.CASCADE, null=True, blank=True, related_name="bi_snapshots")
    snapshot_date = models.DateField(db_index=True)
    currency = models.CharField(max_length=8, default="AED")
    cash_balance = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    ar_balance = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    ap_balance = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    revenue_mtd = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    operating_profit_mtd = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    projected_inflow_30d = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    projected_outflow_30d = models.DecimalField(max_digits=18, decimal_places=2, default=Decimal("0.00"))
    metrics_payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-snapshot_date", "-id"]
        unique_together = [("site", "snapshot_date", "currency")]

    def __str__(self):
        scope = self.site.name if self.site_id else "Consolidated"
        return f"{scope} @ {self.snapshot_date} ({self.currency})"


class KpiThreshold(models.Model):
    METRIC_CHOICES = [
        ("cash_runway_days", "Cash Runway (Days)"),
        ("operating_margin_pct", "Operating Margin (%)"),
        ("dso_days", "Days Sales Outstanding (DSO)"),
        ("quick_ratio", "Quick Ratio"),
    ]
    COMPARATOR_CHOICES = [
        ("lt", "Less Than"),
        ("gt", "Greater Than"),
    ]

    site = models.ForeignKey(Site, on_delete=models.CASCADE, null=True, blank=True, related_name="bi_thresholds")
    metric_key = models.CharField(max_length=48, choices=METRIC_CHOICES)
    comparator = models.CharField(max_length=8, choices=COMPARATOR_CHOICES, default="lt")
    threshold_value = models.DecimalField(max_digits=14, decimal_places=2)
    is_active = models.BooleanField(default=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["metric_key", "id"]
        unique_together = [("site", "metric_key")]
