from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from .comparative_statements import (
    build_comparative_balance_sheet,
    build_comparative_income_statement,
)
from .cash_flow import build_cash_flow_statement
from .models import SubsequentEvent

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val) -> Decimal:
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def build_ias34_interim_report(
    ledger,
    *,
    interim_start: date,
    interim_end: date,
    compare_start: date | None = None,
    compare_end: date | None = None,
    seasonality_note: str = "",
    accounting_policy_changes: str = "",
    allowed_sites=None,
    site_filter=None,
    cost_center_id=None,
) -> dict:
    """IAS 34 Condensed Interim Financial Report."""
    if compare_start is None or compare_end is None:
        try:
            compare_start = interim_start.replace(year=interim_start.year - 1)
        except ValueError:
            compare_start = interim_start.replace(year=interim_start.year - 1, day=28)
        try:
            compare_end = interim_end.replace(year=interim_end.year - 1)
        except ValueError:
            compare_end = interim_end.replace(year=interim_end.year - 1, day=28)

    prior_day_curr = interim_start - timedelta(days=1)
    prior_day_comp = compare_start - timedelta(days=1)

    income_stmt = build_comparative_income_statement(
        ledger,
        start=interim_start,
        end=interim_end,
        compare_mode="prior_period",
        compare_start=compare_start,
        compare_end=compare_end,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
        cost_center_id=cost_center_id,
    )
    balance_sheet = build_comparative_balance_sheet(
        ledger,
        as_of=interim_end,
        compare_as_of=compare_end,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
        cost_center_id=cost_center_id,
    )
    opening_bs = build_comparative_balance_sheet(
        ledger,
        as_of=prior_day_curr,
        compare_as_of=prior_day_comp,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
        cost_center_id=cost_center_id,
    )
    cash_flows = build_cash_flow_statement(
        ledger,
        start=interim_start,
        end=interim_end,
        compare_start=compare_start,
        compare_end=compare_end,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
        cost_center_id=cost_center_id,
    )

    eq_open = Decimal(opening_bs["totals"]["equity"]["current"])
    eq_close = Decimal(balance_sheet["totals"]["equity"]["current"])
    net_inc = Decimal(income_stmt["totals"]["net_income"]["current"])
    other_eq_movements = _q2(eq_close - eq_open - net_inc)

    events_qs = SubsequentEvent.objects.filter(
        ledger=ledger,
        event_date__gte=interim_start,
        event_date__lte=interim_end,
    ).order_by("event_date", "id")

    significant_events = [
        {
            "id": ev.pk,
            "code": ev.code,
            "title": ev.title,
            "event_type": ev.event_type,
            "event_date": ev.event_date.isoformat(),
            "estimated_financial_effect_base": str(_q2(ev.estimated_financial_effect_base)),
        }
        for ev in events_qs
    ]

    return {
        "standard": "IAS 34",
        "statement": "condensed_interim_financial_report",
        "currency": ledger.currency,
        "interim_period": {
            "start": interim_start.isoformat(),
            "end": interim_end.isoformat(),
        },
        "comparative_period": {
            "start": compare_start.isoformat(),
            "end": compare_end.isoformat(),
        },
        "condensed_statements": {
            "income_statement": income_stmt,
            "balance_sheet": balance_sheet,
            "cash_flows": cash_flows,
            "changes_in_equity": {
                "opening_equity": str(_q2(eq_open)),
                "interim_net_income": str(_q2(net_inc)),
                "other_equity_movements": str(other_eq_movements),
                "closing_equity": str(_q2(eq_close)),
            },
        },
        "explanatory_notes": {
            "accounting_policies_basis": accounting_policy_changes
            or "Same accounting policies and methods of computation as the most recent annual financial statements (IAS 34.16A(a)).",
            "seasonality_or_cyclicality": seasonality_note
            or "No material seasonal or cyclical distortion identified for the interim period (IAS 34.16A(b)).",
            "significant_events_and_transactions": significant_events,
        },
    }
