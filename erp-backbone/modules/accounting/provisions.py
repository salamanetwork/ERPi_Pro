import calendar
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from backbone.access import audit
from backbone.http import Problem
from .models import (
    Ledger,
    Account,
    Period,
    ProvisionCase,
    ProvisionMovement,
    WarrantyAccrualRecord,
    WarrantyProvisionPolicy,
)
from .services import ledger_lock, period_for, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _add_months(src_date, months):
    month = src_date.month - 1 + months
    year = src_date.year + month // 12
    month = month % 12 + 1
    day = min(src_date.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _ensure_provision_accounts(ledger):
    specs = [
        ("PROVISION-LIAB", "Provisions & Warranty Liabilities (IAS 37)", "liability"),
        ("PROVISION-EXP", "Provision & Warranty Expense (IAS 37)", "expense"),
        ("PROVISION-SETTLE", "Provision Settlement Clearing (IAS 37)", "liability"),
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
def create_provision_case(
    ledger_id,
    code,
    title,
    category,
    probability,
    recognized_date,
    estimated_amount_base,
    user,
    site_id=None,
    notes="",
):
    """IAS 37.14 & 37.27: Recognize liability only when probable; record possible items for disclosure."""
    ledger_lock()
    ledger = Ledger.objects.get(pk=ledger_id)
    amount = _q2(estimated_amount_base)
    if amount < ZERO:
        raise Problem("finance_invalid_provision_amount", 400)
    if ProvisionCase.objects.filter(ledger=ledger, code=code).exists():
        raise Problem("finance_duplicate_provision_code", 409)

    period = period_for(ledger, recognized_date)
    if period.closed_at is not None and probability == ProvisionCase.PROB_PROBABLE and amount > ZERO:
        raise Problem("finance_period_locked", 409)

    entry = None
    if probability == ProvisionCase.PROB_PROBABLE and amount > ZERO:
        accounts = _ensure_provision_accounts(ledger)
        entry = posted_entry(
            ledger,
            period,
            recognized_date,
            user,
            f"IAS 37 Provision Recognition: {code} - {title}",
            "ias37_provision",
            [
                (accounts["PROVISION-EXP"], amount, None, None),
                (accounts["PROVISION-LIAB"], -amount, None, None),
            ],
        )

    case = ProvisionCase.objects.create(
        ledger=ledger,
        site_id=site_id,
        code=code,
        title=title,
        category=category,
        probability=probability,
        recognized_date=recognized_date,
        estimated_amount_base=amount,
        notes=notes,
        initial_entry=entry,
        last_reviewed_period=period,
        created_by=getattr(user, "username", str(user)),
    )
    if entry is not None:
        ProvisionMovement.objects.create(
            provision=case,
            period=period,
            movement_date=recognized_date,
            movement_type=ProvisionMovement.TYPE_RECOGNITION,
            amount_base=amount,
            notes="Initial IAS 37 recognition",
            entry=entry,
            posted_by=getattr(user, "username", str(user)),
        )

    audit(user, "accounting.provision.created", f"ProvisionCase:{case.id}")
    return case


@transaction.atomic
def record_provision_movement(
    provision_id,
    movement_date,
    movement_type,
    amount_base,
    user,
    notes="",
    settlement_account_code="PROVISION-SETTLE",
):
    """IAS 37.59 & 37.61: Subsequent increase, reversal, or actual claim utilization."""
    ledger_lock()
    case = ProvisionCase.objects.select_for_update().select_related("ledger").get(pk=provision_id)
    ledger = Ledger.objects.get(pk=case.ledger_id)
    period = period_for(ledger, movement_date)
    if period.closed_at is not None:
        raise Problem("finance_period_locked", 409)

    amount = _q2(amount_base)
    if amount <= ZERO:
        raise Problem("finance_invalid_provision_amount", 400)

    accounts = _ensure_provision_accounts(ledger)
    rem = case.remaining_balance_base

    if movement_type == ProvisionMovement.TYPE_INCREASE:
        case.estimated_amount_base = _q2(case.estimated_amount_base + amount)
        lines = [
            (accounts["PROVISION-EXP"], amount, None, None),
            (accounts["PROVISION-LIAB"], -amount, None, None),
        ]
    elif movement_type == ProvisionMovement.TYPE_REVERSAL:
        if amount > rem:
            raise Problem("finance_provision_exceeds_remaining", 409)
        case.released_amount_base = _q2(case.released_amount_base + amount)
        lines = [
            (accounts["PROVISION-LIAB"], amount, None, None),
            (accounts["PROVISION-EXP"], -amount, None, None),
        ]
    elif movement_type == ProvisionMovement.TYPE_UTILIZATION:
        if amount > rem:
            raise Problem("finance_provision_exceeds_remaining", 409)
        case.utilized_amount_base = _q2(case.utilized_amount_base + amount)
        settle_acc = Account.objects.filter(ledger=ledger, code=settlement_account_code, detail=True).first() or accounts["PROVISION-SETTLE"]
        lines = [
            (accounts["PROVISION-LIAB"], amount, None, None),
            (settle_acc, -amount, None, None),
        ]
    else:
        raise Problem("finance_invalid_provision_movement_type", 400)

    entry = posted_entry(
        ledger,
        period,
        movement_date,
        user,
        f"IAS 37 Provision {movement_type}: {case.code}",
        "ias37_provision",
        lines,
    )

    if case.remaining_balance_base == ZERO:
        case.status = (
            ProvisionCase.STATUS_SETTLED
            if case.utilized_amount_base > ZERO
            else ProvisionCase.STATUS_RELEASED
        )
    case.last_reviewed_period = period
    case.save(
        update_fields=[
            "estimated_amount_base",
            "utilized_amount_base",
            "released_amount_base",
            "status",
            "last_reviewed_period",
        ]
    )

    mov = ProvisionMovement.objects.create(
        provision=case,
        period=period,
        movement_date=movement_date,
        movement_type=movement_type,
        amount_base=amount,
        notes=notes,
        entry=entry,
        posted_by=getattr(user, "username", str(user)),
    )
    audit(user, "accounting.provision.movement", f"ProvisionMovement:{mov.id}")
    return mov


@transaction.atomic
def configure_warranty_policy(ledger_id, name, warranty_months, provision_rate_pct, user, site_id=None, active=True):
    """Create or update an automated IAS 37 sales warranty provision policy linked to a warranty ProvisionCase."""
    ledger_lock()
    ledger = Ledger.objects.get(pk=ledger_id)
    rate = Decimal(str(provision_rate_pct)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    if rate < Decimal("0.0000") or rate > Decimal("1.0000"):
        raise Problem("finance_invalid_warranty_rate", 400)

    pool_code = f"WARRANTY-POOL-{site_id or 'ALL'}"
    case = ProvisionCase.objects.filter(ledger=ledger, code=pool_code).first()
    if case is None:
        case = ProvisionCase.objects.create(
            ledger=ledger,
            site_id=site_id,
            code=pool_code,
            title=f"{name} — Warranty Reserve Pool",
            category=ProvisionCase.CAT_WARRANTY,
            probability=ProvisionCase.PROB_PROBABLE,
            recognized_date=timezone.now().date(),
            estimated_amount_base=ZERO,
            notes="Automated IAS 37 sales warranty provision pool",
            created_by=getattr(user, "username", str(user)),
        )

    policy, _ = WarrantyProvisionPolicy.objects.update_or_create(
        ledger=ledger,
        site_id=site_id,
        defaults={
            "name": name,
            "warranty_months": int(warranty_months),
            "provision_rate_pct": rate,
            "provision_case": case,
            "active": bool(active),
            "updated_by": getattr(user, "username", str(user)),
        },
    )
    return policy


@transaction.atomic
def apply_invoice_warranty_provision(ledger, period, invoice_date, invoice_ref, net_sales_base, actor, site_id=None):
    """Idempotently accrue IAS 37 warranty provision upon posting a sales invoice."""
    net_sales = _q2(net_sales_base)
    if net_sales <= ZERO:
        return None
    existing = WarrantyAccrualRecord.objects.filter(ledger=ledger, invoice_ref=invoice_ref).first()
    if existing is not None:
        return existing

    policy = (
        WarrantyProvisionPolicy.objects.filter(ledger=ledger, active=True)
        .filter(Q(site_id=site_id) | Q(site_id__isnull=True))
        .order_by("-site_id", "-id")
        .first()
    )
    if policy is None or policy.provision_rate_pct <= Decimal("0.0000"):
        return None

    accrual = _q2(net_sales * Decimal(policy.provision_rate_pct))
    if accrual <= ZERO:
        return None

    accounts = _ensure_provision_accounts(ledger)
    entry = posted_entry(
        ledger,
        period,
        invoice_date,
        actor,
        f"IAS 37 Auto Warranty Accrual ({invoice_ref})",
        "ias37_warranty",
        [
            (accounts["PROVISION-EXP"], accrual, None, None),
            (accounts["PROVISION-LIAB"], -accrual, None, None),
        ],
    )

    case = ProvisionCase.objects.select_for_update().get(pk=policy.provision_case_id)
    case.estimated_amount_base = _q2(case.estimated_amount_base + accrual)
    case.status = ProvisionCase.STATUS_OPEN
    case.last_reviewed_period = period
    case.save(update_fields=["estimated_amount_base", "status", "last_reviewed_period"])

    ProvisionMovement.objects.create(
        provision=case,
        period=period,
        movement_date=invoice_date,
        movement_type=ProvisionMovement.TYPE_INCREASE,
        amount_base=accrual,
        notes=f"Auto warranty accrual for {invoice_ref}",
        entry=entry,
        posted_by=getattr(actor, "username", str(actor)),
    )

    expiry = _add_months(invoice_date, policy.warranty_months)
    return WarrantyAccrualRecord.objects.create(
        policy=policy,
        ledger=ledger,
        period=period,
        invoice_ref=invoice_ref,
        invoice_date=invoice_date,
        expiry_date=expiry,
        net_sales_base=net_sales,
        accrued_amount_base=accrual,
        status=WarrantyAccrualRecord.STATUS_ACTIVE,
        entry=entry,
    )


@transaction.atomic
def release_expired_warranties(ledger_id, period_id, user):
    """IAS 37.59: Release unused warranty accruals whose warranty window expired on or before period.end."""
    ledger_lock()
    ledger = Ledger.objects.get(pk=ledger_id)
    period = Period.objects.get(pk=period_id, ledger=ledger)
    if period.closed_at is not None:
        raise Problem("finance_period_locked", 409)

    expired_qs = list(
        WarrantyAccrualRecord.objects.select_for_update()
        .filter(
            ledger=ledger,
            status=WarrantyAccrualRecord.STATUS_ACTIVE,
            expiry_date__lte=period.end,
        )
        .select_related("policy", "policy__provision_case")
    )

    accounts = _ensure_provision_accounts(ledger)
    total_released = ZERO
    released_count = 0

    for rec in expired_qs:
        case = ProvisionCase.objects.select_for_update().get(pk=rec.policy.provision_case_id)
        releasable = min(rec.accrued_amount_base, case.remaining_balance_base)
        if releasable > ZERO:
            rel_entry = posted_entry(
                ledger,
                period,
                period.end,
                user,
                f"IAS 37 Expired Warranty Release ({rec.invoice_ref})",
                "ias37_warr_rel",
                [
                    (accounts["PROVISION-LIAB"], releasable, None, None),
                    (accounts["PROVISION-EXP"], -releasable, None, None),
                ],
            )
            case.released_amount_base = _q2(case.released_amount_base + releasable)
            if case.remaining_balance_base == ZERO:
                case.status = ProvisionCase.STATUS_RELEASED
            case.last_reviewed_period = period
            case.save(update_fields=["released_amount_base", "status", "last_reviewed_period"])

            ProvisionMovement.objects.create(
                provision=case,
                period=period,
                movement_date=period.end,
                movement_type=ProvisionMovement.TYPE_REVERSAL,
                amount_base=releasable,
                notes=f"Expired warranty window release ({rec.invoice_ref})",
                entry=rel_entry,
                posted_by=getattr(user, "username", str(user)),
            )
            rec.release_entry = rel_entry
            total_released = _q2(total_released + releasable)

        rec.status = WarrantyAccrualRecord.STATUS_RELEASED
        rec.save(update_fields=["status", "release_entry"])
        released_count += 1

    return {
        "ledger_id": ledger.id,
        "period_id": period.id,
        "released_records_count": released_count,
        "total_released_base": str(total_released),
    }
