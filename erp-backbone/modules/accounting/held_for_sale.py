from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from backbone.access import audit
from .models import (
    Account,
    HeldForSaleAsset,
    HeldForSaleValuationRun,
    Period,
)
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _ensure_ifrs5_accounts(ledger):
    specs = [
        ("HFS-ASSET", "Non-Current Assets Held for Sale (IFRS 5)", "asset"),
        ("HFS-WRITEDOWN-LOSS", "Impairment Writedown Loss - Held for Sale (IFRS 5.20)", "expense"),
        ("HFS-REVERSAL-GAIN", "Reversal of Writedown - Held for Sale (IFRS 5.21)", "income"),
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
def classify_held_for_sale_asset(
    *,
    ledger_id: int,
    code: str,
    name: str,
    classification_date,
    initial_carrying_amount_base,
    fair_value_less_costs_to_sell_base,
    user,
    site_id=None,
    asset_id=None,
    is_discontinued_operation: bool = False,
    notes: str = "",
):
    ledger = ledger_lock()
    carrying = _q2(initial_carrying_amount_base)
    fvlcts = _q2(fair_value_less_costs_to_sell_base)
    obj, _ = HeldForSaleAsset.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "site_id": site_id,
            "asset_id": asset_id,
            "name": name,
            "classification_date": classification_date,
            "initial_carrying_amount_base": carrying,
            "current_carrying_amount_base": carrying,
            "fair_value_less_costs_to_sell_base": fvlcts,
            "is_discontinued_operation": bool(is_discontinued_operation),
            "status": HeldForSaleAsset.STATUS_HELD,
            "notes": notes,
        },
    )
    audit(user, "accounting.ifrs5.classify", f"HeldForSaleAsset:{obj.id}")
    return obj


def preview_period_held_for_sale(ledger, period: Period):
    assets = HeldForSaleAsset.objects.filter(
        ledger=ledger,
        status=HeldForSaleAsset.STATUS_HELD,
        classification_date__lte=period.end,
    ).order_by("code", "id")

    breakdown = []
    total_writedown = ZERO
    total_reversal = ZERO

    for a in assets:
        writedown = ZERO
        reversal = ZERO
        if a.fair_value_less_costs_to_sell_base < a.current_carrying_amount_base:
            writedown = _q2(a.current_carrying_amount_base - a.fair_value_less_costs_to_sell_base)
        elif a.fair_value_less_costs_to_sell_base > a.current_carrying_amount_base and a.cumulative_writedown_base > ZERO:
            potential_gain = _q2(a.fair_value_less_costs_to_sell_base - a.current_carrying_amount_base)
            reversal = min(a.cumulative_writedown_base, potential_gain)

        new_carrying = _q2(a.current_carrying_amount_base - writedown + reversal)
        total_writedown = _q2(total_writedown + writedown)
        total_reversal = _q2(total_reversal + reversal)
        breakdown.append({
            "hfs_id": a.id,
            "code": a.code,
            "name": a.name,
            "is_discontinued_operation": a.is_discontinued_operation,
            "carrying_before_base": f"{a.current_carrying_amount_base:.2f}",
            "fvlcts_base": f"{a.fair_value_less_costs_to_sell_base:.2f}",
            "writedown_loss_base": f"{writedown:.2f}",
            "reversal_gain_base": f"{reversal:.2f}",
            "carrying_after_base": f"{new_carrying:.2f}",
        })

    existing = HeldForSaleValuationRun.objects.filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "assets": breakdown,
        "total_writedown_loss_base": f"{total_writedown:.2f}",
        "total_reversal_gain_base": f"{total_reversal:.2f}",
        "existing_run": {
            "id": existing.id,
            "status": existing.status,
            "total_writedown_loss_base": f"{existing.total_writedown_loss_base:.2f}",
            "total_reversal_gain_base": f"{existing.total_reversal_gain_base:.2f}",
            "entry_id": existing.entry_id,
        } if existing else None,
    }


@transaction.atomic
def execute_period_held_for_sale_run(ledger_id: int, period: Period, user):
    ledger = ledger_lock()
    existing = HeldForSaleValuationRun.objects.filter(
        ledger=ledger, period=period, status=HeldForSaleValuationRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    accounts = _ensure_ifrs5_accounts(ledger)
    preview = preview_period_held_for_sale(ledger, period)
    total_wd = Decimal(preview["total_writedown_loss_base"])
    total_rev = Decimal(preview["total_reversal_gain_base"])

    gl_lines = []
    if total_wd > ZERO:
        gl_lines.append((accounts["HFS-WRITEDOWN-LOSS"], total_wd, None, None))
        gl_lines.append((accounts["HFS-ASSET"], -total_wd, None, None))
    if total_rev > ZERO:
        gl_lines.append((accounts["HFS-ASSET"], total_rev, None, None))
        gl_lines.append((accounts["HFS-REVERSAL-GAIN"], -total_rev, None, None))

    entry = None
    if gl_lines:
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"IFRS 5 Held-for-Sale Valuation ({period.start}..{period.end})",
            "ifrs5_hfs",
            gl_lines,
        )

    for row in preview["assets"]:
        a = HeldForSaleAsset.objects.select_for_update().get(pk=row["hfs_id"])
        wd = Decimal(row["writedown_loss_base"])
        rv = Decimal(row["reversal_gain_base"])
        a.current_carrying_amount_base = Decimal(row["carrying_after_base"])
        a.cumulative_writedown_base = _q2(a.cumulative_writedown_base + wd - rv)
        a.save(update_fields=["current_carrying_amount_base", "cumulative_writedown_base"])

    run, _ = HeldForSaleValuationRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": HeldForSaleValuationRun.STATUS_POSTED,
            "total_writedown_loss_base": total_wd,
            "total_reversal_gain_base": total_rev,
            "asset_breakdown": preview["assets"],
            "entry": entry,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ifrs5.run", f"HeldForSaleValuationRun:{run.id}")
    return run
