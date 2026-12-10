from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from .engine_base import FinancialEngine
from .models import Period, SubsequentEvent
from .services import ledger_lock, resolve_active_account

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


@transaction.atomic
def upsert_subsequent_event(
    *,
    ledger_id: int,
    period: Period,
    code: str,
    title: str,
    event_date,
    user,
    event_type: str = SubsequentEvent.TYPE_NON_ADJUSTING,
    financial_impact_base="0.00",
    description: str = "",
):
    ledger = ledger_lock()
    obj, _ = SubsequentEvent.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "period": period,
            "title": title,
            "event_date": event_date,
            "event_type": event_type,
            "financial_impact_base": _q2(financial_impact_base),
            "description": description,
        },
    )
    FinancialEngine.audit_event(user, "accounting.ias10.event.upsert", f"SubsequentEvent:{obj.id}")
    return obj


@transaction.atomic
def resolve_subsequent_event(event_id: int, user):
    ledger = ledger_lock()
    ev = FinancialEngine.lock_records(SubsequentEvent.objects.select_related("period")).get(pk=event_id, ledger=ledger)
    if ev.status == SubsequentEvent.STATUS_RESOLVED:
        return ev

    entry = None
    if ev.event_type == SubsequentEvent.TYPE_ADJUSTING and ev.financial_impact_base != ZERO:
        FinancialEngine.validate_period(ledger, ev.period, ev.period.end)
        exp_acc = resolve_active_account(
            ledger,
            purpose="subsequent_event_adjusting_expense",
            kinds=("expense",),
            required=True,
        )
        liab_acc = resolve_active_account(
            ledger,
            purpose="subsequent_event_adjusting_liability",
            kinds=("liability",),
            exclude_ids=(exp_acc.id,),
            required=True,
        )
        amt = _q2(ev.financial_impact_base)
        FinancialEngine.guard_postable(amt, allow_zero=False)
        entry = FinancialEngine.post_journal(
            ledger,
            ev.period,
            ev.period.end,
            user,
            f"IAS 10 Adjusting Subsequent Event: {ev.title} ({ev.code})",
            "adjustment",
            [(exp_acc, amt), (liab_acc, -amt)],
        )

    ev.status = SubsequentEvent.STATUS_RESOLVED
    ev.entry = entry
    ev.resolved_by = getattr(user, "username", "") or "system"
    ev.resolved_at = timezone.now()
    ev.save(update_fields=["status", "entry", "resolved_by", "resolved_at"])
    FinancialEngine.audit_event(user, "accounting.ias10.event.resolve", f"SubsequentEvent:{ev.id}")
    return ev
