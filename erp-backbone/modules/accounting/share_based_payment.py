from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from backbone.access import audit
from .models import (
    Account,
    Period,
    ShareBasedPaymentPlan,
    ShareBasedPaymentRun,
)
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _ensure_ifrs2_accounts(ledger):
    specs = [
        ("SBP-COMP-EXPENSE", "Share-based Payment Compensation Expense (IFRS 2)", "expense"),
        ("SBP-EQUITY-RESERVE", "Share-based Payment Equity Reserve (IFRS 2.10)", "equity"),
        ("SBP-CASH-LIABILITY", "Share-based Payment Cash-Settled Liability (IFRS 2.30)", "liability"),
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
def upsert_sbp_plan(
    *,
    ledger_id: int,
    code: str,
    name: str,
    grant_date,
    granted_units,
    grant_date_fair_value_base,
    user,
    site_id=None,
    settlement_type: str = ShareBasedPaymentPlan.SETTLEMENT_EQUITY,
    vesting_months: int = 36,
    elapsed_months: int = 0,
    expected_forfeiture_rate_pct="0.0000",
    current_fair_value_base=None,
    notes: str = "",
):
    ledger = ledger_lock()
    gdfv = Decimal(grant_date_fair_value_base)
    cfv = Decimal(current_fair_value_base) if current_fair_value_base is not None else gdfv
    plan, _ = ShareBasedPaymentPlan.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "site_id": site_id,
            "name": name,
            "settlement_type": settlement_type,
            "grant_date": grant_date,
            "vesting_months": max(1, int(vesting_months)),
            "elapsed_months": max(0, int(elapsed_months)),
            "granted_units": _q2(granted_units),
            "expected_forfeiture_rate_pct": Decimal(expected_forfeiture_rate_pct),
            "grant_date_fair_value_base": gdfv,
            "current_fair_value_base": cfv,
            "status": ShareBasedPaymentPlan.STATUS_ACTIVE,
            "notes": notes,
        },
    )
    audit(user, "accounting.ifrs2.plan.upsert", f"ShareBasedPaymentPlan:{plan.id}")
    return plan


def preview_period_sbp(ledger, period: Period):
    plans = ShareBasedPaymentPlan.objects.filter(
        ledger=ledger,
        status=ShareBasedPaymentPlan.STATUS_ACTIVE,
        grant_date__lte=period.end,
    ).order_by("code", "id")

    breakdown = []
    total_eq = ZERO
    total_cash = ZERO

    for p in plans:
        next_elapsed = min(p.vesting_months, p.elapsed_months + 1)
        vesting_fraction = Decimal(next_elapsed) / Decimal(max(1, p.vesting_months))
        retention_factor = Decimal("1.0000") - (p.expected_forfeiture_rate_pct / Decimal("100.0000"))
        effective_units = p.granted_units * max(ZERO, retention_factor)
        fv = p.grant_date_fair_value_base if p.settlement_type == ShareBasedPaymentPlan.SETTLEMENT_EQUITY else p.current_fair_value_base
        target_cumulative = _q2(effective_units * fv * vesting_fraction)
        period_expense = _q2(target_cumulative - p.cumulative_recognized_base)

        if p.settlement_type == ShareBasedPaymentPlan.SETTLEMENT_EQUITY:
            total_eq = _q2(total_eq + period_expense)
        else:
            total_cash = _q2(total_cash + period_expense)

        breakdown.append({
            "plan_id": p.id,
            "code": p.code,
            "name": p.name,
            "settlement_type": p.settlement_type,
            "next_elapsed_months": next_elapsed,
            "vesting_months": p.vesting_months,
            "target_cumulative_base": f"{target_cumulative:.2f}",
            "recognized_before_base": f"{p.cumulative_recognized_base:.2f}",
            "period_expense_base": f"{period_expense:.2f}",
        })

    existing = ShareBasedPaymentRun.objects.filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "plans": breakdown,
        "total_equity_settled_expense_base": f"{total_eq:.2f}",
        "total_cash_settled_expense_base": f"{total_cash:.2f}",
        "existing_run": {
            "id": existing.id,
            "status": existing.status,
            "total_equity_settled_expense_base": f"{existing.total_equity_settled_expense_base:.2f}",
            "total_cash_settled_expense_base": f"{existing.total_cash_settled_expense_base:.2f}",
            "entry_id": existing.entry_id,
        } if existing else None,
    }


@transaction.atomic
def execute_period_sbp_run(ledger_id: int, period: Period, user):
    ledger = ledger_lock()
    existing = ShareBasedPaymentRun.objects.filter(
        ledger=ledger, period=period, status=ShareBasedPaymentRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    accounts = _ensure_ifrs2_accounts(ledger)
    preview = preview_period_sbp(ledger, period)
    total_eq = Decimal(preview["total_equity_settled_expense_base"])
    total_cash = Decimal(preview["total_cash_settled_expense_base"])

    gl_lines = []
    if total_eq > ZERO:
        gl_lines.append((accounts["SBP-COMP-EXPENSE"], total_eq, None, None))
        gl_lines.append((accounts["SBP-EQUITY-RESERVE"], -total_eq, None, None))
    if total_cash > ZERO:
        gl_lines.append((accounts["SBP-COMP-EXPENSE"], total_cash, None, None))
        gl_lines.append((accounts["SBP-CASH-LIABILITY"], -total_cash, None, None))
    elif total_cash < ZERO:
        amt = abs(total_cash)
        gl_lines.append((accounts["SBP-CASH-LIABILITY"], amt, None, None))
        gl_lines.append((accounts["SBP-COMP-EXPENSE"], -amt, None, None))

    entry = None
    if gl_lines:
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"IFRS 2 Share-based Payment Vesting ({period.start}..{period.end})",
            "ifrs2_sbp",
            gl_lines,
        )

    for row in preview["plans"]:
        p = ShareBasedPaymentPlan.objects.select_for_update().get(pk=row["plan_id"])
        p.elapsed_months = int(row["next_elapsed_months"])
        p.cumulative_recognized_base = Decimal(row["target_cumulative_base"])
        if p.elapsed_months >= p.vesting_months:
            p.status = ShareBasedPaymentPlan.STATUS_VESTED
        p.save(update_fields=["elapsed_months", "cumulative_recognized_base", "status"])

    run, _ = ShareBasedPaymentRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": ShareBasedPaymentRun.STATUS_POSTED,
            "total_equity_settled_expense_base": total_eq,
            "total_cash_settled_expense_base": total_cash,
            "plan_breakdown": preview["plans"],
            "entry": entry,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ifrs2.run", f"ShareBasedPaymentRun:{run.id}")
    return run
