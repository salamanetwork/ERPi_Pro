from django.conf import settings
from django.db import models
from backbone.models import Site


class AutomationRule(models.Model):
    site = models.ForeignKey(Site, on_delete=models.CASCADE, null=True, blank=True, related_name="automation_rules")
    name = models.CharField(max_length=160)
    description = models.TextField(blank=True, default="")
    event_topic = models.CharField(max_length=120, db_index=True)
    conditions = models.JSONField(default=dict, blank=True)
    actions = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    max_chain_depth = models.PositiveSmallIntegerField(default=3)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return f"{self.name} [{self.event_topic}]"


class AutomationExecutionLog(models.Model):
    STATUS_CHOICES = [
        ("matched", "Matched & Executed"),
        ("skipped", "Condition Not Met"),
        ("blocked_loop", "Blocked (Max Chain Depth)"),
        ("failed", "Execution Failed"),
    ]

    rule = models.ForeignKey(AutomationRule, on_delete=models.CASCADE, related_name="executions")
    site = models.ForeignKey(Site, on_delete=models.SET_NULL, null=True, blank=True)
    event_topic = models.CharField(max_length=120)
    idempotency_key = models.CharField(max_length=160, unique=True)
    chain_depth = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=24, choices=STATUS_CHOICES, db_index=True)
    input_payload = models.JSONField(default=dict, blank=True)
    output_summary = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True, default="")
    duration_ms = models.PositiveIntegerField(default=0)
    executed_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-executed_at", "-id"]
