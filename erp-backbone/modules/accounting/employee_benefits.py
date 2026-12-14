from decimal import Decimal, ROUND_HALF_UP
from django.apps import apps
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone
from backbone.access import audit
from backbone.http import Problem
from .engine_base import FinancialEngine
from .models import Account, ActuarialBenefitPlan, EmployeeBenefitValuationRun, Period
from .services import ledger_lock, require_postable, resolve_active_account

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


@transaction.atomic
def upsert_benefit_plan(
    *,
    ledger_id: int,
    code: str,
    name: str,
    user,
    plan_type: str = ActuarialBenefitPlan.TYPE_EOSB,
    discount_rate_pct="4.5000",
    present_value_obligation_base="0.00",
    plan_assets_fv_base="0.00",
    current_service_cost_base="0.00",
    actuarial_gain_loss_oci_base="0.00",
    active: bool = True,
):
    ledger = ledger_lock()
    obj, _ = ActuarialBenefitPlan.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "name": name,
            "plan_type": plan_type,
            "discount_rate_pct": Decimal(discount_rate_pct),
            "present_value_obligation_base": _q2(present_value_obligation_base),
            "plan_assets_fv_base": _q2(plan_assets_fv_base),
            "current_service_cost_base": _q2(current_service_cost_base),
            "actuarial_gain_loss_oci_base": _q2(actuarial_gain_loss_oci_base),
            "active": bool(active),
        },
    )
    audit(user, "accounting.ias19.plan.upsert", f"ActuarialBenefitPlan:{obj.id}")
    return obj


def _hr_eosb_liability_for_period(period: Period) -> Decimal:
    EOSBAccrualRun = apps.get_model("hr", "EOSBAccrualRun")
    total = (
        EOSBAccrualRun.objects.filter(
            period_month__year=period.end.year,
            period_month__month=period.end.month,
            status="posted",
        ).aggregate(s=Sum("total_cumulative_liability"))["s"]
        or ZERO
    )
    return _q2(total)


def preview_period_employee_benefits(ledger, period: Period):
    plans = ActuarialBenefitPlan.objects.filter(ledger=ledger, active=True).order_by("code", "id")
    hr_eosb = _hr_eosb_liability_for_period(period)
    total_cost = ZERO
    total_oci = ZERO
    total_net_liab = ZERO
    breakdown = []

    for p in plans:
        pvo = p.present_value_obligation_base
        if p.plan_type == ActuarialBenefitPlan.TYPE_EOSB and hr_eosb > ZERO and pvo == ZERO:
            pvo = hr_eosb
        net_liab = _q2(pvo - p.plan_assets_fv_base)
        interest_cost = _q2(net_liab * (p.discount_rate_pct / Decimal("100")) / Decimal("12"))
        period_cost = _q2(p.current_service_cost_base + interest_cost)
        total_cost = _q2(total_cost + period_cost)
        total_oci = _q2(total_oci + p.actuarial_gain_loss_oci_base)
        total_net_liab = _q2(total_net_liab + net_liab)
        breakdown.append({
            "id": p.id,
            "code": p.code,
            "name": p.name,
            "plan_type": p.plan_type,
            "net_defined_benefit_liability_base": f"{net_liab:.2f}",
            "period_service_and_interest_cost_base": f"{period_cost:.2f}",
            "actuarial_gain_loss_oci_base": f"{p.actuarial_gain_loss_oci_base:.2f}",
        })

    existing = FinancialEngine.lock_records(EmployeeBenefitValuationRun.objects).filter(ledger=ledger, period=period).first()
    return {
        "period_id": period.id,
        "hr_eosb_liability_base": f"{hr_eosb:.2f}",
        "total_service_and_interest_cost_base": f"{total_cost:.2f}",
        "total_actuarial_oci_base": f"{total_oci:.2f}",
        "net_defined_benefit_liability_base": f"{total_net_liab:.2f}",
        "plans": breakdown,
        "existing_run": {"id": existing.id, "status": existing.status} if existing else None,
    }


@transaction.atomic

def _ensure_ias19_accounts(ledger) -> dict[str, Account]:
    """Ensure default IAS 19 accounts & AccountPurposeMappings exist on fresh installs."""
    from .models import AccountPurposeMapping

    specs = [
        (
            "employee_benefit_actuarial_oci_reserve",
            "ACTUARIAL-OCI",
            "Actuarial Remeasurement OCI Reserve",
            "equity",
        ),
    ]
    resolved: dict[str, Account] = {}
    for purpose, code, name, kind in specs:
        existing_map = (
            AccountPurposeMapping.objects.filter(ledger=ledger, purpose=purpose)
            .select_related("account")
            .first()
        )
        if existing_map is not None:
            resolved[code] = existing_map.account
            continue
        acc, _ = Account.objects.get_or_create(
            ledger=ledger,
            code=code,
            defaults={"name": name, "kind": kind, "detail": True, "active": True},
        )
        AccountPurposeMapping.objects.get_or_create(
            ledger=ledger,
            purpose=purpose,
            defaults={"account": acc},
        )
        resolved[code] = acc
    return resolved


def execute_period_employee_benefits_run(ledger_id: int, period: Period, user, reason: str | None = None):
    ledger = ledger_lock()
    existing = FinancialEngine.lock_records(EmployeeBenefitValuationRun.objects).filter(
        ledger=ledger, period=period, status=EmployeeBenefitValuationRun.STATUS_POSTED
    ).first()
    if existing:
        return existing

    preview = preview_period_employee_benefits(ledger, period)
    total_cost = Decimal(preview["total_service_and_interest_cost_base"])
    total_oci = Decimal(preview["total_actuarial_oci_base"])
    gross_activity = _q2(abs(total_cost) + abs(total_oci))
    guard = require_postable(gross_activity, allow_zero=True, reason_if_zero=reason)

    entry = None
    audit_reason = ""
    if guard["action"] == "requires_entry":
        liab_acc = resolve_active_account(
            ledger,
            purpose="defined_benefit_obligation_liability",
            code="DBO-LIABILITY",
            kinds=("liability",),
            required=True,
        )
        journal_lines = []
        net_liab_delta = ZERO

        if total_cost != ZERO:
            exp_acc = resolve_active_account(
                ledger,
                purpose="employee_benefit_service_and_interest_expense",
                code="ACTUARIAL-EXPENSE",
                kinds=("expense",),
                exclude_ids=(liab_acc.id,),
                required=True,
            )
            journal_lines.append((exp_acc, total_cost))
            net_liab_delta = _q2(net_liab_delta + total_cost)

        if total_oci != ZERO:
            # IAS 19 remeasurement in OCI: positive = actuarial loss (debit OCI equity), negative = actuarial gain (credit OCI equity)
            oci_acc = resolve_active_account(
                ledger,
                purpose="employee_benefit_actuarial_oci_reserve",
                code="ACTUARIAL-OCI",
                kinds=("equity",),
                exclude_ids=(liab_acc.id,),
                required=True,
            )
            journal_lines.append((oci_acc, total_oci))
            net_liab_delta = _q2(net_liab_delta + total_oci)

        if net_liab_delta != ZERO:
            journal_lines.append((liab_acc, -net_liab_delta))
            entry = FinancialEngine.post_journal(
                ledger,
                period,
                period.end,
                user,
                f"IAS 19 Defined Benefit Service, Interest & OCI Remeasurement ({period.start}..{period.end})",
                "adjustment",
                journal_lines,
            )
        else:
            audit_reason = reason or "zero_net_defined_benefit_delta"
    else:
        audit_reason = guard["reason"]

    run, _ = EmployeeBenefitValuationRun.objects.update_or_create(
        ledger=ledger,
        period=period,
        defaults={
            "as_of_date": period.end,
            "status": EmployeeBenefitValuationRun.STATUS_POSTED,
            "hr_eosb_liability_base": Decimal(preview["hr_eosb_liability_base"]),
            "total_service_and_interest_cost_base": total_cost,
            "total_actuarial_oci_base": total_oci,
            "net_defined_benefit_liability_base": Decimal(preview["net_defined_benefit_liability_base"]),
            "plan_breakdown": preview["plans"],
            "entry": entry,
            "audit_reason": audit_reason,
            "posted_by": getattr(user, "username", "") or "system",
            "posted_at": timezone.now(),
        },
    )
    audit(user, "accounting.ias19.run", f"EmployeeBenefitValuationRun:{run.id}")
    return run
