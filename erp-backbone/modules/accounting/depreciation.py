from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.db import IntegrityError, transaction
from django.db.models import Max

from backbone.access import audit
from backbone.http import Problem
from backbone.registry import enabled_modules
from .models import Account, DepreciationRun, DepreciationRunLine
from .services import posted_entry

ZERO = Decimal("0.00")


def _asset_model(apps_registry):
    if "assets" not in enabled_modules():
        return None
    try:
        return apps_registry.get_model("assets", "Asset")
    except LookupError:
        return None


def _months_inclusive(start_day, end_day):
    return (end_day.year - start_day.year) * 12 + (end_day.month - start_day.month) + 1


def _preview_account_info(ledger, code, default_name, expected_kind):
    clean_code = (code or "").strip().upper()
    acct = Account.objects.filter(ledger=ledger, code=clean_code).first() if clean_code else None
    if acct is None:
        return {
            "code": clean_code,
            "name": default_name,
            "expected_kind": expected_kind,
            "actual_kind": expected_kind,
            "exists": False,
            "valid": bool(clean_code),
            "will_auto_create": bool(clean_code),
        }
    valid = bool(acct.active and acct.detail and acct.kind == expected_kind)
    return {
        "code": acct.code,
        "name": acct.name,
        "expected_kind": expected_kind,
        "actual_kind": acct.kind,
        "exists": True,
        "valid": valid,
        "will_auto_create": False,
    }


def _ensure_depreciation_account(ledger, code, name, expected_kind):
    clean_code = (code or "").strip().upper()
    if not clean_code:
        raise Problem("finance_account_unavailable", 409)
    acct = Account.objects.filter(ledger=ledger, code=clean_code).first()
    if acct is not None:
        if not acct.active or not acct.detail:
            raise Problem("finance_account_unavailable", 409)
        if acct.kind != expected_kind:
            raise Problem("finance_depreciation_account_kind_mismatch", 409)
        return acct
    return Account.objects.create(
        ledger=ledger,
        code=clean_code,
        name=name,
        kind=expected_kind,
        detail=True,
        control=False,
        active=True,
    )


def compute_eligible_depreciation_items(
    apps_registry, period, *, lock_assets=False, exclude_asset_ids=None
):
    AssetModel = _asset_model(apps_registry)
    if AssetModel is None:
        return []

    excluded = set(exclude_asset_ids or ())
    qs = AssetModel.objects.filter(
        depreciation_method="straight_line",
        base_purchase_cost__isnull=False,
        useful_life_months__gte=1,
    ).order_by("tag", "id")
    if excluded:
        qs = qs.exclude(pk__in=excluded)
    if lock_assets:
        qs = qs.select_for_update()

    items = []
    for asset in qs:
        effective_start = (
            asset.depreciation_start_date
            or getattr(asset, "available_for_use_date", None)
            or asset.purchased_on
        )
        if effective_start is None or effective_start > period.end:
            continue
        if asset.last_depreciated_on is not None and asset.last_depreciated_on >= period.end:
            continue

        base_cost = Decimal(asset.base_purchase_cost or ZERO)
        salvage = Decimal(asset.salvage_value or ZERO)
        accum = Decimal(asset.accumulated_depreciation or ZERO)
        depreciable_total = base_cost - salvage
        remaining_depreciable = depreciable_total - accum
        if remaining_depreciable <= ZERO:
            continue

        est_date = getattr(asset, "estimate_effective_date", None)
        rem_life_override = getattr(asset, "remaining_useful_life_months", None)

        if est_date and rem_life_override and rem_life_override >= 1 and est_date <= period.end:
            basis_start = est_date
            basis_life = int(rem_life_override)
            basis_depreciable = remaining_depreciable
            months_elapsed = max(1, _months_inclusive(basis_start, period.end))
        else:
            basis_start = effective_start
            basis_life = int(asset.useful_life_months)
            basis_depreciable = depreciable_total
            months_elapsed = max(1, _months_inclusive(basis_start, period.end))

        is_final_month = months_elapsed >= basis_life
        if is_final_month:
            charge = remaining_depreciable.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            monthly_amount = (basis_depreciable / Decimal(basis_life)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if monthly_amount <= ZERO:
                monthly_amount = remaining_depreciable
            charge = min(monthly_amount, remaining_depreciable).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )

        if charge <= ZERO:
            continue

        accum_after = (accum + charge).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        nbv_after = max(ZERO, base_cost - accum_after).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        items.append(
            {
                "asset": asset,
                "asset_id": asset.pk,
                "asset_tag": asset.tag,
                "asset_name": asset.name,
                "site_id": asset.site_id,
                "effective_start_date": effective_start.isoformat(),
                "is_final_month": is_final_month,
                "base_purchase_cost": f"{base_cost:.2f}",
                "salvage_value": f"{salvage:.2f}",
                "useful_life_months": int(asset.useful_life_months),
                "accumulated_before": f"{accum:.2f}",
                "depreciation_amount": f"{charge:.2f}",
                "accumulated_after": f"{accum_after:.2f}",
                "net_book_value_after": f"{nbv_after:.2f}",
                "_charge": charge,
                "_accum_after": accum_after,
                "_nbv_after": nbv_after,
            }
        )
    return items


def serialize_depreciation_run(run, include_lines=False):
    payload = {
        "id": run.pk,
        "number": f"DEP-{run.pk:06d}",
        "run_sequence": run.run_sequence,
        "is_supplementary": run.run_sequence > 1,
        "period_id": run.period_id,
        "period_start": run.period.start.isoformat(),
        "period_end": run.period.end.isoformat(),
        "run_date": run.run_date.isoformat(),
        "status": run.status,
        "expense_account_code": run.expense_account.code,
        "expense_account_name": run.expense_account.name,
        "accumulated_account_code": run.accumulated_account.code,
        "accumulated_account_name": run.accumulated_account.name,
        "assets_count": run.assets_count,
        "total_amount": f"{run.total_amount:.2f}",
        "entry_id": run.entry_id,
        "entry_number": f"JE-{run.entry_id:06d}",
        "created_by": run.created_by,
        "created_at": run.created_at.isoformat(),
    }
    if include_lines:
        payload["lines"] = [
            {
                "id": ln.pk,
                "asset_id": ln.asset_id,
                "asset_tag": ln.asset_tag,
                "asset_name": ln.asset_name,
                "site_id": ln.site_id,
                "depreciation_amount": f"{ln.depreciation_amount:.2f}",
                "accumulated_after": f"{ln.accumulated_after:.2f}",
                "net_book_value_after": f"{ln.net_book_value_after:.2f}",
            }
            for ln in run.lines.all()
        ]
    return payload


def preview_period_depreciation(
    apps_registry, period, *, expense_code="DEPR-EXP", accumulated_code="ACCUM-DEPR"
):
    existing_runs = list(
        DepreciationRun.objects.filter(ledger=period.ledger, period=period)
        .select_related("period", "expense_account", "accumulated_account")
        .prefetch_related("lines")
        .order_by("run_sequence", "id")
    )
    already_posted_ids = set()
    already_posted_amount = ZERO
    for r in existing_runs:
        already_posted_amount += r.total_amount
        for ln in r.lines.all():
            already_posted_ids.add(ln.asset_id)

    raw_items = compute_eligible_depreciation_items(
        apps_registry,
        period,
        lock_assets=False,
        exclude_asset_ids=already_posted_ids,
    )
    total = sum((row["_charge"] for row in raw_items), ZERO)
    public_items = [
        {k: v for k, v in row.items() if not k.startswith("_") and k != "asset"}
        for row in raw_items
    ]

    clean_exp = (expense_code or "DEPR-EXP").strip().upper()
    clean_acc = (accumulated_code or "ACCUM-DEPR").strip().upper()
    accounts_preview = {
        "expense_account": _preview_account_info(
            period.ledger, clean_exp, "Depreciation Expense", "expense"
        ),
        "accumulated_account": _preview_account_info(
            period.ledger, clean_acc, "Accumulated Depreciation", "asset"
        ),
    }

    has_prior_runs = len(existing_runs) > 0
    requires_supplementary = has_prior_runs and len(public_items) > 0

    return {
        "period": {
            "id": period.pk,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
            "closed_at": period.closed_at.isoformat() if period.closed_at else None,
        },
        "ledger_currency": period.ledger.currency,
        "already_posted": has_prior_runs and len(public_items) == 0,
        "has_prior_runs": has_prior_runs,
        "requires_supplementary_run": requires_supplementary,
        "already_posted_count": len(already_posted_ids),
        "already_posted_amount": f"{already_posted_amount:.2f}",
        "existing_run": serialize_depreciation_run(existing_runs[-1], include_lines=True) if existing_runs else None,
        "posted_runs": [serialize_depreciation_run(r, include_lines=True) for r in existing_runs],
        "assets_count": len(public_items),
        "total_amount": f"{total:.2f}",
        "expense_account_code": clean_exp,
        "accumulated_account_code": clean_acc,
        "accounts_preview": accounts_preview,
        "items": public_items,
    }


def execute_period_depreciation(
    apps_registry,
    ledger,
    period,
    user,
    *,
    expense_code="DEPR-EXP",
    accumulated_code="ACCUM-DEPR",
):
    if not ledger.activated_at:
        raise Problem("finance_not_active", 409)
    if period.closed_at:
        raise Problem("finance_period_closed", 409)

    existing_runs_qs = DepreciationRun.objects.filter(ledger=ledger, period=period)
    already_posted_ids = set(
        DepreciationRunLine.objects.filter(run__ledger=ledger, run__period=period).values_list(
            "asset_id", flat=True
        )
    )

    items = compute_eligible_depreciation_items(
        apps_registry,
        period,
        lock_assets=True,
        exclude_asset_ids=already_posted_ids,
    )
    if not items:
        if existing_runs_qs.exists():
            raise Problem("finance_depreciation_already_posted", 409)
        raise Problem("finance_no_depreciable_assets", 409)

    total_amount = sum((row["_charge"] for row in items), ZERO).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if total_amount <= ZERO:
        raise Problem("finance_no_depreciable_assets", 409)

    exp_acct = _ensure_depreciation_account(
        ledger, expense_code or "DEPR-EXP", "Depreciation Expense", "expense"
    )
    acc_acct = _ensure_depreciation_account(
        ledger, accumulated_code or "ACCUM-DEPR", "Accumulated Depreciation", "asset"
    )
    if exp_acct.pk == acc_acct.pk:
        raise Problem("finance_account_unavailable", 409)

    max_seq = existing_runs_qs.aggregate(m=Max("run_sequence")).get("m") or 0
    next_seq = max_seq + 1

    by_site = defaultdict(lambda: ZERO)
    for row in items:
        by_site[row["site_id"]] += row["_charge"]

    journal_values = []
    for site_id, amt in by_site.items():
        if amt > ZERO:
            journal_values.append((exp_acct, amt, site_id, None, amt))
            journal_values.append((acc_acct, -amt, site_id, None, -amt))

    prefix = "Supplementary asset depreciation" if next_seq > 1 else "Monthly asset depreciation"
    memo = f"{prefix} {period.start.isoformat()} to {period.end.isoformat()} ({len(items)} assets)"
    entry = posted_entry(
        ledger,
        period,
        period.end,
        user.get_username(),
        memo,
        "depreciation",
        journal_values,
        source_date=period.end,
    )

    try:
        with transaction.atomic():
            run = DepreciationRun.objects.create(
                ledger=ledger,
                period=period,
                run_sequence=next_seq,
                run_date=period.end,
                status=DepreciationRun.STATUS_POSTED,
                expense_account=exp_acct,
                accumulated_account=acc_acct,
                assets_count=len(items),
                total_amount=total_amount,
                entry=entry,
                created_by=user.get_username(),
            )
    except IntegrityError:
        raise Problem("finance_depreciation_already_posted", 409) from None

    DepreciationRunLine.objects.bulk_create(
        [
            DepreciationRunLine(
                run=run,
                asset_id=row["asset_id"],
                asset_tag=row["asset_tag"],
                asset_name=row["asset_name"],
                site_id=row["site_id"],
                depreciation_amount=row["_charge"],
                accumulated_after=row["_accum_after"],
                net_book_value_after=row["_nbv_after"],
            )
            for row in items
        ]
    )

    for row in items:
        asset = row["asset"]
        asset.accumulated_depreciation = row["_accum_after"]
        asset.last_depreciated_on = period.end
        update_fields = ["accumulated_depreciation", "last_depreciated_on"]
        if getattr(asset, "remaining_useful_life_months", None):
            asset.remaining_useful_life_months = max(0, int(asset.remaining_useful_life_months) - 1)
            update_fields.append("remaining_useful_life_months")
        asset.save(update_fields=update_fields)

    audit(
        user,
        "accounting.depreciation.run",
        f"DEP-{run.pk:06d} (seq {next_seq}) / {period.end.isoformat()} / {total_amount:.2f}",
    )
    run = (
        DepreciationRun.objects.filter(pk=run.pk)
        .select_related("period", "expense_account", "accumulated_account")
        .prefetch_related("lines")
        .get()
    )
    return serialize_depreciation_run(run, include_lines=True)
