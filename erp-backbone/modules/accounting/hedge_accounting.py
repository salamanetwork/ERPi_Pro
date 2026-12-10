from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from backbone.access import audit
from .models import (
    Account,
    HedgeEffectivenessRun,
    HedgingInstrument,
    Period,
)
from .engine_base import FinancialEngine
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _ensure_ifrs9_hedge_accounts(ledger):
    specs = [
        ("DERIVATIVE-ASSET", "Derivative Financial Instruments Asset/Liability (IFRS 9)", "asset"),
        ("OCI-CASH-FLOW-HEDGE", "Cash Flow Hedge Reserve - OCI (IFRS 9.6.5.11)", "equity"),
        ("HEDGE-FV-GAIN", "Fair Value Hedge Gain (IFRS 9.6.5.8)", "income"),
        ("HEDGE-FV-LOSS", "Fair Value Hedge / Ineffectiveness Loss (IFRS 9.6.5.8)", "expense"),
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
def upsert_hedging_instrument(
    *,
    ledger_id: int,
    code: str,
    name: str,
    hedged_item_description: str,
    notional_amount_base,
    designation_date,
    maturity_date,
    user,
    site_id=None,
    hedge_type: str = HedgingInstrument.TYPE_CASH_FLOW,
    instrument_fv_change_base="0.00",
    hedged_item_fv_change_base="0.00",
    notes: str = "",
):
    ledger = ledger_lock()
    inst, _ = HedgingInstrument.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "site_id": site_id,
            "name": name,
            "hedge_type": hedge_type,
            "hedged_item_description": hedged_item_description,
            "notional_amount_base": _q2(notional_amount_base),
            "designation_date": designation_date,
            "maturity_date": maturity_date,
            "instrument_fv_change_base": _q2(instrument_fv_change_base),
            "hedged_item_fv_change_base": _q2(hedged_item_fv_change_base),
            "status": HedgingInstrument.STATUS_ACTIVE,
            "notes": notes,
        },
    )
    audit(user, "accounting.ifrs9.hedge.upsert", f"HedgingInstrument:{inst.id}")
    return inst


def preview_period_hedges(ledger, period: Period):
    instruments = HedgingInstrument.objects.filter(
        ledger=ledger,
        status=HedgingInstrument.STATUS_ACTIVE,
        designation_date__lte=period.end,
    ).order_by("code", "id")

    breakdown = []
    total_oci_net = ZERO
    total_pnl_net = ZERO

    for h in instruments:
        inst_delta = _q2(h.instrument_fv_change_base)
        item_delta = _q2(h.hedged_item_fv_change_base)
        if item_delta != ZERO:
            ratio = abs(inst_delta / item_delta)
        else:
            ratio = Decimal("1.00") if inst_delta == ZERO else Decimal("0.00")
        is_effective = Decimal("0.80") <= ratio <= Decimal("1.25")

        oci_portion = ZERO
        pnl_portion = ZERO
        if h.hedge_type == HedgingInstrument.TYPE_CASH_FLOW and is_effective:
            # Lower of cumulative gain/loss on hedging instrument and hedged item goes to OCI
            if inst_delta >= ZERO:
                oci_portion = min(inst_delta, abs(item_delta)) if item_delta != ZERO else inst_delta
            else:
                oci_portion = -min(abs(inst_delta), abs(item_delta)) if item_delta != ZERO else inst_delta
            pnl_portion = _q2(inst_delta - oci_portion)
        else:
            # Fair value hedge or ineffective portion goes directly to P&L
            pnl_portion = inst_delta

        total_oci_net = _q2(total_oci_net + oci_portion)
        total_pnl_net = _q2(total_pnl_net + pnl_portion)
        breakdown.append({
            "instrument_id": h.id,
            "code": h.code,
            "name": h.name,
            "hedge_type": h.hedge_type,
            "instrument_fv_change_base": f"{inst_delta:.2f}",
            "hedged_item_fv_change_base": f"{item_delta:.2f}",
            "effectiveness_ratio": f"{ratio:.4f}",
            "is_highly_effective": is_effective,
            "oci_effective_base": f"{oci_portion:.2f}",
            "pnl_gain_loss_base": f"{pnl_portion:.2f}",
        })

    existing = HedgeEffectivenessRun.objects.filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "instruments": breakdown,
        "total_oci_effective_base": f"{total_oci_net:.2f}",
        "total_pnl_gain_loss_base": f"{total_pnl_net:.2f}",
        "existing_run": {
            "id": existing.id,
            "status": existing.status,
            "total_oci_effective_base": f"{existing.total_oci_effective_base:.2f}",
            "total_pnl_gain_loss_base": f"{existing.total_pnl_gain_loss_base:.2f}",
            "entry_id": existing.entry_id,
        } if existing else None,
    }


@transaction.atomic
def execute_period_hedges_run(ledger_id: int, period: Period, user):
    ledger = ledger_lock()
    existing = FinancialEngine.lock_records(HedgeEffectivenessRun.objects).filter(
        ledger=ledger, period=period, status=HedgeEffectivenessRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    accounts = _ensure_ifrs9_hedge_accounts(ledger)
    preview = preview_period_hedges(ledger, period)
    total_oci = Decimal(preview["total_oci_effective_base"])
    total_pnl = Decimal(preview["total_pnl_gain_loss_base"])

    gl_lines = []
    if total_oci > ZERO:
        gl_lines.append((accounts["DERIVATIVE-ASSET"], total_oci, None, None))
        gl_lines.append((accounts["OCI-CASH-FLOW-HEDGE"], -total_oci, None, None))
    elif total_oci < ZERO:
        amt = abs(total_oci)
        gl_lines.append((accounts["OCI-CASH-FLOW-HEDGE"], amt, None, None))
        gl_lines.append((accounts["DERIVATIVE-ASSET"], -amt, None, None))

    if total_pnl > ZERO:
        gl_lines.append((accounts["DERIVATIVE-ASSET"], total_pnl, None, None))
        gl_lines.append((accounts["HEDGE-FV-GAIN"], -total_pnl, None, None))
    elif total_pnl < ZERO:
        amt = abs(total_pnl)
        gl_lines.append((accounts["HEDGE-FV-LOSS"], amt, None, None))
        gl_lines.append((accounts["DERIVATIVE-ASSET"], -amt, None, None))

    entry = None
    if gl_lines:
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"IFRS 9 Hedge Effectiveness & MtM ({period.start}..{period.end})",
            "ifrs9_hedge",
            gl_lines,
        )

    run, _ = HedgeEffectivenessRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": HedgeEffectivenessRun.STATUS_POSTED,
            "total_oci_effective_base": total_oci,
            "total_pnl_gain_loss_base": total_pnl,
            "instrument_breakdown": preview["instruments"],
            "entry": entry,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ifrs9.hedge.run", f"HedgeEffectivenessRun:{run.id}")
    return run
