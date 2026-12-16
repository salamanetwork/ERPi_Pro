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


class ScheduledAutomationJob(models.Model):
    FREQUENCY_CHOICES = [
        ("hourly", "Hourly"),
        ("daily", "Daily"),
        ("weekly", "Weekly"),
        ("monthly", "Monthly"),
    ]
    JOB_TYPE_CHOICES = [
        ("bi_snapshot_and_alerts", "Capture BI Snapshot & Evaluate Thresholds"),
        ("rule_trigger", "Trigger Automation Event Topic"),
    ]

    site = models.ForeignKey(Site, on_delete=models.CASCADE, null=True, blank=True, related_name="scheduled_automations")
    name = models.CharField(max_length=160)
    job_type = models.CharField(max_length=40, choices=JOB_TYPE_CHOICES, default="bi_snapshot_and_alerts")
    frequency = models.CharField(max_length=16, choices=FREQUENCY_CHOICES, default="daily")
    event_topic = models.CharField(max_length=120, blank=True, default="automation.schedule.tick")
    payload = models.JSONField(default=dict, blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    last_run_at = models.DateTimeField(null=True, blank=True)
    next_run_at = models.DateTimeField(db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["next_run_at", "id"]


class WebhookSubscription(models.Model):
    site = models.ForeignKey(Site, on_delete=models.CASCADE, null=True, blank=True, related_name="webhook_subscriptions")
    name = models.CharField(max_length=140)
    event_topic = models.CharField(max_length=120, db_index=True)
    target_url = models.URLField(max_length=500)
    secret_token = models.CharField(max_length=128)
    max_retries = models.PositiveSmallIntegerField(default=3)
    is_active = models.BooleanField(default=True, db_index=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]


class WebhookDeliveryLog(models.Model):
    STATUS_CHOICES = [
        ("delivered", "Delivered"),
        ("retrying", "Retrying"),
        ("dead_letter", "Dead Letter"),
    ]

    subscription = models.ForeignKey(WebhookSubscription, on_delete=models.CASCADE, related_name="deliveries")
    event_topic = models.CharField(max_length=120)
    idempotency_key = models.CharField(max_length=180, unique=True)
    payload = models.JSONField(default=dict, blank=True)
    signature_header = models.CharField(max_length=128)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="retrying", db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    error_message = models.TextField(blank=True, default="")
    next_retry_at = models.DateTimeField(null=True, blank=True, db_index=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
