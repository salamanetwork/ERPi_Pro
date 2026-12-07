from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from accounting.models import Account, Ledger, Line, Period
from accounting.services import ledger_lock, period_for, posted_entry
from backbone.access import audit
from backbone.http import Problem
from .models import InventoryCostLayer, InventoryNRVValuationLine, InventoryNRVValuationRun, Item

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")
Q4 = Decimal("0.0001")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _q4(val):
    return Decimal(val).quantize(Q4, rounding=ROUND_HALF_UP)


def _ensure_nrv_accounts(ledger):
    specs = [
        ("INV-NRV-ALLOWANCE", "Inventory NRV Allowance (IAS 2)", "asset"),
        ("INV-NRV-WRITEDOWN", "Inventory NRV Write-Down / (Reversal) (IAS 2)", "expense"),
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


def record_cost_layer(site, item, receipt_date, qty, unit_cost_base, source_ref="", currency="AED"):
    qty_d = _q4(qty)
    cost_d = _q4(unit_cost_base)
    if qty_d <= Decimal("0.0000") or cost_d < Decimal("0.0000"):
        raise Problem("inventory_invalid_cost_layer", 400)
    return InventoryCostLayer.objects.create(
        site=site,
        item=item,
        receipt_date=receipt_date,
        source_ref=source_ref,
        qty_received=qty_d,
        qty_remaining=qty_d,
        unit_cost_base=cost_d,
        currency=currency,
    )


@transaction.atomic
def consume_cost_layers(site, item, qty, method="FIFO"):
    """Consume inventory cost layers using FIFO or AVCO (IAS 2.25-27) and return total COGS in base currency."""
    needed = _q4(qty)
    if needed <= Decimal("0.0000"):
        raise Problem("inventory_invalid_consumption_qty", 400)

    layers = list(
        InventoryCostLayer.objects.select_for_update()
        .filter(site=site, item=item, qty_remaining__gt=Decimal("0.0000"))
        .order_by("receipt_date", "id")
    )
    total_avail = sum((l.qty_remaining for l in layers), Decimal("0.0000"))
    if total_avail < needed:
        raise Problem("inventory_insufficient_cost_layers", 409)

    if method == InventoryNRVValuationRun.METHOD_AVCO:
        total_val = sum((l.qty_remaining * l.unit_cost_base for l in layers), Decimal("0.0000"))
        avco_unit = _q4(total_val / total_avail)
        cogs_base = _q2(needed * avco_unit)
        rem_to_deduct = needed
        for layer in layers:
            if rem_to_deduct <= Decimal("0.0000"):
                break
            take = min(layer.qty_remaining, rem_to_deduct)
            layer.qty_remaining = _q4(layer.qty_remaining - take)
            layer.save(update_fields=["qty_remaining"])
            rem_to_deduct = _q4(rem_to_deduct - take)
        return cogs_base

    # Default: FIFO
    cogs_accum = Decimal("0.0000")
    rem_to_deduct = needed
    for layer in layers:
        if rem_to_deduct <= Decimal("0.0000"):
            break
        take = min(layer.qty_remaining, rem_to_deduct)
        cogs_accum += take * layer.unit_cost_base
        layer.qty_remaining = _q4(layer.qty_remaining - take)
        layer.save(update_fields=["qty_remaining"])
        rem_to_deduct = _q4(rem_to_deduct - take)
    return _q2(cogs_accum)


def _current_nrv_allowance(ledger, as_of_date):
    agg = (
        Line.objects.filter(
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=as_of_date,
            account__code="INV-NRV-ALLOWANCE",
        ).aggregate(total=Sum("amount"))["total"]
        or ZERO
    )
    # Contra-asset holds credit (negative) balance in GL; return positive allowance magnitude
    val = _q2(-Decimal(agg))
    return val if val > ZERO else ZERO


def preview_period_nrv(ledger, period, site_id=None, nrv_overrides=None, method="AVCO"):
    """Compute IAS 2.9-33 Lower of Cost or NRV valuation across remaining cost layers."""
    nrv_overrides = nrv_overrides or {}
    qs = InventoryCostLayer.objects.filter(
        receipt_date__lte=period.end,
        qty_remaining__gt=Decimal("0.0000"),
    ).select_related("item", "site")
    if site_id:
        qs = qs.filter(site_id=site_id)

    by_item = {}
    for layer in qs:
        entry = by_item.setdefault(
            layer.item_id,
            {"item": layer.item, "qty": Decimal("0.0000"), "cost_total": Decimal("0.0000")},
        )
        entry["qty"] += layer.qty_remaining
        entry["cost_total"] += layer.qty_remaining * layer.unit_cost_base

    total_carrying = ZERO
    total_nrv = ZERO
    required_allowance = ZERO
    breakdown = []

    for item_id, data in sorted(by_item.items(), key=lambda kv: kv[1]["item"].code):
        item = data["item"]
        qty = _q4(data["qty"])
        carrying = _q2(data["cost_total"])
        unit_cost = _q4(carrying / qty) if qty > Decimal("0.0000") else Decimal("0.0000")

        ov = nrv_overrides.get(str(item_id)) or nrv_overrides.get(item.code) or {}
        est_sell = _q4(ov.get("estimated_selling_price", item.default_price or unit_cost))
        sell_cost = _q4(ov.get("selling_costs", "0.0000"))
        nrv_unit = _q4(max(Decimal("0.0000"), est_sell - sell_cost))
        line_nrv = _q2(qty * nrv_unit)
        writedown = _q2(carrying - line_nrv) if carrying > line_nrv else ZERO

        total_carrying = _q2(total_carrying + carrying)
        total_nrv = _q2(total_nrv + line_nrv)
        required_allowance = _q2(required_allowance + writedown)

        breakdown.append({
            "item_id": item.id,
            "item_code": item.code,
            "item_name": item.name,
            "qty_on_hand": str(qty),
            "unit_cost_base": str(unit_cost),
            "carrying_cost_base": str(carrying),
            "estimated_selling_price_base": str(est_sell),
            "selling_costs_base": str(sell_cost),
            "nrv_per_unit_base": str(nrv_unit),
            "total_nrv_base": str(line_nrv),
            "writedown_base": str(writedown),
        })

    prior_allowance = _current_nrv_allowance(ledger, period.end)
    net_movement = _q2(required_allowance - prior_allowance)

    return {
        "ledger_id": ledger.id,
        "period_id": period.id,
        "as_of_date": str(period.end),
        "valuation_method": method,
        "total_carrying_cost_base": str(total_carrying),
        "total_nrv_base": str(total_nrv),
        "required_allowance_base": str(required_allowance),
        "prior_allowance_base": str(prior_allowance),
        "net_writedown_movement_base": str(net_movement),
        "lines": breakdown,
    }


@transaction.atomic
def execute_period_nrv_run(ledger_id, period_id, user, site_id=None, nrv_overrides=None, method="AVCO"):
    ledger_lock()
    ledger = Ledger.objects.get(pk=ledger_id)
    period = Period.objects.get(pk=period_id, ledger=ledger)
    if period.closed_at is not None:
        raise Problem("finance_period_locked", 409)
    if InventoryNRVValuationRun.objects.filter(ledger=ledger, period=period, status=InventoryNRVValuationRun.STATUS_POSTED).exists():
        raise Problem("inventory_nrv_already_posted", 409)

    calc = preview_period_nrv(ledger, period, site_id=site_id, nrv_overrides=nrv_overrides, method=method)
    net_mov = Decimal(calc["net_writedown_movement_base"])
    accounts = _ensure_nrv_accounts(ledger)

    entry = None
    if net_mov != ZERO:
        # Positive movement = additional write-down (Dr Expense, Cr Contra-Asset Allowance)
        # Negative movement = IAS 2.33 reversal up to original cost (Dr Allowance, Cr Expense)
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"IAS 2 Inventory NRV Valuation ({period.start})",
            "ias2_nrv",
            [
                (accounts["INV-NRV-WRITEDOWN"], net_mov, None, None),
                (accounts["INV-NRV-ALLOWANCE"], -net_mov, None, None),
            ],
        )

    run, _ = InventoryNRVValuationRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "site_id": site_id,
            "as_of_date": period.end,
            "valuation_method": method,
            "status": InventoryNRVValuationRun.STATUS_POSTED,
            "total_carrying_cost_base": Decimal(calc["total_carrying_cost_base"]),
            "total_nrv_base": Decimal(calc["total_nrv_base"]),
            "required_allowance_base": Decimal(calc["required_allowance_base"]),
            "prior_allowance_base": Decimal(calc["prior_allowance_base"]),
            "net_writedown_movement_base": net_mov,
            "entry": entry,
            "posted_by": getattr(user, "username", str(user)),
            "posted_at": timezone.now(),
        },
    )
    run.lines.all().delete()
    for ln in calc["lines"]:
        InventoryNRVValuationLine.objects.create(
            run=run,
            item_id=ln["item_id"],
            qty_on_hand=Decimal(ln["qty_on_hand"]),
            unit_cost_base=Decimal(ln["unit_cost_base"]),
            carrying_cost_base=Decimal(ln["carrying_cost_base"]),
            estimated_selling_price_base=Decimal(ln["estimated_selling_price_base"]),
            selling_costs_base=Decimal(ln["selling_costs_base"]),
            nrv_per_unit_base=Decimal(ln["nrv_per_unit_base"]),
            total_nrv_base=Decimal(ln["total_nrv_base"]),
            writedown_base=Decimal(ln["writedown_base"]),
        )

    audit(user, "inventory.nrv_run.posted", f"InventoryNRVValuationRun:{run.id}")
    return run
