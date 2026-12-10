from accounting.models import Period
from accounting.models import Period
import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from backbone.access import audit
from backbone.http import Problem
from .models import Account, LeaseContract, LeaseScheduleLine
from .engine_base import FinancialEngine
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _add_months(dt, months):
    y = dt.year + (dt.month - 1 + months) // 12
    m = (dt.month - 1 + months) % 12 + 1
    last_day = calendar.monthrange(y, m)[1]
    return date(y, m, min(dt.day, last_day))


def _ensure_lease_accounts(ledger):
    specs = [
        ("ROU-ASSET", "Right-of-Use (ROU) Lease Assets", "asset"),
        ("ROU-ACCUM-AMORT", "Accumulated Amortization - ROU Assets", "asset"),
        ("LEASE-LIABILITY", "IFRS 16 Lease Liabilities", "liability"),
        ("ROU-AMORTIZATION", "ROU Asset Amortization Expense", "expense"),
        ("LEASE-INTEREST", "IFRS 16 Lease Interest Expense", "expense"),
    ]
    accounts = {}
    for code, name, kind in specs:
        (acc, _) = Account.objects.get_or_create(
            ledger=ledger,
            code=code,
            defaults={"name": name, "kind": kind, "detail": True},
        )
        accounts[code] = acc
    return accounts


def _resolve_cash_or_clearing_account(ledger):
    for code in ("CASH", "BANK", "AP", "ACCRUED-EXPENSES"):
        acc = Account.objects.filter(ledger=ledger, code=code).first()
        if acc:
            return acc
    (acc, _) = Account.objects.get_or_create(
        ledger=ledger,
        code="LEASE-CLEARING",
        defaults={"name": "Lease Payments Clearing", "kind": "liability", "detail": True},
    )
    return acc


def compute_pv_and_schedule(
    commencement_date,
    term_months,
    monthly_payment,
    annual_discount_rate,
    initial_direct_costs=ZERO,
    prepaid_lease_payment=ZERO,
):
    term = int(term_months)
    if term <= 0:
        raise Problem("invalid_lease_term", 400)
    pmt = _q2(monthly_payment)
    if pmt <= ZERO:
        raise Problem("invalid_lease_payment", 400)

    annual_rate = Decimal(annual_discount_rate)
    r = annual_rate / Decimal("12")

    if r == ZERO:
        pv = _q2(pmt * Decimal(term))
    else:
        one_plus_r = Decimal("1") + r
        pv_raw = sum((pmt / (one_plus_r ** t) for t in range(1, term + 1)), Decimal("0"))
        pv = _q2(pv_raw)

    rou_initial = _q2(pv + _q2(initial_direct_costs) + _q2(prepaid_lease_payment))
    monthly_amort_base = _q2(rou_initial / Decimal(term))

    schedule = []
    opening_liab = pv
    remaining_rou = rou_initial

    for idx in range(1, term + 1):
        due = _add_months(commencement_date, idx - 1)
        period_month = date(due.year, due.month, 1)

        if idx == term:
            interest = _q2(opening_liab * r)
            principal = opening_liab
            actual_pmt = _q2(principal + interest)
            closing_liab = ZERO
            amort = remaining_rou
            closing_rou = ZERO
        else:
            interest = _q2(opening_liab * r)
            principal = _q2(pmt - interest)
            if principal > opening_liab:
                principal = opening_liab
            actual_pmt = _q2(principal + interest)
            closing_liab = _q2(opening_liab - principal)
            amort = monthly_amort_base
            closing_rou = _q2(remaining_rou - amort)

        schedule.append(
            {
                "installment_no": idx,
                "period_month": period_month,
                "due_date": due,
                "opening_liability": opening_liab,
                "lease_payment": actual_pmt,
                "interest_expense": interest,
                "principal_reduction": principal,
                "closing_liability": closing_liab,
                "rou_amortization": amort,
                "closing_rou_carrying": closing_rou,
            }
        )
        opening_liab = closing_liab
        remaining_rou = closing_rou

    return {
        "initial_lease_liability": pv,
        "initial_rou_asset": rou_initial,
        "schedule": schedule,
    }


@transaction.atomic
def create_and_activate_lease(ledger_id, payload, user, activate=True):
    ledger = ledger_lock()
    accounts = _ensure_lease_accounts(ledger)

    code = (payload.get("code") or "").strip()
    lessor_name = (payload.get("lessor_name") or "").strip()
    asset_description = (payload.get("asset_description") or "").strip()
    if not code or not lessor_name or not asset_description:
        raise Problem("missing_lease_fields", 400)

    commencement_raw = payload.get("commencement_date")
    commencement_date = (
        commencement_raw
        if isinstance(commencement_raw, date)
        else date.fromisoformat(str(commencement_raw))
    )
    term_months = int(payload.get("term_months") or 0)
    monthly_payment = _q2(payload.get("monthly_payment") or "0")
    annual_discount_rate = Decimal(str(payload.get("annual_discount_rate") or "0.0600"))
    initial_direct_costs = _q2(payload.get("initial_direct_costs") or "0")
    prepaid_lease_payment = _q2(payload.get("prepaid_lease_payment") or "0")
    site_id = payload.get("site_id")

    calc = compute_pv_and_schedule(
        commencement_date=commencement_date,
        term_months=term_months,
        monthly_payment=monthly_payment,
        annual_discount_rate=annual_discount_rate,
        initial_direct_costs=initial_direct_costs,
        prepaid_lease_payment=prepaid_lease_payment,
    )

    contract = LeaseContract.objects.create(
        ledger=ledger,
        site_id=site_id,
        code=code,
        lessor_name=lessor_name,
        asset_description=asset_description,
        commencement_date=commencement_date,
        term_months=term_months,
        monthly_payment=monthly_payment,
        annual_discount_rate=annual_discount_rate,
        initial_direct_costs=initial_direct_costs,
        prepaid_lease_payment=prepaid_lease_payment,
        initial_lease_liability=calc["initial_lease_liability"],
        initial_rou_asset=calc["initial_rou_asset"],
        status=LeaseContract.STATUS_ACTIVE if activate else LeaseContract.STATUS_DRAFT,
        created_by=getattr(user, "username", "") or "system",
    )

    LeaseScheduleLine.objects.bulk_create(
        [LeaseScheduleLine(contract=contract, **row) for row in calc["schedule"]]
    )

    if activate:
        upfront = _q2(initial_direct_costs + prepaid_lease_payment)
        lines = [
            {
                "account": accounts["ROU-ASSET"],
                "amount": contract.initial_rou_asset,
                "site_id": site_id,
            },
            {
                "account": accounts["LEASE-LIABILITY"],
                "amount": -contract.initial_lease_liability,
                "site_id": site_id,
            },
        ]
        if upfront > ZERO:
            clearing = _resolve_cash_or_clearing_account(ledger)
            lines.append(
                {
                    "account": clearing,
                    "amount": -upfront,
                    "site_id": site_id,
                }
            )

        period = Period.objects.filter(ledger=contract.ledger, start__lte=contract.commencement_date, end__gte=contract.commencement_date).first()
        values = [(ln["account"], ln["amount"], ln.get("site_id"), None) for ln in lines]
        entry = posted_entry(
            contract.ledger,
            period,
            contract.commencement_date,
            user,
            f"IFRS 16 Initial Recognition - {contract.code}: {contract.asset_description}",
            "ifrs16_initial",
            values,
        )
        contract.recognition_entry = entry
        contract.save(update_fields=["recognition_entry"])

    audit(user, "accounting.lease.created", f"LeaseContract:{contract.id}")
    return contract


def preview_period_leases(ledger, period):
    due_lines = list(
        FinancialEngine.lock_records(LeaseScheduleLine.objects.select_related("contract"))
        .filter(
            contract__ledger=ledger,
            contract__status=LeaseContract.STATUS_ACTIVE,
            due_date__gte=period.start,
            due_date__lte=period.end,
        )
        .order_by("contract__code", "installment_no")
    )
    unposted = [ln for ln in due_lines if ln.posted_entry_id is None]
    total_amort = _q2(sum((ln.rou_amortization for ln in unposted), ZERO))
    total_interest = _q2(sum((ln.interest_expense for ln in unposted), ZERO))
    total_principal = _q2(sum((ln.principal_reduction for ln in unposted), ZERO))
    total_payment = _q2(sum((ln.lease_payment for ln in unposted), ZERO))

    return {
        "period_id": period.id,
        "due_installments_count": len(due_lines),
        "unposted_installments_count": len(unposted),
        "total_rou_amortization": f"{total_amort:.2f}",
        "total_interest_expense": f"{total_interest:.2f}",
        "total_principal_reduction": f"{total_principal:.2f}",
        "total_lease_payment": f"{total_payment:.2f}",
        "items": [
            {
                "schedule_line_id": ln.id,
                "contract_code": ln.contract.code,
                "installment_no": ln.installment_no,
                "due_date": ln.due_date.isoformat(),
                "lease_payment": f"{ln.lease_payment:.2f}",
                "interest_expense": f"{ln.interest_expense:.2f}",
                "principal_reduction": f"{ln.principal_reduction:.2f}",
                "rou_amortization": f"{ln.rou_amortization:.2f}",
                "posted": ln.posted_entry_id is not None,
            }
            for ln in due_lines
        ],
    }


@transaction.atomic
def execute_period_lease_run(ledger_id, period, user):
    ledger = ledger_lock()
    accounts = _ensure_lease_accounts(ledger)
    clearing = _resolve_cash_or_clearing_account(ledger)

    unposted = list(
        FinancialEngine.lock_records(LeaseScheduleLine.objects.select_related("contract"))
        .filter(
            contract__ledger=ledger,
            contract__status=LeaseContract.STATUS_ACTIVE,
            due_date__gte=period.start,
            due_date__lte=period.end,
            posted_entry__isnull=True,
        )
        .order_by("contract__code", "installment_no")
    )
    if not unposted:
        return {
            "period_id": period.id,
            "posted_count": 0,
            "entry_id": None,
            "total_rou_amortization": "0.00",
            "total_interest_expense": "0.00",
            "total_lease_payment": "0.00",
        }

    total_amort = _q2(sum((ln.rou_amortization for ln in unposted), ZERO))
    total_interest = _q2(sum((ln.interest_expense for ln in unposted), ZERO))
    total_principal = _q2(sum((ln.principal_reduction for ln in unposted), ZERO))
    total_payment = _q2(sum((ln.lease_payment for ln in unposted), ZERO))

    entry_lines = []
    if total_amort > ZERO:
        entry_lines.extend(
            [
                {"account": accounts["ROU-AMORTIZATION"], "amount": total_amort},
                {"account": accounts["ROU-ACCUM-AMORT"], "amount": -total_amort},
            ]
        )
    if total_interest > ZERO:
        entry_lines.extend(
            [
                {"account": accounts["LEASE-INTEREST"], "amount": total_interest},
                {"account": accounts["LEASE-LIABILITY"], "amount": -total_interest},
            ]
        )
    if total_payment > ZERO:
        entry_lines.extend(
            [
                {"account": accounts["LEASE-LIABILITY"], "amount": total_payment},
                {"account": clearing, "amount": -total_payment},
            ]
        )

    values = [(ln["account"], ln["amount"], None, None) for ln in entry_lines]
    entry = posted_entry(
        ledger,
        period,
        period.end,
        user,
        f"IFRS 16 Period Lease Run ({period.start.isoformat()} - {period.end.isoformat()})",
        "ifrs16_lease",
        values,
    )

    now = timezone.now()
    for ln in unposted:
        ln.posted_entry = entry
        ln.posted_at = now
        ln.save(update_fields=["posted_entry", "posted_at"])

    audit(user, "accounting.lease.period_posted", f"Period:{period.id}:Entry:{entry.id}")
    return {
        "period_id": period.id,
        "posted_count": len(unposted),
        "entry_id": entry.id,
        "total_rou_amortization": f"{total_amort:.2f}",
        "total_interest_expense": f"{total_interest:.2f}",
        "total_principal_reduction": f"{total_principal:.2f}",
        "total_lease_payment": f"{total_payment:.2f}",
    }
