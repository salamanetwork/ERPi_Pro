from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from backbone.access import audit
from backbone.http import Problem
from .models import FairValueMeasurement
from .services import ledger_lock

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val) -> Decimal:
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


@transaction.atomic
def upsert_fair_value_measurement(
    *,
    ledger_id: int,
    code: str,
    instrument_name: str,
    hierarchy_level: str,
    measurement_date: date,
    user,
    account_id: int | None = None,
    valuation_technique: str = "market_approach",
    unobservable_inputs_note: str = "",
    opening_fair_value_base="0.00",
    unrealized_gain_loss_base="0.00",
    additions_base="0.00",
    disposals_base="0.00",
    transfers_in_base="0.00",
    transfers_out_base="0.00",
    closing_fair_value_base=None,
    recurring: bool = True,
):
    if hierarchy_level not in {
        FairValueMeasurement.LEVEL_1,
        FairValueMeasurement.LEVEL_2,
        FairValueMeasurement.LEVEL_3,
    }:
        raise Problem("ifrs13_invalid_hierarchy_level", 400, field="hierarchy_level")

    if hierarchy_level == FairValueMeasurement.LEVEL_3 and not (unobservable_inputs_note or "").strip():
        raise Problem("ifrs13_level3_requires_unobservable_inputs_note", 409, field="unobservable_inputs_note")

    ledger = ledger_lock()
    opening = _q2(opening_fair_value_base)
    gain_loss = _q2(unrealized_gain_loss_base)
    additions = _q2(additions_base)
    disposals = _q2(disposals_base)
    t_in = _q2(transfers_in_base)
    t_out = _q2(transfers_out_base)

    computed_closing = _q2(opening + gain_loss + additions - disposals + t_in - t_out)
    if closing_fair_value_base is not None:
        closing = _q2(closing_fair_value_base)
        if closing != computed_closing:
            raise Problem(
                "ifrs13_reconciliation_mismatch",
                409,
                detail=f"Expected closing {computed_closing}, got {closing}",
            )
    else:
        closing = computed_closing

    obj, _ = FairValueMeasurement.objects.update_or_create(
        ledger=ledger,
        code=code.strip(),
        measurement_date=measurement_date,
        defaults={
            "account_id": account_id,
            "instrument_name": instrument_name.strip(),
            "hierarchy_level": hierarchy_level,
            "valuation_technique": valuation_technique.strip() or "market_approach",
            "unobservable_inputs_note": unobservable_inputs_note.strip(),
            "opening_fair_value_base": opening,
            "unrealized_gain_loss_base": gain_loss,
            "additions_base": additions,
            "disposals_base": disposals,
            "transfers_in_base": t_in,
            "transfers_out_base": t_out,
            "closing_fair_value_base": closing,
            "recurring": bool(recurring),
        },
    )
    audit(user, "accounting.ifrs13.upsert", f"FairValueMeasurement:{obj.id}")
    return obj


def build_ifrs13_fair_value_report(ledger, *, as_of: date) -> dict:
    """IFRS 13 Fair Value Hierarchy (Levels 1, 2, 3) & Level 3 Roll-Forward Disclosure."""
    qs = FairValueMeasurement.objects.filter(
        ledger=ledger,
        measurement_date__lte=as_of,
    ).order_by("hierarchy_level", "code", "-measurement_date", "-id")

    latest_by_code = {}
    for item in qs:
        if item.code not in latest_by_code:
            latest_by_code[item.code] = item

    levels = {
        FairValueMeasurement.LEVEL_1: {"total_closing": ZERO, "items": []},
        FairValueMeasurement.LEVEL_2: {"total_closing": ZERO, "items": []},
        FairValueMeasurement.LEVEL_3: {"total_closing": ZERO, "items": []},
    }

    l3_open = ZERO
    l3_gain_loss = ZERO
    l3_add = ZERO
    l3_disp = ZERO
    l3_tin = ZERO
    l3_tout = ZERO
    l3_close = ZERO

    for item in latest_by_code.values():
        lvl = item.hierarchy_level
        levels[lvl]["total_closing"] = _q2(levels[lvl]["total_closing"] + item.closing_fair_value_base)
        levels[lvl]["items"].append({
            "id": item.pk,
            "code": item.code,
            "instrument_name": item.instrument_name,
            "account_id": item.account_id,
            "hierarchy_level": lvl,
            "measurement_date": item.measurement_date.isoformat(),
            "valuation_technique": item.valuation_technique,
            "unobservable_inputs_note": item.unobservable_inputs_note,
            "closing_fair_value_base": str(_q2(item.closing_fair_value_base)),
            "recurring": item.recurring,
        })
        if lvl == FairValueMeasurement.LEVEL_3:
            l3_open = _q2(l3_open + item.opening_fair_value_base)
            l3_gain_loss = _q2(l3_gain_loss + item.unrealized_gain_loss_base)
            l3_add = _q2(l3_add + item.additions_base)
            l3_disp = _q2(l3_disp + item.disposals_base)
            l3_tin = _q2(l3_tin + item.transfers_in_base)
            l3_tout = _q2(l3_tout + item.transfers_out_base)
            l3_close = _q2(l3_close + item.closing_fair_value_base)

    grand_total = _q2(sum(v["total_closing"] for v in levels.values()))

    return {
        "standard": "IFRS 13",
        "as_of": as_of.isoformat(),
        "currency": ledger.currency,
        "total_fair_value_base": str(grand_total),
        "hierarchy": {
            lvl: {
                "total_closing_base": str(data["total_closing"]),
                "count": len(data["items"]),
                "items": data["items"],
            }
            for lvl, data in levels.items()
        },
        "level_3_reconciliation": {
            "opening_fair_value_base": str(l3_open),
            "unrealized_gain_loss_base": str(l3_gain_loss),
            "additions_base": str(l3_add),
            "disposals_base": str(l3_disp),
            "transfers_in_base": str(l3_tin),
            "transfers_out_base": str(l3_tout),
            "closing_fair_value_base": str(l3_close),
        },
    }
