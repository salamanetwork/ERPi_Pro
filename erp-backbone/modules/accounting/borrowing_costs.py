from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from backbone.access import audit
from .models import (
    Account,
    BorrowingCostCapitalizationRun,
    Period,
    QualifyingAssetProject,
)
from .engine_base import FinancialEngine
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _ensure_ias23_accounts(ledger):
    specs = [
        ("ASSET-UNDER-CONSTRUCTION", "Qualifying Assets Under Construction (IAS 23)", "asset"),
        ("FINANCE-COST-CAPITALIZED", "Capitalized Borrowing Costs Offset (IAS 23)", "expense"),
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
def create_qualifying_asset_project(
    *,
    ledger_id: int,
    code: str,
    name: str,
    commencement_date,
    user,
    site_id=None,
    project_id=None,
    asset_id=None,
    borrowing_type: str = QualifyingAssetProject.BORROWING_SPECIFIC,
    annual_interest_rate="0.0600",
    accumulated_expenditure_base="0.00",
    specific_borrowing_principal_base="0.00",
    temporary_investment_income_base="0.00",
    cessation_date=None,
    status: str = QualifyingAssetProject.STATUS_ACTIVE,
    notes: str = "",
):
    ledger = ledger_lock()
    qa, _ = QualifyingAssetProject.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "site_id": site_id,
            "project_id": project_id,
            "asset_id": asset_id,
            "name": name,
            "borrowing_type": borrowing_type,
            "annual_interest_rate": Decimal(str(annual_interest_rate)),
            "accumulated_expenditure_base": _q2(accumulated_expenditure_base),
            "specific_borrowing_principal_base": _q2(specific_borrowing_principal_base),
            "temporary_investment_income_base": _q2(temporary_investment_income_base),
            "commencement_date": commencement_date,
            "cessation_date": cessation_date,
            "status": status,
            "notes": notes,
        },
    )
    audit(user, "accounting.ias23.qualifying_asset", f"QualifyingAssetProject:{qa.id}")
    return qa


def _period_months_factor(period: Period) -> Decimal:
    days = (period.end - period.start).days + 1
    months = max(1, round(days / 30))
    return Decimal(months) / Decimal("12")


def preview_period_borrowing_costs(ledger, period: Period):
    factor = _period_months_factor(period)
    eligible = QualifyingAssetProject.objects.filter(
        ledger=ledger,
        status=QualifyingAssetProject.STATUS_ACTIVE,
        commencement_date__lte=period.end,
    ).order_by("code", "id")

    breakdown = []
    total_cap = ZERO

    for qa in eligible:
        if qa.cessation_date and qa.cessation_date < period.start:
            continue

        rate = Decimal(qa.annual_interest_rate)
        if qa.borrowing_type == QualifyingAssetProject.BORROWING_SPECIFIC:
            # IAS 23.12: actual borrowing costs on specific funds less temporary investment income
            principal = qa.specific_borrowing_principal_base or qa.accumulated_expenditure_base
            gross_interest = _q2(principal * rate * factor)
            temp_income = _q2(qa.temporary_investment_income_base * factor)
            cap_amount = max(ZERO, _q2(gross_interest - temp_income))
        else:
            # IAS 23.14: capitalization rate applied to weighted-average expenditures
            cap_amount = max(ZERO, _q2(qa.accumulated_expenditure_base * rate * factor))

        total_cap = _q2(total_cap + cap_amount)
        breakdown.append({
            "qualifying_asset_id": qa.id,
            "code": qa.code,
            "name": qa.name,
            "borrowing_type": qa.borrowing_type,
            "annual_interest_rate": f"{rate:.4f}",
            "capitalized_amount_base": f"{cap_amount:.2f}",
        })

    return {
        "period_id": period.id,
        "as_of_date": period.end.isoformat(),
        "eligible_projects_count": len(breakdown),
        "total_capitalized_base": f"{total_cap:.2f}",
        "project_breakdown": breakdown,
    }


@transaction.atomic
def execute_period_borrowing_costs_run(ledger_id: int, period: Period, user):
    ledger = ledger_lock()
    existing = FinancialEngine.lock_records(BorrowingCostCapitalizationRun.objects).filter(
        ledger=ledger, period=period, status=BorrowingCostCapitalizationRun.STATUS_POSTED
    ).first()
    if existing is not None:
        return existing

    accounts = _ensure_ias23_accounts(ledger)
    preview = preview_period_borrowing_costs(ledger, period)
    total_cap = _q2(preview["total_capitalized_base"])

    entry = None
    if total_cap > ZERO:
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"IAS 23 Borrowing Cost Capitalization ({period.start}..{period.end})",
            "ias23_borrowing",
            [
                (accounts["ASSET-UNDER-CONSTRUCTION"], total_cap, None, None),
                (accounts["FINANCE-COST-CAPITALIZED"], -total_cap, None, None),
            ],
        )

    for row in preview["project_breakdown"]:
        qa = QualifyingAssetProject.objects.get(pk=row["qualifying_asset_id"])
        qa.capitalized_to_date_base = _q2(qa.capitalized_to_date_base + _q2(row["capitalized_amount_base"]))
        qa.save(update_fields=["capitalized_to_date_base"])

    run, _ = BorrowingCostCapitalizationRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": BorrowingCostCapitalizationRun.STATUS_POSTED,
            "total_capitalized_base": total_cap,
            "project_breakdown": preview["project_breakdown"],
            "entry": entry,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ias23.run", f"BorrowingCostCapitalizationRun:{run.id}")
    return run
