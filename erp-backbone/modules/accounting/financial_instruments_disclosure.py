from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db.models import Q, Sum

from .models import Account, ECLRun, Line
from .services import fx_exposure_report

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val) -> Decimal:
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _classify_ifrs9_category(account: Account) -> str:
    code = (account.code or "").strip()
    name_l = (account.name or "").lower()
    if "fvoci" in name_l or "fair value through oci" in name_l:
        return "FVOCI"
    if "fvtpl" in name_l or "fair value through profit" in name_l or "trading" in name_l:
        return "FVTPL"
    if code.startswith(("11", "12", "13", "21", "22", "23", "24")):
        return "AMORTIZED_COST"
    return "AMORTIZED_COST"


def build_ifrs7_disclosures(
    ledger,
    *,
    as_of: date,
    allowed_sites=None,
    site_filter=None,
) -> dict:
    """IFRS 7 Financial Instruments: Carrying Categories & Quantitative Risk Disclosures."""
    lines_qs = Line.objects.filter(
        entry__ledger=ledger,
        entry__posted_at__isnull=False,
        entry__date__lte=as_of,
    )
    if allowed_sites is not None and None not in allowed_sites:
        scoped = [s for s in allowed_sites if s is not None]
        lines_qs = lines_qs.filter(Q(site_id__in=scoped) | Q(site_id__isnull=True))
    if site_filter is not None:
        lines_qs = lines_qs.filter(site_id=site_filter)

    balances = dict(
        lines_qs.values("account_id")
        .annotate(total=Sum("amount"))
        .values_list("account_id", "total")
    )

    accounts = Account.objects.filter(
        ledger=ledger,
        kind__in=("asset", "liability"),
        pk__in=balances.keys(),
    ).order_by("code")

    categories = {
        "AMORTIZED_COST": {"financial_assets": ZERO, "financial_liabilities": ZERO, "accounts": []},
        "FVOCI": {"financial_assets": ZERO, "financial_liabilities": ZERO, "accounts": []},
        "FVTPL": {"financial_assets": ZERO, "financial_liabilities": ZERO, "accounts": []},
    }

    liquid_assets = ZERO
    short_term_liabilities = ZERO
    long_term_liabilities = ZERO
    receivables_gross = ZERO

    for acct in accounts:
        raw = _q2(balances.get(acct.pk) or ZERO)
        if raw == ZERO:
            continue
        code = (acct.code or "").strip()
        name_l = (acct.name or "").lower()
        is_financial = (
            code.startswith(("11", "12", "21", "22", "23", "24"))
            or any(k in name_l for k in ("cash", "bank", "receivable", "payable", "loan", "debt", "investment", "lease"))
        )
        if not is_financial:
            continue

        cat = _classify_ifrs9_category(acct)
        if acct.kind == "asset":
            carrying = raw
            categories[cat]["financial_assets"] = _q2(categories[cat]["financial_assets"] + carrying)
            if code.startswith("11") or "cash" in name_l or "bank" in name_l:
                liquid_assets = _q2(liquid_assets + carrying)
            if code.startswith("12") or "receivable" in name_l:
                receivables_gross = _q2(receivables_gross + carrying)
        else:
            carrying = _q2(-raw)
            categories[cat]["financial_liabilities"] = _q2(categories[cat]["financial_liabilities"] + carrying)
            if code.startswith(("21", "22")) or "payable" in name_l or "accrual" in name_l:
                short_term_liabilities = _q2(short_term_liabilities + carrying)
            else:
                long_term_liabilities = _q2(long_term_liabilities + carrying)

        categories[cat]["accounts"].append({
            "account_id": acct.pk,
            "code": acct.code,
            "name": acct.name,
            "kind": acct.kind,
            "carrying_amount": str(carrying),
        })

    latest_ecl = (
        ECLRun.objects.filter(ledger=ledger, as_of_date__lte=as_of)
        .order_by("-as_of_date", "-id")
        .first()
    )
    ecl_allowance = _q2(latest_ecl.total_allowance_base) if latest_ecl else ZERO
    net_credit_exposure = _q2(max(ZERO, receivables_gross - ecl_allowance))

    fx_report = fx_exposure_report(
        ledger,
        as_of,
        allowed_sites=allowed_sites,
        site_filter=site_filter,
    )
    fx_items = fx_report.get("items", []) if isinstance(fx_report, dict) else []
    total_fx_net = ZERO
    for item in fx_items:
        net_val = Decimal(str(item.get("net_base") or item.get("base_balance") or "0.00"))
        total_fx_net = _q2(total_fx_net + abs(net_val))
    fx_shock_5pct = _q2(total_fx_net * Decimal("0.05"))

    return {
        "standard": "IFRS 7",
        "as_of": as_of.isoformat(),
        "currency": ledger.currency,
        "categories_of_financial_instruments": {
            k: {
                "financial_assets": str(v["financial_assets"]),
                "financial_liabilities": str(v["financial_liabilities"]),
                "accounts": v["accounts"],
            }
            for k, v in categories.items()
        },
        "risk_disclosures": {
            "credit_risk": {
                "gross_receivables_exposure": str(receivables_gross),
                "expected_credit_loss_allowance": str(ecl_allowance),
                "net_credit_exposure": str(net_credit_exposure),
                "latest_ecl_run_date": latest_ecl.as_of_date.isoformat() if latest_ecl else None,
            },
            "liquidity_risk": {
                "liquid_cash_and_bank": str(liquid_assets),
                "maturity_less_than_1_year": str(short_term_liabilities),
                "maturity_1_to_5_years": str(long_term_liabilities),
                "net_short_term_liquidity_gap": str(_q2(liquid_assets - short_term_liabilities)),
            },
            "market_risk_fx_sensitivity": {
                "aggregate_foreign_currency_exposure_base": str(total_fx_net),
                "pnl_impact_plus_5pct_shift": str(fx_shock_5pct),
                "pnl_impact_minus_5pct_shift": str(_q2(-fx_shock_5pct)),
                "currency_breakdown": fx_items,
            },
        },
    }
