from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from backbone.access import audit
from backbone.http import Problem
from .models import Account, BiologicalAsset, BiologicalAssetValuationRun, Entry, Line, Period
from .services import ledger_lock, require_postable

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


@transaction.atomic
def upsert_biological_asset(
    *,
    ledger_id: int,
    code: str,
    name: str,
    acquisition_date,
    carrying_amount_base,
    fair_value_less_costs_to_sell_base,
    user,
    category: str = BiologicalAsset.CATEGORY_CROPS,
    quantity="1.00",
    status: str = BiologicalAsset.STATUS_ACTIVE,
    notes: str = "",
):
    ledger = ledger_lock()
    obj, _ = BiologicalAsset.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "name": name,
            "category": category,
            "acquisition_date": acquisition_date,
            "quantity": _q2(quantity),
            "carrying_amount_base": _q2(carrying_amount_base),
            "fair_value_less_costs_to_sell_base": _q2(fair_value_less_costs_to_sell_base),
            "status": status,
            "notes": notes,
        },
    )
    audit(user, "accounting.ias41.asset.upsert", f"BiologicalAsset:{obj.id}")
    return obj


def preview_period_biological_assets(ledger, period: Period):
    assets = BiologicalAsset.objects.filter(
        ledger=ledger,
        status=BiologicalAsset.STATUS_ACTIVE,
        acquisition_date__lte=period.end,
    ).order_by("code", "id")

    total_gain_loss = ZERO
    breakdown = []
    for a in assets:
        delta = _q2(a.fair_value_less_costs_to_sell_base - a.carrying_amount_base)
        total_gain_loss = _q2(total_gain_loss + delta)
        breakdown.append({
            "id": a.id,
            "code": a.code,
            "name": a.name,
            "category": a.category,
            "carrying_amount_base": f"{a.carrying_amount_base:.2f}",
            "fair_value_less_costs_to_sell_base": f"{a.fair_value_less_costs_to_sell_base:.2f}",
            "fv_gain_loss_base": f"{delta:.2f}",
        })

    existing = BiologicalAssetValuationRun.objects.filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "assets_count": len(breakdown),
        "total_fv_gain_loss_base": f"{total_gain_loss:.2f}",
        "assets": breakdown,
        "existing_run": {"id": existing.id, "status": existing.status} if existing else None,
    }


@transaction.atomic
def execute_period_biological_assets_run(ledger_id: int, period: Period, user, reason: str | None = None):
    ledger = ledger_lock()
    existing = BiologicalAssetValuationRun.objects.filter(
        ledger=ledger, period=period, status=BiologicalAssetValuationRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    preview = preview_period_biological_assets(ledger, period)
    total_delta = Decimal(preview["total_fv_gain_loss_base"])
    guard = require_postable(total_delta, allow_zero=True, reason_if_zero=reason)

    entry = None
    audit_reason = ""
    if guard["action"] == "requires_entry":
        asset_acc = Account.objects.filter(ledger=ledger, detail=True, kind="asset").order_by("code").first()
        if not asset_acc:
            raise Problem("finance_missing_required_account", 409)
        inc_acc = (
            Account.objects.filter(ledger=ledger, detail=True, kind__in=("revenue", "income"))
            .exclude(id=asset_acc.id)
            .order_by("code")
            .first()
        )
        if not inc_acc:
            raise Problem("finance_missing_required_account", 409)

        entry = Entry.objects.create(
            ledger=ledger,
            period=period,
            date=period.end,
            description=f"IAS 41 Biological Assets Fair Value Re-measurement ({period.start}..{period.end})",
            kind="adjustment",
            created_by=getattr(user, "username", "") or "system",
            posted_by=getattr(user, "username", "") or "system",
            posted_at=timezone.now(),
        )
        Line.objects.create(entry=entry, account=asset_acc, amount=total_delta)
        Line.objects.create(entry=entry, account=inc_acc, amount=-total_delta)
    else:
        audit_reason = guard["reason"]

    for row in preview["assets"]:
        a = BiologicalAsset.objects.get(pk=row["id"])
        a.carrying_amount_base = Decimal(row["fair_value_less_costs_to_sell_base"])
        a.save(update_fields=["carrying_amount_base"])

    run, _ = BiologicalAssetValuationRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": BiologicalAssetValuationRun.STATUS_POSTED,
            "total_fv_gain_loss_base": total_delta,
            "asset_breakdown": preview["assets"],
            "entry": entry,
            "audit_reason": audit_reason,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ias41.run", f"BiologicalAssetValuationRun:{run.id}")
    return run
