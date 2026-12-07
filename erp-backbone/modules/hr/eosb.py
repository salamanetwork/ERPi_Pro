import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounting.models import Account, Ledger, Reference
from accounting.services import convert_to_base, ledger_lock, period_for, posted_entry, resolve_rate
from backbone.access import audit
from backbone.http import Problem
from backbone.models import Site
from .models import Compensation, EOSBAccrualLine, EOSBAccrualRun, EOSBPolicy, Employee

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")
Q4 = Decimal("0.0001")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _q4(val):
    return Decimal(val).quantize(Q4, rounding=ROUND_HALF_UP)


def get_or_create_eosb_policy(site_id):
    policy, _ = EOSBPolicy.objects.get_or_create(
        site_id=site_id,
        defaults={
            "jurisdiction": EOSBPolicy.JURISDICTION_UAE,
            "first_five_years_days": Decimal("21.00"),
            "after_five_years_days": Decimal("30.00"),
            "days_per_month_basis": Decimal("30.00"),
            "max_years_cap": Decimal("24.00"),
            "active": True,
        },
    )
    return policy


def compute_employee_cumulative_eosb(joined_date, as_of_date, basic_salary_base, policy, total_monthly_wage_base=None):
    """
    IAS 19 / GCC Gratuity computation:
    - First 5 years: first_five_years_days per year (21d UAE, 15d KSA)
    - Over 5 years: after_five_years_days per year (30d UAE/KSA)
    - Capped at max_years_cap months of total wage (UAE statutory 2-year cap).
    """
    if as_of_date < joined_date or basic_salary_base <= ZERO:
        return 0, Decimal("0.0000"), Decimal("0.0000"), ZERO

    service_days = (as_of_date - joined_date).days + 1
    service_years = _q4(Decimal(service_days) / Decimal("365"))
    daily_wage = _q4(Decimal(basic_salary_base) / Decimal(policy.days_per_month_basis or Decimal("30")))

    first_band_years = min(service_years, Decimal("5.0000"))
    excess_years = max(service_years - Decimal("5.0000"), Decimal("0.0000"))

    entitlement_days = (first_band_years * Decimal(policy.first_five_years_days)) + (
        excess_years * Decimal(policy.after_five_years_days)
    )
    gross_entitlement = _q2(entitlement_days * daily_wage)

    wage_for_cap = Decimal(total_monthly_wage_base) if total_monthly_wage_base is not None else Decimal(basic_salary_base)
    max_cap_amount = _q2(wage_for_cap * Decimal(policy.max_years_cap or Decimal("24")))
    if max_cap_amount > ZERO and gross_entitlement > max_cap_amount:
        gross_entitlement = max_cap_amount

    return service_days, service_years, daily_wage, gross_entitlement


def preview_site_eosb(site_id, period_month):
    month_start = period_month.replace(day=1)
    last_day = calendar.monthrange(month_start.year, month_start.month)[1]
    as_of_date = month_start.replace(day=last_day)

    policy = get_or_create_eosb_policy(site_id)
    ledger = Ledger.objects.filter(pk=1).first()
    base_currency = (ledger.currency if ledger and ledger.currency else "AED").upper()

    employees = list(
        Employee.objects.filter(site_id=site_id, joined__lte=as_of_date)
        .filter(Q(ended__isnull=True) | Q(ended__gte=month_start))
        .order_by("id")
    )

    items = []
    total_cumulative = ZERO
    total_prior = ZERO
    total_expense = ZERO

    for emp in employees:
        eff_date = min(as_of_date, emp.ended) if emp.ended else as_of_date
        term = (
            Compensation.objects.filter(employee_id=emp.id, effective__lte=eff_date)
            .order_by("-effective", "-id")
            .first()
        )
        if term is None:
            continue

        term_currency = (term.currency or base_currency).upper()
        if term_currency == base_currency or ledger is None:
            basic_base = _q2(term.basic)
            total_wage_base = _q2(Decimal(term.basic) + Decimal(term.allowance))
        else:
            rate, _ = resolve_rate(ledger, term_currency, base_currency, eff_date)
            basic_base = _q2(convert_to_base(term.basic, rate))
            total_wage_base = _q2(convert_to_base(Decimal(term.basic) + Decimal(term.allowance), rate))

        service_days, service_years, daily_wage, cumulative = compute_employee_cumulative_eosb(
            emp.joined, eff_date, basic_base, policy, total_monthly_wage_base=total_wage_base
        )

        last_posted_line = (
            EOSBAccrualLine.objects.filter(
                employee_id=emp.id,
                run__site_id=site_id,
                run__status=EOSBAccrualRun.STATUS_POSTED,
                run__period_month__lt=month_start,
            )
            .order_by("-run__period_month", "-id")
            .first()
        )
        prior_accrued = _q2(last_posted_line.cumulative_entitlement) if last_posted_line else ZERO
        period_accrual = _q2(cumulative - prior_accrued)

        total_cumulative += cumulative
        total_prior += prior_accrued
        total_expense += period_accrual

        items.append(
            {
                "employee_id": emp.id,
                "employee_number": emp.number,
                "employee_name": emp.name,
                "center_id": term.center_id,
                "service_days": service_days,
                "service_years": str(service_years),
                "basic_salary_base": str(basic_base),
                "daily_wage_base": str(daily_wage),
                "cumulative_entitlement": str(cumulative),
                "prior_accrued": str(prior_accrued),
                "period_accrual": str(period_accrual),
            }
        )

    existing_run = EOSBAccrualRun.objects.filter(site_id=site_id, period_month=month_start).first()
    return {
        "site_id": site_id,
        "period_month": month_start.isoformat(),
        "as_of_date": as_of_date.isoformat(),
        "jurisdiction": policy.jurisdiction,
        "currency": base_currency,
        "employees_count": len(items),
        "total_cumulative_liability": str(_q2(total_cumulative)),
        "total_prior_accrued": str(_q2(total_prior)),
        "total_period_expense": str(_q2(total_expense)),
        "existing_run": {
            "id": existing_run.id,
            "status": existing_run.status,
            "entry_id": existing_run.entry_id,
        }
        if existing_run
        else None,
        "items": items,
    }


def _resolve_eosb_accounts(ledger):
    exp_acc = Account.objects.filter(
        ledger=ledger, code="EOSB-EXPENSE", detail=True, active=True, kind="expense"
    ).first()
    prov_acc = Account.objects.filter(
        ledger=ledger, code="EOSB-PROVISION", detail=True, active=True, kind="liability"
    ).first()
    if exp_acc is None or prov_acc is None:
        raise Problem("finance_account_unavailable", 409)
    return exp_acc, prov_acc


@transaction.atomic
def create_and_post_eosb_run(site_id, period_month, user, auto_post=True):
    month_start = period_month.replace(day=1)
    Site.objects.select_for_update().get(pk=site_id)

    existing = EOSBAccrualRun.objects.select_for_update().filter(site_id=site_id, period_month=month_start).first()
    if existing and existing.status == EOSBAccrualRun.STATUS_POSTED:
        raise Problem("eosb_period_already_posted", 409)

    preview = preview_site_eosb(site_id, month_start)
    as_of_date = date.fromisoformat(preview["as_of_date"])

    if existing:
        run = existing
        run.lines.all().delete()
    else:
        run = EOSBAccrualRun(site_id=site_id, period_month=month_start)

    run.as_of_date = as_of_date
    run.jurisdiction = preview["jurisdiction"]
    run.currency = preview["currency"]
    run.total_cumulative_liability = Decimal(preview["total_cumulative_liability"])
    run.total_prior_accrued = Decimal(preview["total_prior_accrued"])
    run.total_period_expense = Decimal(preview["total_period_expense"])
    run.created_by = user.get_username()
    run.save()

    line_objs = [
        EOSBAccrualLine(
            run=run,
            employee_id=row["employee_id"],
            center_id=row["center_id"],
            service_days=row["service_days"],
            service_years=Decimal(row["service_years"]),
            basic_salary_base=Decimal(row["basic_salary_base"]),
            daily_wage_base=Decimal(row["daily_wage_base"]),
            cumulative_entitlement=Decimal(row["cumulative_entitlement"]),
            prior_accrued=Decimal(row["prior_accrued"]),
            period_accrual=Decimal(row["period_accrual"]),
        )
        for row in preview["items"]
    ]
    if line_objs:
        EOSBAccrualLine.objects.bulk_create(line_objs)

    if auto_post:
        post_eosb_run(run.id, user)
        run.refresh_from_db()

    return run


@transaction.atomic
def post_eosb_run(run_id, user):
    run = EOSBAccrualRun.objects.select_for_update().get(pk=run_id)
    if run.status == EOSBAccrualRun.STATUS_POSTED:
        raise Problem("eosb_run_already_posted", 409)

    ledger = ledger_lock()
    period = period_for(ledger, run.as_of_date)
    exp_acc, prov_acc = _resolve_eosb_accounts(ledger)

    by_center = defaultdict(lambda: ZERO)
    for line in run.lines.all():
        if line.period_accrual != ZERO:
            by_center[line.center_id] += line.period_accrual

    net_total = sum(by_center.values(), ZERO)
    if net_total != ZERO:
        centers = Reference.objects.in_bulk([cid for cid in by_center if cid])
        gl_lines = [(exp_acc, amt, run.site_id, centers.get(cid)) for cid, amt in by_center.items() if amt != ZERO]
        gl_lines.append((prov_acc, -net_total, run.site_id, None))
        entry = posted_entry(
            ledger,
            period,
            run.as_of_date,
            user.get_username(),
            f"IAS 19 EOSB Accrual ({run.period_month.strftime('%Y-%m')})",
            "hr_eosb",
            gl_lines,
        )
        run.entry = entry

    run.status = EOSBAccrualRun.STATUS_POSTED
    run.posted_by = user.get_username()
    run.posted_at = timezone.now()
    run.save(update_fields=["entry", "status", "posted_by", "posted_at"])
    audit(user, "hr.eosb.post", f"EOSBAccrualRun:{run.id}")
    return run
