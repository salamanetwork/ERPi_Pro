import json
import secrets
import uuid
from datetime import timedelta
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from backbone.access import audit, has_permission, preload_scopes, scopes
from backbone.http import Problem, endpoint
from backbone.services.connector_client import resolve as resolve_destination
from .models import (
    AutomationExecutionLog,
    AutomationRule,
    ScheduledAutomationJob,
    WebhookDeliveryLog,
    WebhookSubscription,
)
from .services import (
    ALLOWED_ACTION_TYPES,
    FREQ_DELTAS,
    attempt_webhook_delivery,
    dispatch_event,
    evaluate_predicate,
    run_due_schedules,
)


def _body(request):
    if not request.body:
        return {}
    return json.loads(request.body.decode("utf-8"))


def _require_perm(user, perm, site_id=...):
    preload_scopes(user)
    if user.is_superuser:
        return
    if not has_permission(user, perm, site_id):
        raise Problem("forbidden", 403)


def _permitted_site_ids(user, perm):
    preload_scopes(user)
    if user.is_superuser:
        return None
    allowed = scopes(user, perm)
    if None in allowed:
        return None
    return sorted(sid for sid in allowed if sid is not None)


def _serialize_rule(r: AutomationRule) -> dict:
    return {
        "id": r.pk,
        "site_id": r.site_id,
        "name": r.name,
        "description": r.description,
        "event_topic": r.event_topic,
        "conditions": r.conditions,
        "actions": r.actions,
        "is_active": r.is_active,
        "max_chain_depth": r.max_chain_depth,
    }


@endpoint("GET", "POST")
def rules(request):
    if request.method == "GET":
        _require_perm(request.user, "automation.view")
        permitted = _permitted_site_ids(request.user, "automation.view")
        qs = AutomationRule.objects.all()
        if permitted is not None:
            qs = qs.filter(Q(site_id__in=permitted) | Q(site__isnull=True))
        return {"items": [_serialize_rule(r) for r in qs]}

    data = _body(request)
    site_id = data.get("site_id")
    site_id = int(site_id) if site_id is not None else None
    _require_perm(request.user, "automation.manage", site_id)

    name = (data.get("name") or "").strip()
    event_topic = (data.get("event_topic") or "").strip()
    actions = data.get("actions") or []
    if not name or not event_topic or not isinstance(actions, list):
        raise Problem("invalid_automation_rule", 400)
    for act in actions:
        if not isinstance(act, dict) or act.get("type") not in ALLOWED_ACTION_TYPES:
            raise Problem("disallowed_action_type", 400)

    rule = AutomationRule.objects.create(
        site_id=site_id,
        name=name,
        description=data.get("description", ""),
        event_topic=event_topic,
        conditions=data.get("conditions") or {},
        actions=actions,
        is_active=bool(data.get("is_active", True)),
        max_chain_depth=max(1, min(int(data.get("max_chain_depth", 3)), 5)),
        created_by=request.user,
    )
    audit(request.user, "automation.rule.created", f"AutomationRule:{rule.pk}")
    return _serialize_rule(rule), 201


@endpoint("PATCH", "DELETE")
def rule_detail(request, pk: int):
    rule = get_object_or_404(AutomationRule, pk=pk)
    _require_perm(request.user, "automation.manage", rule.site_id)
    if request.method == "DELETE":
        rule.delete()
        audit(request.user, "automation.rule.deleted", f"AutomationRule:{pk}")
        return {"deleted": True}

    data = _body(request)
    if "name" in data:
        rule.name = str(data["name"]).strip()
    if "is_active" in data:
        rule.is_active = bool(data["is_active"])
    if "conditions" in data:
        rule.conditions = data["conditions"] or {}
    if "actions" in data:
        for act in data["actions"] or []:
            if act.get("type") not in ALLOWED_ACTION_TYPES:
                raise Problem("disallowed_action_type", 400)
        rule.actions = data["actions"] or []
    rule.save()
    audit(request.user, "automation.rule.updated", f"AutomationRule:{rule.pk}")
    return _serialize_rule(rule)


@endpoint("POST")
def simulate_or_trigger(request):
    data = _body(request)
    site_id = data.get("site_id")
    site_id = int(site_id) if site_id is not None else None
    _require_perm(request.user, "automation.execute", site_id)

    event_topic = (data.get("event_topic") or "").strip()
    payload = data.get("payload") or {}
    dry_run = bool(data.get("dry_run", True))
    if not event_topic:
        raise Problem("event_topic_required", 400)

    if dry_run:
        qs = AutomationRule.objects.filter(is_active=True, event_topic=event_topic)
        if site_id is not None:
            qs = qs.filter(Q(site_id=site_id) | Q(site__isnull=True))
        matches = [
            {"rule_id": r.pk, "name": r.name, "matched": evaluate_predicate(r.conditions, payload)}
            for r in qs
        ]
        return {"dry_run": True, "event_topic": event_topic, "results": matches}

    event_id = str(data.get("event_id") or uuid.uuid4())
    chain_depth = int(data.get("chain_depth", 1))
    logs = dispatch_event(event_topic, payload, event_id=event_id, site_id=site_id, chain_depth=chain_depth)
    return {
        "dry_run": False,
        "executed_count": len(logs),
        "executions": [
            {
                "id": l.pk,
                "rule_id": l.rule_id,
                "status": l.status,
                "output_summary": l.output_summary,
                "error_message": l.error_message,
            }
            for l in logs
        ],
    }


@endpoint("GET")
def execution_logs(request):
    _require_perm(request.user, "automation.view")
    permitted = _permitted_site_ids(request.user, "automation.view")
    qs = AutomationExecutionLog.objects.select_related("rule").all()[:100]
    if permitted is not None:
        qs = AutomationExecutionLog.objects.select_related("rule").filter(
            Q(site_id__in=permitted) | Q(site__isnull=True)
        )[:100]
    return {
        "items": [
            {
                "id": l.pk,
                "rule_id": l.rule_id,
                "rule_name": l.rule.name,
                "site_id": l.site_id,
                "event_topic": l.event_topic,
                "status": l.status,
                "chain_depth": l.chain_depth,
                "output_summary": l.output_summary,
                "duration_ms": l.duration_ms,
                "executed_at": l.executed_at.isoformat(),
            }
            for l in qs
        ]
    }


@endpoint("GET", "POST")
def schedules(request):
    if request.method == "GET":
        _require_perm(request.user, "automation.view")
        permitted = _permitted_site_ids(request.user, "automation.view")
        qs = ScheduledAutomationJob.objects.all()
        if permitted is not None:
            qs = qs.filter(Q(site_id__in=permitted) | Q(site__isnull=True))
        return {
            "items": [
                {
                    "id": j.pk,
                    "site_id": j.site_id,
                    "name": j.name,
                    "job_type": j.job_type,
                    "frequency": j.frequency,
                    "event_topic": j.event_topic,
                    "is_active": j.is_active,
                    "last_run_at": j.last_run_at.isoformat() if j.last_run_at else None,
                    "next_run_at": j.next_run_at.isoformat(),
                }
                for j in qs
            ]
        }

    data = _body(request)
    site_id = int(data["site_id"]) if data.get("site_id") is not None else None
    _require_perm(request.user, "automation.manage", site_id)
    name = (data.get("name") or "").strip()
    job_type = data.get("job_type", "bi_snapshot_and_alerts")
    frequency = data.get("frequency", "daily")
    if not name or job_type not in dict(ScheduledAutomationJob.JOB_TYPE_CHOICES) or frequency not in FREQ_DELTAS:
        raise Problem("invalid_schedule_spec", 400)
    next_run = parse_datetime(data["next_run_at"]) if data.get("next_run_at") else timezone.now()
    if next_run is None:
        raise Problem("invalid_next_run_at", 400)
    if timezone.is_naive(next_run):
        next_run = timezone.make_aware(next_run, timezone.get_current_timezone())

    job = ScheduledAutomationJob.objects.create(
        site_id=site_id,
        name=name,
        job_type=job_type,
        frequency=frequency,
        event_topic=(data.get("event_topic") or "automation.schedule.tick").strip(),
        payload=data.get("payload") or {},
        is_active=bool(data.get("is_active", True)),
        next_run_at=next_run,
        created_by=request.user,
    )
    audit(request.user, "automation.schedule.created", f"ScheduledAutomationJob:{job.pk}")
    return {"id": job.pk, "name": job.name, "next_run_at": job.next_run_at.isoformat()}, 201


@endpoint("POST")
def run_schedules_now(request):
    _require_perm(request.user, "automation.execute")
    _require_perm(request.user, "automation.execute", None)
    executed = run_due_schedules()
    return {"executed_count": len(executed), "results": executed}


@endpoint("GET", "POST")
def webhooks(request):
    if request.method == "GET":
        _require_perm(request.user, "automation.view")
        permitted = _permitted_site_ids(request.user, "automation.view")
        qs = WebhookSubscription.objects.all()
        if permitted is not None:
            qs = qs.filter(Q(site_id__in=permitted) | Q(site__isnull=True))
        return {
            "items": [
                {
                    "id": w.pk,
                    "site_id": w.site_id,
                    "name": w.name,
                    "event_topic": w.event_topic,
                    "target_url": w.target_url,
                    "max_retries": w.max_retries,
                    "is_active": w.is_active,
                    "secret_preview": f"{w.secret_token[:6]}...",
                }
                for w in qs
            ]
        }

    data = _body(request)
    site_id = int(data["site_id"]) if data.get("site_id") is not None else None
    _require_perm(request.user, "automation.manage", site_id)
    name = (data.get("name") or "").strip()
    event_topic = (data.get("event_topic") or "").strip()
    target_url = (data.get("target_url") or "").strip()
    if not name or not event_topic or not target_url:
        raise Problem("invalid_webhook_spec", 400)
    resolve_destination(target_url)

    secret = (data.get("secret_token") or "").strip() or secrets.token_hex(24)
    sub = WebhookSubscription.objects.create(
        site_id=site_id,
        name=name,
        event_topic=event_topic,
        target_url=target_url,
        secret_token=secret,
        max_retries=max(1, min(int(data.get("max_retries", 3)), 10)),
        is_active=bool(data.get("is_active", True)),
        created_by=request.user,
    )
    audit(request.user, "automation.webhook.created", f"WebhookSubscription:{sub.pk}")
    return {
        "id": sub.pk,
        "name": sub.name,
        "event_topic": sub.event_topic,
        "target_url": sub.target_url,
        "secret_token": sub.secret_token,
    }, 201


@endpoint("GET")
def webhook_deliveries(request):
    _require_perm(request.user, "automation.view")
    status_filter = request.GET.get("status")
    qs = WebhookDeliveryLog.objects.select_related("subscription").all()
    permitted = _permitted_site_ids(request.user, "automation.view")
    if permitted is not None:
        qs = qs.filter(subscription__site_id__in=permitted)
    if status_filter:
        qs = qs.filter(status=status_filter)
    return {
        "items": [
            {
                "id": d.pk,
                "subscription_id": d.subscription_id,
                "subscription_name": d.subscription.name,
                "event_topic": d.event_topic,
                "status": d.status,
                "attempts": d.attempts,
                "response_status": d.response_status,
                "signature_header": d.signature_header,
                "error_message": d.error_message,
                "created_at": d.created_at.isoformat(),
            }
            for d in qs[:100]
        ]
    }


@endpoint("POST")
def retry_webhook_delivery(request, pk: int):
    delivery = get_object_or_404(WebhookDeliveryLog.objects.select_related("subscription"), pk=pk)
    _require_perm(request.user, "automation.execute", delivery.subscription.site_id)
    attempt_webhook_delivery(delivery)
    return {
        "id": delivery.pk,
        "status": delivery.status,
        "attempts": delivery.attempts,
        "response_status": delivery.response_status,
        "error_message": delivery.error_message,
    }
