from decimal import Decimal, ROUND_HALF_UP

from django.apps import apps as apps_registry
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from backbone.access import audit
from .models import (
    Account,
    ContractRevenueScheduleRun,
    PerformanceObligation,
    Period,
    RevenueContract,
)
from .engine_base import FinancialEngine
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")
Q4 = Decimal("0.0001")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _q4(val):
    return Decimal(val).quantize(Q4, rounding=ROUND_HALF_UP)


def _ensure_ifrs15_accounts(ledger):
    specs = [
        ("CONTRACT-ASSET", "Contract Assets / Unbilled Revenue (IFRS 15)", "asset"),
        ("CONTRACT-LIABILITY", "Contract Liabilities / Deferred Revenue (IFRS 15)", "liability"),
        ("CONTRACT-REVENUE", "Contract Revenue Recognized Over Time (IFRS 15)", "income"),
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
def create_revenue_contract(
    *,
    ledger_id: int,
    contract_number: str,
    customer_name: str,
    contract_date,
    total_transaction_price_base,
    obligations: list,
    user,
    site_id=None,
    project_id=None,
    billed_to_date_base=ZERO,
    notes: str = "",
):
    ledger = ledger_lock()
    total_price = _q2(total_transaction_price_base)
    contract = RevenueContract.objects.create(
        ledger=ledger,
        site_id=site_id,
        project_id=project_id,
        contract_number=contract_number,
        customer_name=customer_name,
        contract_date=contract_date,
        total_transaction_price_base=total_price,
        billed_to_date_base=_q2(billed_to_date_base),
        notes=notes,
        created_by=getattr(user, "username", "") or "system",
    )

    total_ssp = sum((_q2(o["standalone_selling_price_base"]) for o in obligations), ZERO)
    allocated_running = ZERO

    for idx, ob in enumerate(obligations):
        ssp = _q2(ob["standalone_selling_price_base"])
        if idx == len(obligations) - 1:
            alloc = _q2(total_price - allocated_running)
        elif total_ssp > ZERO:
            alloc = _q2((ssp / total_ssp) * total_price)
            allocated_running = _q2(allocated_running + alloc)
        else:
            alloc = ZERO

        PerformanceObligation.objects.create(
            contract=contract,
            code=str(ob["code"]),
            description=str(ob["description"]),
            standalone_selling_price_base=ssp,
            allocated_price_base=alloc,
            recognition_method=str(ob.get("recognition_method", PerformanceObligation.METHOD_COST)),
            estimated_total_cost_base=_q2(ob.get("estimated_total_cost_base", ZERO)),
            actual_cost_to_date_base=_q2(ob.get("actual_cost_to_date_base", ZERO)),
            estimated_total_hours=_q2(ob.get("estimated_total_hours", ZERO)),
            actual_hours_to_date=_q2(ob.get("actual_hours_to_date", ZERO)),
            manual_completion_pct=_q4(ob.get("manual_completion_pct", ZERO)),
        )

    audit(user, "accounting.ifrs15.contract_created", f"RevenueContract:{contract.id}")
    return contract


@transaction.atomic
def update_obligation_progress(
    *,
    obligation_id: int,
    user,
    actual_cost_to_date_base=None,
    actual_hours_to_date=None,
    manual_completion_pct=None,
    billed_to_date_base=None,
):
    ledger_lock()
    ob = PerformanceObligation.objects.select_related("contract").get(pk=obligation_id)
    if actual_cost_to_date_base is not None:
        ob.actual_cost_to_date_base = _q2(actual_cost_to_date_base)
    if actual_hours_to_date is not None:
        ob.actual_hours_to_date = _q2(actual_hours_to_date)
    if manual_completion_pct is not None:
        ob.manual_completion_pct = _q4(manual_completion_pct)
    ob.save()

    if billed_to_date_base is not None:
        ob.contract.billed_to_date_base = _q2(billed_to_date_base)
        ob.contract.save(update_fields=["billed_to_date_base"])

    audit(user, "accounting.ifrs15.obligation_updated", f"PerformanceObligation:{ob.id}")
    return ob


def _obligation_completion_ratio(ob: PerformanceObligation) -> Decimal:
    if ob.recognition_method == PerformanceObligation.METHOD_COST:
        if ob.estimated_total_cost_base <= ZERO:
            return ZERO
        ratio = ob.actual_cost_to_date_base / ob.estimated_total_cost_base
    elif ob.recognition_method == PerformanceObligation.METHOD_HOURS:
        hours = ob.actual_hours_to_date
        if hours <= ZERO and ob.contract.project_id:
            TimeAllocation = apps_registry.get_model("projects", "TimeAllocation")
            secs = (
                TimeAllocation.objects.filter(task__project_id=ob.contract.project_id).aggregate(
                    total=Sum("approved_seconds")
                )["total"]
                or 0
            )
            hours = Decimal(secs) / Decimal("3600")
        if ob.estimated_total_hours <= ZERO:
            return ZERO
        ratio = hours / ob.estimated_total_hours
    else:
        ratio = Decimal(ob.manual_completion_pct) / Decimal("100.00")

    if ratio < ZERO:
        return ZERO
    if ratio > Decimal("1.0000"):
        return Decimal("1.0000")
    return _q4(ratio)


def preview_period_contract_revenue(ledger, period):
    contracts = list(
        RevenueContract.objects.filter(
            ledger=ledger,
            status=RevenueContract.STATUS_ACTIVE,
            contract_date__lte=period.end,
        )
        .prefetch_related("obligations")
        .order_by("contract_number")
    )

    total_rev_delta = ZERO
    total_asset_delta = ZERO
    total_liab_delta = ZERO
    breakdown = []

    for c in contracts:
        prior_asset = c.contract_asset_balance_base
        prior_liab = c.contract_liability_balance_base
        contract_rev_delta = ZERO
        ob_list = []

        for ob in c.obligations.all():
            pct = _obligation_completion_ratio(ob)
            target_cum_rev = _q2(ob.allocated_price_base * pct)
            delta = _q2(target_cum_rev - ob.recognized_amount_base)
            if delta < ZERO:
                delta = ZERO
            contract_rev_delta = _q2(contract_rev_delta + delta)
            ob_list.append(
                {
                    "obligation_id": ob.id,
                    "code": ob.code,
                    "allocated_price_base": f"{ob.allocated_price_base:.2f}",
                    "completion_pct": f"{(pct * Decimal('100')):.2f}",
                    "target_cumulative_base": f"{target_cum_rev:.2f}",
                    "prior_recognized_base": f"{ob.recognized_amount_base:.2f}",
                    "period_revenue_delta_base": f"{delta:.2f}",
                }
            )

        new_recognized = _q2(c.recognized_to_date_base + contract_rev_delta)
        new_asset = _q2(new_recognized - c.billed_to_date_base) if new_recognized > c.billed_to_date_base else ZERO
        new_liab = _q2(c.billed_to_date_base - new_recognized) if c.billed_to_date_base > new_recognized else ZERO

        asset_delta = _q2(new_asset - prior_asset)
        liab_delta = _q2(new_liab - prior_liab)

        total_rev_delta = _q2(total_rev_delta + contract_rev_delta)
        total_asset_delta = _q2(total_asset_delta + asset_delta)
        total_liab_delta = _q2(total_liab_delta + liab_delta)

        breakdown.append(
            {
                "contract_id": c.id,
                "contract_number": c.contract_number,
                "customer_name": c.customer_name,
                "transaction_price_base": f"{c.total_transaction_price_base:.2f}",
                "billed_to_date_base": f"{c.billed_to_date_base:.2f}",
                "prior_recognized_base": f"{c.recognized_to_date_base:.2f}",
                "period_revenue_delta_base": f"{contract_rev_delta:.2f}",
                "new_recognized_base": f"{new_recognized:.2f}",
                "contract_asset_base": f"{new_asset:.2f}",
                "contract_liability_base": f"{new_liab:.2f}",
                "obligations": ob_list,
            }
        )

    return {
        "period_id": period.id,
        "as_of_date": period.end.isoformat(),
        "active_contracts_count": len(contracts),
        "recognized_delta_base": f"{total_rev_delta:.2f}",
        "contract_asset_delta_base": f"{total_asset_delta:.2f}",
        "contract_liability_delta_base": f"{total_liab_delta:.2f}",
        "contracts": breakdown,
    }


@transaction.atomic
def execute_period_contract_revenue_run(ledger_id: int, period, user):
    ledger = ledger_lock()
    accounts = _ensure_ifrs15_accounts(ledger)
    existing = FinancialEngine.lock_records(ContractRevenueScheduleRun.objects).filter(ledger=ledger, period=period).first()
    if existing and existing.status == ContractRevenueScheduleRun.STATUS_POSTED:
        return existing

    preview = preview_period_contract_revenue(ledger, period)
    rev_delta = Decimal(preview["recognized_delta_base"])
    asset_delta = Decimal(preview["contract_asset_delta_base"])
    liab_delta = Decimal(preview["contract_liability_delta_base"])
    entry = None

    if rev_delta > ZERO:
        values = []
        if asset_delta != ZERO:
            values.append((accounts["CONTRACT-ASSET"], asset_delta, None, None))
        if liab_delta != ZERO:
            # Reduction in contract liability is a debit (+amount on liability account)
            values.append((accounts["CONTRACT-LIABILITY"], -liab_delta, None, None))
        values.append((accounts["CONTRACT-REVENUE"], -rev_delta, None, None))

        entry = posted_entry(
            ledger,
            period,
            period.end,
            user,
            f"IFRS 15 Contract Revenue POC ({period.end.isoformat()})",
            "ifrs15_revenue",
            values,
        )

    for c_row in preview["contracts"]:
        c = RevenueContract.objects.get(pk=c_row["contract_id"])
        for ob_row in c_row["obligations"]:
            ob = PerformanceObligation.objects.get(pk=ob_row["obligation_id"])
            ob.recognized_amount_base = Decimal(ob_row["target_cumulative_base"])
            ob.save(update_fields=["recognized_amount_base"])
        c.recognized_to_date_base = Decimal(c_row["new_recognized_base"])
        if c.recognized_to_date_base >= c.total_transaction_price_base:
            c.status = RevenueContract.STATUS_COMPLETED
        c.save(update_fields=["recognized_to_date_base", "status"])

    defaults = {
        "as_of_date": period.end,
        "status": ContractRevenueScheduleRun.STATUS_POSTED,
        "recognized_delta_base": rev_delta,
        "contract_asset_delta_base": asset_delta,
        "contract_liability_delta_base": liab_delta,
        "contract_breakdown": preview["contracts"],
        "entry": entry,
        "posted_by": getattr(user, "username", "") or "system",
        "posted_at": timezone.now(),
    }

    if existing:
        for k, v in defaults.items():
            setattr(existing, k, v)
        existing.save()
        run = existing
    else:
        run = ContractRevenueScheduleRun.objects.create(ledger=ledger, period=period, **defaults)

    audit(user, "accounting.ifrs15.posted", f"ContractRevenueScheduleRun:{run.id}")
    return run
