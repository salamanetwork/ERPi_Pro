from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from backbone.access import audit
from backbone.http import Problem
from .models import Account, AssociateEquityMethodRun, AssociateInvestment, Entry, Line, Period
from .services import ledger_lock, require_postable

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _resolve_ias28_accounts(ledger):
    inv_acc = (
        Account.objects.filter(ledger=ledger, code="INV-ASSOC").first()
        or Account.objects.filter(ledger=ledger, detail=True, kind="asset").exclude(code__in=("1110", "1000", "ASSOC-DIV-RECV")).order_by("code").first()
        or Account.objects.filter(ledger=ledger, detail=True, kind="asset").order_by("code").first()
    )
    if not inv_acc:
        raise Problem("finance_missing_required_account", 409)

    cash_or_recv_acc = (
        Account.objects.filter(ledger=ledger, code__in=("1110", "1000", "ASSOC-DIV-RECV")).order_by("code").first()
        or Account.objects.filter(ledger=ledger, detail=True, kind="asset").exclude(id=inv_acc.id).order_by("code").first()
        or inv_acc
    )
    income_acc = (
        Account.objects.filter(ledger=ledger, detail=True, kind__in=("revenue", "income"))
        .exclude(id=inv_acc.id)
        .order_by("code")
        .first()
    )
    if not income_acc:
        raise Problem("finance_missing_required_account", 409)

    loss_acc = (
        Account.objects.filter(ledger=ledger, detail=True, kind="expense").order_by("code").first()
        or income_acc
    )
    return inv_acc, cash_or_recv_acc, income_acc, loss_acc


@transaction.atomic
def upsert_associate_investment(
    *,
    ledger_id: int,
    code: str,
    associate_name: str,
    ownership_pct,
    acquisition_date,
    initial_cost_base,
    user,
    status: str = AssociateInvestment.STATUS_ACTIVE,
    notes: str = "",
):
    ledger = ledger_lock()
    cost = _q2(initial_cost_base)
    existing_obj = AssociateInvestment.objects.filter(ledger=ledger, code=code).first()
    carrying = (
        existing_obj.carrying_amount_base
        if (existing_obj and existing_obj.carrying_amount_base not in (None, ZERO))
        else cost
    )
    obj, _ = AssociateInvestment.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "associate_name": associate_name,
            "ownership_pct": Decimal(ownership_pct),
            "acquisition_date": acquisition_date,
            "initial_cost_base": cost,
            "carrying_amount_base": carrying,
            "status": status,
            "notes": notes,
        },
    )
    audit(user, "accounting.ias28.associate.upsert", f"AssociateInvestment:{obj.id}")
    return obj


def _compute_associate_step(inv: AssociateInvestment, raw_profit: Decimal, raw_div: Decimal):
    """Apply IAS 28.10 & IAS 28.38 per associate with zero-carrying floor and unrecognized loss tracking."""
    carrying = _q2(inv.carrying_amount_base)
    unrec = _q2(inv.unrecognized_losses_base)
    recognized_profit = ZERO
    recognized_loss = ZERO

    if raw_profit > ZERO:
        if unrec > ZERO:
            absorbed = min(raw_profit, unrec)
            unrec = _q2(unrec - absorbed)
            recognized_profit = _q2(raw_profit - absorbed)
        else:
            recognized_profit = raw_profit
        carrying = _q2(carrying + recognized_profit)
    elif raw_profit < ZERO:
        loss_amt = _q2(-raw_profit)
        if carrying >= loss_amt:
            recognized_loss = loss_amt
            carrying = _q2(carrying - loss_amt)
        else:
            recognized_loss = carrying
            unrec = _q2(unrec + (loss_amt - carrying))
            carrying = ZERO

    carrying_reduction_from_div = ZERO
    excess_div_income = ZERO
    if raw_div > ZERO:
        if carrying >= raw_div:
            carrying_reduction_from_div = raw_div
            carrying = _q2(carrying - raw_div)
        else:
            carrying_reduction_from_div = carrying
            excess = _q2(raw_div - carrying)
            carrying = ZERO
            if unrec > ZERO:
                absorbed_div = min(excess, unrec)
                unrec = _q2(unrec - absorbed_div)
                excess = _q2(excess - absorbed_div)
            excess_div_income = excess

    return {
        "new_carrying": carrying,
        "new_unrecognized_losses": unrec,
        "recognized_profit": recognized_profit,
        "recognized_loss": recognized_loss,
        "carrying_reduction_from_div": carrying_reduction_from_div,
        "excess_div_income": excess_div_income,
    }


def preview_period_associates(ledger, period: Period, profit_shares: dict | None = None, dividends: dict | None = None):
    profit_shares = profit_shares or {}
    dividends = dividends or {}
    items = AssociateInvestment.objects.filter(
        ledger=ledger,
        status=AssociateInvestment.STATUS_ACTIVE,
        acquisition_date__lte=period.end,
    ).order_by("code", "id")

    breakdown = []
    total_profit = ZERO
    total_div = ZERO
    total_recognized_profit = ZERO
    total_recognized_loss = ZERO
    total_carrying_div_reduction = ZERO
    total_excess_div_income = ZERO

    for inv in items:
        raw_profit = _q2(profit_shares.get(inv.code) or profit_shares.get(str(inv.id)) or ZERO)
        raw_div = _q2(dividends.get(inv.code) or dividends.get(str(inv.id)) or ZERO)
        step = _compute_associate_step(inv, raw_profit, raw_div)

        total_profit = _q2(total_profit + raw_profit)
        total_div = _q2(total_div + raw_div)
        total_recognized_profit = _q2(total_recognized_profit + step["recognized_profit"])
        total_recognized_loss = _q2(total_recognized_loss + step["recognized_loss"])
        total_carrying_div_reduction = _q2(total_carrying_div_reduction + step["carrying_reduction_from_div"])
        total_excess_div_income = _q2(total_excess_div_income + step["excess_div_income"])

        breakdown.append({
            "id": inv.id,
            "code": inv.code,
            "associate_name": inv.associate_name,
            "ownership_pct": f"{inv.ownership_pct:.4f}",
            "prior_carrying_base": f"{inv.carrying_amount_base:.2f}",
            "prior_unrecognized_losses_base": f"{inv.unrecognized_losses_base:.2f}",
            "share_of_profit_base": f"{raw_profit:.2f}",
            "recognized_profit_base": f"{step['recognized_profit']:.2f}",
            "recognized_loss_base": f"{step['recognized_loss']:.2f}",
            "dividends_received_base": f"{raw_div:.2f}",
            "carrying_div_reduction_base": f"{step['carrying_reduction_from_div']:.2f}",
            "excess_div_income_base": f"{step['excess_div_income']:.2f}",
            "new_carrying_base": f"{step['new_carrying']:.2f}",
            "new_unrecognized_losses_base": f"{step['new_unrecognized_losses']:.2f}",
        })

    existing = AssociateEquityMethodRun.objects.filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "associates_count": len(breakdown),
        "total_share_of_profit_base": f"{total_profit:.2f}",
        "total_recognized_profit_base": f"{total_recognized_profit:.2f}",
        "total_recognized_loss_base": f"{total_recognized_loss:.2f}",
        "total_dividends_received_base": f"{total_div:.2f}",
        "total_carrying_div_reduction_base": f"{total_carrying_div_reduction:.2f}",
        "total_excess_div_income_base": f"{total_excess_div_income:.2f}",
        "items": breakdown,
        "existing_run": {"id": existing.id, "status": existing.status} if existing else None,
    }


@transaction.atomic
def declare_associate_distribution(associate_id: int, period: Period, amount, user, declaration_date=None):
    """IAS 28.10: Recognize dividend receivable upon declaration and reduce carrying amount."""
    ledger = ledger_lock()
    inv = AssociateInvestment.objects.get(pk=associate_id, ledger=ledger)
    amt = _q2(amount)
    require_postable(amt, allow_zero=False)

    inv_acc, _, income_acc, _ = _resolve_ias28_accounts(ledger)
    recv_acc, _ = Account.objects.get_or_create(
        ledger=ledger,
        code="ASSOC-DIV-RECV",
        defaults={"name": "Dividends Receivable from Associates", "kind": "asset", "detail": True},
    )

    step = _compute_associate_step(inv, ZERO, amt)
    entry = Entry.objects.create(
        ledger=ledger,
        period=period,
        date=declaration_date or period.end,
        description=f"IAS 28 Associate Dividend Declared: {inv.associate_name} ({inv.code})",
        kind="adjustment",
        created_by=getattr(user, "username", "") or "system",
        posted_by=getattr(user, "username", "") or "system",
        posted_at=timezone.now(),
    )
    Line.objects.create(entry=entry, account=recv_acc, amount=amt)
    if step["carrying_reduction_from_div"] > ZERO:
        Line.objects.create(entry=entry, account=inv_acc, amount=-step["carrying_reduction_from_div"])
    if step["excess_div_income"] > ZERO:
        Line.objects.create(entry=entry, account=income_acc, amount=-step["excess_div_income"])

    inv.carrying_amount_base = step["new_carrying"]
    inv.unrecognized_losses_base = step["new_unrecognized_losses"]
    inv.cumulative_dividends_base = _q2(inv.cumulative_dividends_base + amt)
    inv.save(update_fields=["carrying_amount_base", "unrecognized_losses_base", "cumulative_dividends_base"])
    audit(user, "accounting.ias28.dividend.declare", f"AssociateInvestment:{inv.id}")
    return entry


@transaction.atomic
def receive_associate_distribution(associate_id: int, period: Period, amount, user, receipt_date=None):
    """Settle previously declared dividend receivable into cash/bank without double-reducing investment."""
    ledger = ledger_lock()
    inv = AssociateInvestment.objects.get(pk=associate_id, ledger=ledger)
    amt = _q2(amount)
    require_postable(amt, allow_zero=False)

    _, cash_acc, _, _ = _resolve_ias28_accounts(ledger)
    recv_acc = Account.objects.filter(ledger=ledger, code="ASSOC-DIV-RECV").first()
    if not recv_acc or recv_acc.id == cash_acc.id:
        raise Problem("finance_missing_required_account", 409)

    entry = Entry.objects.create(
        ledger=ledger,
        period=period,
        date=receipt_date or period.end,
        description=f"IAS 28 Associate Dividend Received: {inv.associate_name} ({inv.code})",
        kind="adjustment",
        created_by=getattr(user, "username", "") or "system",
        posted_by=getattr(user, "username", "") or "system",
        posted_at=timezone.now(),
    )
    Line.objects.create(entry=entry, account=cash_acc, amount=amt)
    Line.objects.create(entry=entry, account=recv_acc, amount=-amt)
    audit(user, "accounting.ias28.dividend.receive", f"AssociateInvestment:{inv.id}")
    return entry


@transaction.atomic
def execute_period_associates_run(
    ledger_id: int,
    period: Period,
    user,
    profit_shares: dict | None = None,
    dividends: dict | None = None,
    reason: str | None = None,
):
    ledger = ledger_lock()
    existing = AssociateEquityMethodRun.objects.filter(
        ledger=ledger, period=period, status=AssociateEquityMethodRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    preview = preview_period_associates(ledger, period, profit_shares=profit_shares, dividends=dividends)
    rec_profit = Decimal(preview["total_recognized_profit_base"])
    rec_loss = Decimal(preview["total_recognized_loss_base"])
    total_div = Decimal(preview["total_dividends_received_base"])
    div_inv_red = Decimal(preview["total_carrying_div_reduction_base"])
    div_excess_inc = Decimal(preview["total_excess_div_income_base"])

    pnl_impact = _q2(rec_profit - rec_loss)
    has_any_economic_event = (pnl_impact != ZERO) or (total_div != ZERO)

    audit_reason = ""
    if not has_any_economic_event:
        guard = require_postable(ZERO, allow_zero=True, reason_if_zero=reason)
        audit_reason = guard["reason"]

    inv_acc, cash_or_recv_acc, income_acc, loss_acc = _resolve_ias28_accounts(ledger)

    # 1. Separate GL Entry for Profit / Loss Share (IAS 28.10)
    profit_loss_entry = None
    if pnl_impact != ZERO:
        require_postable(pnl_impact, allow_zero=False)
        profit_loss_entry = Entry.objects.create(
            ledger=ledger,
            period=period,
            date=period.end,
            description=f"IAS 28 Equity Method Profit/Loss Share ({period.start}..{period.end})",
            kind="adjustment",
            created_by=getattr(user, "username", "") or "system",
            posted_by=getattr(user, "username", "") or "system",
            posted_at=timezone.now(),
        )
        if pnl_impact > ZERO:
            Line.objects.create(entry=profit_loss_entry, account=inv_acc, amount=pnl_impact)
            Line.objects.create(entry=profit_loss_entry, account=income_acc, amount=-pnl_impact)
        else:
            loss_amt = _q2(-pnl_impact)
            Line.objects.create(entry=profit_loss_entry, account=loss_acc, amount=loss_amt)
            Line.objects.create(entry=profit_loss_entry, account=inv_acc, amount=-loss_amt)

    # 2. Separate GL Entry for Distributions (IAS 28.10 — never netted against profit share)
    distribution_entry = None
    if total_div != ZERO:
        require_postable(total_div, allow_zero=False)
        distribution_entry = Entry.objects.create(
            ledger=ledger,
            period=period,
            date=period.end,
            description=f"IAS 28 Equity Method Distributions ({period.start}..{period.end})",
            kind="adjustment",
            created_by=getattr(user, "username", "") or "system",
            posted_by=getattr(user, "username", "") or "system",
            posted_at=timezone.now(),
        )
        Line.objects.create(entry=distribution_entry, account=cash_or_recv_acc, amount=total_div)
        if div_inv_red > ZERO:
            Line.objects.create(entry=distribution_entry, account=inv_acc, amount=-div_inv_red)
        if div_excess_inc > ZERO:
            Line.objects.create(entry=distribution_entry, account=income_acc, amount=-div_excess_inc)

    for row in preview["items"]:
        inv = AssociateInvestment.objects.get(pk=row["id"])
        inv.carrying_amount_base = Decimal(row["new_carrying_base"])
        inv.unrecognized_losses_base = Decimal(row["new_unrecognized_losses_base"])
        inv.cumulative_share_profit_base = _q2(inv.cumulative_share_profit_base + Decimal(row["share_of_profit_base"]))
        inv.cumulative_dividends_base = _q2(inv.cumulative_dividends_base + Decimal(row["dividends_received_base"]))
        inv.save(
            update_fields=[
                "carrying_amount_base",
                "unrecognized_losses_base",
                "cumulative_share_profit_base",
                "cumulative_dividends_base",
            ]
        )

    run, _ = AssociateEquityMethodRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": AssociateEquityMethodRun.STATUS_POSTED,
            "total_share_of_profit_base": Decimal(preview["total_share_of_profit_base"]),
            "total_dividends_received_base": total_div,
            "associate_breakdown": preview["items"],
            "entry": profit_loss_entry,
            "distribution_entry": distribution_entry,
            "audit_reason": audit_reason,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ias28.run", f"AssociateEquityMethodRun:{run.id}")
    return run
