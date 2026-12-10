from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from backbone.access import audit
from assets.models import Asset
from .models import (
    Account,
    CashGeneratingUnit,
    ImpairmentTestLine,
    ImpairmentTestRun,
    Period,
)
from .engine_base import FinancialEngine
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _ensure_ias36_accounts(ledger):
    specs = [
        ("IMPAIRMENT-LOSS", "Impairment Loss on Non-Current Assets (IAS 36)", "expense"),
        ("ACCUM-IMPAIRMENT", "Accumulated Impairment Losses (IAS 36)", "asset"),
        ("IMPAIRMENT-REVERSAL", "Reversal of Impairment Loss (IAS 36)", "income"),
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
def upsert_cgu(
    *,
    ledger_id: int,
    code: str,
    name: str,
    user,
    site_id=None,
    discount_rate="0.1000",
    has_impairment_indicator: bool = True,
    active: bool = True,
    notes: str = "",
):
    ledger = ledger_lock()
    cgu, _ = CashGeneratingUnit.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "site_id": site_id,
            "name": name,
            "discount_rate": Decimal(str(discount_rate)),
            "has_impairment_indicator": bool(has_impairment_indicator),
            "active": bool(active),
            "notes": notes,
        },
    )
    audit(user, "accounting.ias36.cgu", f"CashGeneratingUnit:{cgu.id}")
    return cgu


def _prior_accumulated_impairment(ledger, asset=None, cgu=None, before_date=None) -> Decimal:
    qs = ImpairmentTestLine.objects.filter(
        run__ledger=ledger,
        run__status=ImpairmentTestRun.STATUS_POSTED,
    )
    if before_date is not None:
        qs = qs.filter(run__as_of_date__lt=before_date)
    if asset is not None:
        qs = qs.filter(asset=asset)
    elif cgu is not None:
        qs = qs.filter(cgu=cgu, asset__isnull=True)
    else:
        return ZERO
    agg = qs.aggregate(
        losses=Sum("impairment_loss_base"),
        reversals=Sum("impairment_reversal_base"),
    )
    net = (agg["losses"] or ZERO) - (agg["reversals"] or ZERO)
    return net if net > ZERO else ZERO


@transaction.atomic
def execute_period_impairment_run(ledger_id: int, period: Period, assessments: list, user):
    """
    IAS 36 Impairment Assessment & Reversal Run.
    Each item in assessments supports:
      - asset_id (optional) / cgu_id (optional)
      - fair_value_less_costs_base
      - value_in_use_base
      - carrying_amount_base (optional override if CGU-level without single asset)
      - depreciated_historical_cap_base (optional IAS 36.114 ceiling)
    """
    ledger = ledger_lock()
    existing = FinancialEngine.lock_records(ImpairmentTestRun.objects).filter(
        ledger=ledger, period=period, status=ImpairmentTestRun.STATUS_POSTED
    ).first()
    if existing is not None:
        return existing

    accounts = _ensure_ias36_accounts(ledger)
    run, _ = ImpairmentTestRun.objects.get_or_create(
        ledger=ledger,
        period=period,
        defaults={"as_of_date": period.end, "status": ImpairmentTestRun.STATUS_DRAFT},
    )
    run.lines.all().delete()

    total_loss = ZERO
    total_reversal = ZERO

    for item in assessments:
        asset = Asset.objects.filter(pk=item["asset_id"]).first() if item.get("asset_id") else None
        cgu = CashGeneratingUnit.objects.filter(pk=item["cgu_id"], ledger=ledger).first() if item.get("cgu_id") else None

        prior_imp = _prior_accumulated_impairment(ledger, asset=asset, cgu=cgu, before_date=period.end)

        if asset is not None:
            hist_cost = _q2(asset.base_purchase_cost or asset.purchase_cost or ZERO)
            accum_depr = _q2(asset.accumulated_depreciation or ZERO)
            depreciated_hist_cap = _q2(item.get("depreciated_historical_cap_base", max(ZERO, hist_cost - accum_depr)))
            carrying = max(ZERO, depreciated_hist_cap - prior_imp)
        else:
            carrying = _q2(item.get("carrying_amount_base", ZERO))
            depreciated_hist_cap = _q2(item.get("depreciated_historical_cap_base", carrying + prior_imp))

        fvlcd = _q2(item.get("fair_value_less_costs_base", ZERO))
        viu = _q2(item.get("value_in_use_base", ZERO))
        recoverable = max(fvlcd, viu)

        loss = ZERO
        reversal = ZERO
        if recoverable < carrying:
            loss = _q2(carrying - recoverable)
        elif recoverable > carrying and prior_imp > ZERO:
            max_allowed_carrying = max(carrying, depreciated_hist_cap)
            target_carrying = min(recoverable, max_allowed_carrying)
            reversal = min(prior_imp, max(ZERO, _q2(target_carrying - carrying)))

        ImpairmentTestLine.objects.create(
            run=run,
            cgu=cgu,
            asset=asset,
            carrying_amount_base=carrying,
            prior_accumulated_impairment_base=prior_imp,
            fair_value_less_costs_base=fvlcd,
            value_in_use_base=viu,
            recoverable_amount_base=recoverable,
            impairment_loss_base=loss,
            impairment_reversal_base=reversal,
            depreciated_historical_cap_base=depreciated_hist_cap,
        )
        total_loss = _q2(total_loss + loss)
        total_reversal = _q2(total_reversal + reversal)

    gl_lines = []
    if total_loss > ZERO:
        gl_lines.append((accounts["IMPAIRMENT-LOSS"], total_loss, None, None))
        gl_lines.append((accounts["ACCUM-IMPAIRMENT"], -total_loss, None, None))
    if total_reversal > ZERO:
        gl_lines.append((accounts["ACCUM-IMPAIRMENT"], total_reversal, None, None))
        gl_lines.append((accounts["IMPAIRMENT-REVERSAL"], -total_reversal, None, None))

    entry = None
    if gl_lines:
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"IAS 36 Impairment Test Run ({period.start}..{period.end})",
            "ias36_impairment",
            gl_lines,
        )

    run.as_of_date = period.end
    run.status = ImpairmentTestRun.STATUS_POSTED
    run.total_impairment_loss_base = total_loss
    run.total_impairment_reversal_base = total_reversal
    run.entry = entry
    run.posted_by = getattr(user, "username", "") or "system"
    run.posted_at = timezone.now()
    run.save()

    audit(user, "accounting.ias36.run", f"ImpairmentTestRun:{run.id}")
    return run
