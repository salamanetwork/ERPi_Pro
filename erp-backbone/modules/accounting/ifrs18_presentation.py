from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.db.models import Sum
from backbone.access import audit
from .models import Line, ManagementPerformanceMeasure, Period
from .services import ledger_lock

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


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
    lines = Line.objects.select_related("account").filter(
        entry__ledger=ledger,
        entry__period=period,
        entry__posted_at__isnull=False,
        account__kind__in=("income", "expense"),
    )

    operating = ZERO
    investing = ZERO
    financing = ZERO
    income_tax = ZERO

    for ln in lines:
        # Sign convention: credit (income) < 0, debit (expense) > 0 -> profit impact = -base_amount
        profit_impact = -ln.amount
        code = (ln.account.code or "").strip()
        name_lower = (ln.account.name or "").lower()
        if "tax" in name_lower or code.startswith("89") or code.startswith("9"):
            income_tax = _q2(income_tax + profit_impact)
        elif any(k in name_lower for k in ("interest", "finance", "borrowing", "lease interest")) or code.startswith("75"):
            financing = _q2(financing + profit_impact)
        elif any(k in name_lower for k in ("investment", "dividend", "associate", "fair value")) or code.startswith("71"):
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
        "operating_profit_base": f"{operating:.2f}",
        "investing_category_base": f"{investing:.2f}",
        "profit_before_financing_and_tax_base": f"{profit_before_financing_and_tax:.2f}",
        "financing_category_base": f"{financing:.2f}",
        "profit_before_tax_base": f"{profit_before_tax:.2f}",
        "income_tax_category_base": f"{income_tax:.2f}",
        "net_profit_base": f"{net_profit:.2f}",
        "mpm_reconciliations": mpm_rows,
    }
