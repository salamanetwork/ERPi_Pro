from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from backbone.access import audit
from .models import (
    EarningsPerShareRun,
    EquityShareCapital,
    Line,
    Period,
)
from .services import ledger_lock

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")
Q4 = Decimal("0.0001")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _q4(val):
    return Decimal(val).quantize(Q4, rounding=ROUND_HALF_UP)


@transaction.atomic
def upsert_share_capital_class(
    *,
    ledger_id: int,
    code: str,
    name: str,
    shares_count,
    effective_date,
    user,
    share_class: str = EquityShareCapital.CLASS_ORDINARY,
    weighting_factor="1.0000",
    preference_dividend_base="0.00",
    incremental_earnings_effect_base="0.00",
    active: bool = True,
):
    ledger = ledger_lock()
    obj, _ = EquityShareCapital.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "name": name,
            "share_class": share_class,
            "shares_count": _q2(shares_count),
            "weighting_factor": Decimal(weighting_factor),
            "preference_dividend_base": _q2(preference_dividend_base),
            "incremental_earnings_effect_base": _q2(incremental_earnings_effect_base),
            "active": bool(active),
            "effective_date": effective_date,
        },
    )
    audit(user, "accounting.ias33.shares.upsert", f"EquityShareCapital:{obj.id}")
    return obj


def _compute_period_net_profit(ledger, period: Period) -> Decimal:
    agg = (
        Line.objects.filter(
            entry__ledger=ledger,
            entry__period=period,
            entry__status="posted",
            account__kind__in=("income", "expense"),
        ).aggregate(total=Sum("base_amount"))["total"]
        or ZERO
    )
    # In sign convention: income is negative (credit), expense is positive (debit) -> net profit = -agg
    return _q2(-agg)


def preview_period_eps(ledger, period: Period, net_profit_override=None):
    net_profit = _q2(net_profit_override) if net_profit_override is not None else _compute_period_net_profit(ledger, period)
    classes = EquityShareCapital.objects.filter(
        ledger=ledger,
        active=True,
        effective_date__lte=period.end,
    ).order_by("code", "id")

    weighted_ordinary = ZERO
    pref_dividends = ZERO
    dilutive_shares = ZERO
    dilutive_earnings = ZERO

    for c in classes:
        weighted = _q2(c.shares_count * c.weighting_factor)
        if c.share_class == EquityShareCapital.CLASS_ORDINARY:
            weighted_ordinary = _q2(weighted_ordinary + weighted)
        elif c.share_class == EquityShareCapital.CLASS_PREFERENCE:
            pref_dividends = _q2(pref_dividends + c.preference_dividend_base)
        elif c.share_class == EquityShareCapital.CLASS_DILUTIVE_OPTION:
            dilutive_shares = _q2(dilutive_shares + weighted)
            dilutive_earnings = _q2(dilutive_earnings + c.incremental_earnings_effect_base)

    attributable = _q2(net_profit - pref_dividends)
    basic_eps = _q4(attributable / weighted_ordinary) if weighted_ordinary > ZERO else Decimal("0.0000")

    diluted_eps = basic_eps
    effective_dilutive_shares = ZERO
    if weighted_ordinary > ZERO and dilutive_shares > ZERO:
        candidate_diluted = _q4((attributable + dilutive_earnings) / (weighted_ordinary + dilutive_shares))
        # IAS 33.41: Potential ordinary shares are dilutive only when conversion decreases EPS (or increases loss per share)
        if candidate_diluted < basic_eps:
            diluted_eps = candidate_diluted
            effective_dilutive_shares = dilutive_shares

    existing = EarningsPerShareRun.objects.filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "net_profit_base": f"{net_profit:.2f}",
        "preference_dividends_base": f"{pref_dividends:.2f}",
        "attributable_ordinary_earnings_base": f"{attributable:.2f}",
        "weighted_avg_ordinary_shares": f"{weighted_ordinary:.2f}",
        "dilutive_incremental_shares": f"{effective_dilutive_shares:.2f}",
        "basic_eps": f"{basic_eps:.4f}",
        "diluted_eps": f"{diluted_eps:.4f}",
        "existing_run": {
            "id": existing.id,
            "status": existing.status,
            "basic_eps": f"{existing.basic_eps:.4f}",
            "diluted_eps": f"{existing.diluted_eps:.4f}",
        } if existing else None,
    }


@transaction.atomic
def execute_period_eps_run(ledger_id: int, period: Period, user, net_profit_override=None):
    ledger = ledger_lock()
    existing = EarningsPerShareRun.objects.filter(
        ledger=ledger, period=period, status=EarningsPerShareRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    preview = preview_period_eps(ledger, period, net_profit_override=net_profit_override)
    run, _ = EarningsPerShareRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": EarningsPerShareRun.STATUS_POSTED,
            "net_profit_base": Decimal(preview["net_profit_base"]),
            "preference_dividends_base": Decimal(preview["preference_dividends_base"]),
            "attributable_ordinary_earnings_base": Decimal(preview["attributable_ordinary_earnings_base"]),
            "weighted_avg_ordinary_shares": Decimal(preview["weighted_avg_ordinary_shares"]),
            "dilutive_incremental_shares": Decimal(preview["dilutive_incremental_shares"]),
            "basic_eps": Decimal(preview["basic_eps"]),
            "diluted_eps": Decimal(preview["diluted_eps"]),
            "eps_breakdown": preview,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ias33.run", f"EarningsPerShareRun:{run.id}")
    return run
