import operator
import time
from decimal import Decimal, InvalidOperation
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q

from backbone.access import has_permission, preload_scopes
from backbone.models import ExperienceNotice, OutboxEvent
from .models import AutomationExecutionLog, AutomationRule

OPS = {
    "eq": operator.eq,
    "ne": operator.ne,
    "gt": operator.gt,
    "gte": operator.ge,
    "lt": operator.lt,
    "lte": operator.le,
}

# Governance boundary: automation actions NEVER mutate GL entries directly.
ALLOWED_ACTION_TYPES = frozenset({"notice", "task", "emit_event"})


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
            if u.is_superuser or has_permission(u, target_perm, rule.site_id if rule.site_id is not None else ...):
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

    return {"type": a_type}


def dispatch_event(event_topic: str, payload: dict, event_id: str, site_id=None, chain_depth: int = 1) -> list:
    """Evaluate and execute all matching active rules for an incoming event with loop & idempotency guards."""
    rules = AutomationRule.objects.filter(is_active=True, event_topic=event_topic)
    if site_id is not None:
        rules = rules.filter(Q(site_id=site_id) | Q(site__isnull=True))
    else:
        rules = rules.filter(site__isnull=True)

    logs = []
    for rule in rules:
        idem_key = f"{event_topic}:{event_id}:rule-{rule.pk}"
        existing = AutomationExecutionLog.objects.filter(idempotency_key=idem_key).first()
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
