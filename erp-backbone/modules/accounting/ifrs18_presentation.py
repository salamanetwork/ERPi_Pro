from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from backbone.access import audit
from backbone.http import Problem
from .models import Account, Line, ManagementPerformanceMeasure, Period
from .services import ledger_lock

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")
REVENUE_KINDS = ("revenue", "income")
INCOME_STATEMENT_KINDS = ("revenue", "income", "expense")
VALID_IFRS18_CATEGORIES = {
    Account.IFRS18_OPERATING,
    Account.IFRS18_INVESTING,
    Account.IFRS18_FINANCING,
    Account.IFRS18_INCOME_TAX,
}


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def resolve_account_ifrs18_category(account: Account) -> str:
    """Resolve explicit Account.ifrs18_category first; fall back deterministically (code -> name) if unset."""
    explicit = (getattr(account, "ifrs18_category", "") or "").strip()
    if explicit:
        if explicit not in VALID_IFRS18_CATEGORIES:
            raise Problem("ifrs18_invalid_account_category", 409, field=account.code, reason="invalid")
        return explicit

    code = (account.code or "").strip()
    name_lower = (account.name or "").lower()
    if code.startswith(("89", "9")) or "tax" in name_lower:
        return Account.IFRS18_INCOME_TAX
    if code.startswith("75") or any(k in name_lower for k in ("interest", "finance", "borrowing", "lease interest")):
        return Account.IFRS18_FINANCING
    if code.startswith("71") or any(k in name_lower for k in ("investment", "dividend", "associate", "fair value")):
        return Account.IFRS18_INVESTING
    return Account.IFRS18_OPERATING


@transaction.atomic
def upsert_ifrs18_mpm(
    *,
    ledger_id: int,
    code: str,
    name: str,
    user,
    subtotal_category: str = ManagementPerformanceMeasure.CATEGORY_OPERATING,
    adjustment_amount_base="0.00",
    tax_effect_base="0.00",
    nci_effect_base="0.00",
    rationale: str = "",
    active: bool = True,
):
    ledger = ledger_lock()
    obj, _ = ManagementPerformanceMeasure.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "name": name,
            "subtotal_category": subtotal_category,
            "adjustment_amount_base": _q2(adjustment_amount_base),
            "tax_effect_base": _q2(tax_effect_base),
            "nci_effect_base": _q2(nci_effect_base),
            "rationale": rationale,
            "active": bool(active),
        },
    )
    audit(user, "accounting.ifrs18.mpm.upsert", f"ManagementPerformanceMeasure:{obj.id}")
    return obj


def generate_ifrs18_income_statement(ledger, period: Period):
    """IFRS 18 Mandatory Subtotals: Operating, Investing, Financing & Tax Categories + MPM Reconciliation."""
    all_posted_lines = Line.objects.select_related("account").filter(
        entry__ledger=ledger,
        entry__period=period,
        entry__posted_at__isnull=False,
    )
    if all_posted_lines.exists() and not Account.objects.filter(ledger=ledger, kind__in=REVENUE_KINDS).exists():
        raise Problem("ifrs18_no_revenue_accounts_found", 409)

    lines = all_posted_lines.filter(account__kind__in=INCOME_STATEMENT_KINDS)

    total_revenue = ZERO
    total_expense = ZERO
    operating = ZERO
    investing = ZERO
    financing = ZERO
    income_tax = ZERO

    for ln in lines:
        profit_impact = -ln.amount
        if ln.account.kind in REVENUE_KINDS:
            total_revenue = _q2(total_revenue + profit_impact)
        elif ln.account.kind == "expense":
            total_expense = _q2(total_expense + ln.amount)

        category = resolve_account_ifrs18_category(ln.account)
        if category == Account.IFRS18_INCOME_TAX:
            income_tax = _q2(income_tax + profit_impact)
        elif category == Account.IFRS18_FINANCING:
            financing = _q2(financing + profit_impact)
        elif category == Account.IFRS18_INVESTING:
            investing = _q2(investing + profit_impact)
        else:
            operating = _q2(operating + profit_impact)

    profit_before_financing_and_tax = _q2(operating + investing)
    profit_before_tax = _q2(profit_before_financing_and_tax + financing)
    net_profit = _q2(profit_before_tax + income_tax)

    mpms = ManagementPerformanceMeasure.objects.filter(ledger=ledger, active=True).order_by("code", "id")
    mpm_rows = []
    for m in mpms:
        base_subtotal = {
            ManagementPerformanceMeasure.CATEGORY_OPERATING: operating,
            ManagementPerformanceMeasure.CATEGORY_INVESTING: investing,
            ManagementPerformanceMeasure.CATEGORY_FINANCING: financing,
        }.get(m.subtotal_category, operating)
        adjusted_mpm = _q2(base_subtotal + m.adjustment_amount_base)
        mpm_rows.append({
            "id": m.id,
            "code": m.code,
            "name": m.name,
            "subtotal_category": m.subtotal_category,
            "ifrs_subtotal_base": f"{base_subtotal:.2f}",
            "adjustment_amount_base": f"{m.adjustment_amount_base:.2f}",
            "tax_effect_base": f"{m.tax_effect_base:.2f}",
            "nci_effect_base": f"{m.nci_effect_base:.2f}",
            "adjusted_mpm_base": f"{adjusted_mpm:.2f}",
            "rationale": m.rationale,
        })

    return {
        "period_id": period.id,
        "total_revenue_base": f"{total_revenue:.2f}",
        "total_expense_base": f"{total_expense:.2f}",
        "operating_profit_base": f"{operating:.2f}",
        "investing_category_base": f"{investing:.2f}",
        "profit_before_financing_and_tax_base": f"{profit_before_financing_and_tax:.2f}",
        "financing_category_base": f"{financing:.2f}",
        "profit_before_tax_base": f"{profit_before_tax:.2f}",
        "income_tax_category_base": f"{income_tax:.2f}",
        "net_profit_base": f"{net_profit:.2f}",
        "mpm_reconciliations": mpm_rows,
    }
