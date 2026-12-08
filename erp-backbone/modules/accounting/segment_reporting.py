from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.db.models import Sum
from backbone.access import audit
from .models import Line, OperatingSegment, Period
from .services import ledger_lock

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


@transaction.atomic
def upsert_operating_segment(
    *,
    ledger_id: int,
    code: str,
    name: str,
    user,
    segment_type: str = OperatingSegment.TYPE_OPERATING,
    cost_center_prefix: str = "",
    allocated_assets_base="0.00",
    allocated_liabilities_base="0.00",
    active: bool = True,
):
    ledger = ledger_lock()
    obj, _ = OperatingSegment.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "name": name,
            "segment_type": segment_type,
            "cost_center_prefix": cost_center_prefix.strip(),
            "allocated_assets_base": _q2(allocated_assets_base),
            "allocated_liabilities_base": _q2(allocated_liabilities_base),
            "active": bool(active),
        },
    )
    audit(user, "accounting.ifrs8.segment.upsert", f"OperatingSegment:{obj.id}")
    return obj


def compute_segment_report(ledger, period: Period):
    segments = OperatingSegment.objects.filter(ledger=ledger, active=True).order_by("code", "id")
    rows = []
    total_revenue = ZERO
    total_profit = ZERO
    total_assets = ZERO

    for seg in segments:
        base_qs = Line.objects.filter(
            entry__ledger=ledger,
            entry__period=period,
            entry__posted_at__isnull=False,
        )
        if seg.cost_center_prefix:
            base_qs = base_qs.filter(cost_center__code__istartswith=seg.cost_center_prefix)
        else:
            base_qs = base_qs.none()

        rev_raw = base_qs.filter(account__kind="income").aggregate(s=Sum("amount"))["s"] or ZERO
        exp_raw = base_qs.filter(account__kind="expense").aggregate(s=Sum("amount"))["s"] or ZERO
        revenue = _q2(-rev_raw)
        expense = _q2(exp_raw)
        profit = _q2(revenue - expense)

        total_revenue = _q2(total_revenue + revenue)
        total_profit = _q2(total_profit + profit)
        total_assets = _q2(total_assets + seg.allocated_assets_base)

        rows.append({
            "id": seg.id,
            "code": seg.code,
            "name": seg.name,
            "segment_type": seg.segment_type,
            "cost_center_prefix": seg.cost_center_prefix,
            "revenue_base": f"{revenue:.2f}",
            "expense_base": f"{expense:.2f}",
            "operating_profit_base": f"{profit:.2f}",
            "allocated_assets_base": f"{seg.allocated_assets_base:.2f}",
            "allocated_liabilities_base": f"{seg.allocated_liabilities_base:.2f}",
        })

    # IFRS 8.13: 10% quantitative threshold check
    for r in rows:
        rev_share = (Decimal(r["revenue_base"]) / total_revenue * Decimal("100")) if total_revenue > ZERO else ZERO
        asset_share = (Decimal(r["allocated_assets_base"]) / total_assets * Decimal("100")) if total_assets > ZERO else ZERO
        r["reportable_10pct_threshold"] = bool(rev_share >= Decimal("10") or asset_share >= Decimal("10"))

    return {
        "period_id": period.id,
        "segments_count": len(rows),
        "total_segment_revenue_base": f"{total_revenue:.2f}",
        "total_segment_profit_base": f"{total_profit:.2f}",
        "total_segment_assets_base": f"{total_assets:.2f}",
        "segments": rows,
    }
