from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from backbone.access import audit
from .models import Account, AssociateEquityMethodRun, AssociateInvestment, Entry, Line, Period
from .services import ledger_lock

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _posting_accounts(ledger):
    asset_acc = (
        Account.objects.filter(ledger=ledger, detail=True, kind="asset").order_by("code").first()
        or Account.objects.filter(ledger=ledger, detail=True).order_by("code").first()
    )
    income_acc = (
        Account.objects.filter(ledger=ledger, detail=True, kind="income").order_by("code").first()
        or asset_acc
    )
    return asset_acc, income_acc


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
    for inv in items:
        raw_profit = profit_shares.get(inv.code) or profit_shares.get(str(inv.id)) or ZERO
        raw_div = dividends.get(inv.code) or dividends.get(str(inv.id)) or ZERO
        share_profit = _q2(raw_profit)
        div_recv = _q2(raw_div)
        new_carrying = _q2(inv.carrying_amount_base + share_profit - div_recv)
        total_profit = _q2(total_profit + share_profit)
        total_div = _q2(total_div + div_recv)
        breakdown.append({
            "id": inv.id,
            "code": inv.code,
            "associate_name": inv.associate_name,
            "ownership_pct": f"{inv.ownership_pct:.4f}",
            "prior_carrying_base": f"{inv.carrying_amount_base:.2f}",
            "share_of_profit_base": f"{share_profit:.2f}",
            "dividends_received_base": f"{div_recv:.2f}",
            "new_carrying_base": f"{new_carrying:.2f}",
        })

    existing = AssociateEquityMethodRun.objects.filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "associates_count": len(breakdown),
        "total_share_of_profit_base": f"{total_profit:.2f}",
        "total_dividends_received_base": f"{total_div:.2f}",
        "items": breakdown,
        "existing_run": {"id": existing.id, "status": existing.status} if existing else None,
    }


@transaction.atomic
def execute_period_associates_run(ledger_id: int, period: Period, user, profit_shares: dict | None = None, dividends: dict | None = None):
    ledger = ledger_lock()
    existing = AssociateEquityMethodRun.objects.filter(
        ledger=ledger, period=period, status=AssociateEquityMethodRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    preview = preview_period_associates(ledger, period, profit_shares=profit_shares, dividends=dividends)
    total_profit = Decimal(preview["total_share_of_profit_base"])
    total_div = Decimal(preview["total_dividends_received_base"])
    net_delta = _q2(total_profit - total_div)

    entry = None
    if net_delta != ZERO:
        asset_acc, income_acc = _posting_accounts(ledger)
        if asset_acc and income_acc and asset_acc.id != income_acc.id:
            entry = Entry.objects.create(
                ledger=ledger,
                period=period,
                date=period.end,
                description=f"IAS 28 Equity Method Share of Associates ({period.start}..{period.end})",
                kind="adjustment",
                created_by=getattr(user, "username", "") or "system",
                posted_by=getattr(user, "username", "") or "system",
                posted_at=timezone.now(),
            )
            Line.objects.create(entry=entry, account=asset_acc, amount=net_delta)
            Line.objects.create(entry=entry, account=income_acc, amount=-net_delta)

    for row in preview["items"]:
        inv = AssociateInvestment.objects.get(pk=row["id"])
        inv.carrying_amount_base = Decimal(row["new_carrying_base"])
        inv.cumulative_share_profit_base = _q2(inv.cumulative_share_profit_base + Decimal(row["share_of_profit_base"]))
        inv.cumulative_dividends_base = _q2(inv.cumulative_dividends_base + Decimal(row["dividends_received_base"]))
        inv.save(update_fields=["carrying_amount_base", "cumulative_share_profit_base", "cumulative_dividends_base"])

    run, _ = AssociateEquityMethodRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": AssociateEquityMethodRun.STATUS_POSTED,
            "total_share_of_profit_base": total_profit,
            "total_dividends_received_base": total_div,
            "associate_breakdown": preview["items"],
            "entry": entry,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ias28.run", f"AssociateEquityMethodRun:{run.id}")
    return run
