from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from backbone.access import audit
from .models import (
    Account,
    InvestmentProperty,
    InvestmentPropertyValuationRun,
    Period,
)
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _ensure_ias40_accounts(ledger):
    specs = [
        ("INVESTMENT-PROPERTY", "Investment Property (IAS 40)", "asset"),
        ("INV-PROP-FV-GAIN", "Fair Value Gain on Investment Property (IAS 40.35)", "income"),
        ("INV-PROP-FV-LOSS", "Fair Value Loss on Investment Property (IAS 40.35)", "expense"),
        ("INV-PROP-DEPR-EXP", "Depreciation on Cost-Model Investment Property (IAS 40.56)", "expense"),
        ("INV-PROP-ACCUM-DEPR", "Accumulated Depreciation - Investment Property", "asset"),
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
def upsert_investment_property(
    *,
    ledger_id: int,
    code: str,
    name: str,
    acquisition_date,
    initial_cost_base,
    latest_fair_value_base,
    user,
    site_id=None,
    measurement_model: str = InvestmentProperty.MODEL_FAIR_VALUE,
    carrying_amount_base=None,
    useful_life_months: int = 240,
    notes: str = "",
):
    ledger = ledger_lock()
    cost = _q2(initial_cost_base)
    carrying = _q2(carrying_amount_base) if carrying_amount_base is not None else cost
    fv = _q2(latest_fair_value_base)
    prop, _ = InvestmentProperty.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "site_id": site_id,
            "name": name,
            "measurement_model": measurement_model,
            "acquisition_date": acquisition_date,
            "initial_cost_base": cost,
            "carrying_amount_base": carrying,
            "latest_fair_value_base": fv,
            "useful_life_months": max(1, int(useful_life_months)),
            "status": InvestmentProperty.STATUS_ACTIVE,
            "notes": notes,
        },
    )
    audit(user, "accounting.ias40.property.upsert", f"InvestmentProperty:{prop.id}")
    return prop


def preview_period_investment_properties(ledger, period: Period):
    props = InvestmentProperty.objects.filter(
        ledger=ledger,
        status=InvestmentProperty.STATUS_ACTIVE,
        acquisition_date__lte=period.end,
    ).order_by("code", "id")

    breakdown = []
    total_gain = ZERO
    total_loss = ZERO
    total_depr = ZERO

    for p in props:
        gain = ZERO
        loss = ZERO
        depr = ZERO
        new_carrying = p.carrying_amount_base
        if p.measurement_model == InvestmentProperty.MODEL_FAIR_VALUE:
            delta = _q2(p.latest_fair_value_base - p.carrying_amount_base)
            if delta > ZERO:
                gain = delta
            elif delta < ZERO:
                loss = abs(delta)
            new_carrying = p.latest_fair_value_base
        else:
            monthly = _q2(p.initial_cost_base / Decimal(max(1, p.useful_life_months)))
            depr = min(p.carrying_amount_base, monthly)
            new_carrying = _q2(p.carrying_amount_base - depr)

        total_gain = _q2(total_gain + gain)
        total_loss = _q2(total_loss + loss)
        total_depr = _q2(total_depr + depr)
        breakdown.append({
            "property_id": p.id,
            "code": p.code,
            "name": p.name,
            "measurement_model": p.measurement_model,
            "carrying_before_base": f"{p.carrying_amount_base:.2f}",
            "latest_fair_value_base": f"{p.latest_fair_value_base:.2f}",
            "fv_gain_base": f"{gain:.2f}",
            "fv_loss_base": f"{loss:.2f}",
            "cost_depreciation_base": f"{depr:.2f}",
            "carrying_after_base": f"{new_carrying:.2f}",
        })

    existing = InvestmentPropertyValuationRun.objects.filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "properties": breakdown,
        "total_fv_gain_base": f"{total_gain:.2f}",
        "total_fv_loss_base": f"{total_loss:.2f}",
        "total_cost_depreciation_base": f"{total_depr:.2f}",
        "existing_run": {
            "id": existing.id,
            "status": existing.status,
            "total_fv_gain_base": f"{existing.total_fv_gain_base:.2f}",
            "total_fv_loss_base": f"{existing.total_fv_loss_base:.2f}",
            "total_cost_depreciation_base": f"{existing.total_cost_depreciation_base:.2f}",
            "entry_id": existing.entry_id,
        } if existing else None,
    }


@transaction.atomic
def execute_period_investment_properties_run(ledger_id: int, period: Period, user):
    ledger = ledger_lock()
    existing = InvestmentPropertyValuationRun.objects.filter(
        ledger=ledger, period=period, status=InvestmentPropertyValuationRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    accounts = _ensure_ias40_accounts(ledger)
    preview = preview_period_investment_properties(ledger, period)
    total_gain = Decimal(preview["total_fv_gain_base"])
    total_loss = Decimal(preview["total_fv_loss_base"])
    total_depr = Decimal(preview["total_cost_depreciation_base"])

    gl_lines = []
    if total_gain > ZERO:
        gl_lines.append((accounts["INVESTMENT-PROPERTY"], total_gain, None, None))
        gl_lines.append((accounts["INV-PROP-FV-GAIN"], -total_gain, None, None))
    if total_loss > ZERO:
        gl_lines.append((accounts["INV-PROP-FV-LOSS"], total_loss, None, None))
        gl_lines.append((accounts["INVESTMENT-PROPERTY"], -total_loss, None, None))
    if total_depr > ZERO:
        gl_lines.append((accounts["INV-PROP-DEPR-EXP"], total_depr, None, None))
        gl_lines.append((accounts["INV-PROP-ACCUM-DEPR"], -total_depr, None, None))

    entry = None
    if gl_lines:
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"IAS 40 Investment Property Valuation ({period.start}..{period.end})",
            "ias40_inv_prop",
            gl_lines,
        )

    for row in preview["properties"]:
        p = InvestmentProperty.objects.select_for_update().get(pk=row["property_id"])
        p.carrying_amount_base = Decimal(row["carrying_after_base"])
        p.save(update_fields=["carrying_amount_base"])

    run, _ = InvestmentPropertyValuationRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": InvestmentPropertyValuationRun.STATUS_POSTED,
            "total_fv_gain_base": total_gain,
            "total_fv_loss_base": total_loss,
            "total_cost_depreciation_base": total_depr,
            "property_breakdown": preview["properties"],
            "entry": entry,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ias40.run", f"InvestmentPropertyValuationRun:{run.id}")
    return run
