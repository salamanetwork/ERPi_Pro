from decimal import Decimal
from django.db import models


class Asset(models.Model):
    DEPRECIATION_NONE = "none"
    DEPRECIATION_STRAIGHT_LINE = "straight_line"
    DEPRECIATION_METHODS = [
        (DEPRECIATION_NONE, "None"),
        (DEPRECIATION_STRAIGHT_LINE, "Straight-Line"),
    ]

    name = models.CharField(max_length=120)
    tag = models.CharField(max_length=60, unique=True)
    revision = models.PositiveIntegerField(default=1)
    purchased_on = models.DateField(null=True, blank=True)
    purchase_cost = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    purchase_currency = models.CharField(max_length=3, blank=True)
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=8, null=True, blank=True)
    base_purchase_cost = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    purchase_reference = models.CharField(max_length=120, blank=True)
    depreciation_method = models.CharField(
        max_length=24, choices=DEPRECIATION_METHODS, default=DEPRECIATION_NONE
    )
    useful_life_months = models.PositiveIntegerField(null=True, blank=True)
    salvage_value = models.DecimalField(max_digits=17, decimal_places=2, default=Decimal("0.00"))
    available_for_use_date = models.DateField(null=True, blank=True)
    depreciation_start_date = models.DateField(null=True, blank=True)
    estimate_effective_date = models.DateField(null=True, blank=True)
    remaining_useful_life_months = models.PositiveIntegerField(null=True, blank=True)
    accumulated_depreciation = models.DecimalField(max_digits=17, decimal_places=2, default=Decimal("0.00"))
    DISPOSAL_SALE = "sale"
    DISPOSAL_SCRAP = "scrap"
    DISPOSAL_TYPES = [
        (DISPOSAL_SALE, "Sale"),
        (DISPOSAL_SCRAP, "Scrap / Write-off"),
    ]

    last_depreciated_on = models.DateField(null=True, blank=True)
    disposal_date = models.DateField(null=True, blank=True)
    disposal_type = models.CharField(max_length=16, choices=DISPOSAL_TYPES, blank=True)
    disposal_proceeds = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    disposal_gain_loss = models.DecimalField(max_digits=17, decimal_places=2, null=True, blank=True)
    disposal_entry_id = models.PositiveIntegerField(null=True, blank=True)
    disposal_notes = models.CharField(max_length=500, blank=True)
    site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True)


class AssetProfile(models.Model):
    asset = models.OneToOneField(Asset, on_delete=models.PROTECT, related_name="maintenance_profile")
    equipment_type = models.CharField(max_length=100, blank=True)
    functional_location = models.CharField(max_length=120, blank=True)
    state = models.CharField(max_length=12, default="active")
    parent = models.ForeignKey(Asset, on_delete=models.PROTECT, null=True, related_name="maintenance_children")
    spare_parts = models.JSONField(default=list)
    revision = models.PositiveIntegerField(default=1)


class AssetTransfer(models.Model):
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name="transfers")
    source_site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, null=True, related_name="+")
    destination_site = models.ForeignKey("backbone.Site", on_delete=models.PROTECT, related_name="+")
    transferred_on = models.DateField()
    recorded_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=500)
    actor = models.ForeignKey("auth.User", on_delete=models.PROTECT)
