from datetime import date, timedelta
from decimal import Decimal
from django.db.models import Q, Sum
from accounting.models import Account, Line

ZERO = Decimal("0.00")


def _q2(val: Decimal | None) -> Decimal:
    return (val or ZERO).quantize(Decimal("0.01"))


def _is_cash_account(acc: Account) -> bool:
    code = (acc.code or "").upper()
    name = (acc.name or "").lower()
    if acc.kind != "asset":
        return False
    return (
        code.startswith("CASH")
        or code.startswith("BANK")
        or code.startswith("101")
        or code.startswith("102")
        or "cash" in name
        or "bank" in name
    )


def _classify_non_cash_bs_account(acc: Account) -> str:
    code = (acc.code or "").upper()
    name = (acc.name or "").lower()
    if acc.kind == "asset":
        if (
            "FIXED-ASSET" in code
            or "ACCUM-DEPR" in code
            or "INTANGIBLE" in code
            or "ACCUM-AMORT" in code
            or "fixed asset" in name
            or "equipment" in name
            or "vehicle" in name
            or "building" in name
            or "intangible" in name
            or "accumulated depreciation" in name
        ):
            return "investing"
        if "INVENTORY" in code or "STOCK" in code or "inventory" in name or "stock" in name:
            return "wc_inventory"
        if "PREPAY" in code or "prepaid" in name or "prepayment" in name:
            return "wc_prepayments"
        return "wc_receivables"
    if acc.kind == "liability":
        if "LOAN" in code or "DEBT" in code or "LEASE" in code or "loan" in name or "borrowing" in name:
            return "financing"
        if "DEFERRED" in code or "SALES-PREPAY" in code or "deferred" in name or "unearned" in name:
            return "wc_deferred_revenue"
        return "wc_payables"
    return "financing"


def _compute_single_period_cash_flow(
    ledger,
    *,
    start: date,
    end: date,
    allowed_sites=None,
    site_filter: int | None = None,
    cost_center_id: int | None = None,
) -> dict:
    base_qs = Line.objects.filter(entry__ledger=ledger, entry__posted_at__isnull=False)
    if allowed_sites is not None and None not in allowed_sites:
        scoped_ids = [s for s in allowed_sites if s is not None]
        base_qs = base_qs.filter(Q(site_id__in=scoped_ids) | Q(site_id__isnull=True))
    if site_filter is not None:
        base_qs = base_qs.filter(site_id=site_filter)
    if cost_center_id is not None:
        base_qs = base_qs.filter(cost_center_id=cost_center_id)

    accounts = list(Account.objects.filter(ledger=ledger, detail=True).order_by("code"))
    cash_ids = [a.id for a in accounts if _is_cash_account(a)]
    rev_ids = [a.id for a in accounts if a.kind == "revenue"]
    exp_ids = [a.id for a in accounts if a.kind == "expense"]

    period_qs = base_qs.filter(entry__date__gte=start, entry__date__lte=end)
    before_qs = base_qs.filter(entry__date__lt=start)
    upto_end_qs = base_qs.filter(entry__date__lte=end)

    rev_total = _q2(-(period_qs.filter(account_id__in=rev_ids).aggregate(t=Sum("amount"))["t"] or ZERO))
    exp_total = _q2(period_qs.filter(account_id__in=exp_ids).aggregate(t=Sum("amount"))["t"] or ZERO)
    net_income = _q2(rev_total - exp_total)

    # Non-cash income statement adjustments
    depr_expense = ZERO
    amort_expense = ZERO
    disposal_gain_loss = ZERO
    unrealized_fx = ZERO

    for acc in accounts:
        code = (acc.code or "").upper()
        name = (acc.name or "").lower()
        if acc.kind in ("revenue", "expense"):
            mv = _q2(period_qs.filter(account_id=acc.id).aggregate(t=Sum("amount"))["t"] or ZERO)
            if mv == ZERO:
                continue
            if "DEPR" in code or "depreciation" in name:
                depr_expense = _q2(depr_expense + mv)
            elif "AMORT" in code or "amortization" in name:
                amort_expense = _q2(amort_expense + mv)
            elif "ASSET-DISPOSAL" in code or "disposal" in name:
                disposal_gain_loss = _q2(disposal_gain_loss + mv)
        if code in ("FX-UNREALIZED", "UNREALIZED-FX") or "unrealized" in name:
            mv = _q2(period_qs.filter(account_id=acc.id).aggregate(t=Sum("amount"))["t"] or ZERO)
            unrealized_fx = _q2(unrealized_fx + mv)

    # Balance sheet delta helper: closing - opening (natural debit-positive for assets, credit-positive for liab/equity)
    wc_receivables = ZERO
    wc_inventory = ZERO
    wc_prepayments = ZERO
    wc_payables = ZERO
    wc_deferred_revenue = ZERO
    investing_capex = ZERO
    investing_proceeds = ZERO
    financing_equity = ZERO
    financing_debt = ZERO

    # Extract asset disposal proceeds from asset_disposal entries directly so CapEx vs Disposal are clean
    disposal_cash_proceeds = _q2(
        period_qs.filter(entry__kind="asset_disposal", account_id__in=cash_ids).aggregate(t=Sum("amount"))["t"] or ZERO
    )
    disposal_cost_credit = ZERO
    disposal_accum_debit = ZERO
    for acc in accounts:
        code = (acc.code or "").upper()
        if "FIXED-ASSET" in code:
            disposal_cost_credit = _q2(
                disposal_cost_credit
                + (period_qs.filter(entry__kind="asset_disposal", account_id=acc.id).aggregate(t=Sum("amount"))["t"] or ZERO)
            )
        elif "ACCUM-DEPR" in code:
            disposal_accum_debit = _q2(
                disposal_accum_debit
                + (period_qs.filter(entry__kind="asset_disposal", account_id=acc.id).aggregate(t=Sum("amount"))["t"] or ZERO)
            )

    for acc in accounts:
        if acc.id in cash_ids or acc.kind in ("revenue", "expense"):
            continue
        code = (acc.code or "").upper()
        name = (acc.name or "").lower()
        # Exclude non-cash depreciation/amortization movements from investing delta
        non_disposal_period_mv = _q2(
            period_qs.filter(account_id=acc.id).exclude(entry__kind="asset_disposal").aggregate(t=Sum("amount"))["t"] or ZERO
        )
        if non_disposal_period_mv == ZERO:
            continue

        bucket = _classify_non_cash_bs_account(acc)
        if bucket == "wc_receivables":
            # Increase in asset (positive debit) = cash outflow (negative)
            wc_receivables = _q2(wc_receivables - non_disposal_period_mv)
        elif bucket == "wc_inventory":
            wc_inventory = _q2(wc_inventory - non_disposal_period_mv)
        elif bucket == "wc_prepayments":
            wc_prepayments = _q2(wc_prepayments - non_disposal_period_mv)
        elif bucket == "wc_payables":
            # Increase in liability (negative debit / credit) = cash inflow (positive)
            wc_payables = _q2(wc_payables - non_disposal_period_mv)
        elif bucket == "wc_deferred_revenue":
            wc_deferred_revenue = _q2(wc_deferred_revenue - non_disposal_period_mv)
        elif bucket == "investing":
            if "ACCUM-DEPR" in code or "ACCUM-AMORT" in code or "accumulated" in name:
                # Non-cash depreciation/amortization contra-asset offset is already added back in operating
                continue
            investing_capex = _q2(investing_capex - non_disposal_period_mv)
        elif bucket == "financing":
            if acc.kind == "equity":
                financing_equity = _q2(financing_equity - non_disposal_period_mv)
            else:
                financing_debt = _q2(financing_debt - non_disposal_period_mv)

    investing_proceeds = disposal_cash_proceeds

    operating_items = [
        {"code": "NET_INCOME", "label": "Net income", "amount": str(net_income)},
        {"code": "DEPRECIATION", "label": "Depreciation expense", "amount": str(depr_expense)},
        {"code": "AMORTIZATION", "label": "Amortization expense", "amount": str(amort_expense)},
        {"code": "DISPOSAL_GAIN_LOSS", "label": "Loss / (gain) on asset disposal", "amount": str(disposal_gain_loss)},
        {"code": "UNREALIZED_FX", "label": "Unrealized FX loss / (gain)", "amount": str(unrealized_fx)},
        {"code": "WC_RECEIVABLES", "label": "Change in receivables & other current assets", "amount": str(wc_receivables)},
        {"code": "WC_INVENTORY", "label": "Change in inventory", "amount": str(wc_inventory)},
        {"code": "WC_PREPAYMENTS", "label": "Change in prepaid expenses", "amount": str(wc_prepayments)},
        {"code": "WC_PAYABLES", "label": "Change in payables & accrued liabilities", "amount": str(wc_payables)},
        {"code": "WC_DEFERRED_REV", "label": "Change in deferred revenue & customer deposits", "amount": str(wc_deferred_revenue)},
    ]
    operating_total = _q2(sum(Decimal(i["amount"]) for i in operating_items))

    investing_items = [
        {"code": "CAPEX", "label": "Additions to property, equipment & intangibles", "amount": str(investing_capex)},
        {"code": "DISPOSAL_PROCEEDS", "label": "Proceeds from disposal of fixed assets", "amount": str(investing_proceeds)},
    ]
    investing_total = _q2(sum(Decimal(i["amount"]) for i in investing_items))

    financing_items = [
        {"code": "EQUITY_MOVEMENTS", "label": "Share capital & equity movements", "amount": str(financing_equity)},
        {"code": "DEBT_MOVEMENTS", "label": "Proceeds / (repayments) of borrowings", "amount": str(financing_debt)},
    ]
    financing_total = _q2(sum(Decimal(i["amount"]) for i in financing_items))

    net_cash_change = _q2(operating_total + investing_total + financing_total)
    opening_cash = _q2(before_qs.filter(account_id__in=cash_ids).aggregate(t=Sum("amount"))["t"] or ZERO)
    closing_cash = _q2(upto_end_qs.filter(account_id__in=cash_ids).aggregate(t=Sum("amount"))["t"] or ZERO)
    actual_cash_change = _q2(closing_cash - opening_cash)
    reconciliation_variance = _q2(actual_cash_change - net_cash_change)

    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "operating": {"items": operating_items, "total": str(operating_total)},
        "investing": {"items": investing_items, "total": str(investing_total)},
        "financing": {"items": financing_items, "total": str(financing_total)},
        "summary": {
            "operating_cash_flow": str(operating_total),
            "investing_cash_flow": str(investing_total),
            "financing_cash_flow": str(financing_total),
            "net_cash_change": str(net_cash_change),
            "opening_cash": str(opening_cash),
            "closing_cash": str(closing_cash),
            "actual_cash_change": str(actual_cash_change),
            "reconciliation_variance": str(reconciliation_variance),
            "is_reconciled": reconciliation_variance == ZERO,
        },
    }


def build_cash_flow_statement(
    ledger,
    *,
    start: date,
    end: date,
    compare_start: date | None = None,
    compare_end: date | None = None,
    allowed_sites=None,
    site_filter: int | None = None,
    cost_center_id: int | None = None,
) -> dict:
    current = _compute_single_period_cash_flow(
        ledger,
        start=start,
        end=end,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
        cost_center_id=cost_center_id,
    )
    if compare_start is None or compare_end is None:
        span_days = (end - start).days + 1
        compare_end = start - timedelta(days=1)
        compare_start = compare_end - timedelta(days=span_days - 1)

    comparative = _compute_single_period_cash_flow(
        ledger,
        start=compare_start,
        end=compare_end,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
        cost_center_id=cost_center_id,
    )
    return {
        "statement": "cash_flow",
        "method": "indirect",
        "standard": "IAS 7",
        "currency": ledger.currency,
        "site_id": site_filter,
        "cost_center_id": cost_center_id,
        "current": current,
        "comparative": comparative,
    }
