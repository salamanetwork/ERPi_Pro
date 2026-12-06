from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Max

from backbone.access import audit
from backbone.http import Problem
from .models import (
    Account,
    AmortizationRun,
    AmortizationRunLine,
    AmortizationSchedule,
    Reference,
)
from .services import posted_entry

ZERO = Decimal("0.00")


def _months_inclusive(start_day: date, end_day: date) -> int:
    return (end_day.year - start_day.year) * 12 + (end_day.month - start_day.month) + 1


def _ensure_default_account(ledger, code: str, name: str, expected_kind: str) -> Account:
    clean = (code or "").strip().upper()
    if not clean:
        raise Problem("finance_account_unavailable", 409)
    acct = Account.objects.filter(ledger=ledger, code=clean).first()
    if acct is not None:
        if not acct.active or not acct.detail:
            raise Problem("finance_account_unavailable", 409)
        if acct.kind != expected_kind:
            raise Problem("finance_amortization_account_kind_mismatch", 409)
        return acct
    return Account.objects.create(
        ledger=ledger,
        code=clean,
        name=name,
        kind=expected_kind,
        detail=True,
        control=False,
        active=True,
    )


def resolve_schedule_accounts(ledger, schedule_type: str, deferral_id=None, recognition_id=None):
    if schedule_type == AmortizationSchedule.TYPE_PREPAID_EXPENSE:
        expected_def_kind, default_def_code, default_def_name = "asset", "PREPAID-EXP", "Prepaid Expenses"
        expected_rec_kind, default_rec_code, default_rec_name = "expense", "AMORT-EXP", "Amortization Expense"
    elif schedule_type == AmortizationSchedule.TYPE_DEFERRED_REVENUE:
        expected_def_kind, default_def_code, default_def_name = "liability", "DEFERRED-REV", "Deferred Revenue"
        expected_rec_kind, default_rec_code, default_rec_name = "revenue", "RECOGNIZED-REV", "Recognized Revenue"
    else:
        raise Problem("invalid_schedule_type")

    if deferral_id:
        def_acct = Account.objects.filter(
            ledger=ledger, pk=deferral_id, active=True, detail=True, kind=expected_def_kind
        ).first()
        if def_acct is None:
            raise Problem("invalid_deferral_account")
    else:
        def_acct = _ensure_default_account(ledger, default_def_code, default_def_name, expected_def_kind)

    if recognition_id:
        rec_acct = Account.objects.filter(
            ledger=ledger, pk=recognition_id, active=True, detail=True, kind=expected_rec_kind
        ).first()
        if rec_acct is None:
            raise Problem("invalid_recognition_account")
    else:
        rec_acct = _ensure_default_account(ledger, default_rec_code, default_rec_name, expected_rec_kind)

    return def_acct, rec_acct


def compute_schedule_installment(schedule: AmortizationSchedule, period) -> dict | None:
    if schedule.status != AmortizationSchedule.STATUS_ACTIVE:
        return None
    if schedule.remaining_amount <= ZERO or schedule.months_recognized >= schedule.total_months:
        return None
    if schedule.start_date > period.end:
        return None
    if AmortizationRunLine.objects.filter(schedule=schedule, period=period).exists():
        return None

    elapsed_months = _months_inclusive(schedule.start_date, period.end)
    if elapsed_months <= schedule.months_recognized:
        return None

    next_month_num = schedule.months_recognized + 1
    remaining_months = schedule.total_months - schedule.months_recognized
    if remaining_months <= 1 or next_month_num >= schedule.total_months:
        amount = schedule.remaining_amount
    else:
        raw_monthly = (schedule.total_amount / Decimal(schedule.total_months)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        amount = min(raw_monthly, schedule.remaining_amount)

    if amount <= ZERO:
        return None

    amortized_after = (schedule.amortized_amount + amount).quantize(Decimal("0.01"))
    remaining_after = (schedule.total_amount - amortized_after).quantize(Decimal("0.01"))
    return {
        "schedule_id": schedule.id,
        "code": schedule.code,
        "name": schedule.name,
        "schedule_type": schedule.schedule_type,
        "reference_number": schedule.reference_number,
        "month_number": next_month_num,
        "total_months": schedule.total_months,
        "site_id": schedule.site_id,
        "cost_center_id": schedule.cost_center_id,
        "deferral_account_id": schedule.deferral_account_id,
        "deferral_account_code": schedule.deferral_account.code,
        "recognition_account_id": schedule.recognition_account_id,
        "recognition_account_code": schedule.recognition_account.code,
        "amount": amount,
        "amortized_after": amortized_after,
        "remaining_after": remaining_after,
    }


def serialize_schedule(row: AmortizationSchedule) -> dict:
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "schedule_type": row.schedule_type,
        "reference_number": row.reference_number,
        "start_date": row.start_date.isoformat(),
        "total_months": row.total_months,
        "months_recognized": row.months_recognized,
        "total_amount": str(row.total_amount),
        "amortized_amount": str(row.amortized_amount),
        "remaining_amount": str(row.remaining_amount),
        "deferral_account_id": row.deferral_account_id,
        "deferral_account_code": row.deferral_account.code,
        "deferral_account_name": row.deferral_account.name,
        "recognition_account_id": row.recognition_account_id,
        "recognition_account_code": row.recognition_account.code,
        "recognition_account_name": row.recognition_account.name,
        "site_id": row.site_id,
        "cost_center_id": row.cost_center_id,
        "status": row.status,
        "cancelled_on": row.cancelled_on.isoformat() if row.cancelled_on else None,
        "cancel_reason": row.cancel_reason,
        "notes": row.notes,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def preview_period_amortization(ledger, period, *, allowed_sites=None, site_filter=None) -> dict:
    qs = (
        AmortizationSchedule.objects.filter(ledger=ledger, status=AmortizationSchedule.STATUS_ACTIVE)
        .select_related("deferral_account", "recognition_account")
        .order_by("code", "id")
    )
    if allowed_sites is not None and None not in allowed_sites:
        scoped = [s for s in allowed_sites if s is not None]
        qs = qs.filter(site_id__in=scoped)
    if site_filter is not None:
        qs = qs.filter(site_id=site_filter)

    items = []
    prepaid_total = ZERO
    deferred_total = ZERO
    for sched in qs:
        inst = compute_schedule_installment(sched, period)
        if inst is None:
            continue
        amt = inst["amount"]
        if sched.schedule_type == AmortizationSchedule.TYPE_PREPAID_EXPENSE:
            prepaid_total += amt
        else:
            deferred_total += amt
        items.append({
            **inst,
            "amount": str(amt),
            "amortized_after": str(inst["amortized_after"]),
            "remaining_after": str(inst["remaining_after"]),
        })

    total = (prepaid_total + deferred_total).quantize(Decimal("0.01"))
    existing_runs = list(
        AmortizationRun.objects.filter(ledger=ledger, period=period)
        .select_related("entry")
        .order_by("run_sequence")
    )
    return {
        "period": {
            "id": period.id,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
            "closed_at": period.closed_at.isoformat() if period.closed_at else None,
        },
        "eligible_count": len(items),
        "prepaid_total": str(prepaid_total.quantize(Decimal("0.01"))),
        "deferred_revenue_total": str(deferred_total.quantize(Decimal("0.01"))),
        "total_amount": str(total),
        "items": items,
        "existing_runs": [
            {
                "id": r.id,
                "run_sequence": r.run_sequence,
                "run_date": r.run_date.isoformat(),
                "schedules_count": r.schedules_count,
                "prepaid_total": str(r.prepaid_total),
                "deferred_revenue_total": str(r.deferred_revenue_total),
                "total_amount": str(r.total_amount),
                "entry_id": r.entry_id,
                "entry_number": r.entry.number,
                "created_by": r.created_by,
            }
            for r in existing_runs
        ],
    }


def run_period_amortization(ledger, period, user) -> dict:
    if not ledger.activated_at:
        raise Problem("finance_ledger_inactive", 409)
    if period.closed_at is not None:
        raise Problem("finance_period_closed", 409)

    with transaction.atomic():
        schedules = list(
            AmortizationSchedule.objects.select_for_update()
            .filter(ledger=ledger, status=AmortizationSchedule.STATUS_ACTIVE)
            .select_related("deferral_account", "recognition_account")
            .order_by("code", "id")
        )
        computed = []
        prepaid_total = ZERO
        deferred_total = ZERO
        grouped = defaultdict(lambda: ZERO)
        accounts_map = {}
        centers_map = {}

        for sched in schedules:
            inst = compute_schedule_installment(sched, period)
            if inst is None:
                continue
            amt = inst["amount"]
            accounts_map[sched.deferral_account_id] = sched.deferral_account
            accounts_map[sched.recognition_account_id] = sched.recognition_account
            if sched.cost_center_id:
                centers_map[sched.cost_center_id] = sched.cost_center

            if sched.schedule_type == AmortizationSchedule.TYPE_PREPAID_EXPENSE:
                prepaid_total += amt
                # Debit Expense (+), Credit Prepaid Asset (-)
                grouped[(sched.recognition_account_id, sched.site_id, sched.cost_center_id)] += amt
                grouped[(sched.deferral_account_id, sched.site_id, sched.cost_center_id)] -= amt
            else:
                deferred_total += amt
                # Debit Deferred Liability (+), Credit Revenue (-)
                grouped[(sched.deferral_account_id, sched.site_id, sched.cost_center_id)] += amt
                grouped[(sched.recognition_account_id, sched.site_id, sched.cost_center_id)] -= amt

            computed.append((sched, inst))

        if not computed:
            raise Problem("finance_no_eligible_amortization", 409)

        total_amount = (prepaid_total + deferred_total).quantize(Decimal("0.01"))
        next_seq = (
            AmortizationRun.objects.filter(ledger=ledger, period=period).aggregate(m=Max("run_sequence"))["m"] or 0
        ) + 1

        entry_values = []
        for (acct_id, site_id, center_id), amt in sorted(
            grouped.items(), key=lambda x: (x[0][0], x[0][1] or 0, x[0][2] or 0)
        ):
            q_amt = amt.quantize(Decimal("0.01"))
            if q_amt == ZERO:
                continue
            entry_values.append((
                accounts_map[acct_id],
                q_amt,
                site_id,
                centers_map.get(center_id) if center_id else None,
            ))

        username = user.get_username() if hasattr(user, "get_username") else str(user)
        entry = posted_entry(
            ledger,
            period,
            period.end,
            username,
            f"Amortization run #{next_seq} ({period.start.isoformat()} to {period.end.isoformat()})",
            "amortization",
            entry_values,
        )

        try:
            run = AmortizationRun.objects.create(
                ledger=ledger,
                period=period,
                run_sequence=next_seq,
                run_date=period.end,
                schedules_count=len(computed),
                prepaid_total=prepaid_total.quantize(Decimal("0.01")),
                deferred_revenue_total=deferred_total.quantize(Decimal("0.01")),
                total_amount=total_amount,
                entry=entry,
                created_by=username,
            )
        except IntegrityError as exc:
            raise Problem("finance_amortization_conflict", 409) from exc

        line_objs = []
        for sched, inst in computed:
            line_objs.append(
                AmortizationRunLine(
                    run=run,
                    schedule=sched,
                    period=period,
                    schedule_code=sched.code,
                    schedule_name=sched.name,
                    schedule_type=sched.schedule_type,
                    month_number=inst["month_number"],
                    site_id=sched.site_id,
                    cost_center_id=sched.cost_center_id,
                    amount=inst["amount"],
                    amortized_after=inst["amortized_after"],
                    remaining_after=inst["remaining_after"],
                )
            )
            sched.amortized_amount = inst["amortized_after"]
            sched.months_recognized = inst["month_number"]
            update_fields = ["amortized_amount", "months_recognized"]
            if sched.remaining_amount <= ZERO or sched.months_recognized >= sched.total_months:
                sched.status = AmortizationSchedule.STATUS_COMPLETED
                update_fields.append("status")
            sched.save(update_fields=update_fields)

        AmortizationRunLine.objects.bulk_create(line_objs)
    audit(user, "accounting.amortization.run", run)

    return {
        "id": run.id,
        "period_id": period.id,
        "run_sequence": run.run_sequence,
        "run_date": run.run_date.isoformat(),
        "schedules_count": run.schedules_count,
        "prepaid_total": str(run.prepaid_total),
        "deferred_revenue_total": str(run.deferred_revenue_total),
        "total_amount": str(run.total_amount),
        "entry_id": entry.id,
        "entry_number": entry.number,
    }
