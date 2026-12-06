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
        disposal_date__isnull=True,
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


def dispose_asset(
    apps_registry,
    ledger,
    period,
    asset,
    user,
    *,
    disposal_date,
    disposal_type,
    proceeds_amount=ZERO,
    proceeds_account_code="",
    asset_cost_account_code="FIXED-ASSETS",
    accumulated_account_code="ACCUM-DEPR",
    gain_account_code="ASSET-DISPOSAL-GAIN",
    loss_account_code="ASSET-DISPOSAL-LOSS",
    notes="",
    allow_unposted_prior_depreciation=False,
):
    from .models import Period

    if getattr(asset, "disposal_date", None) is not None:
        raise Problem("asset_already_disposed", 409)

    base_cost = Decimal(asset.base_purchase_cost or ZERO).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if base_cost <= ZERO:
        raise Problem("asset_missing_purchase_cost", 409)

    clean_type = (disposal_type or "").strip().lower()
    if clean_type not in ("sale", "scrap"):
        raise Problem("invalid_disposal_type", 400, field="disposal_type")

    if asset.purchased_on and disposal_date < asset.purchased_on:
        raise Problem("invalid_disposal_date", 400, field="disposal_date")
    if asset.last_depreciated_on and disposal_date < asset.last_depreciated_on:
        raise Problem("invalid_disposal_date", 400, field="disposal_date")

    proceeds = Decimal(proceeds_amount or ZERO).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if clean_type == "scrap":
        if proceeds != ZERO:
            raise Problem("invalid_disposal_proceeds", 400, field="proceeds_amount")
    else:
        if proceeds < ZERO:
            raise Problem("invalid_disposal_proceeds", 400, field="proceeds_amount")

    # Guardrail: check if an earlier ended period has unposted depreciation for this asset
    if (
        not allow_unposted_prior_depreciation
        and getattr(asset, "depreciation_method", "none") == "straight_line"
        and getattr(asset, "useful_life_months", None)
    ):
        eff_start = (
            getattr(asset, "depreciation_start_date", None)
            or getattr(asset, "available_for_use_date", None)
            or getattr(asset, "purchased_on", None)
        )
        salvage = Decimal(getattr(asset, "salvage_value", None) or ZERO)
        accum_now = Decimal(getattr(asset, "accumulated_depreciation", None) or ZERO)
        if eff_start and (base_cost - salvage - accum_now) > ZERO:
            prior_periods = Period.objects.filter(
                ledger=ledger,
                end__lt=disposal_date,
                end__gte=eff_start,
            ).order_by("end")
            for prior_p in prior_periods:
                if asset.last_depreciated_on is None or asset.last_depreciated_on < prior_p.end:
                    raise Problem("finance_asset_unposted_depreciation_before_disposal", 409)

    accum = Decimal(asset.accumulated_depreciation or ZERO).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if accum < ZERO or accum > base_cost:
        raise Problem("invalid_accumulated_depreciation", 409)

    nbv = (base_cost - accum).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    gain_loss = (proceeds - nbv).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    cost_acct = _ensure_depreciation_account(
        ledger,
        asset_cost_account_code or "FIXED-ASSETS",
        "Fixed Assets",
        "asset",
    )
    accum_acct = _ensure_depreciation_account(
        ledger,
        accumulated_account_code or "ACCUM-DEPR",
        "Accumulated Depreciation",
        "asset",
    )

    site_id = getattr(asset, "site_id", None)
    journal_values = []
    if proceeds > ZERO:
        clean_proc_code = (proceeds_account_code or "").strip().upper()
        if not clean_proc_code:
            raise Problem("finance_proceeds_account_required", 400, field="proceeds_account")
        proc_acct = Account.objects.filter(ledger=ledger, code=clean_proc_code).first()
        if proc_acct is None or not proc_acct.active or not proc_acct.detail:
            raise Problem("finance_account_unavailable", 409)
        if proc_acct.kind != "asset":
            raise Problem("finance_depreciation_account_kind_mismatch", 409)
        journal_values.append((proc_acct, proceeds, site_id, None))

    if accum > ZERO:
        journal_values.append((accum_acct, accum, site_id, None))

    if gain_loss > ZERO:
        gain_acct = _ensure_depreciation_account(
            ledger,
            gain_account_code or "ASSET-DISPOSAL-GAIN",
            "Gain on Asset Disposal",
            "income",
        )
        journal_values.append((gain_acct, -gain_loss, site_id, None))
    elif gain_loss < ZERO:
        loss_acct = _ensure_depreciation_account(
            ledger,
            loss_account_code or "ASSET-DISPOSAL-LOSS",
            "Loss on Asset Disposal",
            "expense",
        )
        journal_values.append((loss_acct, abs(gain_loss), site_id, None))

    journal_values.append((cost_acct, -base_cost, site_id, None))

    memo = f"Asset disposal ({clean_type}): {asset.tag} - {asset.name} on {disposal_date.isoformat()}"
    entry = posted_entry(
        ledger,
        period,
        disposal_date,
        user.get_username(),
        memo,
        "asset_disposal",
        journal_values,
        source_date=disposal_date,
    )

    asset.disposal_date = disposal_date
    asset.disposal_type = clean_type
    asset.disposal_proceeds = proceeds
    asset.disposal_gain_loss = gain_loss
    asset.disposal_entry_id = entry.pk
    asset.disposal_notes = (notes or "").strip()[:500]
    asset.revision = int(getattr(asset, "revision", 1) or 1) + 1
    asset.save(
        update_fields=[
            "disposal_date",
            "disposal_type",
            "disposal_proceeds",
            "disposal_gain_loss",
            "disposal_entry_id",
            "disposal_notes",
            "revision",
        ]
    )

    try:
        AssetProfile = apps_registry.get_model("assets", "AssetProfile")
        AssetProfile.objects.update_or_create(asset_id=asset.pk, defaults={"state": "retired"})
    except LookupError:
        pass

    audit(
        user,
        "asset.dispose",
        f"{asset.tag} ({clean_type}) / {disposal_date.isoformat()} / proceeds={proceeds:.2f} / nbv={nbv:.2f} / gl={gain_loss:.2f} / JE-{entry.pk:06d}",
    )
    return {
        "asset_id": asset.pk,
        "asset_tag": asset.tag,
        "asset_name": asset.name,
        "disposal_date": disposal_date.isoformat(),
        "disposal_type": clean_type,
        "base_purchase_cost": f"{base_cost:.2f}",
        "accumulated_depreciation": f"{accum:.2f}",
        "net_book_value": f"{nbv:.2f}",
        "disposal_proceeds": f"{proceeds:.2f}",
        "disposal_gain_loss": f"{gain_loss:.2f}",
        "disposal_entry_id": entry.pk,
        "disposal_entry_number": f"JE-{entry.pk:06d}",
        "disposal_notes": asset.disposal_notes,
        "revision": asset.revision,
    }


def build_asset_register_report(
    apps_registry,
    ledger,
    *,
    date_from,
    date_to,
    site_id=None,
    status_filter="all",
    group_by="none",
    cost_account_code="FIXED-ASSETS",
    accumulated_account_code="ACCUM-DEPR",
    visible_qs=None,
):
    from django.db.models import Sum
    from .models import Line

    AssetModel = _asset_model(apps_registry)
    if AssetModel is None:
        return {
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
            "currency": ledger.currency,
            "summary": {},
            "groups": [],
            "rows": [],
            "reconciliation": {"is_reconciled": True},
        }

    qs = visible_qs if visible_qs is not None else AssetModel.objects.all()
    qs = qs.select_related("site").order_by("tag", "id")
    if site_id is not None:
        qs = qs.filter(site_id=site_id)

    assets_list = list(qs)
    asset_ids = [a.pk for a in assets_list]

    # Map posted depreciation lines before date_from and within [date_from, date_to]
    prior_depr_map = defaultdict(lambda: ZERO)
    period_depr_map = defaultdict(lambda: ZERO)
    if asset_ids:
        lines_qs = DepreciationRunLine.objects.filter(
            run__ledger=ledger,
            run__status=DepreciationRun.STATUS_POSTED,
            asset_id__in=asset_ids,
            run__period__end__lte=date_to,
        ).values("asset_id", "run__period__end", "depreciation_amount")
        for ln in lines_qs:
            aid = ln["asset_id"]
            amt = Decimal(ln["depreciation_amount"] or ZERO)
            p_end = ln["run__period__end"]
            if p_end < date_from:
                prior_depr_map[aid] += amt
            else:
                period_depr_map[aid] += amt

    rows = []
    totals = {
        "assets_count": 0,
        "opening_cost": ZERO,
        "additions": ZERO,
        "disposals_cost": ZERO,
        "closing_cost": ZERO,
        "opening_accumulated_depreciation": ZERO,
        "period_depreciation": ZERO,
        "disposals_accumulated_depreciation": ZERO,
        "closing_accumulated_depreciation": ZERO,
        "closing_net_book_value": ZERO,
        "period_disposal_proceeds": ZERO,
        "period_disposal_gain_loss": ZERO,
    }

    for asset in assets_list:
        acq_date = asset.purchased_on or asset.available_for_use_date or asset.depreciation_start_date
        disp_date = getattr(asset, "disposal_date", None)

        # Exclude assets acquired after date_to or disposed strictly before date_from
        if acq_date and acq_date > date_to:
            continue
        if disp_date and disp_date < date_from:
            continue

        base_cost = Decimal(asset.base_purchase_cost or ZERO).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        salvage = Decimal(asset.salvage_value or ZERO).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        is_addition_in_period = bool(acq_date and date_from <= acq_date <= date_to)
        is_disposed_in_period = bool(disp_date and date_from <= disp_date <= date_to)

        opening_cost = ZERO if is_addition_in_period else base_cost
        additions = base_cost if is_addition_in_period else ZERO
        disposals_cost = base_cost if is_disposed_in_period else ZERO
        closing_cost = (opening_cost + additions - disposals_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        prior_depr = prior_depr_map[asset.pk].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        period_depr = period_depr_map[asset.pk].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        # Fallback if asset had pre-existing accumulated depreciation without run lines before date_from
        recorded_accum = Decimal(asset.accumulated_depreciation or ZERO).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if prior_depr == ZERO and recorded_accum > period_depr and not is_addition_in_period:
            prior_depr = (recorded_accum - period_depr).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        opening_accum = ZERO if is_addition_in_period else prior_depr
        disposals_accum = (opening_accum + period_depr).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if is_disposed_in_period else ZERO
        closing_accum = (opening_accum + period_depr - disposals_accum).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        closing_nbv = max(ZERO, closing_cost - closing_accum).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        disp_proceeds = Decimal(getattr(asset, "disposal_proceeds", None) or ZERO).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if is_disposed_in_period else ZERO
        disp_gl = Decimal(getattr(asset, "disposal_gain_loss", None) or ZERO).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if is_disposed_in_period else ZERO

        if is_disposed_in_period or (disp_date and disp_date <= date_to):
            row_status = "disposed"
        elif closing_cost > ZERO and closing_nbv <= salvage:
            row_status = "fully_depreciated"
        else:
            row_status = "active"

        if status_filter and status_filter != "all" and row_status != status_filter:
            continue

        row_data = {
            "asset_id": asset.pk,
            "asset_tag": asset.tag,
            "asset_name": asset.name,
            "site_id": asset.site_id,
            "site_name": asset.site.name if asset.site else "",
            "purchased_on": asset.purchased_on.isoformat() if asset.purchased_on else "",
            "available_for_use_date": asset.available_for_use_date.isoformat() if asset.available_for_use_date else "",
            "depreciation_method": asset.depreciation_method or "none",
            "useful_life_months": asset.useful_life_months,
            "salvage_value": f"{salvage:.2f}",
            "status": row_status,
            "disposal_date": disp_date.isoformat() if disp_date else "",
            "disposal_type": getattr(asset, "disposal_type", "") or "",
            "opening_cost": f"{opening_cost:.2f}",
            "additions": f"{additions:.2f}",
            "disposals_cost": f"{disposals_cost:.2f}",
            "closing_cost": f"{closing_cost:.2f}",
            "opening_accumulated_depreciation": f"{opening_accum:.2f}",
            "period_depreciation": f"{period_depr:.2f}",
            "disposals_accumulated_depreciation": f"{disposals_accum:.2f}",
            "closing_accumulated_depreciation": f"{closing_accum:.2f}",
            "closing_net_book_value": f"{closing_nbv:.2f}",
            "disposal_proceeds": f"{disp_proceeds:.2f}",
            "disposal_gain_loss": f"{disp_gl:.2f}",
            "_num": {
                "opening_cost": opening_cost,
                "additions": additions,
                "disposals_cost": disposals_cost,
                "closing_cost": closing_cost,
                "opening_accumulated_depreciation": opening_accum,
                "period_depreciation": period_depr,
                "disposals_accumulated_depreciation": disposals_accum,
                "closing_accumulated_depreciation": closing_accum,
                "closing_net_book_value": closing_nbv,
                "period_disposal_proceeds": disp_proceeds,
                "period_disposal_gain_loss": disp_gl,
            },
        }
        rows.append(row_data)
        totals["assets_count"] += 1
        for k, v in row_data["_num"].items():
            totals[k] += v

    groups = []
    if group_by in ("site", "status"):
        grouped = defaultdict(lambda: {
            "assets_count": 0,
            "opening_cost": ZERO,
            "additions": ZERO,
            "disposals_cost": ZERO,
            "closing_cost": ZERO,
            "opening_accumulated_depreciation": ZERO,
            "period_depreciation": ZERO,
            "disposals_accumulated_depreciation": ZERO,
            "closing_accumulated_depreciation": ZERO,
            "closing_net_book_value": ZERO,
            "period_disposal_proceeds": ZERO,
            "period_disposal_gain_loss": ZERO,
        })
        labels = {}
        for r in rows:
            if group_by == "site":
                g_key = str(r["site_id"] or "unassigned")
                labels[g_key] = r["site_name"] or "Unassigned"
            else:
                g_key = r["status"]
                labels[g_key] = r["status"]
            bucket = grouped[g_key]
            bucket["assets_count"] += 1
            for k, v in r["_num"].items():
                bucket[k] += v
        for g_key, bucket in grouped.items():
            groups.append({
                "key": g_key,
                "label": labels[g_key],
                "assets_count": bucket["assets_count"],
                **{k: f"{v:.2f}" for k, v in bucket.items() if k != "assets_count"},
            })

    for r in rows:
        r.pop("_num", None)

    # GL Reconciliation against control accounts up to date_to
    clean_cost_code = (cost_account_code or "FIXED-ASSETS").strip().upper()
    clean_accum_code = (accumulated_account_code or "ACCUM-DEPR").strip().upper()
    cost_acct = Account.objects.filter(ledger=ledger, code=clean_cost_code).first()
    accum_acct = Account.objects.filter(ledger=ledger, code=clean_accum_code).first()

    gl_cost_balance = ZERO
    if cost_acct is not None:
        raw_cost = Line.objects.filter(
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=date_to,
            account=cost_acct,
        ).aggregate(total=Sum("amount"))["total"] or ZERO
        gl_cost_balance = Decimal(raw_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    gl_accum_balance = ZERO
    if accum_acct is not None:
        raw_accum = Line.objects.filter(
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=date_to,
            account=accum_acct,
        ).aggregate(total=Sum("amount"))["total"] or ZERO
        # Accumulated depreciation has normal credit balance (negative signed amount in Line)
        gl_accum_balance = (-Decimal(raw_accum)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    cost_variance = (totals["closing_cost"] - gl_cost_balance).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    accum_variance = (totals["closing_accumulated_depreciation"] - gl_accum_balance).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "currency": ledger.currency,
        "group_by": group_by,
        "status_filter": status_filter,
        "summary": {
            "assets_count": totals["assets_count"],
            **{k: f"{v:.2f}" for k, v in totals.items() if k != "assets_count"},
        },
        "groups": groups,
        "rows": rows,
        "reconciliation": {
            "cost_account_code": clean_cost_code,
            "cost_account_exists": cost_acct is not None,
            "register_closing_cost": f"{totals['closing_cost']:.2f}",
            "gl_cost_balance": f"{gl_cost_balance:.2f}",
            "cost_variance": f"{cost_variance:.2f}",
            "accumulated_account_code": clean_accum_code,
            "accumulated_account_exists": accum_acct is not None,
            "register_closing_accumulated": f"{totals['closing_accumulated_depreciation']:.2f}",
            "gl_accumulated_balance": f"{gl_accum_balance:.2f}",
            "accumulated_variance": f"{accum_variance:.2f}",
            "is_reconciled": bool(cost_acct and accum_acct and cost_variance == ZERO and accum_variance == ZERO),
        },
    }
