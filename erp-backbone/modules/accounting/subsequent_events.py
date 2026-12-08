from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from backbone.access import audit
from .models import Account, Entry, Line, Period, SubsequentEvent
from .services import ledger_lock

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
    audit(user, "accounting.ias10.event.upsert", f"SubsequentEvent:{obj.id}")
    return obj


@transaction.atomic
def resolve_subsequent_event(event_id: int, user):
    ledger = ledger_lock()
    ev = SubsequentEvent.objects.select_related("period").get(pk=event_id, ledger=ledger)
    if ev.status == SubsequentEvent.STATUS_RESOLVED:
        return ev

    entry = None
    if ev.event_type == SubsequentEvent.TYPE_ADJUSTING and ev.financial_impact_base != ZERO:
        exp_acc = Account.objects.filter(ledger=ledger, detail=True, kind="expense").order_by("code").first()
        liab_acc = Account.objects.filter(ledger=ledger, detail=True, kind="liability").order_by("code").first()
        if exp_acc and liab_acc and exp_acc.id != liab_acc.id:
            entry = Entry.objects.create(
                ledger=ledger,
                period=ev.period,
                date=ev.period.end,
                description=f"IAS 10 Adjusting Subsequent Event: {ev.title} ({ev.code})",
                kind="adjustment",
                created_by=getattr(user, "username", "") or "system",
                posted_by=getattr(user, "username", "") or "system",
                posted_at=timezone.now(),
            )
            amt = _q2(ev.financial_impact_base)
            Line.objects.create(entry=entry, account=exp_acc, amount=amt)
            Line.objects.create(entry=entry, account=liab_acc, amount=-amt)

    ev.status = SubsequentEvent.STATUS_RESOLVED
    ev.entry = entry
    ev.resolved_by = getattr(user, "username", "") or "system"
    ev.resolved_at = timezone.now()
    ev.save(update_fields=["status", "entry", "resolved_by", "resolved_at"])
    audit(user, "accounting.ias10.event.resolve", f"SubsequentEvent:{ev.id}")
    return ev
