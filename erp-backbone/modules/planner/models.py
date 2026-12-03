from django.conf import settings
from django.db import models
from backbone.models import Site

class PlannerSection(models.Model):
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="planner_sections")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="planner_sections")
    name = models.CharField(max_length=120)
    is_shared = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)
    collapsed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["position", "id"]

class PlannerBoard(models.Model):
    VISIBILITY_CHOICES = (("personal", "Personal"), ("shared", "Shared Team"))
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="planner_boards")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_planner_boards")
    section = models.ForeignKey(PlannerSection, on_delete=models.SET_NULL, null=True, blank=True, related_name="boards")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    visibility = models.CharField(max_length=20, choices=VISIBILITY_CHOICES, default="personal")
    background = models.CharField(max_length=120, default="linear-gradient(135deg,#0f172a,#1e3a8a)")
    icon = models.CharField(max_length=40, default="kanban")
    starred = models.BooleanField(default=False)
    archived = models.BooleanField(default=False)
    is_template = models.BooleanField(default=False)
    project_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True, db_index=True)
    labels_config = models.JSONField(default=list, blank=True)
    custom_fields_config = models.JSONField(default=list, blank=True)
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ["-starred", "id"]

class BoardMember(models.Model):
    ROLE_CHOICES = (("manager", "Manager"), ("member", "Member"), ("viewer", "Viewer"))
    board = models.ForeignKey(PlannerBoard, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="planner_memberships")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default="member")
    starred = models.BooleanField(default=False)
    added_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = ("board", "user")

class PlannerBucket(models.Model):
    board = models.ForeignKey(PlannerBoard, on_delete=models.CASCADE, related_name="buckets")
    title = models.CharField(max_length=160)
    color = models.CharField(max_length=32, blank=True, default="")
    position = models.PositiveIntegerField(default=0)
    wip_limit = models.PositiveIntegerField(default=0)
    auto_progress = models.CharField(max_length=32, blank=True, default="")
    auto_complete = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["position", "id"]

class PlannerCard(models.Model):
    PROGRESS_CHOICES = (("not_started", "Not started"), ("in_progress", "In progress"), ("completed", "Completed"))
    PRIORITY_CHOICES = (("urgent", "Urgent"), ("important", "Important"), ("medium", "Medium"), ("low", "Low"))
    board = models.ForeignKey(PlannerBoard, on_delete=models.CASCADE, related_name="cards")
    bucket = models.ForeignKey(PlannerBucket, on_delete=models.CASCADE, related_name="cards")
    parent_card = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="subtasks")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="created_planner_cards")
    assignees = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="assigned_planner_cards")
    linked_cards = models.ManyToManyField("self", blank=True)
    title = models.CharField(max_length=300)
    description = models.TextField(blank=True, default="")
    position = models.PositiveIntegerField(default=0)
    progress = models.CharField(max_length=20, choices=PROGRESS_CHOICES, default="not_started")
    priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default="medium")
    labels = models.JSONField(default=list, blank=True)
    custom_values = models.JSONField(default=dict, blank=True)
    start_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    due_time = models.TimeField(null=True, blank=True)
    reminder_at = models.DateTimeField(null=True, blank=True)
    repeat_rule = models.CharField(max_length=40, default="none")
    cover_color = models.CharField(max_length=32, blank=True, default="")
    cover_image = models.TextField(blank=True, default="")
    show_description_on_card = models.BooleanField(default=False)
    show_checklist_on_card = models.BooleanField(default=True)
    show_attachments_on_card = models.BooleanField(default=False)
    skip_bucket_rules = models.BooleanField(default=False)
    my_day_date = models.DateField(null=True, blank=True)
    estimate_minutes = models.PositiveIntegerField(default=0)
    logged_seconds = models.PositiveIntegerField(default=0)
    active_timer_started_at = models.DateTimeField(null=True, blank=True)
    active_timer_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="active_planner_timers")
    archived = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)
    project_task_id = models.PositiveBigIntegerField(null=True, blank=True, unique=True, db_index=True)
    revision = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        ordering = ["position", "id"]

class CardChecklistItem(models.Model):
    card = models.ForeignKey(PlannerCard, on_delete=models.CASCADE, related_name="checklist_items")
    title = models.CharField(max_length=255)
    is_done = models.BooleanField(default=False)
    position = models.PositiveIntegerField(default=0)
    class Meta:
        ordering = ["position", "id"]

class CardAttachment(models.Model):
    card = models.ForeignKey(PlannerCard, on_delete=models.CASCADE, related_name="attachments")
    name = models.CharField(max_length=255)
    url = models.TextField()
    kind = models.CharField(max_length=32, default="link")
    size_bytes = models.PositiveIntegerField(default=0)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

class CardComment(models.Model):
    card = models.ForeignKey(PlannerCard, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at", "-id"]

class CardTimeLog(models.Model):
    card = models.ForeignKey(PlannerCard, on_delete=models.CASCADE, related_name="time_logs")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    seconds = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=255, blank=True, default="")
    logged_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-logged_at", "-id"]

class CardActivity(models.Model):
    card = models.ForeignKey(PlannerCard, on_delete=models.CASCADE, related_name="activities")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    action = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at", "-id"]


class WorkGroup(models.Model):
    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="work_groups")
    handle = models.SlugField(max_length=64, unique=True)
    name = models.CharField(max_length=140)
    description = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="created_work_groups")
    linked_board = models.ForeignKey(PlannerBoard, on_delete=models.SET_NULL, null=True, blank=True, related_name="work_groups")
    project_id = models.PositiveBigIntegerField(null=True, blank=True, db_index=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name", "id"]


class WorkGroupMember(models.Model):
    ROLE_CHOICES = (
        ("manager", "Manager"),
        ("observer", "Observer"),
        ("member", "Member"),
    )
    group = models.ForeignKey(WorkGroup, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="work_group_memberships")
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default="member")
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("group", "user")
        ordering = ["id"]


class InternalMessage(models.Model):
    PRIORITY_NORMAL = "normal"
    PRIORITY_IMPORTANT = "important"
    PRIORITY_URGENT = "urgent"
    PRIORITY_CHOICES = [
        (PRIORITY_NORMAL, "Normal"),
        (PRIORITY_IMPORTANT, "Important"),
        (PRIORITY_URGENT, "Urgent"),
    ]

    group = models.ForeignKey(WorkGroup, on_delete=models.CASCADE, null=True, blank=True, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sent_internal_messages")
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="direct_internal_messages")
    recipients = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name="received_internal_messages")
    card = models.ForeignKey(PlannerCard, on_delete=models.SET_NULL, null=True, blank=True, related_name="linked_messages")
    priority = models.CharField(max_length=16, choices=PRIORITY_CHOICES, default=PRIORITY_NORMAL, db_index=True)
    body = models.TextField()
    body_html = models.TextField(blank=True, default="")
    attachments = models.JSONField(default=list, blank=True)
    mentions = models.JSONField(default=list, blank=True)
    is_pinned = models.BooleanField(default=False)
    edited_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_pinned", "-created_at", "-id"]


class InternalMessageReceipt(models.Model):
    message = models.ForeignKey(InternalMessage, on_delete=models.CASCADE, related_name="receipts")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="message_receipts")
    read_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ("message", "user")
        ordering = ["-read_at", "-id"]
