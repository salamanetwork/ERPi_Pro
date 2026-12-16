from decimal import Decimal
from django.db import transaction
from django.db.models import Sum
from django.views.decorators.cache import never_cache

from accounting.views import day_field
from backbone.access import audit, has_permission
from backbone.http import Problem, body, endpoint
from .models import Compensation, Employee, Leave, LeaveAdjustment


def _my_employee(user) -> Employee:
    emp = Employee.objects.select_related("site").filter(user=user, archived_at__isnull=True).first()
    if not emp or not has_permission(user, "hr.self", emp.site_id):
        raise Problem("employee_profile_not_linked", 404)
    return emp


@never_cache
@endpoint("GET", module="hr")
def self_service_overview(request):
    emp = _my_employee(request.user)
    comp = Compensation.objects.filter(employee=emp).order_by("-effective").first()
    adjustments = LeaveAdjustment.objects.filter(employee=emp).aggregate(t=Sum("days"))["t"] or 0
    approved_leaves = Leave.objects.filter(employee=emp, state="approved", paid=True)
    used_days = sum(((lv.end - lv.start).days + 1) for lv in approved_leaves)

    recent_leaves = [
        {
            "id": lv.pk,
            "start": lv.start.isoformat(),
            "end": lv.end.isoformat(),
            "paid": lv.paid,
            "state": lv.state,
            "reason": lv.reason,
        }
        for lv in Leave.objects.filter(employee=emp).order_by("-pk")[:15]
    ]

    payslips = []
    try:
        from hr.models import PayrollLine
        for line in PayrollLine.objects.select_related("run").filter(employee=emp).order_by("-run__period_end", "-pk")[:12]:
            payslips.append({
                "id": line.pk,
                "period_start": line.run.period_start.isoformat() if getattr(line.run, "period_start", None) else None,
                "period_end": line.run.period_end.isoformat() if getattr(line.run, "period_end", None) else None,
                "gross": str(getattr(line, "gross", Decimal("0.00"))),
                "net": str(getattr(line, "net", Decimal("0.00"))),
                "status": getattr(line.run, "status", "posted"),
            })
    except Exception:
        payslips = []

    return {
        "employee": {
            "id": emp.pk,
            "number": emp.number,
            "name": emp.name,
            "site_id": emp.site_id,
            "site_name": emp.site.name,
            "department": emp.department,
            "title": emp.title,
            "joined": emp.joined.isoformat(),
        },
        "compensation": {
            "basic": str(comp.basic) if comp else "0.00",
            "allowance": str(comp.allowance) if comp else "0.00",
            "currency": comp.currency if comp and comp.currency else "AED",
        },
        "leave_balance": {
            "accrued_or_adjusted_days": adjustments,
            "used_paid_days": used_days,
            "available_days": adjustments - used_days,
        },
        "recent_leaves": recent_leaves,
        "payslips": payslips,
    }


@never_cache
@endpoint("POST", module="hr")
def self_service_leave_request(request):
    emp = _my_employee(request.user)
    if not has_permission(request.user, "hr.leave.request", emp.site_id):
        raise Problem("forbidden", 403)
    data = body(request)
    start = day_field(data, "start")
    end = day_field(data, "end")
    if end < start:
        raise Problem("invalid_leave_dates", 400)
    reason = str(data.get("reason") or "").strip()
    if not reason or len(reason) > 500:
        raise Problem("invalid_reason", 400)
    paid = bool(data.get("paid", True))
    with transaction.atomic():
        lv = Leave.objects.create(
            employee=emp,
            site=emp.site,
            start=start,
            end=end,
            paid=paid,
            reason=reason,
            state="pending",
        )
        audit(request.user, "hr.self_service.leave_requested", f"Leave:{lv.pk}")
    return {"id": lv.pk, "state": lv.state, "start": lv.start.isoformat(), "end": lv.end.isoformat()}, 201
