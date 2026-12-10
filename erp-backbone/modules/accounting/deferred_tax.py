from accounting.models import Period
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from backbone.access import audit
from .models import Account, DeferredTaxConfig, DeferredTaxItem, DeferredTaxRun, Line
from .engine_base import FinancialEngine
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def get_or_create_dt_config(ledger):
    (cfg, _) = DeferredTaxConfig.objects.get_or_create(
        ledger=ledger,
        defaults={
            "corporate_tax_rate": Decimal("0.0900"),
            "jurisdiction": "uae_ct",
            "active": True,
        },
    )
    return cfg


def _ensure_dt_accounts(ledger):
    specs = [
        ("DEFERRED-TAX-ASSET", "Deferred Tax Assets (IAS 12)", "asset"),
        ("DEFERRED-TAX-LIABILITY", "Deferred Tax Liabilities (IAS 12)", "liability"),
        ("DEFERRED-TAX-EXPENSE", "Deferred Tax Expense / (Benefit) (IAS 12)", "expense"),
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


def _current_net_dta_balance(ledger, as_of_date):
    dta_agg = (
        Line.objects.filter(
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=as_of_date,
            account__code="DEFERRED-TAX-ASSET",
        ).aggregate(total=Sum("amount"))["total"]
        or ZERO
    )
    dtl_agg = (
        Line.objects.filter(
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=as_of_date,
            account__code="DEFERRED-TAX-LIABILITY",
        ).aggregate(total=Sum("amount"))["total"]
        or ZERO
    )
    return _q2(Decimal(dta_agg) + Decimal(dtl_agg))


def preview_period_deferred_tax(ledger, period):
    cfg = get_or_create_dt_config(ledger)
    rate = Decimal(cfg.corporate_tax_rate)
    items = list(DeferredTaxItem.objects.filter(ledger=ledger, active=True).order_by("code"))

    deductible_diff = ZERO
    taxable_diff = ZERO
    breakdown = []

    for item in items:
        ca = _q2(item.carrying_amount)
        tb = _q2(item.tax_base)
        if item.is_liability_item:
            diff = _q2(ca - tb)
            if diff >= ZERO:
                item_deductible = diff
                item_taxable = ZERO
            else:
                item_deductible = ZERO
                item_taxable = abs(diff)
        else:
            diff = _q2(ca - tb)
            if diff >= ZERO:
                item_taxable = diff
                item_deductible = ZERO
            else:
                item_taxable = ZERO
                item_deductible = abs(diff)

        deductible_diff = _q2(deductible_diff + item_deductible)
        taxable_diff = _q2(taxable_diff + item_taxable)

        breakdown.append(
            {
                "code": item.code,
                "name": item.name,
                "category": item.category,
                "is_liability_item": item.is_liability_item,
                "carrying_amount": f"{ca:.2f}",
                "tax_base": f"{tb:.2f}",
                "deductible_temp_diff": f"{item_deductible:.2f}",
                "taxable_temp_diff": f"{item_taxable:.2f}",
            }
        )

    required_dta = _q2(deductible_diff * rate)
    required_dtl = _q2(taxable_diff * rate)
    required_net_dta = _q2(required_dta - required_dtl)
    prior_net_dta = _current_net_dta_balance(ledger, period.end)
    net_movement = _q2(required_net_dta - prior_net_dta)

    return {
        "period_id": period.id,
        "as_of_date": period.end.isoformat(),
        "jurisdiction": cfg.jurisdiction,
        "corporate_tax_rate": f"{rate:.4f}",
        "active_items_count": len(items),
        "deductible_temp_diff": f"{deductible_diff:.2f}",
        "taxable_temp_diff": f"{taxable_diff:.2f}",
        "required_dta_base": f"{required_dta:.2f}",
        "required_dtl_base": f"{required_dtl:.2f}",
        "prior_net_dta_base": f"{prior_net_dta:.2f}",
        "net_dta_movement_base": f"{net_movement:.2f}",
        "items": breakdown,
    }


@transaction.atomic
def execute_period_deferred_tax_run(ledger_id, period, user):
    ledger = ledger_lock()
    accounts = _ensure_dt_accounts(ledger)
    preview = preview_period_deferred_tax(ledger, period)

    existing = FinancialEngine.lock_records(DeferredTaxRun.objects).filter(ledger=ledger, period=period).first()
    if existing and existing.status == DeferredTaxRun.STATUS_POSTED:
        return existing

    movement = Decimal(preview["net_dta_movement_base"])
    entry = None

    if movement != ZERO:
        current_dta = _q2(
            Line.objects.filter(
                entry__ledger=ledger,
                entry__posted_at__isnull=False,
                entry__date__lte=period.end,
                account=accounts["DEFERRED-TAX-ASSET"],
            ).aggregate(total=Sum("amount"))["total"]
            or ZERO
        )
        current_dtl_credit = _q2(
            -(
                Line.objects.filter(
                    entry__ledger=ledger,
                    entry__posted_at__isnull=False,
                    entry__date__lte=period.end,
                    account=accounts["DEFERRED-TAX-LIABILITY"],
                ).aggregate(total=Sum("amount"))["total"]
                or ZERO
            )
        )

        target_dta = Decimal(preview["required_dta_base"])
        target_dtl = Decimal(preview["required_dtl_base"])

        dta_delta = _q2(target_dta - current_dta)
        dtl_delta = _q2(target_dtl - current_dtl_credit)

        lines = []
        if dta_delta != ZERO:
            lines.append({"account": accounts["DEFERRED-TAX-ASSET"], "amount": dta_delta})
        if dtl_delta != ZERO:
            lines.append({"account": accounts["DEFERRED-TAX-LIABILITY"], "amount": -dtl_delta})

        net_tax_expense = _q2(dtl_delta - dta_delta)
        if net_tax_expense != ZERO:
            lines.append({"account": accounts["DEFERRED-TAX-EXPENSE"], "amount": net_tax_expense})

        if lines:
            values = [(ln["account"], ln["amount"], None, None) for ln in lines]
            entry = posted_entry(
                ledger,
                period,
                period.end,
                user,
                f"IAS 12 Deferred Tax Movement ({period.end.isoformat()})",
                "deferred_tax",
                values,
            )

    defaults = {
        "as_of_date": period.end,
        "status": DeferredTaxRun.STATUS_POSTED,
        "tax_rate": Decimal(preview["corporate_tax_rate"]),
        "deductible_temp_diff": Decimal(preview["deductible_temp_diff"]),
        "taxable_temp_diff": Decimal(preview["taxable_temp_diff"]),
        "required_dta_base": Decimal(preview["required_dta_base"]),
        "required_dtl_base": Decimal(preview["required_dtl_base"]),
        "prior_net_dta_base": Decimal(preview["prior_net_dta_base"]),
        "net_dta_movement_base": movement,
        "item_breakdown": preview["items"],
        "entry": entry,
        "posted_by": getattr(user, "username", "") or "system",
        "posted_at": timezone.now(),
    }

    if existing:
        for (k, v) in defaults.items():
            setattr(existing, k, v)
        existing.save()
        run = existing
    else:
        run = DeferredTaxRun.objects.create(ledger=ledger, period=period, **defaults)

    audit(user, "accounting.deferred_tax.posted", f"DeferredTaxRun:{run.id}")
    return run
