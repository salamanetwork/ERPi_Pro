from django.http import HttpResponse
import csv
import io
from .models import PeriodCloseAuditLog
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db import transaction
from django.db.models import F, Q, Sum
from django.utils import timezone

from backbone.validation import field_path
from backbone.access import audit, scopes
from backbone.http import Problem, body, endpoint, identifier, once, require, site, string
from purchasing.money import decimal_value
from .chart import KINDS
from .centers import center_for_site
from .models import Account, Accrual, Currency, Entry, ExchangeRate, InvoiceMatch, Ledger, Line, Period, Posting, Reference, Rule, SettlementAllocation, SupplierInvoice
from .services import activate, fx_exposure_report, revalue_period_fx, ledger_lock, month_end, period_for, preview, process, write_lines

MODULE = "accounting"


def require_finance(user, permission="view"):
    require(user, "accounting.view", None)
    if permission != "view":
        require(user, f"accounting.{permission}", None)


def day_field(data, field, *, error=None):
    value = data.get(field)
    try:
        if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        return date.fromisoformat(value)
    except ValueError:
        raise Problem(error or f"invalid_{field}", field=field,
                      reason="required" if value in (None, "") else "invalid_date") from None


def find(model, ledger, key, **filters):
    row = model.objects.filter(ledger=ledger, pk=identifier(key, "id"), **filters).first()
    if row is None:
        raise Problem("not_found", 404)
    return row


@endpoint("GET", module=MODULE)
def setup(request):
    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    return {"currency": ledger.currency, "cutoff": ledger.cutoff, "activated_at": ledger.activated_at,
            "activated_by": ledger.activated_by,
            "currencies": list(Currency.objects.filter(active=True).order_by("code").values()),
            "accounts": list(Account.objects.filter(ledger=ledger).order_by("code").values()),
            "periods": list(Period.objects.filter(ledger=ledger).order_by("-start").values()),
            "rules": list(Rule.objects.filter(ledger=ledger).order_by("kind", "-starts").values()),
            "references": list(Reference.objects.filter(ledger=ledger).annotate(
                center_active=F("center_scope__active"), center_site_id=F("center_scope__site_id"))
                .order_by("kind", "code", "-starts").values())}


@endpoint("POST", module=MODULE)
def account(request):
    user = request.user
    require_finance(user, "setup")
    data = body(request)
    code = string(data, "code", 24).upper()
    name = string(data, "name", 120)
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]*", code):
        raise Problem("invalid_code")
    kind = data.get("kind")
    detail, active = data.get("detail"), data.get("active", True)
    if kind not in ("asset", "liability", "equity", "revenue", "expense") or type(detail) is not bool or type(active) is not bool:
        raise Problem("invalid_account")
    with transaction.atomic():
        ledger = ledger_lock()
        existing = find(Account, ledger, data["id"]) if data.get("id") is not None else None
        parent = find(Account, ledger, data["parent_id"], detail=False, kind=kind) if data.get("parent_id") is not None else None
        if existing:
            structure_changed = (existing.code, existing.kind, existing.detail, existing.parent_id) != (
                code, kind, detail, parent.pk if parent else None)
            if structure_changed and ledger.activated_at:
                raise Problem("finance_account_structure_locked", 409)
            if structure_changed and (Line.objects.filter(account=existing).exists()
                    or Accrual.objects.filter(Q(account=existing) | Q(inventory_account=existing)).exists()):
                raise Problem("finance_account_structure_locked", 409)
            if existing.account_set.exists() and (detail or kind != existing.kind):
                raise Problem("invalid_parent")
        ancestor = parent
        while ancestor is not None:
            if ancestor == existing:
                raise Problem("invalid_parent")
            ancestor = ancestor.parent
        if Account.objects.filter(ledger=ledger, code=code).exclude(pk=existing.pk if existing else None).exists():
            raise Problem("finance_duplicate_code", 409)
        row = existing or Account(ledger=ledger)
        if row.pk and not active and (Accrual.objects.filter(Q(account=row) | Q(inventory_account=row), remaining__gt=0).exists()):
            raise Problem("finance_open_accrual_account", 409)
        row.code, row.name, row.kind, row.parent, row.detail, row.active = code, name, kind, parent, detail, active
        if row.control and not detail:
            raise Problem("invalid_account")
        row.save()
        audit(user, "accounting.account", f"{row.code} · {name}")
        return {"id": row.pk}, 200 if existing else 201


@endpoint("POST", module=MODULE)
def rule(request):
    user = request.user
    require_finance(user, "setup")
    data = body(request)
    kind = data.get("kind")
    starts = day_field(data, "starts")
    if kind not in KINDS:
        raise Problem("invalid_kind")
    with transaction.atomic():
        ledger = ledger_lock()
        if ledger.activated_at and (starts < ledger.cutoff or Posting.objects.filter(
                ledger=ledger, movement__kind=kind, movement__business_date__gte=starts).exclude(state="pending").exists()):
            raise Problem("finance_rule_history_locked", 409)
        source = Rule.objects.filter(ledger=ledger, kind="receipt", starts__lte=starts).order_by("-starts").first()
        if kind in ("receipt", "opening", "maint_issue", "transfer_out", "mfg_issue"):
            inventory = find(Account, ledger, data.get("inventory_id"), active=True, detail=True, kind="asset")
            offset = find(Account, ledger, data.get("offset_id"), active=True, detail=True,
                          kind={"opening": "equity", "maint_issue": "expense", "transfer_out": "asset", "mfg_issue": "asset"}.get(kind, "liability"))
        else:
            if source is None:
                raise Problem("finance_rule_missing", 409)
            inventory, offset = source.inventory, source.offset
        variance = find(Account, ledger, data.get("variance_id"), active=True, detail=True,
                        kind="expense") if kind in ("return", "transfer_out", "mfg_issue") else None
        if kind in ("transfer_out", "mfg_issue") and inventory.pk == offset.pk:
            raise Problem("invalid_offset_id", field="offset_id", reason="invalid_choice")
        row, created = Rule.objects.get_or_create(ledger=ledger, kind=kind, starts=starts,
            defaults={"inventory": inventory, "offset": offset, "variance": variance, "created_by": user.get_username()})
        if not created:
            raise Problem("finance_duplicate_rule", 409)
        Account.objects.filter(pk__in=[inventory.pk, offset.pk, variance.pk if variance else None]).update(control=True)
        audit(user, "accounting.rule.publish", f"{kind} / {starts} / #{row.pk}")
        return {"id": row.pk}, 201


@endpoint("POST", module=MODULE)
def reference(request):
    user = request.user
    require_finance(user, "setup")
    data = body(request)
    kind = data.get("kind")
    if kind not in ("cost_center", "tax"):
        raise Problem("invalid_kind")
    if kind == "cost_center":
        raise Problem("use_cost_center_setup", 409)
    code = string(data, "code", 24).upper()
    starts = day_field(data, "starts") if kind == "tax" else None
    rate = decimal_value(data.get("rate"), 3, 4, "rate") if kind == "tax" else None
    if rate is not None and rate > 100:
        raise Problem("invalid_rate")
    with transaction.atomic():
        ledger = ledger_lock()
        row, created = Reference.objects.get_or_create(ledger=ledger, kind=kind, code=code, starts=starts,
                           defaults={"name": string(data, "name", 120), "rate": rate})
        if not created:
            raise Problem("finance_duplicate_code", 409)
        audit(user, "accounting.reference", f"{kind} / {code}")
        return {"id": row.pk}, 201


@endpoint("POST", module=MODULE)
def periods(request):
    require_finance(request.user, "setup")
    start = day_field(body(request), "start", error="invalid_period_start")
    if start.day != 1:
        raise Problem("invalid_period_start")
    end = month_end(start)
    with transaction.atomic():
        ledger = ledger_lock()
        existing = Period.objects.filter(ledger=ledger, start=start).first()
        if existing:
            return {"id": existing.pk}, 200
        if Period.objects.filter(ledger=ledger, start__lte=end, end__gte=start).exists():
            raise Problem("finance_period_overlap", 409)
        row = Period.objects.create(ledger=ledger, start=start, end=end)
        audit(request.user, "accounting.period.open", start.isoformat())
        return {"id": row.pk}, 201


@endpoint("GET", module=MODULE)
def period_readiness(request, pk):
    from django.apps import apps as django_apps
    from .prepayment_audit import evaluate_period_close_readiness

    require_finance(request.user, "view")
    with transaction.atomic():
        ledger = ledger_lock()
        period = find(Period, ledger, pk)
    return evaluate_period_close_readiness(django_apps, period)


@endpoint("POST", module=MODULE)
def close(request, pk):
    from django.apps import apps as django_apps
    from .prepayment_audit import evaluate_period_close_readiness

    require_finance(request.user, "close")
    data = body(request) if request.body else {}
    acknowledge_warnings = bool(data.get("acknowledge_warnings", False))
    reason = str(data.get("reason") or "").strip()[:1000]

    with transaction.atomic():
        ledger = ledger_lock()
        period = find(Period, ledger, pk)
        if not ledger.activated_at:
            raise Problem("finance_not_active", 409)
        if Posting.objects.filter(ledger=ledger, state="pending").filter(
                Q(movement__business_date__lte=period.end) | Q(sale__document__date__lte=period.end)).exists():
            raise Problem("finance_pending_postings", 409)
        if not period.closed_at:
            if Period.objects.filter(ledger=ledger, start__lt=period.start, closed_at__isnull=True).exists():
                raise Problem("finance_prior_period_open", 409)
            readiness = evaluate_period_close_readiness(django_apps, period)
            if not readiness.get("can_close") or readiness.get("status") == "BLOCKED":
                raise Problem("finance_period_blocked", 409)
            warnings_cnt = int(readiness.get("warnings_count") or 0)
            if warnings_cnt > 0 and not acknowledge_warnings:
                raise Problem("finance_period_warnings_unacknowledged", 409)
            min_len = max(3, int(ledger.min_governance_reason_length or 3))
            if warnings_cnt > 0 and ledger.require_override_reason and len(reason) < min_len:
                raise Problem("finance_override_reason_required", 400)
            period.closed_at = timezone.now()
            period.save(update_fields=["closed_at"])
            is_override = bool(acknowledge_warnings and warnings_cnt > 0)
            audit_log = PeriodCloseAuditLog.objects.create(
                period=period,
                action=PeriodCloseAuditLog.ACTION_CLOSED,
                actor=request.user,
                readiness_status=str(readiness.get("status") or ""),
                warnings_count=warnings_cnt,
                blocking_count=int(readiness.get("blocking_count") or 0),
                warnings_acknowledged=is_override,
                reason=reason,
                readiness_snapshot=readiness,
            )
            if is_override and ledger.emit_governance_outbox_alerts:
                from backbone.models import OutboxEvent
                OutboxEvent.objects.get_or_create(
                    key=f"accounting:period-override:{audit_log.pk}",
                    defaults={
                        "module": MODULE,
                        "object_id": period.pk,
                        "event": "period.warning_override",
                    },
                )
            audit(request.user, "accounting.period.close", period.start.isoformat())
        return {"closed_at": period.closed_at}


@endpoint("GET", module=MODULE)
def period_audit_log(request, pk):
    require_finance(request.user, "view")
    with transaction.atomic():
        ledger = ledger_lock()
        period = find(Period, ledger, pk)
    logs = list(
        PeriodCloseAuditLog.objects.filter(period=period)
        .select_related("actor")
        .order_by("-created_at", "-id")
    )
    rows = [
        {
            "id": entry.pk,
            "action": entry.action,
            "actor_id": entry.actor_id,
            "actor_username": getattr(entry.actor, "username", str(entry.actor_id)),
            "created_at": entry.created_at.isoformat(),
            "readiness_status": entry.readiness_status,
            "warnings_count": entry.warnings_count,
            "blocking_count": entry.blocking_count,
            "warnings_acknowledged": entry.warnings_acknowledged,
            "reason": entry.reason,
            "readiness_snapshot": entry.readiness_snapshot,
        }
        for entry in logs
    ]
    if request.GET.get("export") == "csv":
        import csv
        import io
        from django.http import HttpResponse

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "id",
            "period_start",
            "period_end",
            "action",
            "actor",
            "timestamp",
            "readiness_status",
            "blocking_count",
            "warnings_count",
            "warnings_acknowledged",
            "reason",
        ])
        for r in rows:
            writer.writerow([
                r["id"],
                period.start.isoformat(),
                period.end.isoformat(),
                r["action"],
                r["actor_username"],
                r["created_at"],
                r["readiness_status"],
                r["blocking_count"],
                r["warnings_count"],
                "yes" if r["warnings_acknowledged"] else "no",
                r["reason"],
            ])
        resp = HttpResponse(
            "﻿" + buf.getvalue(),
            content_type="text/csv; charset=utf-8-sig",
        )
        resp["Content-Disposition"] = f'attachment; filename="period_{period.start.isoformat()}_audit_log.csv"'
        return resp
    return {
        "period": {
            "id": period.pk,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
            "closed_at": period.closed_at.isoformat() if period.closed_at else None,
        },
        "logs": rows,
    }


@endpoint("GET", module=MODULE)
def period_governance_summary(request):
    require_finance(request.user, "view")
    with transaction.atomic():
        ledger = ledger_lock()
        periods_qs = list(Period.objects.filter(ledger=ledger).order_by("-start"))

    year_raw = (request.GET.get("year") or "").strip()
    year_filter = None
    if year_raw:
        try:
            year_filter = int(year_raw)
        except ValueError:
            return JsonResponse({"error": "invalid_year"}, status=400)

    action_filter = (request.GET.get("action") or "").strip().lower()
    if action_filter and action_filter not in {PeriodCloseAuditLog.ACTION_CLOSED, PeriodCloseAuditLog.ACTION_REOPENED}:
        return JsonResponse({"error": "invalid_action"}, status=400)

    actor_filter = (request.GET.get("actor") or "").strip().lower()
    overrides_only = (request.GET.get("overrides_only") or "").strip().lower() in {"1", "true", "yes"}

    if year_filter is not None:
        periods_filtered = [p for p in periods_qs if p.start.year == year_filter or p.end.year == year_filter]
    else:
        periods_filtered = periods_qs

    total_periods = len(periods_filtered)
    closed_periods = sum(1 for p in periods_filtered if p.closed_at is not None)
    open_periods = total_periods - closed_periods

    logs_qs = (
        PeriodCloseAuditLog.objects.filter(period__ledger=ledger)
        .select_related("period", "actor")
        .order_by("-created_at", "-id")
    )
    if year_filter is not None:
        from django.db.models import Q
        logs_qs = logs_qs.filter(Q(period__start__year=year_filter) | Q(period__end__year=year_filter))

    def _is_warning_override(item):
        return item.action == PeriodCloseAuditLog.ACTION_CLOSED and (
            item.warnings_acknowledged or item.warnings_count > 0
        )

    def _is_clean_close(item):
        return item.action == PeriodCloseAuditLog.ACTION_CLOSED and not (
            item.warnings_acknowledged or item.warnings_count > 0
        )

    def _is_exception_event(item):
        return _is_warning_override(item) or item.action == PeriodCloseAuditLog.ACTION_REOPENED

    filtered_logs = list(logs_qs)
    if action_filter:
        filtered_logs = [item for item in filtered_logs if item.action == action_filter]
    if actor_filter:
        filtered_logs = [
            item for item in filtered_logs
            if actor_filter in getattr(item.actor, "username", str(item.actor_id)).lower()
        ]
    if overrides_only:
        filtered_logs = [item for item in filtered_logs if _is_exception_event(item)]

    total_closes = sum(1 for item in filtered_logs if item.action == PeriodCloseAuditLog.ACTION_CLOSED)
    total_reopens = sum(1 for item in filtered_logs if item.action == PeriodCloseAuditLog.ACTION_REOPENED)
    clean_closes = sum(1 for item in filtered_logs if _is_clean_close(item))
    noted_clean_closes = sum(
        1 for item in filtered_logs if _is_clean_close(item) and bool((item.reason or "").strip())
    )
    warning_override_closes = sum(1 for item in filtered_logs if _is_warning_override(item))
    exception_events = warning_override_closes + total_reopens

    warning_override_rate_pct = round((warning_override_closes / total_closes) * 100, 1) if total_closes else 0.0
    clean_close_rate_pct = round((clean_closes / total_closes) * 100, 1) if total_closes else 0.0
    reopen_rate_pct = round((total_reopens / len(filtered_logs)) * 100, 1) if filtered_logs else 0.0
    override_rate_pct = round((exception_events / len(filtered_logs)) * 100, 1) if filtered_logs else 0.0

    actor_counts = {}
    for item in filtered_logs:
        uname = getattr(item.actor, "username", str(item.actor_id))
        rec = actor_counts.setdefault(
            uname,
            {
                "actor_username": uname,
                "closes": 0,
                "clean_closes": 0,
                "warning_overrides": 0,
                "reopens": 0,
                "overrides": 0,
                "total": 0,
            },
        )
        rec["total"] += 1
        if item.action == PeriodCloseAuditLog.ACTION_CLOSED:
            rec["closes"] += 1
            if _is_warning_override(item):
                rec["warning_overrides"] += 1
            else:
                rec["clean_closes"] += 1
        elif item.action == PeriodCloseAuditLog.ACTION_REOPENED:
            rec["reopens"] += 1
        if _is_exception_event(item):
            rec["overrides"] += 1

    top_actors = sorted(actor_counts.values(), key=lambda x: (-x["total"], x["actor_username"]))[:5]

    rows = [
        {
            "id": item.pk,
            "period_id": item.period_id,
            "period_start": item.period.start.isoformat(),
            "period_end": item.period.end.isoformat(),
            "action": item.action,
            "actor_id": item.actor_id,
            "actor_username": getattr(item.actor, "username", str(item.actor_id)),
            "created_at": item.created_at.isoformat(),
            "readiness_status": item.readiness_status,
            "blocking_count": item.blocking_count,
            "warnings_count": item.warnings_count,
            "warnings_acknowledged": item.warnings_acknowledged,
            "reason": item.reason,
        }
        for item in filtered_logs
    ]

    if (request.GET.get("export") or "").strip().lower() == "csv":
        import csv
        import io
        from django.http import HttpResponse

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "id",
            "period_start",
            "period_end",
            "action",
            "actor",
            "timestamp",
            "readiness_status",
            "blocking_count",
            "warnings_count",
            "warnings_acknowledged",
            "reason",
        ])
        for r in rows:
            writer.writerow([
                r["id"],
                r["period_start"],
                r["period_end"],
                r["action"],
                r["actor_username"],
                r["created_at"],
                r["readiness_status"],
                r["blocking_count"],
                r["warnings_count"],
                "yes" if r["warnings_acknowledged"] else "no",
                r["reason"],
            ])
        resp = HttpResponse(
            "﻿" + buf.getvalue(),
            content_type="text/csv; charset=utf-8-sig",
        )
        resp["Content-Disposition"] = 'attachment; filename="period_governance_summary.csv"'
        return resp

    return {
        "policy": {
            "require_override_reason": bool(ledger.require_override_reason),
            "min_governance_reason_length": int(ledger.min_governance_reason_length or 3),
            "enforce_reopen_sod": bool(ledger.enforce_reopen_sod),
            "emit_governance_outbox_alerts": bool(ledger.emit_governance_outbox_alerts),
        },
        "kpis": {
            "total_periods": total_periods,
            "open_periods": open_periods,
            "closed_periods": closed_periods,
            "total_closes": total_closes,
            "clean_closes": clean_closes,
            "noted_clean_closes": noted_clean_closes,
            "total_reopens": total_reopens,
            "warning_override_closes": warning_override_closes,
            "exception_events": exception_events,
            "warning_override_rate_pct": warning_override_rate_pct,
            "clean_close_rate_pct": clean_close_rate_pct,
            "reopen_rate_pct": reopen_rate_pct,
            "override_rate_pct": override_rate_pct,
        },
        "top_actors": top_actors,
        "count": len(rows),
        "events": rows,
    }


@endpoint("POST", module=MODULE)
def cutover(request):
    user = request.user
    require_finance(user, "setup")
    data = body(request)
    cutoff = day_field(data, "cutoff")
    with transaction.atomic():
        ledger = ledger_lock()
        if "token" not in data:
            return preview(ledger, cutoff)
        result = activate(ledger, cutoff, string(data, "token", 64), user)
        return {"entry_id": result.pk if result else None, "cutoff": cutoff}, 201


def entry_data(row):
    posting = Posting.objects.filter(entry=row).values("movement_id", "movement__receipt_id",
                                                        "movement__receipt__order_id", "sale__document_id").first()
    if row.kind in ("maint_issue", "maint_return") and posting:
        from inventory.models import Movement

        facts = Movement.objects.values_list("facts", flat=True).get(pk=posting["movement_id"])
        posting["work_order_id"] = facts["work_order_id"]
    if row.kind in ("ap_invoice", "ap_reverse"):
        invoice = SupplierInvoice.objects.filter(Q(entry=row) | Q(reversal_entry=row)).values_list("pk", flat=True).first()
        posting = {"ap_invoice_ids": [invoice]} if invoice else None
    elif row.kind in ("ap_payment", "ap_credit"):
        posting = {"ap_invoice_ids": list(SettlementAllocation.objects.filter(settlement__entry=row)
                                        .values_list("invoice_id", flat=True).order_by().distinct())}
    return {"id": row.pk, "number": row.number, "date": row.date.isoformat(), "source_date": row.source_date.isoformat() if row.source_date else None,
            "description": row.description, "kind": row.kind, "created_by": row.created_by, "posted_at": row.posted_at,
            "posted_by": row.posted_by, "posting_note": row.posting_note, "revision": row.revision,
            "reversal_of_id": row.reversal_of_id, "original_entry_id": row.original_entry_id,
            "rule_id": row.rule_id, "source": posting,
            "lines": [{"account_id": line.account_id, "code": line.account.code, "site_id": line.site_id,
                       "cost_center_id": line.cost_center_id, "debit": str(max(line.amount, Decimal("0.00"))),
                       "credit": str(max(-line.amount, Decimal("0.00")))}
                      for line in row.lines.select_related("account").order_by("id")]}


def manual_values(ledger, data):
    lines = data.get("lines")
    if not isinstance(lines, list) or not 2 <= len(lines) <= 100:
        raise Problem("invalid_lines")
    values = []
    for index, line in enumerate(lines):
        with field_path(f"lines.{index}"):
            if not isinstance(line, dict):
                raise Problem("invalid_lines")
            account = find(Account, ledger, line.get("account_id"), active=True, detail=True, control=False)
            debit = decimal_value(line.get("debit"), 15, 2, "debit")
            credit = decimal_value(line.get("credit"), 15, 2, "credit")
            if bool(debit) == bool(credit):
                raise Problem("finance_invalid_line_direction", fields={"debit": ["line_direction"], "credit": ["line_direction"]})
            site_id = site(line)
            center = center_for_site(line.get("cost_center_id"), site_id)
            values.append((account, debit - credit, site_id, center))
    return values


@endpoint("GET", "POST", module=MODULE)
def journals(request):
    user = request.user
    require_finance(user)
    ledger = Ledger.objects.get(pk=1)
    if request.method == "GET":
        rows = Entry.objects.filter(ledger=ledger).order_by("-id")
        before = request.GET.get("before")
        if before is not None:
            if not before.isascii() or not before.isdecimal() or len(before) > 18:
                raise Problem("invalid_cursor")
            rows = rows.filter(pk__lt=int(before))
        if "page_size" in request.GET:
            from backbone.services.pagination import operational_page
            return {**operational_page(request,rows,entry_data,['description', 'kind'])}
        page = list(rows[:101])
        return {"items": [entry_data(row) for row in page[:100]], "next_before": page[99].pk if len(page) > 100 else None}
    require_finance(user, "manual")
    data = body(request)
    description = string(data, "description", 1000)
    day = day_field(data, "date")

    def create():
        current = ledger_lock()
        values = manual_values(current, data)
        row = Entry.objects.create(ledger=current, kind="manual", date=day, description=description,
                                   created_by=user.get_username())
        write_lines(row, values)
        audit(user, "accounting.journal.create", f"{row.number} · {description}")
        return entry_data(row)

    return once(request, "accounting.journal.create", data, create)


@endpoint("GET", "PATCH", module=MODULE)
def journal(request, pk):
    user = request.user
    require_finance(user)
    if request.method == "GET":
        return entry_data(find(Entry, Ledger.objects.get(pk=1), pk))
    require_finance(user, "manual")
    data = body(request)
    description = string(data, "description", 1000)
    with transaction.atomic():
        ledger = ledger_lock()
        row = find(Entry, ledger, pk, kind="manual", posted_at__isnull=True, reversal_of__isnull=True)
        if identifier(data.get("revision"), "revision") != row.revision:
            raise Problem("revision_conflict", 409)
        values = manual_values(ledger, data)
        row.date, row.description = day_field(data, "date"), description
        row.revision += 1
        row.save(update_fields=["date", "description", "revision"])
        row.lines.all().delete()
        write_lines(row, values)
        audit(user, "accounting.journal.edit", f"{row.number} · {description}")
        return entry_data(row)


@endpoint("POST", module=MODULE)
def manual_post(request, pk):
    user = request.user
    require_finance(user, "manual.post")
    data = body(request)
    with transaction.atomic():
        ledger = ledger_lock()
        row = find(Entry, ledger, pk, kind="manual")
        if row.posted_at:
            raise Problem("finance_already_posted", 409)
        if identifier(data.get("revision"), "revision") != row.revision:
            raise Problem("revision_conflict", 409)
        if not ledger.activated_at or row.date < ledger.cutoff:
            raise Problem("finance_before_cutoff", 409)
        if row.reversal_of_id and row.date < row.reversal_of.date:
            raise Problem("finance_before_original", 409)
        period = period_for(ledger, row.date)
        if row.lines.filter(Q(account__active=False) | Q(account__detail=False) | Q(account__control=True)).exists():
            raise Problem("finance_account_unavailable", 409)
        if not row.reversal_of_id:
            for line in row.lines.exclude(cost_center_id=None):
                center_for_site(line.cost_center_id, line.site_id, legacy=True)
        row.period, row.posted_at, row.posted_by = period, timezone.now(), user.get_username()
        row.revision += 1
        row.save(update_fields=["period", "posted_at", "posted_by", "revision"])
        audit(user, "accounting.journal.post", f"{row.number} · {row.description}")
        return entry_data(row)


@endpoint("POST", module=MODULE)
def reverse_manual(request, pk):
    user = request.user
    require_finance(user, "manual")
    data = body(request)
    reason = string(data, "description", 1000)
    day = day_field(data, "date")

    def create():
        ledger = ledger_lock()
        original = Entry.objects.select_for_update().filter(
            ledger=ledger, pk=identifier(pk, "id"), kind="manual", posted_at__isnull=False
        ).first()
        if original is None:
            raise Problem("not_found", 404)
        if day < original.date or Entry.objects.filter(reversal_of=original).exists():
            raise Problem("finance_invalid_reversal", 409)
        row = Entry.objects.create(ledger=ledger, kind="manual", date=day, description=reason,
                                   created_by=user.get_username(), reversal_of=original)
        write_lines(row, [(line.account, -line.amount, line.site_id, line.cost_center)
                          for line in original.lines.select_related("account", "cost_center").order_by("id")])
        audit(user, "accounting.journal.reverse", f"{row.number} / {original.number} · {reason}")
        return entry_data(row)

    return once(request, "accounting.journal.reverse", {**data, "id": pk}, create)


def posting_data(row):
    source = row.sale.document if row.sale_id else row.movement
    return {"id": row.pk, "movement_id": row.movement_id, "sale_id": source.pk if row.sale_id else None,
            "sale_number": source.number if row.sale_id else None, "entry_id": row.entry_id,
            "state": row.state, "error": row.error, "kind": source.kind,
            "source_date": source.date if row.sale_id else source.business_date}


@endpoint("GET", module=MODULE)
def queue(request):
    require_finance(request.user)
    rows = Posting.objects.select_related("movement", "sale__document").order_by("-id")
    state = request.GET.get("state", "pending")
    if state != "all":
        rows = rows.filter(state=state)
    count = rows.count()
    before = request.GET.get("before")
    if before is not None:
        if not before.isascii() or not before.isdecimal() or len(before) > 18:
            raise Problem("invalid_cursor")
        rows = rows.filter(pk__lt=int(before))
    page = list(rows[:101])
    if "page_size" in request.GET:
        from backbone.services.pagination import operational_page
        return {**operational_page(request,rows,posting_data,['state', 'error'])}
    return {"items": [posting_data(row) for row in page[:100]], "count": count,
            "next_before": page[99].pk if len(page) > 100 else None}


@endpoint("POST", module=MODULE)
def retry(request, pk):
    user = request.user
    require_finance(user, "post")
    data = body(request)
    override = day_field(data, "date") if data.get("date") else None
    note = string(data, "reason", 1000, required=override is not None)
    with transaction.atomic():
        ledger = ledger_lock()
        row = find(Posting, ledger, pk)
        result = process(row, user.get_username(), override, note)
        audit(user, "accounting.posting.retry", f"{row.sale.document.number if row.sale_id else f'Movement #{row.movement_id}'} · {result.state} · {note}")
        return posting_data(result)


def _parse_optional_id(raw, err="invalid_filter"):
    if not raw:
        return None
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 18 or int(raw) < 1:
        raise Problem(err)
    return int(raw)


@endpoint("GET", module=MODULE)
def reports(request, kind):
    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    allowed_sites = scopes(request.user, "accounting.view")
    site_filter = _parse_optional_id(request.GET.get("site_id"))
    if site_filter is not None and None not in allowed_sites and site_filter not in allowed_sites:
        raise Problem("forbidden", 403)
    if kind == "grni":
        rows = Accrual.objects.filter(ledger=ledger).select_related("receipt_movement__receipt__order")
        if None not in allowed_sites:
            rows = rows.filter(receipt_movement__site_id__in=[s for s in allowed_sites if s is not None])
        if site_filter is not None:
            rows = rows.filter(receipt_movement__site_id=site_filter)
        invoiced = dict(InvoiceMatch.objects.filter(invoice__reversal_entry__isnull=True).values("accrual_id").annotate(total=Sum("amount"))
                        .values_list("accrual_id", "total"))
        return {"items": [{
            "movement_id": row.receipt_movement_id, "entry_id": row.entry_id, "site_id": row.receipt_movement.site_id,
            "value": str(row.remaining), "account_id": row.account_id,
            "original_value": str(row.receipt_movement.value), "invoiced_value": str(invoiced.get(row.pk, Decimal("0.00"))),
            "returned_value": str(row.receipt_movement.value - row.remaining - invoiced.get(row.pk, Decimal("0.00"))),
            "receipt": row.receipt_movement.receipt.number if row.receipt_movement.receipt_id else None,
            "order": row.receipt_movement.receipt.order.number if row.receipt_movement.receipt_id else None,
            "supplier": row.receipt_movement.receipt.order.snapshot["supplier"]["name"] if row.receipt_movement.receipt_id else None,
        } for row in rows.order_by("receipt_movement_id")
          if row.remaining > 0 or row.pk in invoiced or request.GET.get("include_closed") == "1"]}
    if kind == "fx_exposure":
        as_of = day_field(request.GET, "as_of") if request.GET.get("as_of") else (
            day_field(request.GET, "end") if request.GET.get("end") else timezone.localdate()
        )
        start = day_field(request.GET, "start") if request.GET.get("start") else None
        if start and as_of < start:
            raise Problem("invalid_report_range")
        return fx_exposure_report(ledger, as_of, start_date=start, allowed_sites=allowed_sites, site_filter=site_filter)
    start, end = day_field(request.GET, "start"), day_field(request.GET, "end")
    if end < start:
        raise Problem("invalid_report_range")
    rows = Line.objects.filter(entry__ledger=ledger, entry__posted_at__isnull=False, entry__date__lte=end)
    if None not in allowed_sites:
        scoped_ids = [s for s in allowed_sites if s is not None]
        rows = rows.filter(Q(site_id__in=scoped_ids) | Q(site_id__isnull=True))
    if site_filter is not None:
        rows = rows.filter(site_id=site_filter)
    center_filter = _parse_optional_id(request.GET.get("cost_center_id"))
    if center_filter is not None:
        rows = rows.filter(cost_center_id=center_filter)
    if kind == "ledger":
        account_id = request.GET.get("account_id")
        if not account_id or not account_id.isascii() or not account_id.isdecimal() or len(account_id) > 18:
            raise Problem("invalid_account")
        rows = rows.filter(account_id=int(account_id))
        opening = rows.filter(entry__date__lt=start).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        return {"opening": str(opening), "items": [{"entry_id": row.entry_id, "number": row.entry.number,
            "date": row.entry.date, "description": row.entry.description, "site_id": row.site_id, "amount": str(row.amount)}
            for row in rows.filter(entry__date__gte=start).select_related("entry").order_by("entry__date", "entry_id", "pk")]}
    if kind != "trial":
        raise Problem("not_found", 404)
    amounts = {r["account_id"]: r for r in rows.values("account_id").annotate(
        opening=Sum("amount", filter=Q(entry__date__lt=start)),
        debit=Sum("amount", filter=Q(entry__date__gte=start, amount__gt=0)),
        credit=Sum("amount", filter=Q(entry__date__gte=start, amount__lt=0)))}
    result = []
    for account in Account.objects.filter(ledger=ledger, pk__in=amounts).order_by("code"):
        data = amounts[account.pk]
        opening, debit, signed_credit = (data[k] or Decimal("0.00") for k in ("opening", "debit", "credit"))
        result.append({"id": account.pk, "code": account.code, "name": account.name, "opening": str(opening),
                       "debit": str(debit), "credit": str(abs(signed_credit)), "closing": str(opening + debit + signed_credit)})
    return {"items": result}


@endpoint("GET", "POST", module=MODULE)
def currencies(request):
    if request.method == "GET":
        require_finance(request.user)
        rows = Currency.objects.order_by("code")
        if request.GET.get("include_inactive") != "1":
            rows = rows.filter(active=True)
        return {"items": list(rows.values("id", "code", "name", "symbol", "decimal_places", "active"))}
    require_finance(request.user, "setup")
    data = body(request)
    code = string(data, "code", 3).upper()
    if len(code) != 3 or not code.isascii() or not code.isalpha():
        raise Problem("invalid_currency", field="code")
    name = string(data, "name", 64)
    symbol = string(data, "symbol", 8, required=False) or code
    places = data.get("decimal_places", 2)
    if type(places) is not int or not 0 <= places <= 4:
        raise Problem("invalid_decimal_places", field="decimal_places")
    active = data.get("active", True)
    if type(active) is not bool:
        raise Problem("invalid_active", field="active")
    ledger = Ledger.objects.get(pk=1)
    if code == ledger.currency and not active:
        raise Problem("finance_base_currency_required", 409)
    with transaction.atomic():
        row, created = Currency.objects.update_or_create(
            code=code,
            defaults={"name": name, "symbol": symbol, "decimal_places": places, "active": active},
        )
        audit(request.user, "accounting.currency", f"{code} · {name}")
        return (
            {"id": row.pk, "code": row.code, "name": row.name, "symbol": row.symbol,
             "decimal_places": row.decimal_places, "active": row.active},
            201 if created else 200,
        )


@endpoint("GET", "POST", module=MODULE)
def exchange_rates(request):
    ledger = Ledger.objects.get(pk=1)
    if request.method == "GET":
        require_finance(request.user)
        rows = ExchangeRate.objects.filter(ledger=ledger).order_by("-effective_date", "from_currency", "rate_type", "-pk")
        from_code = (request.GET.get("from_currency") or "").strip().upper()
        if from_code:
            rows = rows.filter(from_currency=from_code)
        rate_type = (request.GET.get("rate_type") or "").strip().lower()
        if rate_type:
            rows = rows.filter(rate_type=rate_type)
        return {"items": [{
            "id": r.pk, "from_currency": r.from_currency, "to_currency": r.to_currency,
            "effective_date": r.effective_date.isoformat(), "rate_type": r.rate_type,
            "rate": str(r.rate), "source": r.source, "created_by": r.created_by,
        } for r in rows[:200]]}
    require_finance(request.user, "setup")
    data = body(request)
    from_code = string(data, "from_currency", 3).upper()
    to_code = (string(data, "to_currency", 3, required=False) or ledger.currency).upper()
    if from_code == to_code:
        raise Problem("invalid_currency_pair", field="from_currency")
    if not Currency.objects.filter(code=from_code, active=True).exists():
        raise Problem("finance_currency_inactive", 409, field="from_currency")
    if not Currency.objects.filter(code=to_code, active=True).exists():
        raise Problem("finance_currency_inactive", 409, field="to_currency")
    eff_date = day_field(data, "effective_date")
    rate_type = (string(data, "rate_type", 16, required=False) or ExchangeRate.RateType.SPOT).lower()
    valid_types = {choice for choice, _ in ExchangeRate.RateType.choices}
    if rate_type not in valid_types:
        raise Problem("invalid_rate_type", field="rate_type")
    rate_val = decimal_value(str(data.get("rate", "")), 10, 8, "rate")
    if rate_val <= 0:
        raise Problem("invalid_rate", field="rate")
    source = string(data, "source", 24, required=False) or "manual"
    with transaction.atomic():
        ledger_locked = ledger_lock()
        row, created = ExchangeRate.objects.update_or_create(
            ledger=ledger_locked,
            from_currency=from_code,
            to_currency=to_code,
            effective_date=eff_date,
            rate_type=rate_type,
            defaults={"rate": rate_val, "source": source, "created_by": request.user.get_username()},
        )
        audit(request.user, "accounting.exchange_rate", f"{from_code}->{to_code} ({rate_type}) @ {eff_date}: {rate_val}")
        return (
            {"id": row.pk, "from_currency": row.from_currency, "to_currency": row.to_currency,
             "effective_date": row.effective_date.isoformat(), "rate_type": row.rate_type,
             "rate": str(row.rate), "source": row.source},
            201 if created else 200,
        )


@endpoint("POST", module="accounting")
def revalue_fx(request):
    user = request.user
    require(user, "accounting.manual")
    data = body(request)
    as_of = day_field(data, "as_of_date")
    dry_run = bool(data.get("dry_run", False))
    auto_reverse = bool(data.get("auto_reverse_next_period", True))
    notes = string(data, "notes", 500, required=False) or ""
    with transaction.atomic():
        ledger = ledger_lock()
        period = period_for(ledger, as_of)
        return revalue_period_fx(
            ledger,
            period,
            as_of,
            user,
            dry_run=dry_run,
            auto_reverse_next_period=auto_reverse,
            notes=notes,
        )


@endpoint("DELETE", module=MODULE)
def account_delete(request, pk):
    user = request.user
    require_finance(user, "setup")
    with transaction.atomic():
        ledger = ledger_lock()
        row = find(Account, ledger, pk)
        if (row.control
                or row.account_set.exists()
                or Line.objects.filter(account=row).exists()
                or Accrual.objects.filter(Q(account=row) | Q(inventory_account=row)).exists()
                or Rule.objects.filter(Q(inventory=row) | Q(offset=row) | Q(variance=row) | Q(revenue=row) | Q(fx_gain_loss=row)).exists()):
            raise Problem("finance_account_in_use", 409)
        code_label = f"{row.code} · {row.name}"
        row.delete()
        audit(user, "accounting.account.delete", code_label)
        return {"deleted": True}


@endpoint("PATCH", "DELETE", module=MODULE)
def rule_detail(request, pk):
    user = request.user
    require_finance(user, "setup")
    with transaction.atomic():
        ledger = ledger_lock()
        row = find(Rule, ledger, pk)
        if Entry.objects.filter(rule=row).exists():
            raise Problem("finance_rule_in_use", 409)
        if request.method == "DELETE":
            label = f"{row.kind} / {row.starts} / #{row.pk}"
            row.delete()
            audit(user, "accounting.rule.delete", label)
            return {"deleted": True}
        data = body(request)
        starts = day_field(data, "starts") if data.get("starts") else row.starts
        if ledger.activated_at and (starts < ledger.cutoff or Posting.objects.filter(
                ledger=ledger, movement__kind=row.kind, movement__business_date__gte=starts).exclude(state="pending").exists()):
            raise Problem("finance_rule_history_locked", 409)
        if row.kind in ("receipt", "opening", "maint_issue", "transfer_out", "mfg_issue"):
            inventory = find(Account, ledger, data.get("inventory_id", row.inventory_id), active=True, detail=True, kind="asset")
            offset = find(Account, ledger, data.get("offset_id", row.offset_id), active=True, detail=True,
                          kind={"opening": "equity", "maint_issue": "expense", "transfer_out": "asset", "mfg_issue": "asset"}.get(row.kind, "liability"))
        else:
            source = Rule.objects.filter(ledger=ledger, kind="receipt", starts__lte=starts).order_by("-starts").first()
            if source is None:
                raise Problem("finance_rule_missing", 409)
            inventory, offset = source.inventory, source.offset
        variance = find(Account, ledger, data.get("variance_id", row.variance_id), active=True, detail=True,
                        kind="expense") if row.kind in ("return", "transfer_out", "mfg_issue") else None
        if row.kind in ("transfer_out", "mfg_issue") and inventory.pk == offset.pk:
            raise Problem("invalid_offset_id", field="offset_id", reason="invalid_choice")
        if Rule.objects.filter(ledger=ledger, kind=row.kind, starts=starts).exclude(pk=row.pk).exists():
            raise Problem("finance_duplicate_rule", 409)
        row.starts, row.inventory, row.offset, row.variance = starts, inventory, offset, variance
        row.save(update_fields=["starts", "inventory", "offset", "variance"])
        Account.objects.filter(pk__in=[inventory.pk, offset.pk, variance.pk if variance else None]).update(control=True)
        audit(user, "accounting.rule.update", f"{row.kind} / {starts} / #{row.pk}")
        return {"id": row.pk}


@endpoint("PATCH", "DELETE", module=MODULE)
def reference_detail(request, pk):
    user = request.user
    require_finance(user, "setup")
    with transaction.atomic():
        ledger = ledger_lock()
        row = find(Reference, ledger, pk)
        if row.kind != "tax":
            raise Problem("use_cost_center_setup", 409)
        if request.method == "DELETE":
            code_label = f"{row.kind} / {row.code}"
            row.delete()
            audit(user, "accounting.reference.delete", code_label)
            return {"deleted": True}
        data = body(request)
        code = string(data, "code", 24).upper()
        name = string(data, "name", 120)
        starts = day_field(data, "starts")
        rate = decimal_value(data.get("rate"), 3, 4, "rate")
        if rate is None or rate > 100:
            raise Problem("invalid_rate")
        if Reference.objects.filter(ledger=ledger, kind="tax", code=code, starts=starts).exclude(pk=row.pk).exists():
            raise Problem("finance_duplicate_code", 409)
        row.code, row.name, row.starts, row.rate = code, name, starts, rate
        row.save(update_fields=["code", "name", "starts", "rate"])
        audit(user, "accounting.reference.update", f"tax / {code}")
        return {"id": row.pk}


@endpoint("POST", module=MODULE)
def reopen_period(request, pk):
    require_finance(request.user, "close")
    data = body(request) if request.body else {}
    reason = str(data.get("reason") or "").strip()[:1000]
    with transaction.atomic():
        ledger = ledger_lock()
        min_len = max(3, int(ledger.min_governance_reason_length or 3)) if ledger.require_override_reason else 3
        if len(reason) < min_len:
            raise Problem("finance_reopen_reason_required", 400)
        period = find(Period, ledger, pk)
        if Period.objects.filter(ledger=ledger, start__gt=period.start, closed_at__isnull=False).exists():
            raise Problem("finance_newer_period_closed", 409)
        if period.closed_at:
            if ledger.enforce_reopen_sod:
                last_close = (
                    PeriodCloseAuditLog.objects.filter(
                        period=period,
                        action=PeriodCloseAuditLog.ACTION_CLOSED,
                    )
                    .order_by("-created_at", "-id")
                    .first()
                )
                if last_close and last_close.actor_id == request.user.id:
                    raise Problem("finance_reopen_sod_violation", 403)
            period.closed_at = None
            period.save(update_fields=["closed_at"])
            reopen_log = PeriodCloseAuditLog.objects.create(
                period=period,
                action=PeriodCloseAuditLog.ACTION_REOPENED,
                actor=request.user,
                reason=reason,
            )
            if ledger.emit_governance_outbox_alerts:
                from backbone.models import OutboxEvent
                OutboxEvent.objects.get_or_create(
                    key=f"accounting:period-reopen:{reopen_log.pk}",
                    defaults={
                        "module": MODULE,
                        "object_id": period.pk,
                        "event": "period.reopened",
                    },
                )
            audit(request.user, "accounting.period.reopen", period.start.isoformat())
        return {"closed_at": None}


@endpoint("DELETE", module=MODULE)
def period_delete(request, pk):
    require_finance(request.user, "setup")
    with transaction.atomic():
        ledger = ledger_lock()
        period = find(Period, ledger, pk)
        if period.closed_at or Entry.objects.filter(period=period).exists():
            raise Problem("finance_period_in_use", 409)
        label = period.start.isoformat()
        period.delete()
        audit(request.user, "accounting.period.delete", label)
        return {"deleted": True}


@endpoint("PATCH", "DELETE", module=MODULE)
def exchange_rate_detail(request, pk):
    user = request.user
    require_finance(user, "setup")
    with transaction.atomic():
        ledger = ledger_lock()
        row = find(ExchangeRate, ledger, pk)
        if request.method == "DELETE":
            label = f"{row.from_currency}->{row.to_currency} ({row.rate_type}) @ {row.effective_date}"
            row.delete()
            audit(user, "accounting.exchange_rate.delete", label)
            return {"deleted": True}
        data = body(request)
        from_code = string(data, "from_currency", 3).upper()
        to_code = (string(data, "to_currency", 3, required=False) or ledger.currency).upper()
        if from_code == to_code:
            raise Problem("invalid_currency_pair", field="from_currency")
        if not Currency.objects.filter(code=from_code, active=True).exists():
            raise Problem("finance_currency_inactive", 409, field="from_currency")
        if not Currency.objects.filter(code=to_code, active=True).exists():
            raise Problem("finance_currency_inactive", 409, field="to_currency")
        eff_date = day_field(data, "effective_date")
        rate_type = (string(data, "rate_type", 16, required=False) or row.rate_type).lower()
        valid_types = {choice for choice, _ in ExchangeRate.RateType.choices}
        if rate_type not in valid_types:
            raise Problem("invalid_rate_type", field="rate_type")
        rate_val = decimal_value(str(data.get("rate", "")), 10, 8, "rate")
        if rate_val <= 0:
            raise Problem("invalid_rate", field="rate")
        if ExchangeRate.objects.filter(
            ledger=ledger, from_currency=from_code, to_currency=to_code, effective_date=eff_date, rate_type=rate_type
        ).exclude(pk=row.pk).exists():
            raise Problem("finance_duplicate_rate", 409)
        row.from_currency, row.to_currency, row.effective_date, row.rate_type, row.rate = (
            from_code, to_code, eff_date, rate_type, rate_val
        )
        row.save(update_fields=["from_currency", "to_currency", "effective_date", "rate_type", "rate"])
        audit(user, "accounting.exchange_rate.update", f"{from_code}->{to_code} ({rate_type}) @ {eff_date}: {rate_val}")
        return {
            "id": row.pk, "from_currency": row.from_currency, "to_currency": row.to_currency,
            "effective_date": row.effective_date.isoformat(), "rate_type": row.rate_type,
            "rate": str(row.rate), "source": row.source,
        }


@endpoint("GET", module=MODULE)
def fx_revaluation_runs(request):
    from .models import FxRevaluationRun, Ledger

    require(request.user, MODULE + ".view")
    ledger = Ledger.objects.get(pk=int(request.GET.get("ledger_id") or 1))
    runs = (
        FxRevaluationRun.objects.filter(ledger=ledger)
        .select_related("period", "entry", "reversal_entry")
        .prefetch_related("lines__account")
        .order_by("-as_of_date", "-id")[:50]
    )
    items = []
    for run in runs:
        lines = []
        for ln in run.lines.all():
            lines.append(
                {
                    "id": ln.pk,
                    "source_kind": ln.source_kind,
                    "source_id": ln.source_id,
                    "source_reference": ln.source_reference,
                    "account_code": ln.account.code if ln.account_id else "",
                    "account_name": ln.account.name if ln.account_id else "",
                    "currency": ln.currency,
                    "foreign_balance": format(ln.foreign_balance, ".2f"),
                    "book_rate": format(ln.book_rate, ".8f"),
                    "closing_rate": format(ln.closing_rate, ".8f"),
                    "carrying_base_amount": format(ln.carrying_base_amount, ".2f"),
                    "revalued_base_amount": format(ln.revalued_base_amount, ".2f"),
                    "unrealized_delta": format(ln.unrealized_delta, ".2f"),
                }
            )
        items.append(
            {
                "id": run.pk,
                "number": run.number,
                "period": f"{run.period.start}..{run.period.end}" if run.period_id else "",
                "as_of_date": str(run.as_of_date),
                "status": run.status,
                "total_unrealized_gain": format(run.total_unrealized_gain, ".2f"),
                "total_unrealized_loss": format(run.total_unrealized_loss, ".2f"),
                "net_unrealized_delta": format(run.net_unrealized_delta, ".2f"),
                "entry_id": run.entry_id,
                "reversal_entry_id": run.reversal_entry_id,
                "created_by": run.created_by,
                "posted_by": run.posted_by,
                "lines_count": len(lines),
                "lines": lines,
            }
        )
    return {"runs": items}


@endpoint("GET", module=MODULE)
def prepayment_provenance(request):
    from django.apps import apps
    from .prepayment_audit import build_carrying_provenance_report

    require(request.user, MODULE + ".view")
    site = request.GET.get("site") or None
    site_id = request.GET.get("site_id") or None
    site_name = request.GET.get("site_name") or None
    source_filter = request.GET.get("source") or None
    exceptions_only = str(request.GET.get("exceptions_only", "")).lower() in ("1", "true", "yes")
    period_id = request.GET.get("period_id") or None
    date_from = request.GET.get("date_from") or None
    date_to = request.GET.get("date_to") or None
    try:
        limit = max(1, min(int(request.GET.get("limit") or 100), 500))
    except ValueError:
        limit = 100
    try:
        offset = max(0, int(request.GET.get("offset") or 0))
    except ValueError:
        offset = 0

    export_fmt = str(request.GET.get("export") or "").strip().lower()
    try:
        report = build_carrying_provenance_report(
            apps,
            site=site,
            site_id=site_id,
            site_name=site_name,
            source_filter=source_filter,
            exceptions_only=exceptions_only,
            period_id=period_id,
            date_from=date_from,
            date_to=date_to,
            limit=None if export_fmt == "csv" else limit,
            offset=0 if export_fmt == "csv" else offset,
        )
    except Exception as exc:
        raise Problem(str(exc), 400)

    if export_fmt == "csv":
        import csv
        import io
        from django.http import HttpResponse

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Journal Entry",
            "Posting Date",
            "Prepayment",
            "Invoice",
            "Currency",
            "Transaction Amount",
            "Invoice Base Amount",
            "Carrying Amount",
            "Recomputed Reference",
            "Provenance Source",
            "Is Exception",
            "GL Line IDs",
        ])
        for rec in report.get("records", []):
            writer.writerow([
                rec.get("entry_number", ""),
                rec.get("entry_date", "") or "",
                rec.get("prepayment_number", ""),
                rec.get("invoice_number", ""),
                rec.get("currency", ""),
                rec.get("transaction_amount", ""),
                rec.get("invoice_base_amount", ""),
                rec.get("carrying_amount", ""),
                rec.get("recomputed_reference", ""),
                rec.get("source", ""),
                "yes" if rec.get("is_exception") else "no",
                ",".join(str(lid) for lid in rec.get("candidate_line_ids", [])),
            ])
        resp = HttpResponse("\ufeff" + buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="prepayment-provenance.csv"'
        return resp

    return report


@endpoint("GET", module=MODULE)
def fx_adjustment_links(request):
    from django.apps import apps
    from django.http import JsonResponse
    from .prepayment_audit import list_fx_adjustment_links

    require(request.user, MODULE + ".view")
    try:
        site_id = int(request.GET["site_id"]) if request.GET.get("site_id") else None
        prepayment_id = int(request.GET["prepayment_id"]) if request.GET.get("prepayment_id") else None
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    period_id = request.GET.get("period_id") or None
    date_from = request.GET.get("date_from") or None
    date_to = request.GET.get("date_to") or None
    try:
        limit = max(1, min(int(request.GET.get("limit") or 200), 500))
    except ValueError:
        limit = 200

    export_fmt = str(request.GET.get("export") or "").strip().lower()
    try:
        links = list_fx_adjustment_links(
            apps,
            site_id=site_id,
            prepayment_id=prepayment_id,
            period_id=period_id,
            date_from=date_from,
            date_to=date_to,
            limit=None if export_fmt == "csv" else limit,
        )
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    if export_fmt == "csv":
        import csv
        import io
        from django.http import HttpResponse

        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Adjustment Entry",
            "Posting Date",
            "Prepayment",
            "Target Type",
            "Target Reference",
            "Base Amount",
            "Source",
            "Description",
            "Notes",
        ])
        for lnk in links:
            target_ref = lnk.get("refund_number") or (f"APP-{lnk['application_id']}" if lnk.get("application_id") else lnk.get("prepayment_number", ""))
            writer.writerow([
                lnk.get("entry_number", ""),
                lnk.get("entry_date", "") or "",
                lnk.get("prepayment_number", ""),
                lnk.get("target_type", ""),
                target_ref,
                lnk.get("base_amount", ""),
                lnk.get("source", ""),
                lnk.get("entry_description", ""),
                lnk.get("notes", ""),
            ])
        resp = HttpResponse("\ufeff" + buf.getvalue(), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="fx-adjustment-links.csv"'
        return resp

    return {"count": len(links), "links": links}


@endpoint("GET", "POST", module=MODULE)
def period_governance_policy(request):
    if request.method == "POST":
        require_finance(request.user, "setup")
        data = body(request) if request.body else {}
        with transaction.atomic():
            ledger = ledger_lock()
            update_fields = []
            if "require_override_reason" in data:
                ledger.require_override_reason = bool(data["require_override_reason"])
                update_fields.append("require_override_reason")
            if "min_governance_reason_length" in data:
                try:
                    val = int(data["min_governance_reason_length"])
                except (TypeError, ValueError):
                    raise Problem("invalid_governance_reason_length", 400)
                if val < 3 or val > 500:
                    raise Problem("invalid_governance_reason_length", 400)
                ledger.min_governance_reason_length = val
                update_fields.append("min_governance_reason_length")
            if "enforce_reopen_sod" in data:
                ledger.enforce_reopen_sod = bool(data["enforce_reopen_sod"])
                update_fields.append("enforce_reopen_sod")
            if "emit_governance_outbox_alerts" in data:
                ledger.emit_governance_outbox_alerts = bool(data["emit_governance_outbox_alerts"])
                update_fields.append("emit_governance_outbox_alerts")
            if update_fields:
                ledger.save(update_fields=update_fields)
                audit(request.user, "accounting.governance.policy.update", ",".join(update_fields))
    else:
        require_finance(request.user, "view")
        with transaction.atomic():
            ledger = ledger_lock()

    return {
        "require_override_reason": bool(ledger.require_override_reason),
        "min_governance_reason_length": int(ledger.min_governance_reason_length or 3),
        "enforce_reopen_sod": bool(ledger.enforce_reopen_sod),
        "emit_governance_outbox_alerts": bool(ledger.emit_governance_outbox_alerts),
    }



@endpoint("GET", module=MODULE)
def period_depreciation_preview(request, pk):
    from django.apps import apps as django_apps
    from .depreciation import preview_period_depreciation

    require_finance(request.user, "view")
    expense_code = (request.GET.get("expense_account") or "DEPR-EXP").strip().upper()
    accumulated_code = (request.GET.get("accumulated_account") or "ACCUM-DEPR").strip().upper()
    with transaction.atomic():
        ledger = ledger_lock()
        period = find(Period, ledger, pk)
    return preview_period_depreciation(
        django_apps,
        period,
        expense_code=expense_code,
        accumulated_code=accumulated_code,
    )


@endpoint("POST", module=MODULE)
def period_depreciation_run(request, pk):
    from django.apps import apps as django_apps
    from .depreciation import execute_period_depreciation

    require_finance(request.user, "post")
    data = body(request) if request.body else {}
    expense_code = (
        string(data, "expense_account", 24, required=False)
        or string(data, "expense_account_code", 24, required=False)
        or "DEPR-EXP"
    )
    accumulated_code = (
        string(data, "accumulated_account", 24, required=False)
        or string(data, "accumulated_account_code", 24, required=False)
        or "ACCUM-DEPR"
    )

    def run():
        with transaction.atomic():
            ledger = ledger_lock()
            period = find(Period, ledger, pk)
            return execute_period_depreciation(
                django_apps,
                ledger,
                period,
                request.user,
                expense_code=expense_code,
                accumulated_code=accumulated_code,
            )

    return once(request, "accounting.depreciation.run", {"period": pk, "exp": expense_code, "acc": accumulated_code}, run)


@endpoint("GET", module=MODULE)
def depreciation_runs(request):
    from .models import DepreciationRun
    from .depreciation import serialize_depreciation_run

    require_finance(request.user, "view")
    with transaction.atomic():
        ledger = ledger_lock()
    qs = (
        DepreciationRun.objects.filter(ledger=ledger)
        .select_related("period", "expense_account", "accumulated_account")
        .prefetch_related("lines")
        .order_by("-run_date", "-id")[:50]
    )
    return {"items": [serialize_depreciation_run(r, include_lines=True) for r in qs]}


@endpoint("GET", module=MODULE)
def asset_register_report(request):
    import csv
    import io
    from datetime import date as py_date
    from django.apps import apps as django_apps
    from django.http import HttpResponse
    from django.utils import timezone
    from backbone.access import visible
    from backbone.registry import enabled_modules
    from .depreciation import build_asset_register_report

    require_finance(request.user, "view")
    today = timezone.localdate()
    default_from = py_date(today.year, 1, 1)

    raw_from = (request.GET.get("date_from") or "").strip()
    raw_to = (request.GET.get("date_to") or "").strip()
    try:
        date_from = py_date.fromisoformat(raw_from) if raw_from else default_from
    except ValueError:
        raise Problem("invalid_date", field="date_from")
    try:
        date_to = py_date.fromisoformat(raw_to) if raw_to else today
    except ValueError:
        raise Problem("invalid_date", field="date_to")
    if date_from > date_to:
        raise Problem("invalid_date_range", field="date_from")

    site_id = None
    raw_site = (request.GET.get("site_id") or "").strip()
    if raw_site:
        site_id = identifier(raw_site, "site_id")

    status_filter = (request.GET.get("status") or "all").strip().lower()
    if status_filter not in ("all", "active", "disposed", "fully_depreciated"):
        raise Problem("invalid_status", field="status")

    group_by = (request.GET.get("group_by") or "none").strip().lower()
    if group_by not in ("none", "site", "status"):
        raise Problem("invalid_group_by", field="group_by")

    cost_code = (request.GET.get("cost_account") or "FIXED-ASSETS").strip().upper()
    accum_code = (request.GET.get("accumulated_account") or "ACCUM-DEPR").strip().upper()

    visible_qs = None
    if "assets" in enabled_modules():
        AssetModel = django_apps.get_model("assets", "Asset")
        visible_qs = visible(AssetModel.objects.all(), request.user, "assets.view")

    with transaction.atomic():
        ledger = ledger_lock()

    payload = build_asset_register_report(
        django_apps,
        ledger,
        date_from=date_from,
        date_to=date_to,
        site_id=site_id,
        status_filter=status_filter,
        group_by=group_by,
        cost_account_code=cost_code,
        accumulated_account_code=accum_code,
        visible_qs=visible_qs,
    )

    if (request.GET.get("format") or "").strip().lower() == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Asset Tag",
            "Asset Name",
            "Site",
            "Status",
            "Purchased On",
            "Available For Use",
            "Useful Life (Months)",
            "Salvage Value",
            "Opening Cost",
            "Additions",
            "Disposals Cost",
            "Closing Cost",
            "Opening Accum. Depr.",
            "Period Depreciation",
            "Disposals Accum. Depr.",
            "Closing Accum. Depr.",
            "Closing NBV",
            "Disposal Date",
            "Disposal Type",
            "Disposal Proceeds",
            "Disposal Gain/Loss",
        ])
        for r in payload["rows"]:
            writer.writerow([
                r["asset_tag"],
                r["asset_name"],
                r["site_name"],
                r["status"],
                r["purchased_on"],
                r["available_for_use_date"],
                r["useful_life_months"] or "",
                r["salvage_value"],
                r["opening_cost"],
                r["additions"],
                r["disposals_cost"],
                r["closing_cost"],
                r["opening_accumulated_depreciation"],
                r["period_depreciation"],
                r["disposals_accumulated_depreciation"],
                r["closing_accumulated_depreciation"],
                r["closing_net_book_value"],
                r["disposal_date"],
                r["disposal_type"],
                r["disposal_proceeds"],
                r["disposal_gain_loss"],
            ])
        csv_bytes = ("﻿" + buf.getvalue()).encode("utf-8")
        resp = HttpResponse(csv_bytes, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="asset_register_{date_from.isoformat()}_{date_to.isoformat()}.csv"'
        return resp

    return payload


@endpoint("GET", "POST", module=MODULE)
def amortization_schedules(request):
    from .models import AmortizationSchedule
    from .amortization import resolve_schedule_accounts, serialize_schedule

    if request.method == "GET":
        require_finance(request.user, "view")
        with transaction.atomic():
            ledger = ledger_lock()
        allowed_sites = scopes(request.user, "accounting.view")
        qs = (
            AmortizationSchedule.objects.filter(ledger=ledger)
            .select_related("deferral_account", "recognition_account")
            .order_by("code", "id")
        )
        if None not in allowed_sites:
            scoped = [s for s in allowed_sites if s is not None]
            qs = qs.filter(Q(site_id__in=scoped) | Q(site_id__isnull=True))
        status_filter = (request.GET.get("status") or "").strip().lower()
        if status_filter in ("active", "completed", "cancelled"):
            qs = qs.filter(status=status_filter)
        type_filter = (request.GET.get("schedule_type") or "").strip().lower()
        if type_filter in ("prepaid_expense", "deferred_revenue"):
            qs = qs.filter(schedule_type=type_filter)
        return {"items": [serialize_schedule(r) for r in qs]}

    require_finance(request.user, "post")
    data = body(request)
    code = string(data, "code", 48).strip().upper()
    name = string(data, "name", 160).strip()
    schedule_type = string(data, "schedule_type", 24).strip().lower()
    if schedule_type not in (
        AmortizationSchedule.TYPE_PREPAID_EXPENSE,
        AmortizationSchedule.TYPE_DEFERRED_REVENUE,
    ):
        raise Problem("invalid_schedule_type")
    start_date = day_field(data, "start_date")
    try:
        total_months = int(data.get("total_months"))
    except (TypeError, ValueError):
        raise Problem("invalid_total_months")
    if total_months < 1 or total_months > 360:
        raise Problem("invalid_total_months")
    try:
        total_amount = Decimal(str(data.get("total_amount"))).quantize(Decimal("0.01"))
    except Exception:
        raise Problem("invalid_total_amount")
    if total_amount <= Decimal("0.00"):
        raise Problem("invalid_total_amount")

    reference_number = string(data, "reference_number", 80, required=False) or ""
    notes = string(data, "notes", 1000, required=False) or ""
    deferral_id = _parse_optional_id(str(data.get("deferral_account_id") or ""), "invalid_deferral_account")
    recognition_id = _parse_optional_id(str(data.get("recognition_account_id") or ""), "invalid_recognition_account")
    site_id = _parse_optional_id(str(data.get("site_id") or ""), "invalid_site")
    center_id = _parse_optional_id(str(data.get("cost_center_id") or ""), "invalid_cost_center")

    def create():
        with transaction.atomic():
            ledger = ledger_lock()
            if AmortizationSchedule.objects.filter(ledger=ledger, code=code).exists():
                raise Problem("duplicate_schedule_code", 409)
            def_acct, rec_acct = resolve_schedule_accounts(ledger, schedule_type, deferral_id, recognition_id)
            center = find(Reference, ledger, center_id) if center_id else None
            username = request.user.get_username() if hasattr(request.user, "get_username") else str(request.user)
            row = AmortizationSchedule.objects.create(
                ledger=ledger,
                code=code,
                name=name,
                schedule_type=schedule_type,
                reference_number=reference_number,
                start_date=start_date,
                total_months=total_months,
                total_amount=total_amount,
                deferral_account=def_acct,
                recognition_account=rec_acct,
                site_id=site_id,
                cost_center=center,
                notes=notes,
                created_by=username,
            )
            audit(request.user, "accounting.amortization.create", row)
            return serialize_schedule(row)

    return once(request, "accounting.amortization.create", {"code": code}, create)


@endpoint("POST", module=MODULE)
def amortization_schedule_cancel(request, pk):
    from .models import AmortizationSchedule
    from .amortization import serialize_schedule

    require_finance(request.user, "post")
    data = body(request) if request.body else {}
    reason = string(data, "reason", 300, required=False) or ""
    with transaction.atomic():
        ledger = ledger_lock()
        row = find(AmortizationSchedule, ledger, pk)
        if row.status == AmortizationSchedule.STATUS_COMPLETED:
            raise Problem("finance_schedule_already_completed", 409)
        if row.status == AmortizationSchedule.STATUS_CANCELLED:
            return serialize_schedule(row)
        row.status = AmortizationSchedule.STATUS_CANCELLED
        row.cancelled_on = timezone.localdate()
        row.cancel_reason = reason
        row.save(update_fields=["status", "cancelled_on", "cancel_reason"])
        audit(request.user, "accounting.amortization.cancel", row, reason=reason)
        return serialize_schedule(row)


@endpoint("GET", module=MODULE)
def period_amortization_preview(request, pk):
    from .amortization import preview_period_amortization

    require_finance(request.user, "view")
    allowed_sites = scopes(request.user, "accounting.view")
    site_filter = _parse_optional_id(request.GET.get("site_id"))
    with transaction.atomic():
        ledger = ledger_lock()
        period = find(Period, ledger, pk)
    return preview_period_amortization(ledger, period, allowed_sites=allowed_sites, site_filter=site_filter)


@endpoint("POST", module=MODULE)
def period_amortization_run(request, pk):
    from .amortization import run_period_amortization

    require_finance(request.user, "post")

    def run():
        with transaction.atomic():
            ledger = ledger_lock()
            period = find(Period, ledger, pk)
            return run_period_amortization(ledger, period, request.user)

    return once(request, "accounting.amortization.run", {"period": pk}, run)


@endpoint("GET", module=MODULE)
def amortization_runs(request):
    from .models import AmortizationRun

    require_finance(request.user, "view")
    with transaction.atomic():
        ledger = ledger_lock()
    qs = (
        AmortizationRun.objects.filter(ledger=ledger)
        .select_related("period", "entry")
        .prefetch_related("lines")
        .order_by("-run_date", "-id")[:50]
    )
    items = []
    for r in qs:
        items.append({
            "id": r.id,
            "period_id": r.period_id,
            "period_start": r.period.start.isoformat(),
            "period_end": r.period.end.isoformat(),
            "run_sequence": r.run_sequence,
            "run_date": r.run_date.isoformat(),
            "schedules_count": r.schedules_count,
            "prepaid_total": str(r.prepaid_total),
            "deferred_revenue_total": str(r.deferred_revenue_total),
            "total_amount": str(r.total_amount),
            "entry_id": r.entry_id,
            "entry_number": r.entry.number,
            "created_by": r.created_by,
            "lines": [
                {
                    "id": ln.id,
                    "schedule_id": ln.schedule_id,
                    "schedule_code": ln.schedule_code,
                    "schedule_name": ln.schedule_name,
                    "schedule_type": ln.schedule_type,
                    "month_number": ln.month_number,
                    "amount": str(ln.amount),
                    "amortized_after": str(ln.amortized_after),
                    "remaining_after": str(ln.remaining_after),
                }
                for ln in r.lines.all()
            ],
        })
    return {"items": items}


@endpoint("GET", module=MODULE)
def amortization_schedule_report(request):
    import csv
    import io
    from django.http import HttpResponse
    from .models import AmortizationSchedule
    from .amortization import serialize_schedule

    require_finance(request.user, "view")
    with transaction.atomic():
        ledger = ledger_lock()
    allowed_sites = scopes(request.user, "accounting.view")
    site_filter = _parse_optional_id(request.GET.get("site_id"))
    qs = (
        AmortizationSchedule.objects.filter(ledger=ledger)
        .select_related("deferral_account", "recognition_account")
        .order_by("code", "id")
    )
    if None not in allowed_sites:
        scoped = [s for s in allowed_sites if s is not None]
        qs = qs.filter(Q(site_id__in=scoped) | Q(site_id__isnull=True))
    if site_filter is not None:
        qs = qs.filter(site_id=site_filter)

    rows = [serialize_schedule(r) for r in qs]
    prepaid_rem = sum((Decimal(r["remaining_amount"]) for r in rows if r["schedule_type"] == "prepaid_expense"), Decimal("0.00"))
    deferred_rem = sum((Decimal(r["remaining_amount"]) for r in rows if r["schedule_type"] == "deferred_revenue"), Decimal("0.00"))
    payload = {
        "currency": ledger.currency,
        "summary": {
            "total_schedules": len(rows),
            "prepaid_remaining_total": str(prepaid_rem.quantize(Decimal("0.01"))),
            "deferred_revenue_remaining_total": str(deferred_rem.quantize(Decimal("0.01"))),
        },
        "items": rows,
    }
    if (request.GET.get("format") or "").strip().lower() == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Code", "Name", "Type", "Reference", "Start Date", "Total Months",
            "Months Recognized", "Total Amount", "Amortized Amount", "Remaining Amount",
            "Deferral Account", "Recognition Account", "Status",
        ])
        for r in rows:
            writer.writerow([
                r["code"], r["name"], r["schedule_type"], r["reference_number"], r["start_date"],
                r["total_months"], r["months_recognized"], r["total_amount"], r["amortized_amount"],
                r["remaining_amount"], r["deferral_account_code"], r["recognition_account_code"], r["status"],
            ])
        csv_bytes = ("﻿" + buf.getvalue()).encode("utf-8")
        resp = HttpResponse(csv_bytes, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="amortization_schedules.csv"'
        return resp
    return payload


@endpoint("GET", module=MODULE)
def comparative_statement_report(request):
    import csv
    import io
    from datetime import timedelta
    from django.http import HttpResponse
    from .comparative_statements import (
        build_comparative_balance_sheet,
        build_comparative_income_statement,
    )

    require_finance(request.user, "view")
    ledger = Ledger.objects.get(pk=1)
    allowed_sites = scopes(request.user, "accounting.view")
    site_filter = _parse_optional_id(request.GET.get("site_id"))
    if site_filter is not None and None not in allowed_sites and site_filter not in allowed_sites:
        raise Problem("forbidden", 403)
    center_filter = _parse_optional_id(request.GET.get("cost_center_id"))
    statement = (request.GET.get("statement") or "income_statement").strip().lower()
    if statement in ("profit_loss", "pnl"):
        statement = "income_statement"

    if statement == "income_statement":
        start = day_field(request.GET, "start")
        end = day_field(request.GET, "end")
        compare_mode = (request.GET.get("compare_mode") or "prior_period").strip().lower()
        compare_start = None
        compare_end = None
        if compare_mode == "prior_period":
            if request.GET.get("compare_start") and request.GET.get("compare_end"):
                compare_start = day_field(request.GET, "compare_start")
                compare_end = day_field(request.GET, "compare_end")
            else:
                span_days = (end - start).days + 1
                compare_end = start - timedelta(days=1)
                compare_start = compare_end - timedelta(days=span_days - 1)
        payload = build_comparative_income_statement(
            ledger,
            start=start,
            end=end,
            compare_mode=compare_mode,
            compare_start=compare_start,
            compare_end=compare_end,
            allowed_sites=allowed_sites,
            site_filter=site_filter,
            cost_center_id=center_filter,
        )
        if (request.GET.get("format") or "").strip().lower() == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow([
                "Section", "Account Code", "Account Name",
                f"Current ({start.isoformat()}..{end.isoformat()})",
                f"Comparative ({payload['comparative_period']['label']})",
                "Variance", "Variance %",
            ])
            for sec_key in ("revenue", "expenses"):
                for r in payload["sections"][sec_key]:
                    writer.writerow([
                        sec_key.upper(), r["code"], r["name"],
                        r["current"], r["comparative"], r["variance"], r["variance_pct"] or "",
                    ])
            tot = payload["totals"]["net_income"]
            writer.writerow([
                "NET_INCOME", "", "Net Income",
                tot["current"], tot["comparative"], tot["variance"], tot["variance_pct"] or "",
            ])
            csv_bytes = ("﻿" + buf.getvalue()).encode("utf-8")
            resp = HttpResponse(csv_bytes, content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = f'attachment; filename="comparative_income_statement_{start.isoformat()}_{end.isoformat()}.csv"'
            return resp
        return payload

    if statement == "balance_sheet":
        as_of = day_field(request.GET, "as_of") if request.GET.get("as_of") else day_field(request.GET, "end")
        if request.GET.get("compare_as_of"):
            compare_as_of = day_field(request.GET, "compare_as_of")
        elif request.GET.get("compare_end"):
            compare_as_of = day_field(request.GET, "compare_end")
        else:
            compare_as_of = as_of.replace(day=1) - timedelta(days=1)
        payload = build_comparative_balance_sheet(
            ledger,
            as_of=as_of,
            compare_as_of=compare_as_of,
            allowed_sites=allowed_sites,
            site_filter=site_filter,
            cost_center_id=center_filter,
        )
        if (request.GET.get("format") or "").strip().lower() == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow([
                "Section", "Account Code", "Account Name",
                f"As Of {as_of.isoformat()}",
                f"Comparative As Of {compare_as_of.isoformat()}",
                "Variance", "Variance %",
            ])
            for sec_key in ("assets", "liabilities", "equity"):
                for r in payload["sections"][sec_key]:
                    writer.writerow([
                        sec_key.upper(), r["code"], r["name"],
                        r["current"], r["comparative"], r["variance"], r["variance_pct"] or "",
                    ])
            csv_bytes = ("﻿" + buf.getvalue()).encode("utf-8")
            resp = HttpResponse(csv_bytes, content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = f'attachment; filename="comparative_balance_sheet_{as_of.isoformat()}.csv"'
            return resp
        return payload

    raise Problem("invalid_statement_type")


@endpoint("GET", module=MODULE)
def cash_flow_report(request):
    from accounting.cash_flow import build_cash_flow_statement
    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    allowed_sites = scopes(request.user, "accounting.view")
    site_filter = _parse_optional_id(request.GET.get("site_id"))
    if site_filter is not None and None not in allowed_sites and site_filter not in allowed_sites:
        raise Problem("forbidden", 403)
    center_filter = _parse_optional_id(request.GET.get("cost_center_id"))
    start = day_field(request.GET, "start")
    end = day_field(request.GET, "end")
    if end < start:
        raise Problem("invalid_report_range")
    compare_start = day_field(request.GET, "compare_start") if request.GET.get("compare_start") else None
    compare_end = day_field(request.GET, "compare_end") if request.GET.get("compare_end") else None
    if (compare_start and not compare_end) or (compare_end and not compare_start):
        raise Problem("invalid_report_range")
    if compare_start and compare_end and compare_end < compare_start:
        raise Problem("invalid_report_range")

    payload = build_cash_flow_statement(
        ledger,
        start=start,
        end=end,
        compare_start=compare_start,
        compare_end=compare_end,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
        cost_center_id=center_filter,
    )
    if (request.GET.get("format") or "").strip().lower() == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Section", "Code", "Line Item",
            f"Current ({payload['current']['start']}..{payload['current']['end']})",
            f"Comparative ({payload['comparative']['start']}..{payload['comparative']['end']})",
        ])
        for sec in ("operating", "investing", "financing"):
            comp_map = {x["code"]: x["amount"] for x in payload["comparative"][sec]["items"]}
            for item in payload["current"][sec]["items"]:
                writer.writerow([sec.upper(), item["code"], item["label"], item["amount"], comp_map.get(item["code"], "0.00")])
            writer.writerow([sec.upper(), f"{sec.upper()}_TOTAL", f"Net cash from {sec} activities", payload["current"][sec]["total"], payload["comparative"][sec]["total"]])
        for k in ("net_cash_change", "opening_cash", "closing_cash"):
            writer.writerow(["SUMMARY", k.upper(), k.replace("_", " ").title(), payload["current"]["summary"][k], payload["comparative"]["summary"][k]])
        csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
        resp = HttpResponse(csv_bytes, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="cash_flow_ias7_{start.isoformat()}_{end.isoformat()}.csv"'
        return resp
    return payload


@endpoint("GET", module=MODULE)
def vat_return_report(request):
    from accounting.vat_return import build_vat_return_report
    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    allowed_sites = scopes(request.user, "accounting.view")
    site_filter = _parse_optional_id(request.GET.get("site_id"))
    if site_filter is not None and None not in allowed_sites and site_filter not in allowed_sites:
        raise Problem("forbidden", 403)
    start = day_field(request.GET, "start")
    end = day_field(request.GET, "end")
    if end < start:
        raise Problem("invalid_report_range")
    payload = build_vat_return_report(
        ledger,
        start=start,
        end=end,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
    )
    if (request.GET.get("format") or "").strip().lower() == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["Box", "Description", "Base Amount", "VAT Amount"])
        for b in payload["boxes"]:
            writer.writerow([b["box"], b["label"], b["base_amount"], b["vat_amount"]])
        writer.writerow([])
        writer.writerow(["Entry Number", "Date", "Account Code", "Account Name", "Bucket", "Site", "Description", "VAT Amount"])
        for ln in payload["audit_lines"]:
            writer.writerow([
                ln["entry_number"], ln["date"], ln["account_code"], ln["account_name"],
                ln["bucket"], ln["site_name"] or "", ln["description"], ln["tax_amount"],
            ])
        csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
        resp = HttpResponse(csv_bytes, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="vat_return_{start.isoformat()}_{end.isoformat()}.csv"'
        return resp
    return payload


@endpoint("GET", "POST", module=MODULE)
def vat_filings(request):
    from accounting.models import TaxReturnFiling
    from accounting.vat_return import build_vat_return_report
    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    if request.method == "GET":
        rows = TaxReturnFiling.objects.filter(ledger=ledger).select_related("site", "period")
        return {
            "items": [
                {
                    "id": f.id,
                    "period_id": f.period_id,
                    "site_id": f.site_id,
                    "site_name": f.site.name if f.site_id else None,
                    "date_from": f.date_from.isoformat(),
                    "date_to": f.date_to.isoformat(),
                    "tax_authority": f.tax_authority,
                    "filing_reference": f.filing_reference,
                    "status": f.status,
                    "output_vat": str(f.output_vat),
                    "input_vat": str(f.input_vat),
                    "reverse_charge_vat": str(f.reverse_charge_vat),
                    "net_vat_payable": str(f.net_vat_payable),
                    "notes": f.notes,
                    "created_by": f.created_by,
                    "filed_by": f.filed_by,
                    "filed_at": f.filed_at.isoformat() if f.filed_at else None,
                }
                for f in rows[:100]
            ]
        }

    data = body(request)
    start = day_field(data, "date_from")
    end = day_field(data, "date_to")
    if end < start:
        raise Problem("invalid_report_range")
    site_id = _parse_optional_id(str(data.get("site_id")) if data.get("site_id") is not None else None)
    period_id = _parse_optional_id(str(data.get("period_id")) if data.get("period_id") is not None else None)
    tax_authority = str(data.get("tax_authority") or "FTA").strip()[:80]
    filing_reference = str(data.get("filing_reference") or "").strip()[:100]
    notes = str(data.get("notes") or "").strip()[:1000]
    mark_filed = bool(data.get("mark_filed", False))

    if mark_filed and TaxReturnFiling.objects.filter(
        ledger=ledger, date_from=start, date_to=end, site_id=site_id, status=TaxReturnFiling.STATUS_FILED
    ).exists():
        raise Problem("vat_return_already_filed", 409)

    report_data = build_vat_return_report(ledger, start=start, end=end, site_filter=site_id)
    summ = report_data["summary"]
    filing = TaxReturnFiling.objects.create(
        ledger=ledger,
        period_id=period_id,
        site_id=site_id,
        date_from=start,
        date_to=end,
        tax_authority=tax_authority,
        filing_reference=filing_reference or f"VAT-{start.strftime('%Y%m')}-{end.strftime('%Y%m')}",
        status=TaxReturnFiling.STATUS_FILED if mark_filed else TaxReturnFiling.STATUS_DRAFT,
        output_vat=Decimal(summ["output_vat"]),
        input_vat=Decimal(summ["input_vat"]),
        reverse_charge_vat=Decimal(summ["reverse_charge_vat"]),
        net_vat_payable=Decimal(summ["net_vat_payable"]),
        summary_snapshot=report_data,
        notes=notes,
        created_by=request.user.username,
        filed_by=request.user.username if mark_filed else "",
        filed_at=timezone.now() if mark_filed else None,
    )
    audit(request.user, "accounting.vat_filing.create", f"{filing.filing_reference} ({filing.status})")
    return {
        "id": filing.id,
        "filing_reference": filing.filing_reference,
        "status": filing.status,
        "net_vat_payable": str(filing.net_vat_payable),
    }, 201


@endpoint("POST", module=MODULE)
def vat_filing_submit(request, pk):
    from accounting.models import TaxReturnFiling
    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    filing = TaxReturnFiling.objects.filter(ledger=ledger, pk=pk).first()
    if not filing:
        raise Problem("not_found", 404)
    if filing.status == TaxReturnFiling.STATUS_FILED:
        raise Problem("vat_return_already_filed", 409)
    data = body(request)
    if data.get("filing_reference"):
        filing.filing_reference = str(data["filing_reference"]).strip()[:100]
    filing.status = TaxReturnFiling.STATUS_FILED
    filing.filed_by = request.user.username
    filing.filed_at = timezone.now()
    filing.save(update_fields=["filing_reference", "status", "filed_by", "filed_at"])
    audit(request.user, "accounting.vat_filing.submit", filing.filing_reference)
    return {
        "id": filing.id,
        "filing_reference": filing.filing_reference,
        "status": filing.status,
        "filed_at": filing.filed_at.isoformat(),
    }


@endpoint("GET", "POST", module=MODULE)
def intercompany_rules(request):
    from accounting.models import IntercompanyEliminationRule
    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    if request.method == "GET":
        rules = IntercompanyEliminationRule.objects.filter(ledger=ledger).select_related("source_account", "reciprocal_account")
        return {
            "items": [
                {
                    "id": r.id,
                    "code": r.code,
                    "name": r.name,
                    "elimination_kind": r.elimination_kind,
                    "source_account_id": r.source_account_id,
                    "source_account_code": r.source_account.code,
                    "source_account_name": r.source_account.name,
                    "reciprocal_account_id": r.reciprocal_account_id,
                    "reciprocal_account_code": r.reciprocal_account.code,
                    "reciprocal_account_name": r.reciprocal_account.name,
                    "active": r.active,
                    "notes": r.notes,
                }
                for r in rules
            ]
        }

    data = body(request)
    code = str(data.get("code") or "").strip().upper()[:48]
    name = str(data.get("name") or "").strip()[:160]
    if not code or not name:
        raise Problem("missing_required_fields")
    if IntercompanyEliminationRule.objects.filter(ledger=ledger, code=code).exists():
        raise Problem("duplicate_intercompany_rule_code", 409)
    elim_kind = str(data.get("elimination_kind") or "balance_sheet").strip()
    if elim_kind not in ("balance_sheet", "income_statement"):
        raise Problem("invalid_elimination_kind")
    src_id = _parse_optional_id(str(data.get("source_account_id")) if data.get("source_account_id") is not None else None)
    rec_id = _parse_optional_id(str(data.get("reciprocal_account_id")) if data.get("reciprocal_account_id") is not None else None)
    if not src_id or not rec_id or src_id == rec_id:
        raise Problem("invalid_intercompany_accounts")
    src_acc = Account.objects.filter(ledger=ledger, pk=src_id, detail=True).first()
    rec_acc = Account.objects.filter(ledger=ledger, pk=rec_id, detail=True).first()
    if not src_acc or not rec_acc:
        raise Problem("invalid_account")

    rule = IntercompanyEliminationRule.objects.create(
        ledger=ledger,
        code=code,
        name=name,
        elimination_kind=elim_kind,
        source_account=src_acc,
        reciprocal_account=rec_acc,
        active=bool(data.get("active", True)),
        notes=str(data.get("notes") or "").strip()[:300],
        created_by=request.user.username,
    )
    audit(request.user, "accounting.intercompany_rule.create", f"{rule.code} / {rule.name}")
    return {"id": rule.id, "code": rule.code, "name": rule.name}, 201


@endpoint("DELETE", module=MODULE)
def intercompany_rule_detail(request, pk):
    from accounting.models import IntercompanyEliminationRule
    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    rule = IntercompanyEliminationRule.objects.filter(ledger=ledger, pk=pk).first()
    if not rule:
        raise Problem("not_found", 404)
    code = rule.code
    rule.delete()
    audit(request.user, "accounting.intercompany_rule.delete", code)
    return {"deleted": True}


@endpoint("GET", module=MODULE)
def consolidated_statements_report(request):
    from accounting.consolidation import build_consolidated_statements
    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    allowed_sites = scopes(request.user, "accounting.view")
    statement = (request.GET.get("statement") or "income_statement").strip().lower()
    if statement not in ("income_statement", "balance_sheet"):
        raise Problem("invalid_statement_type")
    end = day_field(request.GET, "end") if request.GET.get("end") else day_field(request.GET, "as_of")
    start = day_field(request.GET, "start") if request.GET.get("start") else None
    if start and end < start:
        raise Problem("invalid_report_range")

    raw_sites = (request.GET.get("site_ids") or "").strip()
    site_ids = [int(x) for x in raw_sites.split(",") if x.strip().isdigit()] if raw_sites else None

    payload = build_consolidated_statements(
        ledger,
        statement=statement,
        start=start,
        end=end,
        site_ids=site_ids,
        allowed_sites=allowed_sites,
    )
    if (request.GET.get("format") or "").strip().lower() == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        entity_headers = [e["name"] for e in payload["entities"]]
        writer.writerow(["Section", "Account Code", "Account Name", *entity_headers, "Combined", "Eliminations", "Consolidated"])
        for sec_key, rows in payload["sections"].items():
            for r in rows:
                writer.writerow([
                    sec_key.upper(), r["code"], r["name"],
                    *[r["by_site"].get(str(e["id"]), "0.00") for e in payload["entities"]],
                    r["combined"], r["eliminations"], r["consolidated"],
                ])
        csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
        resp = HttpResponse(csv_bytes, content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="consolidated_{statement}_{end.isoformat()}.csv"'
        return resp
    return payload


def _ecl_run_data(run):
    return {
        "id": run.id,
        "ledger_id": run.ledger_id,
        "period_id": run.period_id,
        "as_of_date": run.as_of_date.isoformat(),
        "status": run.status,
        "gross_receivables_base": str(run.gross_receivables_base),
        "required_allowance_base": str(run.required_allowance_base),
        "existing_allowance_base": str(run.existing_allowance_base),
        "net_adjustment_base": str(run.net_adjustment_base),
        "bucket_breakdown": run.bucket_breakdown or {},
        "entry_id": run.entry_id,
        "posted_by": run.posted_by,
        "posted_at": run.posted_at.isoformat() if run.posted_at else None,
    }


@endpoint("GET", "POST", module="accounting")
def ecl_rule(request):
    from accounting.ecl import get_or_create_ecl_rule

    ledger = Ledger.objects.filter(pk=1).first()
    if ledger is None:
        raise Problem("finance_ledger_unavailable", 409)

    if request.method == "GET":
        require(request.user, "accounting.view")
        rule = get_or_create_ecl_rule(ledger)
        return {
            "id": rule.id,
            "ledger_id": rule.ledger_id,
            "rate_current": str(rule.rate_current),
            "rate_1_30": str(rule.rate_1_30),
            "rate_31_60": str(rule.rate_31_60),
            "rate_61_90": str(rule.rate_61_90),
            "rate_90_plus": str(rule.rate_90_plus),
            "active": rule.active,
        }

    require(request.user, "accounting.setup")
    data = body(request)
    rule = get_or_create_ecl_rule(ledger)
    for fld in ("rate_current", "rate_1_30", "rate_31_60", "rate_61_90", "rate_90_plus"):
        if fld in data and data[fld] is not None:
            setattr(rule, fld, Decimal(str(data[fld])))
    if "active" in data:
        rule.active = bool(data["active"])
    rule.updated_by = request.user.get_username()
    rule.save()
    audit(request.user, "accounting.ecl.rule", f"ECLProvisionRule:{rule.id}")
    return {
        "id": rule.id,
        "ledger_id": rule.ledger_id,
        "rate_current": str(rule.rate_current),
        "rate_1_30": str(rule.rate_1_30),
        "rate_31_60": str(rule.rate_31_60),
        "rate_61_90": str(rule.rate_61_90),
        "rate_90_plus": str(rule.rate_90_plus),
        "active": rule.active,
    }


@endpoint("GET", module="accounting")
def period_ecl_preview(request, pk):
    from accounting.ecl import preview_period_ecl

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_ecl(period.ledger, period)


@endpoint("POST", module="accounting")
def period_ecl_run(request, pk):
    from accounting.ecl import execute_period_ecl_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        run = execute_period_ecl_run(period.ledger_id, period, request.user)
        return _ecl_run_data(run)

    return once(request, "accounting.ecl.run", {"period_id": period.id}, _exec)


@endpoint("GET", module="accounting")
def ecl_runs(request):
    from accounting.models import ECLRun

    require(request.user, "accounting.view")
    qs = ECLRun.objects.filter(ledger_id=1).order_by("-as_of_date", "-id")
    return {"items": [_ecl_run_data(r) for r in qs[:100]]}


def _lease_contract_data(c):
    return {
        "id": c.id,
        "ledger_id": c.ledger_id,
        "site_id": c.site_id,
        "code": c.code,
        "lessor_name": c.lessor_name,
        "asset_description": c.asset_description,
        "commencement_date": c.commencement_date.isoformat(),
        "term_months": c.term_months,
        "monthly_payment": f"{c.monthly_payment:.2f}",
        "annual_discount_rate": f"{c.annual_discount_rate:.4f}",
        "initial_direct_costs": f"{c.initial_direct_costs:.2f}",
        "prepaid_lease_payment": f"{c.prepaid_lease_payment:.2f}",
        "initial_lease_liability": f"{c.initial_lease_liability:.2f}",
        "initial_rou_asset": f"{c.initial_rou_asset:.2f}",
        "status": c.status,
        "recognition_entry_id": c.recognition_entry_id,
    }


@endpoint("GET", "POST", module="accounting")
def lease_contracts(request):
    from accounting.leases import create_and_activate_lease
    from accounting.models import LeaseContract

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = LeaseContract.objects.filter(ledger_id=1).order_by("-commencement_date", "-id")
        return {"items": [_lease_contract_data(c) for c in qs[:200]]}

    require(request.user, "accounting.post")
    payload = body(request)

    def _exec():
        contract = create_and_activate_lease(
            ledger_id=1,
            payload=payload,
            user=request.user,
            activate=bool(payload.get("activate", True)),
        )
        return _lease_contract_data(contract)

    return once(request, "accounting.lease.create", {"code": payload.get("code", "")}, _exec)


@endpoint("GET", module="accounting")
def lease_contract_schedule(request, pk):
    from accounting.models import LeaseContract

    require(request.user, "accounting.view")
    c = LeaseContract.objects.filter(pk=pk).first()
    if c is None:
        raise Problem("not_found", 404)
    return {
        "contract": _lease_contract_data(c),
        "schedule": [
            {
                "installment_no": ln.installment_no,
                "period_month": ln.period_month.isoformat(),
                "due_date": ln.due_date.isoformat(),
                "opening_liability": f"{ln.opening_liability:.2f}",
                "lease_payment": f"{ln.lease_payment:.2f}",
                "interest_expense": f"{ln.interest_expense:.2f}",
                "principal_reduction": f"{ln.principal_reduction:.2f}",
                "closing_liability": f"{ln.closing_liability:.2f}",
                "rou_amortization": f"{ln.rou_amortization:.2f}",
                "closing_rou_carrying": f"{ln.closing_rou_carrying:.2f}",
                "posted_entry_id": ln.posted_entry_id,
            }
            for ln in c.schedule_lines.all()
        ],
    }


@endpoint("GET", module="accounting")
def period_leases_preview(request, pk):
    from accounting.leases import preview_period_leases

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_leases(period.ledger, period)


@endpoint("POST", module="accounting")
def period_leases_run(request, pk):
    from accounting.leases import execute_period_lease_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        return execute_period_lease_run(period.ledger_id, period, request.user)

    return once(request, "accounting.leases.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def deferred_tax_config(request):
    from accounting.deferred_tax import get_or_create_dt_config

    ledger = Ledger.objects.get(pk=1)
    if request.method == "GET":
        require(request.user, "accounting.view")
        cfg = get_or_create_dt_config(ledger)
        return {
            "id": cfg.id,
            "ledger_id": cfg.ledger_id,
            "corporate_tax_rate": f"{cfg.corporate_tax_rate:.4f}",
            "jurisdiction": cfg.jurisdiction,
            "active": cfg.active,
        }

    require(request.user, "accounting.post")
    payload = body(request)
    cfg = get_or_create_dt_config(ledger)
    if "corporate_tax_rate" in payload:
        cfg.corporate_tax_rate = Decimal(str(payload["corporate_tax_rate"]))
    if "jurisdiction" in payload:
        cfg.jurisdiction = str(payload["jurisdiction"])
    if "active" in payload:
        cfg.active = bool(payload["active"])
    cfg.updated_by = getattr(request.user, "username", "") or "system"
    cfg.save()
    return {
        "id": cfg.id,
        "ledger_id": cfg.ledger_id,
        "corporate_tax_rate": f"{cfg.corporate_tax_rate:.4f}",
        "jurisdiction": cfg.jurisdiction,
        "active": cfg.active,
    }


@endpoint("GET", "POST", module="accounting")
def deferred_tax_items(request):
    from accounting.models import DeferredTaxItem

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = DeferredTaxItem.objects.filter(ledger_id=1).order_by("code")
        return {
            "items": [
                {
                    "id": i.id,
                    "code": i.code,
                    "name": i.name,
                    "category": i.category,
                    "carrying_amount": f"{i.carrying_amount:.2f}",
                    "tax_base": f"{i.tax_base:.2f}",
                    "is_liability_item": i.is_liability_item,
                    "active": i.active,
                }
                for i in qs
            ]
        }

    require(request.user, "accounting.post")
    payload = body(request)
    code = (payload.get("code") or "").strip()
    if not code:
        raise Problem("missing_code", 400)
    item, _ = DeferredTaxItem.objects.update_or_create(
        ledger_id=1,
        code=code,
        defaults={
            "name": (payload.get("name") or code).strip(),
            "category": payload.get("category") or "other_temp_diff",
            "carrying_amount": Decimal(str(payload.get("carrying_amount") or "0.00")),
            "tax_base": Decimal(str(payload.get("tax_base") or "0.00")),
            "is_liability_item": bool(payload.get("is_liability_item", False)),
            "active": bool(payload.get("active", True)),
            "updated_by": getattr(request.user, "username", "") or "system",
        },
    )
    return {
        "id": item.id,
        "code": item.code,
        "name": item.name,
        "category": item.category,
        "carrying_amount": f"{item.carrying_amount:.2f}",
        "tax_base": f"{item.tax_base:.2f}",
        "is_liability_item": item.is_liability_item,
        "active": item.active,
    }


def _dt_run_data(run):
    return {
        "id": run.id,
        "ledger_id": run.ledger_id,
        "period_id": run.period_id,
        "as_of_date": run.as_of_date.isoformat(),
        "status": run.status,
        "tax_rate": f"{run.tax_rate:.4f}",
        "deductible_temp_diff": f"{run.deductible_temp_diff:.2f}",
        "taxable_temp_diff": f"{run.taxable_temp_diff:.2f}",
        "required_dta_base": f"{run.required_dta_base:.2f}",
        "required_dtl_base": f"{run.required_dtl_base:.2f}",
        "prior_net_dta_base": f"{run.prior_net_dta_base:.2f}",
        "net_dta_movement_base": f"{run.net_dta_movement_base:.2f}",
        "entry_id": run.entry_id,
        "posted_by": run.posted_by,
        "posted_at": run.posted_at.isoformat() if run.posted_at else None,
    }


@endpoint("GET", module="accounting")
def period_deferred_tax_preview(request, pk):
    from accounting.deferred_tax import preview_period_deferred_tax

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_deferred_tax(period.ledger, period)


@endpoint("POST", module="accounting")
def period_deferred_tax_run(request, pk):
    from accounting.deferred_tax import execute_period_deferred_tax_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        run = execute_period_deferred_tax_run(period.ledger_id, period, request.user)
        return _dt_run_data(run)

    return once(request, "accounting.deferred_tax.run", {"period_id": period.id}, _exec)


def _provision_case_data(case):
    return {
        "id": case.id,
        "ledger_id": case.ledger_id,
        "site_id": case.site_id,
        "code": case.code,
        "title": case.title,
        "category": case.category,
        "probability": case.probability,
        "recognized_date": case.recognized_date.isoformat(),
        "estimated_amount_base": f"{case.estimated_amount_base:.2f}",
        "utilized_amount_base": f"{case.utilized_amount_base:.2f}",
        "released_amount_base": f"{case.released_amount_base:.2f}",
        "remaining_balance_base": f"{case.remaining_balance_base:.2f}",
        "status": case.status,
        "initial_entry_id": case.initial_entry_id,
    }


@endpoint("GET", "POST", module="accounting")
def provision_cases(request):
    from datetime import date
    from accounting.models import ProvisionCase
    from accounting.provisions import create_provision_case

    if request.method == "GET":
        require(request.user, "accounting.view")
        ledger_id = request.GET.get("ledger_id")
        qs = ProvisionCase.objects.all()
        if ledger_id:
            qs = qs.filter(ledger_id=int(ledger_id))
        return {"items": [_provision_case_data(c) for c in qs[:200]]}

    require(request.user, "accounting.post")
    data = body(request)
    rec_date = date.fromisoformat(str(data["recognized_date"]))

    def _exec():
        case = create_provision_case(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            title=str(data["title"]),
            category=str(data.get("category", "legal")),
            probability=str(data.get("probability", "probable")),
            recognized_date=rec_date,
            estimated_amount_base=data["estimated_amount_base"],
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            notes=str(data.get("notes", "")),
        )
        return _provision_case_data(case)

    return once(request, "accounting.provision.create", data, _exec)


@endpoint("POST", module="accounting")
def provision_case_movement(request, pk):
    from datetime import date
    from accounting.provisions import record_provision_movement

    require(request.user, "accounting.post")
    data = body(request)
    mov_date = date.fromisoformat(str(data["movement_date"]))

    def _exec():
        mov = record_provision_movement(
            provision_id=int(pk),
            movement_date=mov_date,
            movement_type=str(data["movement_type"]),
            amount_base=data["amount_base"],
            user=request.user,
            notes=str(data.get("notes", "")),
        )
        return {
            "id": mov.id,
            "provision_id": mov.provision_id,
            "movement_type": mov.movement_type,
            "amount_base": f"{mov.amount_base:.2f}",
            "entry_id": mov.entry_id,
            "remaining_balance_base": f"{mov.provision.remaining_balance_base:.2f}",
            "status": mov.provision.status,
        }

    return once(request, "accounting.provision.move", {"pk": pk, **data}, _exec)


@endpoint("GET", "POST", module="accounting")
def warranty_policies(request):
    from accounting.models import WarrantyProvisionPolicy
    from accounting.provisions import configure_warranty_policy

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = WarrantyProvisionPolicy.objects.select_related("provision_case").all()
        return {
            "items": [
                {
                    "id": p.id,
                    "ledger_id": p.ledger_id,
                    "site_id": p.site_id,
                    "name": p.name,
                    "warranty_months": p.warranty_months,
                    "provision_rate_pct": f"{p.provision_rate_pct:.4f}",
                    "provision_case_id": p.provision_case_id,
                    "active": p.active,
                }
                for p in qs[:100]
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        p = configure_warranty_policy(
            ledger_id=int(data["ledger_id"]),
            name=str(data["name"]),
            warranty_months=int(data.get("warranty_months", 12)),
            provision_rate_pct=data["provision_rate_pct"],
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            active=bool(data.get("active", True)),
        )
        return {
            "id": p.id,
            "ledger_id": p.ledger_id,
            "site_id": p.site_id,
            "name": p.name,
            "warranty_months": p.warranty_months,
            "provision_rate_pct": f"{p.provision_rate_pct:.4f}",
            "provision_case_id": p.provision_case_id,
            "active": p.active,
        }

    return once(request, "accounting.warranty.policy", data, _exec)


@endpoint("POST", module="accounting")
def period_warranty_release(request, pk):
    from accounting.provisions import release_expired_warranties

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        return release_expired_warranties(period.ledger_id, period.id, request.user)

    return once(request, "accounting.warranty.release", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def corporate_tax_adjustments(request):
    from accounting.corporate_tax import add_corporate_tax_adjustment
    from accounting.models import CorporateTaxAdjustment

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = CorporateTaxAdjustment.objects.all()
        if request.GET.get("period_id"):
            qs = qs.filter(period_id=int(request.GET["period_id"]))
        return {
            "items": [
                {
                    "id": a.id,
                    "ledger_id": a.ledger_id,
                    "period_id": a.period_id,
                    "code": a.code,
                    "description": a.description,
                    "adjustment_type": a.adjustment_type,
                    "amount_base": f"{a.amount_base:.2f}",
                    "notes": a.notes,
                }
                for a in qs[:200]
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        a = add_corporate_tax_adjustment(
            ledger_id=int(data["ledger_id"]),
            period_id=int(data["period_id"]),
            code=str(data["code"]),
            description=str(data["description"]),
            adjustment_type=str(data.get("adjustment_type", "non_deductible_addback")),
            amount_base=data["amount_base"],
            user=request.user,
            notes=str(data.get("notes", "")),
        )
        return {
            "id": a.id,
            "ledger_id": a.ledger_id,
            "period_id": a.period_id,
            "code": a.code,
            "description": a.description,
            "adjustment_type": a.adjustment_type,
            "amount_base": f"{a.amount_base:.2f}",
        }

    return once(request, "accounting.corporate_tax.adj", data, _exec)


@endpoint("GET", module="accounting")
def period_corporate_tax_preview(request, pk):
    from accounting.corporate_tax import preview_period_corporate_tax

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_corporate_tax(period.ledger, period)


@endpoint("POST", module="accounting")
def period_corporate_tax_run(request, pk):
    from accounting.corporate_tax import execute_period_corporate_tax_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        r = execute_period_corporate_tax_run(period.ledger_id, period, request.user)
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "accounting_profit_base": f"{r.accounting_profit_base:.2f}",
            "taxable_income_base": f"{r.taxable_income_base:.2f}",
            "exempt_threshold_base": f"{r.exempt_threshold_base:.2f}",
            "taxable_above_threshold_base": f"{r.taxable_above_threshold_base:.2f}",
            "current_tax_expense_base": f"{r.current_tax_expense_base:.2f}",
            "deferred_tax_movement_base": f"{r.deferred_tax_movement_base:.2f}",
            "total_tax_expense_base": f"{r.total_tax_expense_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.corporate_tax.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def revenue_contracts(request):
    from datetime import date
    from accounting.ifrs15_contracts import create_revenue_contract
    from accounting.models import RevenueContract

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = RevenueContract.objects.prefetch_related("obligations").all()
        return {
            "items": [
                {
                    "id": c.id,
                    "ledger_id": c.ledger_id,
                    "contract_number": c.contract_number,
                    "customer_name": c.customer_name,
                    "contract_date": c.contract_date.isoformat(),
                    "total_transaction_price_base": f"{c.total_transaction_price_base:.2f}",
                    "billed_to_date_base": f"{c.billed_to_date_base:.2f}",
                    "recognized_to_date_base": f"{c.recognized_to_date_base:.2f}",
                    "contract_asset_balance_base": f"{c.contract_asset_balance_base:.2f}",
                    "contract_liability_balance_base": f"{c.contract_liability_balance_base:.2f}",
                    "status": c.status,
                }
                for c in qs[:200]
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        c = create_revenue_contract(
            ledger_id=int(data["ledger_id"]),
            contract_number=str(data["contract_number"]),
            customer_name=str(data["customer_name"]),
            contract_date=date.fromisoformat(str(data["contract_date"])),
            total_transaction_price_base=data["total_transaction_price_base"],
            obligations=list(data.get("obligations", [])),
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            project_id=int(data["project_id"]) if data.get("project_id") else None,
            billed_to_date_base=data.get("billed_to_date_base", "0.00"),
            notes=str(data.get("notes", "")),
        )
        return {
            "id": c.id,
            "contract_number": c.contract_number,
            "total_transaction_price_base": f"{c.total_transaction_price_base:.2f}",
            "obligations_count": c.obligations.count(),
            "status": c.status,
        }

    return once(request, "accounting.ifrs15.contract", data, _exec)


@endpoint("POST", module="accounting")
def revenue_obligation_progress(request, pk):
    from accounting.ifrs15_contracts import update_obligation_progress

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        ob = update_obligation_progress(
            obligation_id=int(pk),
            user=request.user,
            actual_cost_to_date_base=data.get("actual_cost_to_date_base"),
            actual_hours_to_date=data.get("actual_hours_to_date"),
            manual_completion_pct=data.get("manual_completion_pct"),
            billed_to_date_base=data.get("billed_to_date_base"),
        )
        return {
            "id": ob.id,
            "code": ob.code,
            "allocated_price_base": f"{ob.allocated_price_base:.2f}",
            "actual_cost_to_date_base": f"{ob.actual_cost_to_date_base:.2f}",
            "actual_hours_to_date": f"{ob.actual_hours_to_date:.2f}",
            "manual_completion_pct": f"{ob.manual_completion_pct:.4f}",
        }

    return once(request, "accounting.ifrs15.progress", {"pk": pk, **data}, _exec)


@endpoint("GET", module="accounting")
def period_contract_revenue_preview(request, pk):
    from accounting.ifrs15_contracts import preview_period_contract_revenue

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_contract_revenue(period.ledger, period)


@endpoint("POST", module="accounting")
def period_contract_revenue_run(request, pk):
    from accounting.ifrs15_contracts import execute_period_contract_revenue_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        r = execute_period_contract_revenue_run(period.ledger_id, period, request.user)
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "recognized_delta_base": f"{r.recognized_delta_base:.2f}",
            "contract_asset_delta_base": f"{r.contract_asset_delta_base:.2f}",
            "contract_liability_delta_base": f"{r.contract_liability_delta_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ifrs15.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def cash_generating_units(request):
    from accounting.impairment import upsert_cgu
    from accounting.models import CashGeneratingUnit

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = CashGeneratingUnit.objects.all()
        return {
            "items": [
                {
                    "id": c.id,
                    "ledger_id": c.ledger_id,
                    "code": c.code,
                    "name": c.name,
                    "discount_rate": f"{c.discount_rate:.4f}",
                    "has_impairment_indicator": c.has_impairment_indicator,
                    "active": c.active,
                }
                for c in qs[:200]
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        c = upsert_cgu(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            discount_rate=data.get("discount_rate", "0.1000"),
            has_impairment_indicator=bool(data.get("has_impairment_indicator", True)),
            active=bool(data.get("active", True)),
            notes=str(data.get("notes", "")),
        )
        return {
            "id": c.id,
            "code": c.code,
            "name": c.name,
            "has_impairment_indicator": c.has_impairment_indicator,
        }

    return once(request, "accounting.ias36.cgu", data, _exec)


@endpoint("POST", module="accounting")
def period_impairment_run(request, pk):
    from accounting.impairment import execute_period_impairment_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    data = body(request)

    def _exec():
        r = execute_period_impairment_run(
            period.ledger_id,
            period,
            list(data.get("assessments", [])),
            request.user,
        )
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_impairment_loss_base": f"{r.total_impairment_loss_base:.2f}",
            "total_impairment_reversal_base": f"{r.total_impairment_reversal_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ias36.run", {"period_id": period.id, **data}, _exec)


@endpoint("GET", "POST", module="accounting")
def qualifying_assets(request):
    from datetime import date
    from accounting.borrowing_costs import create_qualifying_asset_project
    from accounting.models import QualifyingAssetProject

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = QualifyingAssetProject.objects.all()
        return {
            "items": [
                {
                    "id": q.id,
                    "ledger_id": q.ledger_id,
                    "code": q.code,
                    "name": q.name,
                    "borrowing_type": q.borrowing_type,
                    "annual_interest_rate": f"{q.annual_interest_rate:.4f}",
                    "accumulated_expenditure_base": f"{q.accumulated_expenditure_base:.2f}",
                    "capitalized_to_date_base": f"{q.capitalized_to_date_base:.2f}",
                    "status": q.status,
                }
                for q in qs[:200]
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        q = create_qualifying_asset_project(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            commencement_date=date.fromisoformat(str(data["commencement_date"])),
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            project_id=int(data["project_id"]) if data.get("project_id") else None,
            asset_id=int(data["asset_id"]) if data.get("asset_id") else None,
            borrowing_type=str(data.get("borrowing_type", QualifyingAssetProject.BORROWING_SPECIFIC)),
            annual_interest_rate=data.get("annual_interest_rate", "0.0600"),
            accumulated_expenditure_base=data.get("accumulated_expenditure_base", "0.00"),
            specific_borrowing_principal_base=data.get("specific_borrowing_principal_base", "0.00"),
            temporary_investment_income_base=data.get("temporary_investment_income_base", "0.00"),
            cessation_date=date.fromisoformat(str(data["cessation_date"])) if data.get("cessation_date") else None,
            status=str(data.get("status", QualifyingAssetProject.STATUS_ACTIVE)),
            notes=str(data.get("notes", "")),
        )
        return {
            "id": q.id,
            "code": q.code,
            "name": q.name,
            "status": q.status,
        }

    return once(request, "accounting.ias23.qualifying_asset", data, _exec)


@endpoint("GET", module="accounting")
def period_borrowing_costs_preview(request, pk):
    from accounting.borrowing_costs import preview_period_borrowing_costs

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_borrowing_costs(period.ledger, period)


@endpoint("POST", module="accounting")
def period_borrowing_costs_run(request, pk):
    from accounting.borrowing_costs import execute_period_borrowing_costs_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        r = execute_period_borrowing_costs_run(period.ledger_id, period, request.user)
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_capitalized_base": f"{r.total_capitalized_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ias23.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def government_grants(request):
    from accounting.grants import create_government_grant
    from accounting.models import GovernmentGrant

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = GovernmentGrant.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": g.id,
                    "ledger_id": g.ledger_id,
                    "code": g.code,
                    "title": g.title,
                    "grant_type": g.grant_type,
                    "grant_amount_base": f"{g.grant_amount_base:.2f}",
                    "recognized_to_date_base": f"{g.recognized_to_date_base:.2f}",
                    "useful_life_months": g.useful_life_months,
                    "grant_date": g.grant_date.isoformat(),
                    "conditions_met": g.conditions_met,
                    "status": g.status,
                }
                for g in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        g = create_government_grant(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            title=str(data["title"]),
            grant_amount_base=data["grant_amount_base"],
            grant_date=date.fromisoformat(str(data["grant_date"])),
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            asset_id=int(data["asset_id"]) if data.get("asset_id") else None,
            grant_type=str(data.get("grant_type", GovernmentGrant.TYPE_ASSET)),
            useful_life_months=int(data.get("useful_life_months", 60)),
            conditions_met=bool(data.get("conditions_met", True)),
            notes=str(data.get("notes", "")),
        )
        return {"id": g.id, "code": g.code, "title": g.title, "status": g.status}

    return once(request, "accounting.ias20.grant", data, _exec)


@endpoint("GET", module="accounting")
def period_government_grants_preview(request, pk):
    from accounting.grants import preview_period_government_grants

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_government_grants(period.ledger, period)


@endpoint("POST", module="accounting")
def period_government_grants_run(request, pk):
    from accounting.grants import execute_period_government_grants_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        r = execute_period_government_grants_run(period.ledger_id, period, request.user)
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_recognized_base": f"{r.total_recognized_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ias20.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def investment_properties(request):
    from accounting.investment_property import upsert_investment_property
    from accounting.models import InvestmentProperty

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = InvestmentProperty.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": p.id,
                    "ledger_id": p.ledger_id,
                    "code": p.code,
                    "name": p.name,
                    "measurement_model": p.measurement_model,
                    "acquisition_date": p.acquisition_date.isoformat(),
                    "initial_cost_base": f"{p.initial_cost_base:.2f}",
                    "carrying_amount_base": f"{p.carrying_amount_base:.2f}",
                    "latest_fair_value_base": f"{p.latest_fair_value_base:.2f}",
                    "useful_life_months": p.useful_life_months,
                    "status": p.status,
                }
                for p in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        p = upsert_investment_property(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            acquisition_date=date.fromisoformat(str(data["acquisition_date"])),
            initial_cost_base=data["initial_cost_base"],
            latest_fair_value_base=data.get("latest_fair_value_base", data["initial_cost_base"]),
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            measurement_model=str(data.get("measurement_model", InvestmentProperty.MODEL_FAIR_VALUE)),
            carrying_amount_base=data.get("carrying_amount_base"),
            useful_life_months=int(data.get("useful_life_months", 240)),
            notes=str(data.get("notes", "")),
        )
        return {
            "id": p.id,
            "code": p.code,
            "name": p.name,
            "carrying_amount_base": f"{p.carrying_amount_base:.2f}",
            "latest_fair_value_base": f"{p.latest_fair_value_base:.2f}",
        }

    return once(request, "accounting.ias40.property", data, _exec)


@endpoint("GET", module="accounting")
def period_investment_properties_preview(request, pk):
    from accounting.investment_property import preview_period_investment_properties

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_investment_properties(period.ledger, period)


@endpoint("POST", module="accounting")
def period_investment_properties_run(request, pk):
    from accounting.investment_property import execute_period_investment_properties_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        r = execute_period_investment_properties_run(period.ledger_id, period, request.user)
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_fv_gain_base": f"{r.total_fv_gain_base:.2f}",
            "total_fv_loss_base": f"{r.total_fv_loss_base:.2f}",
            "total_cost_depreciation_base": f"{r.total_cost_depreciation_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ias40.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def held_for_sale_assets(request):
    from accounting.held_for_sale import classify_held_for_sale_asset
    from accounting.models import HeldForSaleAsset

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = HeldForSaleAsset.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": a.id,
                    "ledger_id": a.ledger_id,
                    "code": a.code,
                    "name": a.name,
                    "classification_date": a.classification_date.isoformat(),
                    "initial_carrying_amount_base": f"{a.initial_carrying_amount_base:.2f}",
                    "current_carrying_amount_base": f"{a.current_carrying_amount_base:.2f}",
                    "fair_value_less_costs_to_sell_base": f"{a.fair_value_less_costs_to_sell_base:.2f}",
                    "is_discontinued_operation": a.is_discontinued_operation,
                    "status": a.status,
                }
                for a in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        a = classify_held_for_sale_asset(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            classification_date=date.fromisoformat(str(data["classification_date"])),
            initial_carrying_amount_base=data["initial_carrying_amount_base"],
            fair_value_less_costs_to_sell_base=data["fair_value_less_costs_to_sell_base"],
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            asset_id=int(data["asset_id"]) if data.get("asset_id") else None,
            is_discontinued_operation=bool(data.get("is_discontinued_operation", False)),
            notes=str(data.get("notes", "")),
        )
        return {"id": a.id, "code": a.code, "name": a.name, "status": a.status}

    return once(request, "accounting.ifrs5.asset", data, _exec)


@endpoint("GET", module="accounting")
def period_held_for_sale_preview(request, pk):
    from accounting.held_for_sale import preview_period_held_for_sale

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_held_for_sale(period.ledger, period)


@endpoint("POST", module="accounting")
def period_held_for_sale_run(request, pk):
    from accounting.held_for_sale import execute_period_held_for_sale_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        r = execute_period_held_for_sale_run(period.ledger_id, period, request.user)
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_writedown_loss_base": f"{r.total_writedown_loss_base:.2f}",
            "total_reversal_gain_base": f"{r.total_reversal_gain_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ifrs5.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def hedging_instruments(request):
    from accounting.hedge_accounting import upsert_hedging_instrument
    from accounting.models import HedgingInstrument

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = HedgingInstrument.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": h.id,
                    "ledger_id": h.ledger_id,
                    "code": h.code,
                    "name": h.name,
                    "hedge_type": h.hedge_type,
                    "hedged_item_description": h.hedged_item_description,
                    "notional_amount_base": f"{h.notional_amount_base:.2f}",
                    "designation_date": h.designation_date.isoformat(),
                    "maturity_date": h.maturity_date.isoformat(),
                    "instrument_fv_change_base": f"{h.instrument_fv_change_base:.2f}",
                    "hedged_item_fv_change_base": f"{h.hedged_item_fv_change_base:.2f}",
                    "status": h.status,
                }
                for h in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        h = upsert_hedging_instrument(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            hedged_item_description=str(data["hedged_item_description"]),
            notional_amount_base=data["notional_amount_base"],
            designation_date=date.fromisoformat(str(data["designation_date"])),
            maturity_date=date.fromisoformat(str(data["maturity_date"])),
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            hedge_type=str(data.get("hedge_type", HedgingInstrument.TYPE_CASH_FLOW)),
            instrument_fv_change_base=data.get("instrument_fv_change_base", "0.00"),
            hedged_item_fv_change_base=data.get("hedged_item_fv_change_base", "0.00"),
            notes=str(data.get("notes", "")),
        )
        return {"id": h.id, "code": h.code, "name": h.name, "status": h.status}

    return once(request, "accounting.ifrs9.hedge", data, _exec)


@endpoint("GET", module="accounting")
def period_hedges_preview(request, pk):
    from accounting.hedge_accounting import preview_period_hedges

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_hedges(period.ledger, period)


@endpoint("POST", module="accounting")
def period_hedges_run(request, pk):
    from accounting.hedge_accounting import execute_period_hedges_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        r = execute_period_hedges_run(period.ledger_id, period, request.user)
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_oci_effective_base": f"{r.total_oci_effective_base:.2f}",
            "total_pnl_gain_loss_base": f"{r.total_pnl_gain_loss_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ifrs9.hedge.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def share_based_payment_plans(request):
    from accounting.models import ShareBasedPaymentPlan
    from accounting.share_based_payment import upsert_sbp_plan

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = ShareBasedPaymentPlan.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": p.id,
                    "ledger_id": p.ledger_id,
                    "code": p.code,
                    "name": p.name,
                    "settlement_type": p.settlement_type,
                    "grant_date": p.grant_date.isoformat(),
                    "vesting_months": p.vesting_months,
                    "elapsed_months": p.elapsed_months,
                    "granted_units": f"{p.granted_units:.2f}",
                    "cumulative_recognized_base": f"{p.cumulative_recognized_base:.2f}",
                    "status": p.status,
                }
                for p in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        p = upsert_sbp_plan(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            grant_date=date.fromisoformat(str(data["grant_date"])),
            granted_units=data["granted_units"],
            grant_date_fair_value_base=data["grant_date_fair_value_base"],
            user=request.user,
            site_id=int(data["site_id"]) if data.get("site_id") else None,
            settlement_type=str(data.get("settlement_type", ShareBasedPaymentPlan.SETTLEMENT_EQUITY)),
            vesting_months=int(data.get("vesting_months", 36)),
            elapsed_months=int(data.get("elapsed_months", 0)),
            expected_forfeiture_rate_pct=data.get("expected_forfeiture_rate_pct", "0.0000"),
            current_fair_value_base=data.get("current_fair_value_base"),
            notes=str(data.get("notes", "")),
        )
        return {"id": p.id, "code": p.code, "name": p.name, "status": p.status}

    return once(request, "accounting.ifrs2.plan", data, _exec)


@endpoint("GET", module="accounting")
def period_sbp_preview(request, pk):
    from accounting.share_based_payment import preview_period_sbp

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_sbp(period.ledger, period)


@endpoint("POST", module="accounting")
def period_sbp_run(request, pk):
    from accounting.share_based_payment import execute_period_sbp_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        r = execute_period_sbp_run(period.ledger_id, period, request.user)
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_equity_settled_expense_base": f"{r.total_equity_settled_expense_base:.2f}",
            "total_cash_settled_expense_base": f"{r.total_cash_settled_expense_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ifrs2.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def equity_share_capital(request):
    from accounting.earnings_per_share import upsert_share_capital_class
    from accounting.models import EquityShareCapital

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = EquityShareCapital.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": c.id,
                    "ledger_id": c.ledger_id,
                    "code": c.code,
                    "name": c.name,
                    "share_class": c.share_class,
                    "shares_count": f"{c.shares_count:.2f}",
                    "weighting_factor": f"{c.weighting_factor:.4f}",
                    "preference_dividend_base": f"{c.preference_dividend_base:.2f}",
                    "active": c.active,
                    "effective_date": c.effective_date.isoformat(),
                }
                for c in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        c = upsert_share_capital_class(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            shares_count=data["shares_count"],
            effective_date=date.fromisoformat(str(data["effective_date"])),
            user=request.user,
            share_class=str(data.get("share_class", EquityShareCapital.CLASS_ORDINARY)),
            weighting_factor=data.get("weighting_factor", "1.0000"),
            preference_dividend_base=data.get("preference_dividend_base", "0.00"),
            incremental_earnings_effect_base=data.get("incremental_earnings_effect_base", "0.00"),
            active=bool(data.get("active", True)),
        )
        return {"id": c.id, "code": c.code, "name": c.name, "share_class": c.share_class}

    return once(request, "accounting.ias33.shares", data, _exec)


@endpoint("GET", module="accounting")
def period_eps_preview(request, pk):
    from accounting.earnings_per_share import preview_period_eps

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    override = request.GET.get("net_profit_override")
    return preview_period_eps(period.ledger, period, net_profit_override=override)


@endpoint("POST", module="accounting")
def period_eps_run(request, pk):
    from accounting.earnings_per_share import execute_period_eps_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    data = body(request) if request.body else {}

    def _exec():
        r = execute_period_eps_run(
            period.ledger_id,
            period,
            request.user,
            net_profit_override=data.get("net_profit_override"),
        )
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "basic_eps": f"{r.basic_eps:.4f}",
            "diluted_eps": f"{r.diluted_eps:.4f}",
        }

    return once(request, "accounting.ias33.run", {"period_id": period.id, **data}, _exec)


@endpoint("GET", "POST", module="accounting")
def associate_investments(request):
    from accounting.equity_associates import upsert_associate_investment
    from accounting.models import AssociateInvestment

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = AssociateInvestment.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": a.id,
                    "ledger_id": a.ledger_id,
                    "code": a.code,
                    "associate_name": a.associate_name,
                    "ownership_pct": f"{a.ownership_pct:.4f}",
                    "acquisition_date": a.acquisition_date.isoformat(),
                    "initial_cost_base": f"{a.initial_cost_base:.2f}",
                    "carrying_amount_base": f"{a.carrying_amount_base:.2f}",
                    "cumulative_share_profit_base": f"{a.cumulative_share_profit_base:.2f}",
                    "cumulative_dividends_base": f"{a.cumulative_dividends_base:.2f}",
                    "status": a.status,
                }
                for a in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        a = upsert_associate_investment(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            associate_name=str(data["associate_name"]),
            ownership_pct=data["ownership_pct"],
            acquisition_date=date.fromisoformat(str(data["acquisition_date"])),
            initial_cost_base=data["initial_cost_base"],
            user=request.user,
            status=str(data.get("status", AssociateInvestment.STATUS_ACTIVE)),
            notes=str(data.get("notes", "")),
        )
        return {"id": a.id, "code": a.code, "associate_name": a.associate_name, "carrying_amount_base": f"{a.carrying_amount_base:.2f}"}

    return once(request, "accounting.ias28.associate", data, _exec)


@endpoint("GET", module="accounting")
def period_associates_preview(request, pk):
    from accounting.equity_associates import preview_period_associates

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_associates(period.ledger, period)


@endpoint("POST", module="accounting")
def period_associates_run(request, pk):
    from accounting.equity_associates import execute_period_associates_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    data = body(request) if request.body else {}

    def _exec():
        r = execute_period_associates_run(
            period.ledger_id,
            period,
            request.user,
            profit_shares=data.get("profit_shares") or {},
            dividends=data.get("dividends") or {},
            reason=data.get("reason"),
        )
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_share_of_profit_base": f"{r.total_share_of_profit_base:.2f}",
            "total_dividends_received_base": f"{r.total_dividends_received_base:.2f}",
            "entry_id": r.entry_id,
            "distribution_entry_id": r.distribution_entry_id,
        }

    return once(request, "accounting.ias28.run", {"period_id": period.id, **data}, _exec)


@endpoint("POST", module="accounting")
def associate_declare_dividend(request, pk):
    from accounting.equity_associates import declare_associate_distribution
    from accounting.services import derive_period_for_date, validate_entry_period

    require(request.user, "accounting.post")
    data = body(request)
    ledger = Ledger.objects.get(pk=1)
    if data.get("period_id") is not None:
        period = Period.objects.filter(pk=int(data["period_id"])).first()
        if period is None:
            raise Problem("not_found", 404)
        declared_date = day_field(data, "declared_date") if data.get("declared_date") else period.end
    else:
        declared_date = day_field(data, "declared_date")
        period = derive_period_for_date(ledger, declared_date)
    validate_entry_period(ledger, period, declared_date)

    amount = decimal_value(data.get("amount"), 15, 2, "amount")
    if amount <= Decimal("0.00"):
        raise Problem("invalid_amount", 400, field="amount", reason="must_be_positive")

    def _exec():
        decl = declare_associate_distribution(
            associate_id=int(pk),
            period=period,
            amount=amount,
            user=request.user,
            declaration_date=declared_date,
            notes=str(data.get("notes", "")),
            return_record=True,
        )
        return {
            "declaration_id": decl.id,
            "associate_id": decl.associate_id,
            "period_id": decl.period_id,
            "declared_amount_base": f"{decl.declared_amount_base:.2f}",
            "open_receivable_base": f"{decl.open_receivable_base:.2f}",
            "status": decl.status,
            "entry_id": decl.declaration_entry_id,
        }

    return once(request, "accounting.ias28.dividend.declare", {"associate_id": int(pk), **data}, _exec)


@endpoint("POST", module="accounting")
def associate_receive_dividend(request, pk):
    from accounting.equity_associates import receive_associate_distribution
    from accounting.services import derive_period_for_date, validate_entry_period

    require(request.user, "accounting.post")
    data = body(request)
    ledger = Ledger.objects.get(pk=1)
    receipt_date = day_field(data, "receipt_date") if data.get("receipt_date") else None
    if data.get("period_id") is not None:
        period = Period.objects.filter(pk=int(data["period_id"])).first()
        if period is None:
            raise Problem("not_found", 404)
        eff_receipt_date = receipt_date or period.end
    elif receipt_date is not None:
        period = derive_period_for_date(ledger, receipt_date)
        eff_receipt_date = receipt_date
    else:
        period = Period.objects.filter(ledger_id=1, closed_at__isnull=True).order_by("-start").first()
        if period is None:
            raise Problem("finance_period_missing", 409)
        eff_receipt_date = period.end
    validate_entry_period(ledger, period, eff_receipt_date)

    amount = decimal_value(data.get("amount"), 15, 2, "amount")
    if amount <= Decimal("0.00"):
        raise Problem("invalid_amount", 400, field="amount", reason="must_be_positive")
    declaration_id = int(data["declaration_id"]) if data.get("declaration_id") is not None else None

    def _exec():
        receipt, decl = receive_associate_distribution(
            associate_id=int(pk),
            period=period,
            amount=amount,
            user=request.user,
            receipt_date=eff_receipt_date,
            declaration_id=declaration_id,
            return_record=True,
        )
        return {
            "receipt_id": receipt.id,
            "declaration_id": decl.id,
            "associate_id": decl.associate_id,
            "entry_id": receipt.receipt_entry_id,
            "received_amount_base": f"{receipt.amount_base:.2f}",
            "remaining": f"{decl.open_receivable_base:.2f}",
            "status": decl.status,
        }

    return once(request, "accounting.ias28.dividend.receive", {"associate_id": int(pk), **data}, _exec)


@endpoint("GET", "POST", module="accounting")
def business_combinations(request):
    from accounting.business_combinations import create_business_combination
    from accounting.models import BusinessCombination

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = BusinessCombination.objects.all().order_by("-acquisition_date", "code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": b.id,
                    "ledger_id": b.ledger_id,
                    "code": b.code,
                    "acquiree_name": b.acquiree_name,
                    "acquisition_date": b.acquisition_date.isoformat(),
                    "ownership_acquired_pct": f"{b.ownership_acquired_pct:.4f}",
                    "consideration_transferred_base": f"{b.consideration_transferred_base:.2f}",
                    "non_controlling_interest_base": f"{b.non_controlling_interest_base:.2f}",
                    "identifiable_net_assets_fv_base": f"{b.identifiable_net_assets_fv_base:.2f}",
                    "goodwill_base": f"{b.goodwill_base:.2f}",
                    "bargain_purchase_gain_base": f"{b.bargain_purchase_gain_base:.2f}",
                    "status": b.status,
                    "entry_id": b.entry_id,
                }
                for b in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        b = create_business_combination(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            acquiree_name=str(data["acquiree_name"]),
            acquisition_date=date.fromisoformat(str(data["acquisition_date"])),
            consideration_transferred_base=data["consideration_transferred_base"],
            identifiable_net_assets_fv_base=data["identifiable_net_assets_fv_base"],
            user=request.user,
            ownership_acquired_pct=data.get("ownership_acquired_pct", "100.0000"),
            non_controlling_interest_base=data.get("non_controlling_interest_base", "0.00"),
            notes=str(data.get("notes", "")),
        )
        return {
            "id": b.id,
            "code": b.code,
            "goodwill_base": f"{b.goodwill_base:.2f}",
            "bargain_purchase_gain_base": f"{b.bargain_purchase_gain_base:.2f}",
            "status": b.status,
        }

    return once(request, "accounting.ifrs3.combination", data, _exec)


@endpoint("POST", module="accounting")
def business_combination_post(request, pk):
    from accounting.business_combinations import post_business_combination
    from accounting.models import BusinessCombination

    require(request.user, "accounting.post")
    bc = BusinessCombination.objects.select_related("ledger").filter(pk=pk).first()
    if bc is None:
        raise Problem("not_found", 404)
    data = body(request) if request.body else {}
    period = None
    if data.get("period_id"):
        period = Period.objects.filter(pk=int(data["period_id"]), ledger=bc.ledger).first()
    if period is None:
        period = Period.objects.filter(ledger=bc.ledger, closed_at__isnull=True).order_by("-start").first() or Period.objects.filter(ledger=bc.ledger).order_by("-start").first()
    if period is None:
        raise Problem("no_period", 400)

    def _exec():
        r = post_business_combination(bc.id, period, request.user, reason=data.get("reason"))
        return {"id": r.id, "status": r.status, "goodwill_base": f"{r.goodwill_base:.2f}", "entry_id": r.entry_id}

    return once(request, "accounting.ifrs3.post", {"id": bc.id, "period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def operating_segments(request):
    from accounting.models import OperatingSegment
    from accounting.segment_reporting import upsert_operating_segment

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = OperatingSegment.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": s.id,
                    "ledger_id": s.ledger_id,
                    "code": s.code,
                    "name": s.name,
                    "segment_type": s.segment_type,
                    "cost_center_prefix": s.cost_center_prefix,
                    "allocated_assets_base": f"{s.allocated_assets_base:.2f}",
                    "allocated_liabilities_base": f"{s.allocated_liabilities_base:.2f}",
                    "active": s.active,
                }
                for s in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        s = upsert_operating_segment(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            user=request.user,
            segment_type=str(data.get("segment_type", OperatingSegment.TYPE_OPERATING)),
            cost_center_prefix=str(data.get("cost_center_prefix", "")),
            allocated_assets_base=data.get("allocated_assets_base", "0.00"),
            allocated_liabilities_base=data.get("allocated_liabilities_base", "0.00"),
            active=bool(data.get("active", True)),
        )
        return {"id": s.id, "code": s.code, "name": s.name}

    return once(request, "accounting.ifrs8.segment", data, _exec)


@endpoint("GET", module="accounting")
def period_segment_report(request, pk):
    from accounting.segment_reporting import compute_segment_report

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return compute_segment_report(period.ledger, period)


@endpoint("GET", "POST", module="accounting")
def employee_benefit_plans(request):
    from accounting.employee_benefits import upsert_benefit_plan
    from accounting.models import ActuarialBenefitPlan

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = ActuarialBenefitPlan.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": p.id,
                    "ledger_id": p.ledger_id,
                    "code": p.code,
                    "name": p.name,
                    "plan_type": p.plan_type,
                    "discount_rate_pct": f"{p.discount_rate_pct:.4f}",
                    "present_value_obligation_base": f"{p.present_value_obligation_base:.2f}",
                    "plan_assets_fv_base": f"{p.plan_assets_fv_base:.2f}",
                    "current_service_cost_base": f"{p.current_service_cost_base:.2f}",
                    "actuarial_gain_loss_oci_base": f"{p.actuarial_gain_loss_oci_base:.2f}",
                    "active": p.active,
                }
                for p in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        p = upsert_benefit_plan(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            user=request.user,
            plan_type=str(data.get("plan_type", ActuarialBenefitPlan.TYPE_EOSB)),
            discount_rate_pct=data.get("discount_rate_pct", "4.5000"),
            present_value_obligation_base=data.get("present_value_obligation_base", "0.00"),
            plan_assets_fv_base=data.get("plan_assets_fv_base", "0.00"),
            current_service_cost_base=data.get("current_service_cost_base", "0.00"),
            actuarial_gain_loss_oci_base=data.get("actuarial_gain_loss_oci_base", "0.00"),
            active=bool(data.get("active", True)),
        )
        return {"id": p.id, "code": p.code, "name": p.name}

    return once(request, "accounting.ias19.plan", data, _exec)


@endpoint("GET", module="accounting")
def period_employee_benefits_preview(request, pk):
    from accounting.employee_benefits import preview_period_employee_benefits

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_employee_benefits(period.ledger, period)


@endpoint("POST", module="accounting")
def period_employee_benefits_run(request, pk):
    from accounting.employee_benefits import execute_period_employee_benefits_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    data = body(request) if request.body else {}

    def _exec():
        r = execute_period_employee_benefits_run(period.ledger_id, period, request.user, reason=data.get("reason"))
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_service_and_interest_cost_base": f"{r.total_service_and_interest_cost_base:.2f}",
            "net_defined_benefit_liability_base": f"{r.net_defined_benefit_liability_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ias19.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def related_parties(request):
    from accounting.models import RelatedParty
    from accounting.related_parties import upsert_related_party

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = RelatedParty.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": rp.id,
                    "ledger_id": rp.ledger_id,
                    "code": rp.code,
                    "name": rp.name,
                    "relationship_type": rp.relationship_type,
                    "tax_id": rp.tax_id,
                    "active": rp.active,
                }
                for rp in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        rp = upsert_related_party(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            user=request.user,
            relationship_type=str(data.get("relationship_type", RelatedParty.REL_KMP)),
            tax_id=str(data.get("tax_id", "")),
            active=bool(data.get("active", True)),
        )
        return {"id": rp.id, "code": rp.code, "name": rp.name}

    return once(request, "accounting.ias24.party", data, _exec)


@endpoint("GET", "POST", module="accounting")
def related_party_transactions(request):
    from accounting.models import RelatedPartyTransaction
    from accounting.related_parties import record_related_party_transaction

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = RelatedPartyTransaction.objects.select_related("related_party").all().order_by("-transaction_date", "-id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        if request.GET.get("period_id"):
            qs = qs.filter(period_id=int(request.GET["period_id"]))
        return {
            "items": [
                {
                    "id": tx.id,
                    "period_id": tx.period_id,
                    "related_party_id": tx.related_party_id,
                    "related_party_name": tx.related_party.name,
                    "relationship_type": tx.related_party.relationship_type,
                    "transaction_date": tx.transaction_date.isoformat(),
                    "nature": tx.nature,
                    "description": tx.description,
                    "transaction_amount_base": f"{tx.transaction_amount_base:.2f}",
                    "outstanding_balance_base": f"{tx.outstanding_balance_base:.2f}",
                    "arms_length": tx.arms_length,
                }
                for tx in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)
    period = Period.objects.filter(pk=int(data["period_id"])).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        tx = record_related_party_transaction(
            ledger_id=int(data["ledger_id"]),
            period=period,
            related_party_id=int(data["related_party_id"]),
            transaction_date=date.fromisoformat(str(data["transaction_date"])),
            description=str(data["description"]),
            transaction_amount_base=data["transaction_amount_base"],
            user=request.user,
            nature=str(data.get("nature", RelatedPartyTransaction.NATURE_GOODS_SERVICES)),
            outstanding_balance_base=data.get("outstanding_balance_base", "0.00"),
            arms_length=bool(data.get("arms_length", True)),
        )
        return {"id": tx.id, "transaction_amount_base": f"{tx.transaction_amount_base:.2f}"}

    return once(request, "accounting.ias24.tx", data, _exec)


@endpoint("GET", module="accounting")
def period_related_party_disclosures(request, pk):
    from accounting.related_parties import get_related_party_disclosure_report

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return get_related_party_disclosure_report(period.ledger, period)


@endpoint("GET", "POST", module="accounting")
def subsequent_events(request):
    from accounting.models import SubsequentEvent
    from accounting.subsequent_events import upsert_subsequent_event

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = SubsequentEvent.objects.all().order_by("-event_date", "code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        if request.GET.get("period_id"):
            qs = qs.filter(period_id=int(request.GET["period_id"]))
        return {
            "items": [
                {
                    "id": e.id,
                    "period_id": e.period_id,
                    "code": e.code,
                    "title": e.title,
                    "event_date": e.event_date.isoformat(),
                    "event_type": e.event_type,
                    "financial_impact_base": f"{e.financial_impact_base:.2f}",
                    "status": e.status,
                    "entry_id": e.entry_id,
                }
                for e in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)
    period = Period.objects.filter(pk=int(data["period_id"])).first()
    if period is None:
        raise Problem("not_found", 404)

    def _exec():
        e = upsert_subsequent_event(
            ledger_id=int(data["ledger_id"]),
            period=period,
            code=str(data["code"]),
            title=str(data["title"]),
            event_date=date.fromisoformat(str(data["event_date"])),
            user=request.user,
            event_type=str(data.get("event_type", SubsequentEvent.TYPE_NON_ADJUSTING)),
            financial_impact_base=data.get("financial_impact_base", "0.00"),
            description=str(data.get("description", "")),
        )
        return {"id": e.id, "code": e.code, "status": e.status}

    return once(request, "accounting.ias10.event", data, _exec)


@endpoint("POST", module="accounting")
def subsequent_event_resolve(request, pk):
    from accounting.models import SubsequentEvent
    from accounting.subsequent_events import resolve_subsequent_event

    require(request.user, "accounting.post")
    ev = SubsequentEvent.objects.filter(pk=pk).first()
    if ev is None:
        raise Problem("not_found", 404)

    def _exec():
        r = resolve_subsequent_event(ev.id, request.user)
        return {"id": r.id, "status": r.status, "entry_id": r.entry_id}

    return once(request, "accounting.ias10.resolve", {"id": ev.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def biological_assets(request):
    from accounting.agriculture import upsert_biological_asset
    from accounting.models import BiologicalAsset

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = BiologicalAsset.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": a.id,
                    "ledger_id": a.ledger_id,
                    "code": a.code,
                    "name": a.name,
                    "category": a.category,
                    "acquisition_date": a.acquisition_date.isoformat(),
                    "quantity": f"{a.quantity:.2f}",
                    "carrying_amount_base": f"{a.carrying_amount_base:.2f}",
                    "fair_value_less_costs_to_sell_base": f"{a.fair_value_less_costs_to_sell_base:.2f}",
                    "status": a.status,
                }
                for a in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        a = upsert_biological_asset(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            acquisition_date=date.fromisoformat(str(data["acquisition_date"])),
            carrying_amount_base=data["carrying_amount_base"],
            fair_value_less_costs_to_sell_base=data["fair_value_less_costs_to_sell_base"],
            user=request.user,
            category=str(data.get("category", BiologicalAsset.CATEGORY_CROPS)),
            quantity=data.get("quantity", "1.00"),
            status=str(data.get("status", BiologicalAsset.STATUS_ACTIVE)),
            notes=str(data.get("notes", "")),
        )
        return {"id": a.id, "code": a.code, "name": a.name}

    return once(request, "accounting.ias41.asset", data, _exec)


@endpoint("GET", module="accounting")
def period_biological_assets_preview(request, pk):
    from accounting.agriculture import preview_period_biological_assets

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return preview_period_biological_assets(period.ledger, period)


@endpoint("POST", module="accounting")
def period_biological_assets_run(request, pk):
    from accounting.agriculture import execute_period_biological_assets_run

    require(request.user, "accounting.post")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)

    data = body(request) if request.body else {}

    def _exec():
        r = execute_period_biological_assets_run(period.ledger_id, period, request.user, reason=data.get("reason"))
        return {
            "id": r.id,
            "period_id": r.period_id,
            "status": r.status,
            "total_fv_gain_loss_base": f"{r.total_fv_gain_loss_base:.2f}",
            "entry_id": r.entry_id,
        }

    return once(request, "accounting.ias41.run", {"period_id": period.id}, _exec)


@endpoint("GET", "POST", module="accounting")
def ifrs18_mpms(request):
    from accounting.ifrs18_presentation import upsert_ifrs18_mpm
    from accounting.models import ManagementPerformanceMeasure

    if request.method == "GET":
        require(request.user, "accounting.view")
        qs = ManagementPerformanceMeasure.objects.all().order_by("code", "id")
        if request.GET.get("ledger_id"):
            qs = qs.filter(ledger_id=int(request.GET["ledger_id"]))
        return {
            "items": [
                {
                    "id": m.id,
                    "ledger_id": m.ledger_id,
                    "code": m.code,
                    "name": m.name,
                    "subtotal_category": m.subtotal_category,
                    "adjustment_amount_base": f"{m.adjustment_amount_base:.2f}",
                    "tax_effect_base": f"{m.tax_effect_base:.2f}",
                    "nci_effect_base": f"{m.nci_effect_base:.2f}",
                    "rationale": m.rationale,
                    "active": m.active,
                }
                for m in qs
            ]
        }

    require(request.user, "accounting.post")
    data = body(request)

    def _exec():
        m = upsert_ifrs18_mpm(
            ledger_id=int(data["ledger_id"]),
            code=str(data["code"]),
            name=str(data["name"]),
            user=request.user,
            subtotal_category=str(data.get("subtotal_category", ManagementPerformanceMeasure.CATEGORY_OPERATING)),
            adjustment_amount_base=data.get("adjustment_amount_base", "0.00"),
            tax_effect_base=data.get("tax_effect_base", "0.00"),
            nci_effect_base=data.get("nci_effect_base", "0.00"),
            rationale=str(data.get("rationale", "")),
            active=bool(data.get("active", True)),
        )
        return {"id": m.id, "code": m.code, "name": m.name}

    return once(request, "accounting.ifrs18.mpm", data, _exec)


@endpoint("GET", module="accounting")
def period_ifrs18_statement(request, pk):
    from accounting.ifrs18_presentation import generate_ifrs18_income_statement

    require(request.user, "accounting.view")
    period = Period.objects.select_related("ledger").filter(pk=pk).first()
    if period is None:
        raise Problem("not_found", 404)
    return generate_ifrs18_income_statement(period.ledger, period)


@endpoint("GET", module="accounting")
def audit_subledger_reconciliation(request):
    from accounting.subledger_reconciliation import run_subledger_reconciliation

    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    allowed_sites = scopes(request.user, "accounting.view")

    site_id = None
    raw_site = (request.GET.get("site_id") or "").strip()
    if raw_site:
        try:
            site_id = int(raw_site)
            if site_id <= 0:
                raise ValueError
        except ValueError:
            raise Problem("invalid_site_id", field="site_id") from None
        if None not in allowed_sites and site_id not in allowed_sites:
            raise Problem("forbidden", 403)
    elif None not in allowed_sites:
        scoped_ids = [s for s in allowed_sites if s is not None]
        if len(scoped_ids) == 1:
            site_id = scoped_ids[0]

    as_of = None
    raw_as_of = (request.GET.get("as_of") or "").strip()
    if raw_as_of:
        as_of = day_field(request.GET, "as_of")

    domain = (request.GET.get("domain") or "all").strip().lower()
    try:
        return run_subledger_reconciliation(
            ledger,
            as_of=as_of,
            site_id=site_id,
            domain=domain,
        )
    except ValueError as exc:
        raise Problem("invalid_domain", field="domain", detail=str(exc)) from None


@endpoint("GET", module="accounting")
def ias34_interim_report(request):
    from accounting.interim_reporting import build_ias34_interim_report

    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    allowed_sites = scopes(request.user, "accounting.view")
    site_filter = _parse_optional_id(request.GET.get("site_id"))
    if site_filter is not None and None not in allowed_sites and site_filter not in allowed_sites:
        raise Problem("forbidden", 403)
    center_filter = _parse_optional_id(request.GET.get("cost_center_id"))
    start = day_field(request.GET, "start")
    end = day_field(request.GET, "end")
    if end < start:
        raise Problem("invalid_report_range")
    compare_start = day_field(request.GET, "compare_start") if request.GET.get("compare_start") else None
    compare_end = day_field(request.GET, "compare_end") if request.GET.get("compare_end") else None
    return build_ias34_interim_report(
        ledger,
        interim_start=start,
        interim_end=end,
        compare_start=compare_start,
        compare_end=compare_end,
        seasonality_note=(request.GET.get("seasonality_note") or "").strip(),
        accounting_policy_changes=(request.GET.get("accounting_policy_changes") or "").strip(),
        allowed_sites=allowed_sites,
        site_filter=site_filter,
        cost_center_id=center_filter,
    )


@endpoint("GET", module="accounting")
def ifrs7_disclosures(request):
    from accounting.financial_instruments_disclosure import build_ifrs7_disclosures

    require_finance(request.user)
    ledger = Ledger.objects.get(pk=1)
    allowed_sites = scopes(request.user, "accounting.view")
    site_filter = _parse_optional_id(request.GET.get("site_id"))
    if site_filter is not None and None not in allowed_sites and site_filter not in allowed_sites:
        raise Problem("forbidden", 403)
    as_of = day_field(request.GET, "as_of") if request.GET.get("as_of") else timezone.localdate()
    return build_ifrs7_disclosures(
        ledger,
        as_of=as_of,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
    )


@endpoint("GET", "POST", module="accounting")
def ifrs13_fair_value(request):
    from accounting.fair_value import (
        build_ifrs13_fair_value_report,
        upsert_fair_value_measurement,
    )

    if request.method == "GET":
        require_finance(request.user)
        ledger = Ledger.objects.get(pk=1)
        as_of = day_field(request.GET, "as_of") if request.GET.get("as_of") else timezone.localdate()
        return build_ifrs13_fair_value_report(ledger, as_of=as_of)

    require_finance(request.user, "setup")
    data = body(request)

    def _exec():
        obj = upsert_fair_value_measurement(
            ledger_id=1,
            code=string(data, "code", 40),
            instrument_name=string(data, "instrument_name", 160),
            hierarchy_level=string(data, "hierarchy_level", 16),
            measurement_date=day_field(data, "measurement_date"),
            user=request.user,
            account_id=_parse_optional_id(data.get("account_id")),
            valuation_technique=str(data.get("valuation_technique", "market_approach")),
            unobservable_inputs_note=str(data.get("unobservable_inputs_note", "")),
            opening_fair_value_base=data.get("opening_fair_value_base", "0.00"),
            unrealized_gain_loss_base=data.get("unrealized_gain_loss_base", "0.00"),
            additions_base=data.get("additions_base", "0.00"),
            disposals_base=data.get("disposals_base", "0.00"),
            transfers_in_base=data.get("transfers_in_base", "0.00"),
            transfers_out_base=data.get("transfers_out_base", "0.00"),
            closing_fair_value_base=data.get("closing_fair_value_base"),
            recurring=bool(data.get("recurring", True)),
        )
        return {
            "id": obj.id,
            "code": obj.code,
            "hierarchy_level": obj.hierarchy_level,
            "closing_fair_value_base": str(obj.closing_fair_value_base),
        }

    return once(request, "accounting.ifrs13.upsert", data, _exec)
