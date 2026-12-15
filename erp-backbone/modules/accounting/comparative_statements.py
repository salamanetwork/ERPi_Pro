from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Q, Sum

from backbone.http import Problem
from .models import Account, BudgetMonth, EquityShareCapital, Line

ZERO = Decimal("0.00")


def _pct_variance(actual: Decimal, comparative: Decimal) -> str | None:
    if comparative == ZERO:
        return None
    pct = ((actual - comparative) / abs(comparative) * Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return str(pct)


def _scoped_lines(ledger, *, allowed_sites=None, site_filter=None, cost_center_id=None):
    qs = Line.objects.filter(entry__ledger=ledger, entry__posted_at__isnull=False)
    if allowed_sites is not None and None not in allowed_sites:
        scoped = [s for s in allowed_sites if s is not None]
        qs = qs.filter(Q(site_id__in=scoped) | Q(site_id__isnull=True))
    if site_filter is not None:
        qs = qs.filter(site_id=site_filter)
    if cost_center_id is not None:
        qs = qs.filter(cost_center_id=cost_center_id)
    return qs


def _budget_totals_by_account(start: date, end: date, *, allowed_sites=None, site_filter=None, cost_center_id=None) -> dict[int, Decimal]:
    if start.year != end.year:
        raise Problem("invalid_budget_compare_range")
    months = list(range(start.month, end.month + 1))
    qs = BudgetMonth.objects.filter(year=start.year, month__in=months)
    if allowed_sites is not None and None not in allowed_sites:
        scoped = [s for s in allowed_sites if s is not None]
        qs = qs.filter(site_id__in=scoped)
    if site_filter is not None:
        qs = qs.filter(site_id=site_filter)
    if cost_center_id is not None:
        qs = qs.filter(center_id=cost_center_id)
    rows = qs.values("account_id").annotate(total=Sum("amount"))
    return {r["account_id"]: (r["total"] or ZERO).quantize(Decimal("0.01")) for r in rows}


def build_comparative_income_statement(
    ledger,
    *,
    start: date,
    end: date,
    compare_mode: str = "prior_period",
    compare_start: date | None = None,
    compare_end: date | None = None,
    allowed_sites=None,
    site_filter=None,
    cost_center_id=None,
) -> dict:
    if end < start:
        raise Problem("invalid_report_range")
    if compare_mode not in ("prior_period", "budget"):
        raise Problem("invalid_compare_mode")

    base_qs = _scoped_lines(
        ledger, allowed_sites=allowed_sites, site_filter=site_filter, cost_center_id=cost_center_id
    )
    curr_raw = dict(
        base_qs.filter(entry__date__gte=start, entry__date__lte=end, account__kind__in=("revenue", "expense"))
        .values("account_id")
        .annotate(total=Sum("amount"))
        .values_list("account_id", "total")
    )

    if compare_mode == "budget":
        comp_raw = _budget_totals_by_account(
            start, end, allowed_sites=allowed_sites, site_filter=site_filter, cost_center_id=cost_center_id
        )
        comp_label = f"Budget {start.isoformat()}..{end.isoformat()}"
    else:
        if compare_start is None or compare_end is None:
            raise Problem("missing_compare_range")
        if compare_end < compare_start:
            raise Problem("invalid_compare_range")
        comp_raw = dict(
            base_qs.filter(
                entry__date__gte=compare_start,
                entry__date__lte=compare_end,
                account__kind__in=("revenue", "expense"),
            )
            .values("account_id")
            .annotate(total=Sum("amount"))
            .values_list("account_id", "total")
        )
        comp_label = f"{compare_start.isoformat()}..{compare_end.isoformat()}"

    acct_ids = set(curr_raw.keys()) | set(comp_raw.keys())
    accounts = Account.objects.filter(ledger=ledger, pk__in=acct_ids, kind__in=("revenue", "expense")).order_by("code")

    revenue_rows = []
    expense_rows = []
    rev_curr_total = ZERO
    rev_comp_total = ZERO
    exp_curr_total = ZERO
    exp_comp_total = ZERO

    for acct in accounts:
        raw_c = (curr_raw.get(acct.pk) or ZERO).quantize(Decimal("0.01"))
        raw_p = (comp_raw.get(acct.pk) or ZERO).quantize(Decimal("0.01"))
        if acct.kind == "revenue":
            # Revenue is credit-normal (negative in signed lines); normalize positive for presentation
            c_val = -raw_c
            p_val = raw_p if compare_mode == "budget" else -raw_p
            var = (c_val - p_val).quantize(Decimal("0.01"))
            rev_curr_total += c_val
            rev_comp_total += p_val
            revenue_rows.append({
                "account_id": acct.pk,
                "code": acct.code,
                "name": acct.name,
                "section": "revenue",
                "current": str(c_val),
                "comparative": str(p_val),
                "variance": str(var),
                "variance_pct": _pct_variance(c_val, p_val),
            })
        else:
            # Expense is debit-normal (positive in signed lines)
            c_val = raw_c
            p_val = raw_p
            var = (c_val - p_val).quantize(Decimal("0.01"))
            exp_curr_total += c_val
            exp_comp_total += p_val
            expense_rows.append({
                "account_id": acct.pk,
                "code": acct.code,
                "name": acct.name,
                "section": "expense",
                "current": str(c_val),
                "comparative": str(p_val),
                "variance": str(var),
                "variance_pct": _pct_variance(c_val, p_val),
            })

    net_curr = (rev_curr_total - exp_curr_total).quantize(Decimal("0.01"))
    net_comp = (rev_comp_total - exp_comp_total).quantize(Decimal("0.01"))
    net_var = (net_curr - net_comp).quantize(Decimal("0.01"))

    return {
        "statement": "income_statement",
        "currency": ledger.currency,
        "compare_mode": compare_mode,
        "current_period": {"start": start.isoformat(), "end": end.isoformat()},
        "comparative_period": {
            "label": comp_label,
            "start": compare_start.isoformat() if compare_start else start.isoformat(),
            "end": compare_end.isoformat() if compare_end else end.isoformat(),
        },
        "sections": {
            "revenue": revenue_rows,
            "expenses": expense_rows,
        },
        "totals": {
            "revenue": {
                "current": str(rev_curr_total),
                "comparative": str(rev_comp_total),
                "variance": str((rev_curr_total - rev_comp_total).quantize(Decimal("0.01"))),
                "variance_pct": _pct_variance(rev_curr_total, rev_comp_total),
            },
            "expenses": {
                "current": str(exp_curr_total),
                "comparative": str(exp_comp_total),
                "variance": str((exp_curr_total - exp_comp_total).quantize(Decimal("0.01"))),
                "variance_pct": _pct_variance(exp_curr_total, exp_comp_total),
            },
            "net_income": {
                "current": str(net_curr),
                "comparative": str(net_comp),
                "variance": str(net_var),
                "variance_pct": _pct_variance(net_curr, net_comp),
            },
        },
    }


def build_comparative_balance_sheet(
    ledger,
    *,
    as_of: date,
    compare_as_of: date,
    allowed_sites=None,
    site_filter=None,
    cost_center_id=None,
) -> dict:
    base_qs = _scoped_lines(
        ledger, allowed_sites=allowed_sites, site_filter=site_filter, cost_center_id=cost_center_id
    )

    def _snapshot(cutoff: date) -> dict[int, Decimal]:
        return dict(
            base_qs.filter(entry__date__lte=cutoff)
            .values("account_id")
            .annotate(total=Sum("amount"))
            .values_list("account_id", "total")
        )

    curr_all = _snapshot(as_of)
    comp_all = _snapshot(compare_as_of)
    all_ids = set(curr_all.keys()) | set(comp_all.keys())
    accounts = Account.objects.filter(ledger=ledger, pk__in=all_ids).order_by("code")

    assets_rows = []
    liab_rows = []
    equity_rows = []

    assets_curr = ZERO
    assets_comp = ZERO
    liab_curr = ZERO
    liab_comp = ZERO
    eq_curr = ZERO
    eq_comp = ZERO
    retained_curr = ZERO
    retained_comp = ZERO

    for acct in accounts:
        raw_c = (curr_all.get(acct.pk) or ZERO).quantize(Decimal("0.01"))
        raw_p = (comp_all.get(acct.pk) or ZERO).quantize(Decimal("0.01"))
        if acct.kind == "asset":
            c_val, p_val = raw_c, raw_p
            assets_curr += c_val
            assets_comp += p_val
            assets_rows.append({
                "account_id": acct.pk,
                "code": acct.code,
                "name": acct.name,
                "section": "assets",
                "current": str(c_val),
                "comparative": str(p_val),
                "variance": str((c_val - p_val).quantize(Decimal("0.01"))),
                "variance_pct": _pct_variance(c_val, p_val),
            })
        elif acct.kind == "liability":
            c_val, p_val = -raw_c, -raw_p
            liab_curr += c_val
            liab_comp += p_val
            liab_rows.append({
                "account_id": acct.pk,
                "code": acct.code,
                "name": acct.name,
                "section": "liabilities",
                "current": str(c_val),
                "comparative": str(p_val),
                "variance": str((c_val - p_val).quantize(Decimal("0.01"))),
                "variance_pct": _pct_variance(c_val, p_val),
            })
        elif acct.kind == "equity":
            c_val, p_val = -raw_c, -raw_p
            eq_curr += c_val
            eq_comp += p_val
            equity_rows.append({
                "account_id": acct.pk,
                "code": acct.code,
                "name": acct.name,
                "section": "equity",
                "current": str(c_val),
                "comparative": str(p_val),
                "variance": str((c_val - p_val).quantize(Decimal("0.01"))),
                "variance_pct": _pct_variance(c_val, p_val),
            })
        elif acct.kind in ("revenue", "expense"):
            # Unclosed P&L balances flow into Current / Retained Earnings (credit-normal = -signed)
            retained_curr += -raw_c
            retained_comp += -raw_p

    retained_curr = retained_curr.quantize(Decimal("0.01"))
    retained_comp = retained_comp.quantize(Decimal("0.01"))
    if retained_curr != ZERO or retained_comp != ZERO:
        eq_curr += retained_curr
        eq_comp += retained_comp
        equity_rows.append({
            "account_id": None,
            "code": "NET-EARNINGS",
            "name": "Cumulative Net Earnings",
            "section": "equity",
            "current": str(retained_curr),
            "comparative": str(retained_comp),
            "variance": str((retained_curr - retained_comp).quantize(Decimal("0.01"))),
            "variance_pct": _pct_variance(retained_curr, retained_comp),
        })

    # IAS 1 para 79(a): Account 3900 Share Capital disclosure
    acct_3900 = Account.objects.filter(ledger=ledger, code="3900").first()
    sc_curr = ZERO
    sc_comp = ZERO
    if acct_3900 is not None:
        sc_curr = (-(curr_all.get(acct_3900.pk) or ZERO)).quantize(Decimal("0.01"))
        sc_comp = (-(comp_all.get(acct_3900.pk) or ZERO)).quantize(Decimal("0.01"))

    def _share_classes_snapshot(cutoff: date) -> tuple[list[dict], Decimal]:
        qs = EquityShareCapital.objects.filter(
            ledger=ledger,
            active=True,
            effective_date__lte=cutoff,
        ).order_by("code", "id")
        items = []
        total_shares = ZERO
        for sc in qs:
            shares = sc.shares_count.quantize(Decimal("0.01"))
            if sc.share_class in (
                EquityShareCapital.CLASS_ORDINARY,
                EquityShareCapital.CLASS_PREFERENCE,
            ):
                total_shares = (total_shares + shares).quantize(Decimal("0.01"))
            items.append({
                "id": sc.pk,
                "code": sc.code,
                "name": sc.name,
                "share_class": sc.share_class,
                "shares_count": str(shares),
                "weighting_factor": str(sc.weighting_factor),
                "preference_dividend_base": str(sc.preference_dividend_base.quantize(Decimal("0.01"))),
                "effective_date": sc.effective_date.isoformat(),
            })
        return items, total_shares

    sc_classes_curr, total_shares_curr = _share_classes_snapshot(as_of)
    sc_classes_comp, total_shares_comp = _share_classes_snapshot(compare_as_of)

    share_capital_disclosure = {
        "standard": "IAS 1.79(a)",
        "account_code": "3900",
        "account_id": acct_3900.pk if acct_3900 is not None else None,
        "account_name": acct_3900.name if acct_3900 is not None else "Share Capital",
        "carrying_amount": {
            "current": str(sc_curr),
            "comparative": str(sc_comp),
            "variance": str((sc_curr - sc_comp).quantize(Decimal("0.01"))),
            "variance_pct": _pct_variance(sc_curr, sc_comp),
        },
        "issued_shares": {
            "current": str(total_shares_curr),
            "comparative": str(total_shares_comp),
            "variance": str((total_shares_curr - total_shares_comp).quantize(Decimal("0.01"))),
        },
        "classes": {
            "current": sc_classes_curr,
            "comparative": sc_classes_comp,
        },
    }

    for row in equity_rows:
        if row.get("code") == "3900":
            row["disclosure"] = share_capital_disclosure

    liab_eq_curr = (liab_curr + eq_curr).quantize(Decimal("0.01"))
    liab_eq_comp = (liab_comp + eq_comp).quantize(Decimal("0.01"))

    return {
        "statement": "balance_sheet",
        "currency": ledger.currency,
        "as_of": as_of.isoformat(),
        "compare_as_of": compare_as_of.isoformat(),
        "balanced": {
            "current": assets_curr.quantize(Decimal("0.01")) == liab_eq_curr,
            "comparative": assets_comp.quantize(Decimal("0.01")) == liab_eq_comp,
        },
        "sections": {
            "assets": assets_rows,
            "liabilities": liab_rows,
            "equity": equity_rows,
        },
        "disclosures": {
            "share_capital": share_capital_disclosure,
        },
        "totals": {
            "assets": {
                "current": str(assets_curr.quantize(Decimal("0.01"))),
                "comparative": str(assets_comp.quantize(Decimal("0.01"))),
                "variance": str((assets_curr - assets_comp).quantize(Decimal("0.01"))),
                "variance_pct": _pct_variance(assets_curr, assets_comp),
            },
            "liabilities": {
                "current": str(liab_curr.quantize(Decimal("0.01"))),
                "comparative": str(liab_comp.quantize(Decimal("0.01"))),
                "variance": str((liab_curr - liab_comp).quantize(Decimal("0.01"))),
                "variance_pct": _pct_variance(liab_curr, liab_comp),
            },
            "equity": {
                "current": str(eq_curr.quantize(Decimal("0.01"))),
                "comparative": str(eq_comp.quantize(Decimal("0.01"))),
                "variance": str((eq_curr - eq_comp).quantize(Decimal("0.01"))),
                "variance_pct": _pct_variance(eq_curr, eq_comp),
            },
            "liabilities_and_equity": {
                "current": str(liab_eq_curr),
                "comparative": str(liab_eq_comp),
                "variance": str((liab_eq_curr - liab_eq_comp).quantize(Decimal("0.01"))),
                "variance_pct": _pct_variance(liab_eq_curr, liab_eq_comp),
            },
        },
    }
