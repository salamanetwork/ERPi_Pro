import hashlib
import hmac

import json
import operator


import time
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from backbone.access import has_permission, preload_scopes
from backbone.models import ExperienceNotice, OutboxEvent
from backbone.services.connector_client import resolve as resolve_destination, send_resolved
from .models import (
    AutomationExecutionLog,
    AutomationRule,
    ScheduledAutomationJob,
    WebhookDeliveryLog,
    WebhookSubscription,
)

OPS = {
    "eq": operator.eq,
    "ne": operator.ne,
    "gt": operator.gt,
    "gte": operator.ge,
    "lt": operator.lt,
    "lte": operator.le,
}

# Governance boundary: automation actions NEVER mutate GL entries directly.
ALLOWED_ACTION_TYPES = frozenset({"notice", "task", "emit_event", "webhook"})

FREQ_DELTAS = {
    "hourly": timedelta(hours=1),
    "daily": timedelta(days=1),
    "weekly": timedelta(days=7),
    "monthly": timedelta(days=30),
}


def compute_hmac_signature(secret_token: str, raw_body: bytes) -> str:
    digest = hmac.new(secret_token.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _send_webhook_http(target_url: str, raw_body: bytes, signature: str, event_topic: str, delivery_key: str) -> tuple[int, str]:
    u, port, ip = resolve_destination(target_url)
    path = (u.path or "/") + (f"?{u.query}" if u.query else "")
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "ERPi-Pro-Webhook/2.47",
        "X-ERPi-Event": event_topic,
        "X-ERPi-Delivery": delivery_key,
        "X-ERPi-Signature": signature,
    }
    status, _ = send_resolved(u, port, ip, "POST", path, headers, raw_body, 8, discard=True)
    return status, ""


def attempt_webhook_delivery(delivery, *, transport=None, manual=False):
    # Durable retry rows are consumed after commit by the dispatcher.
    if transaction.get_connection().in_atomic_block:
        transaction.on_commit(lambda: attempt_webhook_delivery(delivery, transport=transport, manual=manual))
        return delivery

    now = timezone.now()
    with transaction.atomic():
        job = (WebhookDeliveryLog.objects.select_for_update(skip_locked=True, of=("self",))
               .select_related("subscription").filter(pk=delivery.pk, subscription__is_active=True).first())
        if not job or job.status == "delivered":
            return delivery
        if job.status == "dead_letter" and not manual:
            return delivery
        if job.next_retry_at and job.next_retry_at > now:
            return delivery
        sub = job.subscription
        raw_body = json.dumps(job.payload, sort_keys=True, default=str).encode("utf-8")
        signature = compute_hmac_signature(sub.secret_token, raw_body)
        # attempts is a fencing token. A stale worker cannot overwrite its successor.
        job.attempts += 1
        job.status = "retrying"
        job.next_retry_at = now + timedelta(minutes=2)
        job.signature_header = signature
        job.save(update_fields=["attempts", "status", "next_retry_at", "signature_header"])

    status = None
    try:
        status, _ = (transport or _send_webhook_http)(
            sub.target_url, raw_body, signature, job.event_topic, job.idempotency_key
        )
        error = "" if 200 <= status < 300 else f"HTTP {status}"
    except Exception as exc:
        error = type(exc).__name__

    finished = timezone.now()
    retry = bool(error) and job.attempts < max(1, sub.max_retries)
    state = "retrying" if retry else ("dead_letter" if error else "delivered")
    delay = min(3600, 30 * 2 ** min(job.attempts - 1, 7))
    WebhookDeliveryLog.objects.filter(pk=job.pk, attempts=job.attempts, status="retrying").update(
        status=state, response_status=status, error_message=error,
        delivered_at=None if error else finished,
        next_retry_at=finished + timedelta(seconds=delay) if retry else None,
    )
    delivery.refresh_from_db()
    return delivery


def enqueue_and_deliver_webhooks(event_topic: str, payload: dict, event_id: str, site_id=None, *, transport=None, legacy_id=None) -> list[WebhookDeliveryLog]:
    subs = WebhookSubscription.objects.filter(is_active=True, event_topic=event_topic)
    if site_id is not None:
        subs = subs.filter(Q(site_id=site_id) | Q(site__isnull=True))
    else:
        subs = subs.filter(site__isnull=True)
    results = []
    for sub in subs:
        idem = f"wh:{sub.pk}:{event_topic}:{event_id}"
        if len(idem) > 180:
            idem = "wh:" + hashlib.sha256(idem.encode()).hexdigest()
        if legacy_id is not None:
            old = WebhookDeliveryLog.objects.filter(
                idempotency_key=f"wh:{sub.pk}:{event_topic}:{legacy_id}", subscription=sub
            ).first()
            if old and old.payload.get("site_id", site_id) == site_id:
                results.append(old)
                continue
        delivery, created = WebhookDeliveryLog.objects.get_or_create(
            idempotency_key=idem,
            defaults={
                "subscription": sub,
                "event_topic": event_topic,
                "payload": payload,
                "signature_header": "",
                "status": "retrying",
            },
        )
        if created and transport is not None:
            attempt_webhook_delivery(delivery, transport=transport)
        results.append(delivery)
    return results


def retry_pending_webhooks(limit: int = 25, *, transport=None) -> int:
    now = timezone.now()
    due = WebhookDeliveryLog.objects.select_related("subscription").filter(
        status="retrying",
        subscription__is_active=True,
    ).filter(Q(next_retry_at__isnull=True) | Q(next_retry_at__lte=now)).order_by("next_retry_at", "pk")[:limit]
    count = 0
    for item in due:
        attempt_webhook_delivery(item, transport=transport)
        count += 1
    return count


def _resolve_path(payload: dict, path: str):
    cur = payload
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def _coerce_comparable(left, right):
    if isinstance(left, (int, float, Decimal)) or isinstance(right, (int, float, Decimal)):
        try:
            return Decimal(str(left)), Decimal(str(right))
        except (InvalidOperation, ValueError, TypeError):
            return left, right
    return left, right


def evaluate_predicate(conditions: dict, payload: dict) -> bool:
    """Safe AST-free structured JSON predicate evaluator (no eval/exec)."""
    if not conditions:
        return True
    if "all" in conditions:
        return all(evaluate_predicate(sub, payload) for sub in conditions["all"])
    if "any" in conditions:
        return any(evaluate_predicate(sub, payload) for sub in conditions["any"])
    if "not" in conditions:
        return not evaluate_predicate(conditions["not"], payload)

    field = conditions.get("field")
    op = conditions.get("op", "eq")
    expected = conditions.get("value")
    actual = _resolve_path(payload, field) if field else None

    if op == "exists":
        return (actual is not None) is bool(expected)
    if op == "in":
        return actual in (expected or [])
    if op == "contains":
        return actual is not None and str(expected) in str(actual)
    if op in OPS:
        if actual is None:
            return False
        l_val, r_val = _coerce_comparable(actual, expected)
        try:
            return bool(OPS[op](l_val, r_val))
        except TypeError:
            return False
    return False


def _execute_single_action(action: dict, rule: AutomationRule, event_topic: str, payload: dict, idempotency_key: str) -> dict:
    a_type = action.get("type")
    if a_type not in ALLOWED_ACTION_TYPES:
        raise ValueError(f"Disallowed or unsupported automation action type: {a_type}")

    if a_type == "notice":
        User = get_user_model()
        target_perm = action.get("target_permission", "automation.view")
        recipients = []
        for u in User.objects.filter(is_active=True):
            preload_scopes(u)
            if u.is_superuser or has_permission(u, target_perm, rule.site_id or payload.get("site_id")):
                recipients.append(u)
        created = 0
        for u in recipients:
            _, was_created = ExperienceNotice.objects.get_or_create(
                user=u,
                key=f"auto:{rule.pk}:{idempotency_key}:{u.pk}",
                defaults={
                    "kind": action.get("kind", "automation"),
                    "object_id": int(payload.get("object_id") or rule.pk),
                    "event": action.get("event_label", event_topic),
                },
            )
            if was_created:
                created += 1
        return {"type": "notice", "notified_users": created}

    if a_type == "task":
        from planner.models import Task
        title = str(action.get("title", f"Follow-up: {rule.name}"))[:180]
        task = Task.objects.create(
            title=title,
            description=str(action.get("description", f"Triggered by {event_topic}")),
            site_id=rule.site_id or payload.get("site_id"),
        )
        return {"type": "task", "task_id": task.pk}

    if a_type == "emit_event":
        target_event = str(action.get("event", "automation.rule.executed"))
        ev, _ = OutboxEvent.objects.get_or_create(
            key=f"auto.emit:{rule.pk}:{idempotency_key}",
            defaults={
                "module": "automation",
                "object_id": int(payload.get("object_id") or rule.pk),
                "event": target_event,
            },
        )
        return {"type": "emit_event", "outbox_id": ev.pk, "event": target_event}

    if a_type == "webhook":
        deliveries = enqueue_and_deliver_webhooks(
            event_topic=event_topic,
            payload={"rule_id": rule.pk, "rule_name": rule.name, "event": event_topic, "data": payload},
            event_id=idempotency_key,
            site_id=rule.site_id or payload.get("site_id"),
        )
        return {
            "type": "webhook",
            "deliveries": [{"id": d.pk, "status": d.status, "response_status": d.response_status} for d in deliveries],
        }

    return {"type": a_type}


def dispatch_event(event_topic: str, payload: dict, event_id: str, site_id=None, chain_depth: int = 1) -> list:
    """Evaluate and execute all matching active rules and webhooks for an incoming event."""
    original_id = event_id
    if site_id is not None:
        # External event IDs need only be unique within their site.
        event_id = hashlib.sha256(f"{site_id}:{event_topic}:{event_id}".encode()).hexdigest()[:32]
    payload = {**payload, "site_id": site_id}
    enqueue_and_deliver_webhooks(event_topic=event_topic, payload=payload, event_id=event_id, site_id=site_id,
                                  legacy_id=original_id if site_id is not None else None)

    rules = AutomationRule.objects.filter(is_active=True, event_topic=event_topic)
    if site_id is not None:
        rules = rules.filter(Q(site_id=site_id) | Q(site__isnull=True))
    else:
        rules = rules.filter(site__isnull=True)

    logs = []
    for rule in rules:
        idem_key = f"{event_topic}:{event_id}:rule-{rule.pk}"
        if len(idem_key) > 80:
            idem_key = hashlib.sha256(idem_key.encode()).hexdigest()
        existing = AutomationExecutionLog.objects.filter(idempotency_key=idem_key).first()
        if not existing:
            existing = AutomationExecutionLog.objects.filter(
                idempotency_key=f"{event_topic}:{original_id}:rule-{rule.pk}", site_id=site_id
            ).first()
        if existing:
            logs.append(existing)
            continue

        t0 = time.monotonic()
        if chain_depth > rule.max_chain_depth:
            log = AutomationExecutionLog.objects.create(
                rule=rule,
                site_id=site_id or rule.site_id,
                event_topic=event_topic,
                idempotency_key=idem_key,
                chain_depth=chain_depth,
                status="blocked_loop",
                input_payload=payload,
                error_message=f"Chain depth {chain_depth} exceeds max_chain_depth {rule.max_chain_depth}",
            )
            logs.append(log)
            continue

        if not evaluate_predicate(rule.conditions, payload):
            log = AutomationExecutionLog.objects.create(
                rule=rule,
                site_id=site_id or rule.site_id,
                event_topic=event_topic,
                idempotency_key=idem_key,
                chain_depth=chain_depth,
                status="skipped",
                input_payload=payload,
                duration_ms=int((time.monotonic() - t0) * 1000),
            )
            logs.append(log)
            continue

        try:
            with transaction.atomic():
                results = [
                    _execute_single_action(act, rule, event_topic, payload, idem_key)
                    for act in (rule.actions or [])
                ]
                OutboxEvent.objects.get_or_create(
                    key=f"automation.rule.executed:{idem_key}",
                    defaults={"module": "automation", "object_id": rule.pk, "event": "automation.rule.executed"},
                )
            log = AutomationExecutionLog.objects.create(
                rule=rule,
                site_id=site_id or rule.site_id,
                event_topic=event_topic,
                idempotency_key=idem_key,
                chain_depth=chain_depth,
                status="matched",
                input_payload=payload,
                output_summary={"actions": results},
                duration_ms=int((time.monotonic() - t0) * 1000),
            )
        except Exception as exc:
            OutboxEvent.objects.get_or_create(
                key=f"automation.rule.failed:{idem_key}",
                defaults={"module": "automation", "object_id": rule.pk, "event": "automation.rule.failed"},
            )
            log = AutomationExecutionLog.objects.create(
                rule=rule,
                site_id=site_id or rule.site_id,
                event_topic=event_topic,
                idempotency_key=idem_key,
                chain_depth=chain_depth,
                status="failed",
                input_payload=payload,
                error_message=str(exc),
                duration_ms=int((time.monotonic() - t0) * 1000),
            )
        logs.append(log)
    return logs


def run_due_schedules(now=None) -> list[dict]:
    now = now or timezone.now()
    due_jobs = ScheduledAutomationJob.objects.filter(is_active=True, next_run_at__lte=now).order_by("next_run_at", "id")
    executed = []
    for job in due_jobs:
        with transaction.atomic():
            locked = ScheduledAutomationJob.objects.select_for_update().filter(pk=job.pk, is_active=True, next_run_at__lte=now).first()
            if not locked:
                continue
            outcome = {"job_id": locked.pk, "name": locked.name, "job_type": locked.job_type}
            if locked.job_type == "bi_snapshot_and_alerts":
                from bi_analytics.services import capture_snapshot, compute_site_kpis, evaluate_thresholds
                snap = capture_snapshot(site_id=locked.site_id, as_of=now.date())
                kpis = compute_site_kpis(site_id=locked.site_id, as_of=now.date())
                breaches = evaluate_thresholds(kpis, site_id=locked.site_id)
                outcome["snapshot_id"] = snap.pk
                outcome["breaches_count"] = len(breaches)
            else:
                logs = dispatch_event(
                    event_topic=locked.event_topic or "automation.schedule.tick",
                    payload={**(locked.payload or {}), "schedule_id": locked.pk, "site_id": locked.site_id},
                    event_id=f"sched-{locked.pk}-{int(now.timestamp())}",
                    site_id=locked.site_id,
                    chain_depth=1,
                )
                outcome["rules_evaluated"] = len(logs)

            delta = FREQ_DELTAS.get(locked.frequency, timedelta(days=1))
            locked.last_run_at = now
            locked.next_run_at = now + delta
            locked.save(update_fields=["last_run_at", "next_run_at"])
            executed.append(outcome)
    return executed
