from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from backbone.access import audit
from .deferred_tax import get_or_create_dt_config, preview_period_deferred_tax
from .models import Account, CorporateTaxAdjustment, CorporateTaxReturn, Line, Period
from .engine_base import FinancialEngine
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")
UAE_CT_THRESHOLD = Decimal("375000.00")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _ensure_ct_accounts(ledger):
    specs = [
        ("CORP-TAX-EXPENSE", "Corporate Income Tax Expense (IAS 12)", "expense"),
        ("CORP-TAX-PAYABLE", "Corporate Income Tax Payable (IAS 12)", "liability"),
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
def add_corporate_tax_adjustment(
    *,
    ledger_id: int,
    period_id: int,
    code: str,
    description: str,
    adjustment_type: str,
    amount_base,
    user,
    notes: str = "",
):
    ledger = ledger_lock()
    period = Period.objects.get(pk=period_id, ledger=ledger)
    adj, _ = CorporateTaxAdjustment.objects.update_or_create(
        ledger=ledger,
        period=period,
        code=code,
        defaults={
            "description": description,
            "adjustment_type": adjustment_type,
            "amount_base": _q2(amount_base),
            "notes": notes,
            "created_by": getattr(user, "username", "") or "system",
        },
    )
    audit(user, "accounting.corporate_tax.adjustment", f"CorporateTaxAdjustment:{adj.id}")
    return adj


def preview_period_corporate_tax(ledger, period, threshold_override=None):
    cfg = get_or_create_dt_config(ledger)
    rate = Decimal(cfg.corporate_tax_rate)
    threshold = _q2(threshold_override) if threshold_override is not None else UAE_CT_THRESHOLD

    # Accounting profit = Income credits (-amount) minus Expense debits (+amount) excluding CORP-TAX-EXPENSE & DEFERRED-TAX-EXPENSE
    lines_qs = Line.objects.filter(
        entry__ledger=ledger,
        entry__posted_at__isnull=False,
        entry__date__gte=period.start,
        entry__date__lte=period.end,
    ).exclude(account__code__in=["CORP-TAX-EXPENSE", "DEFERRED-TAX-EXPENSE"])

    income_net = (
        lines_qs.filter(account__kind="income").aggregate(total=Sum("amount"))["total"] or ZERO
    )
    expense_net = (
        lines_qs.filter(account__kind="expense").aggregate(total=Sum("amount"))["total"] or ZERO
    )
    accounting_profit = _q2(-Decimal(income_net) - Decimal(expense_net))

    adjs = list(CorporateTaxAdjustment.objects.filter(ledger=ledger, period=period).order_by("code"))
    addbacks = ZERO
    exemptions = ZERO
    breakdown = []
    for a in adjs:
        amt = _q2(a.amount_base)
        if a.adjustment_type == CorporateTaxAdjustment.TYPE_ADDBACK:
            addbacks = _q2(addbacks + amt)
        else:
            exemptions = _q2(exemptions + amt)
        breakdown.append(
            {
                "code": a.code,
                "description": a.description,
                "adjustment_type": a.adjustment_type,
                "amount_base": f"{amt:.2f}",
            }
        )

    taxable_income = _q2(accounting_profit + addbacks - exemptions)
    if taxable_income > threshold:
        taxable_above = _q2(taxable_income - threshold)
    else:
        taxable_above = ZERO

    current_tax = _q2(taxable_above * rate)
    dt_preview = preview_period_deferred_tax(ledger, period)
    dt_movement = _q2(-Decimal(dt_preview["net_dta_movement_base"]))
    total_tax_expense = _q2(current_tax + dt_movement)

    return {
        "period_id": period.id,
        "as_of_date": period.end.isoformat(),
        "jurisdiction": cfg.jurisdiction,
        "corporate_tax_rate": f"{rate:.4f}",
        "accounting_profit_base": f"{accounting_profit:.2f}",
        "non_deductible_addbacks_base": f"{addbacks:.2f}",
        "exempt_income_base": f"{exemptions:.2f}",
        "taxable_income_base": f"{taxable_income:.2f}",
        "exempt_threshold_base": f"{threshold:.2f}",
        "taxable_above_threshold_base": f"{taxable_above:.2f}",
        "current_tax_expense_base": f"{current_tax:.2f}",
        "deferred_tax_movement_base": f"{dt_movement:.2f}",
        "total_tax_expense_base": f"{total_tax_expense:.2f}",
        "adjustments": breakdown,
    }


@transaction.atomic
def execute_period_corporate_tax_run(ledger_id: int, period, user, threshold_override=None):
    ledger = ledger_lock()
    accounts = _ensure_ct_accounts(ledger)
    existing = FinancialEngine.lock_records(CorporateTaxReturn.objects).filter(ledger=ledger, period=period).first()
    if existing and existing.status == CorporateTaxReturn.STATUS_POSTED:
        return existing

    preview = preview_period_corporate_tax(ledger, period, threshold_override=threshold_override)
    current_tax = Decimal(preview["current_tax_expense_base"])
    entry = None

    if current_tax > ZERO:
        values = [
            (accounts["CORP-TAX-EXPENSE"], current_tax, None, None),
            (accounts["CORP-TAX-PAYABLE"], -current_tax, None, None),
        ]
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"UAE Corporate Tax Provision ({period.end.isoformat()})",
            "corporate_tax",
            values,
        )

    defaults = {
        "as_of_date": period.end,
        "status": CorporateTaxReturn.STATUS_POSTED,
        "accounting_profit_base": Decimal(preview["accounting_profit_base"]),
        "non_deductible_addbacks_base": Decimal(preview["non_deductible_addbacks_base"]),
        "exempt_income_base": Decimal(preview["exempt_income_base"]),
        "taxable_income_base": Decimal(preview["taxable_income_base"]),
        "exempt_threshold_base": Decimal(preview["exempt_threshold_base"]),
        "taxable_above_threshold_base": Decimal(preview["taxable_above_threshold_base"]),
        "tax_rate": Decimal(preview["corporate_tax_rate"]),
        "current_tax_expense_base": current_tax,
        "deferred_tax_movement_base": Decimal(preview["deferred_tax_movement_base"]),
        "total_tax_expense_base": Decimal(preview["total_tax_expense_base"]),
        "adjustment_breakdown": preview["adjustments"],
        "entry": entry,
        "posted_by": getattr(user, "username", "") or "system",
        "posted_at": timezone.now(),
    }

    if existing:
        for k, v in defaults.items():
            setattr(existing, k, v)
        existing.save()
        ct_run = existing
    else:
        ct_run = CorporateTaxReturn.objects.create(ledger=ledger, period=period, **defaults)

    audit(user, "accounting.corporate_tax.posted", f"CorporateTaxReturn:{ct_run.id}")
    return ct_run
