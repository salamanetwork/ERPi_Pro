from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from backbone.access import audit
from .models import (
    Account,
    GovernmentGrant,
    GovernmentGrantAmortizationRun,
    Period,
)
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _ensure_ias20_accounts(ledger):
    specs = [
        ("DEFERRED-GRANT-INCOME", "Deferred Government Grant Income (IAS 20)", "liability"),
        ("GRANT-INCOME", "Government Grant Income Recognized (IAS 20)", "income"),
    ]
    accounts = {}
    for code, name, kind in specs:
        acc, _ = Account.objects.get_or_create(
            ledger=ledger,
            code=code,
            defaults={"name": name, "kind": kind, "detail": True},
        )
        accounts[code] = acc
    return accounts


@transaction.atomic
def create_government_grant(
    *,
    ledger_id: int,
    code: str,
    title: str,
    grant_amount_base,
    grant_date,
    user,
    site_id=None,
    asset_id=None,
    grant_type: str = GovernmentGrant.TYPE_ASSET,
    useful_life_months: int = 60,
    conditions_met: bool = True,
    notes: str = "",
):
    ledger = ledger_lock()
    grant, _ = GovernmentGrant.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "site_id": site_id,
            "asset_id": asset_id,
            "title": title,
            "grant_type": grant_type,
            "grant_amount_base": _q2(grant_amount_base),
            "useful_life_months": max(1, int(useful_life_months)),
            "grant_date": grant_date,
            "conditions_met": bool(conditions_met),
            "status": GovernmentGrant.STATUS_ACTIVE,
            "notes": notes,
        },
    )
    audit(user, "accounting.ias20.grant.upsert", f"GovernmentGrant:{grant.id}")
    return grant


def preview_period_government_grants(ledger, period: Period):
    grants = GovernmentGrant.objects.filter(
        ledger=ledger,
        status=GovernmentGrant.STATUS_ACTIVE,
        grant_date__lte=period.end,
        conditions_met=True,
    ).order_by("code", "id")

    breakdown = []
    total_to_recognize = ZERO
    for g in grants:
        remaining = _q2(g.grant_amount_base - g.recognized_to_date_base)
        if remaining <= ZERO:
            continue
        if g.grant_type == GovernmentGrant.TYPE_INCOME:
            period_amt = remaining
        else:
            monthly = _q2(g.grant_amount_base / Decimal(max(1, g.useful_life_months)))
            period_amt = min(remaining, monthly)
        total_to_recognize = _q2(total_to_recognize + period_amt)
        breakdown.append({
            "grant_id": g.id,
            "code": g.code,
            "title": g.title,
            "grant_type": g.grant_type,
            "grant_amount_base": f"{g.grant_amount_base:.2f}",
            "recognized_before_base": f"{g.recognized_to_date_base:.2f}",
            "period_recognition_base": f"{period_amt:.2f}",
            "remaining_after_base": f"{_q2(remaining - period_amt):.2f}",
        })

    existing = GovernmentGrantAmortizationRun.objects.filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "grants": breakdown,
        "total_recognized_base": f"{total_to_recognize:.2f}",
        "existing_run": {
            "id": existing.id,
            "status": existing.status,
            "total_recognized_base": f"{existing.total_recognized_base:.2f}",
            "entry_id": existing.entry_id,
        } if existing else None,
    }


@transaction.atomic
def execute_period_government_grants_run(ledger_id: int, period: Period, user):
    ledger = ledger_lock()
    existing = GovernmentGrantAmortizationRun.objects.filter(
        ledger=ledger, period=period, status=GovernmentGrantAmortizationRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    accounts = _ensure_ias20_accounts(ledger)
    preview = preview_period_government_grants(ledger, period)
    total_rec = Decimal(preview["total_recognized_base"])

    entry = None
    if total_rec > ZERO:
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"IAS 20 Government Grant Recognition ({period.start}..{period.end})",
            "ias20_grant",
            [
                (accounts["DEFERRED-GRANT-INCOME"], total_rec, None, None),
                (accounts["GRANT-INCOME"], -total_rec, None, None),
            ],
        )

    for row in preview["grants"]:
        g = GovernmentGrant.objects.select_for_update().get(pk=row["grant_id"])
        rec_amt = Decimal(row["period_recognition_base"])
        g.recognized_to_date_base = _q2(g.recognized_to_date_base + rec_amt)
        if g.recognized_to_date_base >= g.grant_amount_base:
            g.status = GovernmentGrant.STATUS_COMPLETED
        g.save(update_fields=["recognized_to_date_base", "status"])

    run, _ = GovernmentGrantAmortizationRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": GovernmentGrantAmortizationRun.STATUS_POSTED,
            "total_recognized_base": total_rec,
            "grant_breakdown": preview["grants"],
            "entry": entry,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ias20.run", f"GovernmentGrantAmortizationRun:{run.id}")
    return run
