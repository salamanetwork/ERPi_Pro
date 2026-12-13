import calendar
import hashlib
import json
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from backbone.access import audit
from backbone.http import Problem
from .signals import allow_control_posting
from backbone.extensions import posting_handler
from backbone.registry import enabled_modules
from inventory.models import Movement
from supply.accounting import KINDS as TRANSFER_KINDS, effect as transfer_effect, transit_value


def receipt_reference(move):
    if not move.receipt_id:
        return {"receipt": None, "order": None, "supplier": None}
    order = move.receipt.order
    return {"receipt": move.receipt.number, "order": order.number,
            "supplier": order.snapshot["supplier"]["name"]}
from .models import (
    CONTROL_ACCOUNT_CODES,
    CONTROL_ACCOUNT_PURPOSES,
    Account,
    Accrual,
    Currency,
    Entry,
    ExchangeRate,
    Ledger,
    Line,
    Period,
    Posting,
    Reference,
    Rule,
)




def validate_entry_period(ledger, period, entry_date):
    """Enforce ledger ownership, open status, and date containment before any GL posting."""
    if period is None:
        raise Problem("finance_period_missing", 409, field="period_id", reason="required")
    if period.ledger_id != ledger.id:
        raise Problem(
            "finance_period_ledger_mismatch",
            409,
            field="period_id",
            reason="invalid",
        )
    if period.closed_at is not None:
        raise Problem(
            "finance_period_closed",
            409,
            field="period_id",
            reason="invalid",
        )
    if not (period.start <= entry_date <= period.end):
        raise Problem(
            "finance_entry_outside_period",
            409,
            field="date",
            reason="invalid",
        )
    return period


def derive_period_for_date(ledger, entry_date):
    """Derive the unique open accounting period containing entry_date on the given ledger."""
    period = (
        Period.objects.filter(
            ledger=ledger,
            start__lte=entry_date,
            end__gte=entry_date,
            closed_at__isnull=True,
        )
        .order_by("start", "id")
        .first()
    )
    if period is None:
        closed_match = Period.objects.filter(
            ledger=ledger,
            start__lte=entry_date,
            end__gte=entry_date,
            closed_at__isnull=False,
        ).first()
        if closed_match is not None:
            raise Problem("finance_period_closed", 409, field="date", reason="invalid")
        raise Problem("finance_no_open_period_for_date", 409, field="date", reason="required")
    return period


def resolve_active_account(
    ledger,
    *,
    purpose: str,
    code: str | None = None,
    codes: tuple[str, ...] | list[str] | None = None,
    kinds: tuple[str, ...] | list[str] | None = None,
    exclude_ids: tuple[int, ...] | list[int] | None = None,
    required: bool = True,
    allow_kind_fallback: bool = True,
):
    """Resolve an active, postable detail account enforcing purpose mapping and combined code+kind validation."""
    from .models import AccountPurposeMapping

    allowed_kinds = list(kinds) if kinds else None
    excluded = set(exclude_ids or ())

    # 1. Explicit per-ledger AccountPurposeMapping takes precedence when configured
    if purpose:
        mapped = (
            AccountPurposeMapping.objects.select_related("account")
            .filter(ledger=ledger, purpose=purpose)
            .first()
        )
        if mapped is not None:
            m_acc = mapped.account
            if m_acc.id not in excluded:
                if not m_acc.active or not m_acc.detail or m_acc.ledger_id != ledger.id:
                    raise Problem(
                        "finance_missing_required_account",
                        409,
                        field=purpose,
                        reason="required",
                    )
                if allowed_kinds and m_acc.kind not in allowed_kinds:
                    raise Problem(
                        "finance_account_kind_mismatch",
                        409,
                        field=purpose,
                        reason="invalid",
                    )
                return m_acc

    base_qs = Account.objects.filter(ledger=ledger, active=True, detail=True)
    if excluded:
        base_qs = base_qs.exclude(id__in=list(excluded))

    candidate_codes = []
    if code:
        candidate_codes.append(code)
    if codes:
        for c in codes:
            if c not in candidate_codes:
                candidate_codes.append(c)

    # 2. Combined code + kind matching (never accept wrong kind just because code matched)
    for c in candidate_codes:
        acc_by_code = base_qs.filter(code=c).first()
        if acc_by_code is not None:
            if allowed_kinds and acc_by_code.kind not in allowed_kinds:
                raise Problem(
                    "finance_account_kind_mismatch",
                    409,
                    field=purpose or c,
                    reason="invalid",
                )
            return acc_by_code

    # 3. Controlled fallback by allowed kinds when permitted
    acc = None
    if allowed_kinds and allow_kind_fallback:
        acc = base_qs.filter(kind__in=allowed_kinds).order_by("code", "id").first()

    if acc is None and required:
        raise Problem(
            "finance_missing_required_account",
            409,
            field=purpose or (code or "account"),
            reason="required",
        )
    return acc


def require_postable(entry_impact, *, allow_zero=False, reason_if_zero=None):
    """Enforce GL integrity before flipping any financial document/run to POSTED."""
    impact = Decimal(entry_impact).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if impact == Decimal("0.00"):
        if not allow_zero:
            raise Problem("finance_zero_impact_not_allowed", 409)
        cleaned_reason = (reason_if_zero or "").strip()
        if not cleaned_reason:
            raise Problem("finance_zero_impact_requires_reason", 409)
        return {"action": "skip_with_reason", "reason": cleaned_reason}
    return {"action": "requires_entry", "impact": impact}

def ledger_lock():
    ledger, _ = Ledger.objects.select_for_update().get_or_create(pk=1)
    return ledger


def period_for(ledger, day):
    period = Period.objects.select_for_update().filter(ledger=ledger, start__lte=day, end__gte=day).first()
    if period is None:
        raise Problem("finance_period_missing", 409)
    if period.closed_at:
        raise Problem("finance_period_closed", 409)
    return period


def rule_for(ledger, kind, day):
    rule = Rule.objects.filter(ledger=ledger, kind=kind, starts__lte=day).order_by("-starts").first()
    if rule is None:
        raise Problem("finance_rule_missing", 409)
    return rule


def resolve_rate(ledger, currency_code, on_date, rate_type=ExchangeRate.RateType.SPOT):
    code = (currency_code or "").upper()
    if not code:
        raise Problem("invalid_currency", 400)
    if code == ledger.currency:
        return Decimal("1.00000000")
    cur = Currency.objects.filter(code=code).first()
    if cur is not None and not cur.active:
        raise Problem("finance_currency_inactive", 409)
    rate_row = (
        ExchangeRate.objects.filter(
            ledger=ledger,
            from_currency=code,
            to_currency=ledger.currency,
            rate_type=rate_type,
            effective_date__lte=on_date,
        )
        .order_by("-effective_date", "-pk")
        .first()
    )
    if rate_row is None:
        raise Problem("finance_exchange_rate_missing", 409)
    return rate_row.rate


def convert_to_base(transaction_amount, rate, places=2):
    quantum = Decimal(10) ** -places
    return (Decimal(transaction_amount) * Decimal(rate)).quantize(quantum, rounding=ROUND_HALF_UP)


def compute_realized_fx_on_settlement(
    *,
    original_rate: Decimal,
    settlement_rate: Decimal,
    foreign_amount: Decimal,
    is_asset: bool,
) -> Decimal:
    """
    Compute signed base-currency realized FX gain/loss for ledger posting:
    - Positive (+) = Realized FX Loss (debit expense account FX-REALIZED)
    - Negative (-) = Realized FX Gain (credit expense account FX-REALIZED)
    """
    orig_base = convert_to_base(foreign_amount, original_rate)
    sett_base = convert_to_base(foreign_amount, settlement_rate)
    delta = sett_base - orig_base
    return -delta if is_asset else delta




def validate_control_account_posting(
    kind,
    accounts,
    *,
    allow_control_accounts=False,
    opening_balance_source="",
):
    """Block manual journal postings to control accounts unless explicitly authorized,
    and require a documented opening_balance_source for opening_balance entries."""
    normalized_kind = (kind or "").strip()
    if normalized_kind == "opening_balance":
        if not (opening_balance_source or "").strip():
            raise Problem(
                "finance_opening_balance_source_required",
                409,
                field="opening_balance_source",
                reason="required",
            )
        return
    if normalized_kind != "manual" or allow_control_accounts:
        return
    for account in accounts:
        code = (getattr(account, "code", "") or "").strip().upper()
        if getattr(account, "control", False) or code in CONTROL_ACCOUNT_CODES:
            raise Problem(
                "finance_control_account_manual_posting_forbidden",
                409,
                field="account_id",
                reason="invalid",
            )


def write_lines(entry, values, *, allow_control_accounts=None):
    normalized = []
    for item in values:
        if len(item) == 4:
            account, amount, site, center = item
            tx_amount = amount
        elif len(item) == 5:
            account, amount, site, center, tx_amount = item
        else:
            raise Problem("finance_unbalanced", 409)
        if amount or tx_amount:
            normalized.append((account, amount, site, center, tx_amount))
    if (
        not normalized
        or sum(amount for _, amount, _, _, _ in normalized)
        or sum(tx_amount for _, _, _, _, tx_amount in normalized)
        or any(abs(amount) >= 10**24 or abs(tx_amount) >= 10**24 for _, amount, _, _, tx_amount in normalized)
    ):
        raise Problem("finance_unbalanced", 409)
    for account, _, _, _, _ in normalized:
        if not account.active or not account.detail or account.ledger_id != entry.ledger_id:
            raise Problem("finance_account_unavailable", 409)
    effective_allow = (
        bool(getattr(entry, "allow_control_accounts", False))
        if allow_control_accounts is None
        else bool(allow_control_accounts)
    )
    validate_control_account_posting(
        getattr(entry, "kind", ""),
        [account for account, _, _, _, _ in normalized],
        allow_control_accounts=effective_allow,
        opening_balance_source=getattr(entry, "opening_balance_source", ""),
    )
    ctx = allow_control_posting("write_lines:allow_control_accounts") if effective_allow else None
    if ctx is not None:
        with ctx:
            for account, amount, site, center, tx_amount in normalized:
                Line.objects.create(
                    entry=entry,
                    account=account,
                    amount=amount,
                    transaction_amount=tx_amount,
                    site_id=site,
                    cost_center=center,
                )
    else:
        for account, amount, site, center, tx_amount in normalized:
            Line.objects.create(
                entry=entry,
                account=account,
                amount=amount,
                transaction_amount=tx_amount,
                site_id=site,
                cost_center=center,
            )


def posted_entry(ledger, period, day, user, description, kind, values, allow_control_accounts=False, **extra):
    validate_entry_period(ledger, period, day)
    normalized_accounts = []
    for item in values:
        if len(item) in (4, 5):
            account, amount = item[0], item[1]
            tx_amount = item[4] if len(item) == 5 else amount
            if amount or tx_amount:
                normalized_accounts.append(account)
    validate_control_account_posting(
        kind,
        normalized_accounts,
        allow_control_accounts=bool(allow_control_accounts),
        opening_balance_source=extra.get("opening_balance_source", ""),
    )
    with transaction.atomic():
        if allow_control_accounts:
            with allow_control_posting(source=f"posted_entry:{kind}"):
                entry = Entry.objects.create(
                    ledger=ledger,
                    period=period,
                    date=day,
                    description=description,
                    kind=kind,
                    created_by=user,
                    posted_by=user,
                    posted_at=timezone.now(),
                    allow_control_accounts=True,
                    **extra,
                )
                write_lines(entry, values, allow_control_accounts=True)
        else:
            entry = Entry.objects.create(
                ledger=ledger,
                period=period,
                date=day,
                description=description,
                kind=kind,
                created_by=user,
                posted_by=user,
                posted_at=timezone.now(),
                allow_control_accounts=False,
                **extra,
            )
            write_lines(entry, values, allow_control_accounts=False)
        return entry


def effect(ledger, movement):
    value = movement.value
    if movement.kind == "maint_issue":
        rule = rule_for(ledger, movement.kind, movement.business_date)
        return rule, [(rule.inventory, value), (rule.offset, -value)], None
    if movement.kind == "maint_return":
        source = Posting.objects.filter(movement_id=movement.original_id, state__in=("posted", "zero")).select_related("entry__rule").first()
        if source is None:
            raise Problem("finance_original_not_posted", 409)
        if not value:
            return None, [], None
        rule = source.entry.rule
        return rule, [(rule.inventory, value), (rule.offset, -value)], None
    rule = rule_for(ledger, movement.kind, movement.business_date)
    if movement.kind in ("opening", "receipt"):
        return rule, [(rule.inventory, value), (rule.offset, -value)], None
    original = Accrual.objects.filter(ledger=ledger, receipt_movement_id=movement.original_id).first()
    if original is None:
        raise Problem("finance_original_not_posted", 409)
    historical = Decimal(movement.facts["original_receipt_value"])
    if historical > original.remaining:
        raise Problem("finance_accrual_insufficient", 409)
    billed = sum((Decimal(part["amount"]) for part in movement.facts.get("ap_return_parts", [])), Decimal(0))
    difference = -value - historical - billed
    if difference and rule.variance_id is None:
        raise Problem("finance_rule_missing", 409)
    values = [(original.inventory_account, value), (original.account, historical)]
    if billed:
        from .payables import control

        values.append((control(ledger, "AP-RETURNS", "asset"), billed))
    if difference:
        values.append((rule.variance, difference))
    return rule, values, original


def process(row, actor, override=None, note=""):
    if row.state != "pending":
        return row
    try:
        with transaction.atomic():
            row = Posting.objects.select_for_update(of=("self",)).select_related("movement", "sale", "ledger").get(pk=row.pk)
            if row.state != "pending":
                return row
            if row.sale_id:
                from sales.ledger import process_sales

                return process_sales(row, actor, override, note)
            movement = row.movement
            ledger = row.ledger
            if movement.facts.get("currency") != ledger.currency:
                raise Problem("finance_currency_invalid", 409)
            day = override or movement.business_date
            if day < ledger.cutoff or day < movement.business_date:
                raise Problem("finance_before_cutoff", 409)
            if movement.kind == "maint_return" and Posting.objects.filter(
                    movement_id=movement.original_id, entry__date__gt=day).exists():
                raise Problem("finance_before_original", 409)
            period = period_for(ledger, day)
            handler = transfer_effect if movement.kind in TRANSFER_KINDS else posting_handler(movement.kind)
            if handler:
                rule, values, original_entry = handler(ledger, movement, day)
                entry = posted_entry(ledger, period, day, actor,
                                     f"{movement.kind} / stock movement #{movement.pk}", movement.kind, values,
                                     source_date=movement.business_date, rule=rule, posting_note=note,
                                     original_entry=original_entry) if any(value for _, value, _, _ in values) else None
            else:
                rule, values, original = effect(ledger, movement)
                entry = None
                if original and original.entry_id and day < original.entry.date:
                    raise Problem("finance_before_original", 409)
                if any(amount for _, amount in values):
                    center = Reference.objects.filter(pk=movement.facts.get("cost_center_id"), ledger=ledger,
                                                      kind="cost_center").first()
                    entry = posted_entry(ledger, period, day, actor, f"{movement.kind} / stock movement #{movement.pk}",
                                         movement.kind, [(account, amount, movement.site_id, center) for account, amount in values],
                                         source_date=movement.business_date, rule=rule, posting_note=note,
                                         original_entry=original.entry if original else None)
                if original:
                    original.remaining -= Decimal(movement.facts["original_receipt_value"])
                    original.save(update_fields=["remaining"])
            if movement.kind == "receipt":
                Accrual.objects.create(ledger=ledger, receipt_movement=movement, account=rule.offset,
                                       inventory_account=rule.inventory, entry=entry, remaining=movement.value)
            row.entry, row.state, row.error = entry, "posted" if entry else "zero", ""
            row.save(update_fields=["entry", "state", "error"])
    except Problem as failure:
        row.error = failure.code
        row.save(update_fields=["error"])
    return row


def observe(ledger, movement):
    if not ledger.activated_at:
        return
    row = Posting.objects.create(ledger=ledger, movement=movement)
    if "accounting" in enabled_modules():
        movement.posting = process(row, "system")


def opening_snapshot(ledger, cutoff):
    movement_rows = Movement.objects.filter(business_date__lt=cutoff).order_by("pk")
    stock = defaultdict(Decimal)
    outstanding = {}
    transit = {}
    ids = []
    for move in movement_rows:
        ids.append(move.pk)
        stock[move.site_id] += move.value
        if move.kind == "transfer_out":
            transit[move.pk] = [move.site_id, transit_value(move)]
        elif move.kind in TRANSFER_KINDS:
            if move.original_id not in transit:
                raise Problem("finance_cutoff_source_order", 409)
            transit[move.original_id][1] -= transit_value(move)
        elif move.kind == "receipt":
            outstanding[move.pk] = [move.site_id, move.value]
        elif move.original_id:
            if move.original_id not in outstanding:
                raise Problem("finance_cutoff_source_order", 409)
            outstanding[move.original_id][1] -= Decimal(move.facts["original_receipt_value"])
    if any(value < 0 for value in stock.values()) or any(value < 0 for _, value in (*outstanding.values(), *transit.values())):
        raise Problem("finance_cutoff_invalid_balance", 409)
    return stock, outstanding, transit, ids


def preview(ledger, cutoff):
    stock, outstanding, transit, ids = opening_snapshot(ledger, cutoff)
    accounts = rule_for(ledger, "opening", cutoff)
    receipt_rule = rule_for(ledger, "receipt", cutoff)
    receipts = Movement.objects.filter(pk__in=[pk for pk, (_, value) in outstanding.items() if value]).select_related("receipt__order").in_bulk()
    result = {"cutoff": cutoff.isoformat(), "inventory": [
        {"site_id": site, "value": str(value)} for site, value in sorted(stock.items())],
        "grni": [{"movement_id": pk, "site_id": site, "value": str(value), **receipt_reference(receipts[pk])}
                 for pk, (site, value) in outstanding.items() if value],
        "opening_rule_id": accounts.pk, "receipt_rule_id": receipt_rule.pk, "movement_count": len(ids)}
    if transit:
        transit_rule = rule_for(ledger, "transfer_out", cutoff)
        result["in_transit"] = [{"movement_id": pk, "site_id": site, "value": str(value)}
                                for pk, (site, value) in transit.items() if value]
        result["transit_account_id"] = transit_rule.offset_id
    token = hashlib.sha256(json.dumps([result, ids], sort_keys=True).encode()).hexdigest()
    return {**result, "token": token}


def activate(ledger, cutoff, token, user):
    if ledger.activated_at:
        raise Problem("finance_already_active", 409)
    if preview(ledger, cutoff)["token"] != token:
        raise Problem("finance_preview_changed", 409)
    period = period_for(ledger, cutoff)
    stock, outstanding, transit, ids = opening_snapshot(ledger, cutoff)
    opening_rule = rule_for(ledger, "opening", cutoff)
    receipt_rule = rule_for(ledger, "receipt", cutoff)
    offset = opening_rule.offset
    inventory = opening_rule.inventory
    if inventory.pk != receipt_rule.inventory_id:
        raise Problem("finance_cutoff_inventory_account_mismatch", 409)
    values = []
    for site, amount in stock.items():
        values.extend([(inventory, amount, site, None), (offset, -amount, site, None)])
    by_site = defaultdict(Decimal)
    for site, amount in outstanding.values():
        by_site[site] += amount
    for site, amount in by_site.items():
        values.extend([(offset, amount, site, None), (receipt_rule.offset, -amount, site, None)])
    if transit:
        transit_account = rule_for(ledger, "transfer_out", cutoff).offset
        for site, amount in transit.values():
            values.extend([(transit_account, amount, site, None), (offset, -amount, site, None)])
    entry = posted_entry(ledger, period, cutoff, user.get_username(), "Approved inventory and GRNI opening",
                         "cutover", values, rule=opening_rule) if any(amount for _, amount, _, _ in values) else None
    Accrual.objects.bulk_create([Accrual(ledger=ledger, receipt_movement_id=pk, remaining=amount,
        account=receipt_rule.offset, inventory_account=inventory, entry=entry)
        for pk, (_, amount) in outstanding.items()])
    Posting.objects.bulk_create([Posting(ledger=ledger, movement_id=pk, state="opening") for pk in ids])
    ledger.cutoff, ledger.activated_at, ledger.activated_by = cutoff, timezone.now(), user.get_username()
    ledger.save(update_fields=["cutoff", "activated_at", "activated_by"])
    Posting.objects.bulk_create([Posting(ledger=ledger, movement_id=pk)
        for pk in Movement.objects.filter(business_date__gte=cutoff).values_list("pk", flat=True)])
    for row in Posting.objects.filter(ledger=ledger, state="pending").order_by("movement_id").iterator(chunk_size=200):
        process(row, "system")
    audit(user, "accounting.cutover", cutoff.isoformat())
    return entry


def month_end(day):
    return day.replace(day=calendar.monthrange(day.year, day.month)[1])


def revalue_period_fx(ledger, period, as_of_date, actor, dry_run=False, auto_reverse_next_period=True, notes=""):
    from .revaluation import execute_period_fx_revaluation
    return execute_period_fx_revaluation(
        ledger,
        period,
        as_of_date,
        actor,
        dry_run=dry_run,
        auto_reverse_next_period=auto_reverse_next_period,
        notes=notes,
    )


def fx_exposure_report(ledger, as_of_date, start_date=None, allowed_sites=None, site_filter=None):
    from django.db.models import Q, Sum
    from .models import Account, Currency, Line, SupplierInvoice
    from .payables import ZERO, exposure, transaction_exposure

    def _site_allowed(sid):
        if site_filter is not None and sid != site_filter:
            return False
        if allowed_sites is not None and None not in allowed_sites and sid not in allowed_sites:
            return False
        return True

    buckets = {}

    def _bucket(code):
        if code not in buckets:
            buckets[code] = {
                "currency": code,
                "ar_open_tx": ZERO,
                "ar_carrying_base": ZERO,
                "ap_open_tx": ZERO,
                "ap_carrying_base": ZERO,
            }
        return buckets[code]

    # 1. Open Foreign AP (SupplierInvoice)
    ap_qs = (
        SupplierInvoice.objects.filter(status="posted", entry__date__lte=as_of_date)
        .exclude(currency=ledger.currency)
        .order_by("currency", "pk")
    )
    if site_filter is not None:
        ap_qs = ap_qs.filter(site_id=site_filter)
    elif allowed_sites is not None and None not in allowed_sites:
        ap_qs = ap_qs.filter(site_id__in=[s for s in allowed_sites if s is not None])

    for inv in ap_qs:
        if inv.reversal_entry_id and inv.reversal_entry.date <= as_of_date:
            continue
        tx_rem = transaction_exposure(inv, as_of_date)[2]
        if tx_rem <= ZERO:
            continue
        carrying_base = exposure(inv, as_of_date)[2]
        b = _bucket(inv.currency)
        b["ap_open_tx"] += tx_rem
        b["ap_carrying_base"] += carrying_base

    # 2. Open Foreign AR (Sales Invoices)
    from sales.models import Document as SalesDocument

    ar_qs = (
        SalesDocument.objects.filter(
            kind="invoice",
            postingevent__posting__state="posted",
            postingevent__posting__entry__date__lte=as_of_date,
        )
        .exclude(currency=ledger.currency)
        .order_by("currency", "pk")
    )
    if site_filter is not None:
        ar_qs = ar_qs.filter(site_id=site_filter)
    elif allowed_sites is not None and None not in allowed_sites:
        ar_qs = ar_qs.filter(site_id__in=[s for s in allowed_sites if s is not None])

    for ar_inv in ar_qs:
        settled_tx = ZERO
        for adj in SalesDocument.objects.filter(
            customer_id=ar_inv.customer_id,
            site_id=ar_inv.site_id,
            kind__in=("credit", "receipt"),
            postingevent__posting__state="posted",
            postingevent__posting__entry__date__lte=as_of_date,
        ):
            if adj.kind == "credit" and adj.source_id == ar_inv.pk:
                settled_tx += adj.amount
            elif adj.kind == "receipt":
                settled_tx += sum(
                    (Decimal(line["amount"]) for line in adj.lines if int(line["invoice_id"]) == ar_inv.pk),
                    ZERO,
                )
        open_tx = ar_inv.amount - settled_tx
        if open_tx <= ZERO:
            continue
        carrying_base = convert_to_base(open_tx, ar_inv.exchange_rate or Decimal("1"))
        b = _bucket(ar_inv.currency)
        b["ar_open_tx"] += open_tx
        b["ar_carrying_base"] += carrying_base

    # 3. Open Foreign AR (Subscription Invoices)
    from subscriptions.models import Cycle as SubCycle
    from billing_core.models import Receipt as BillingReceipt

    sub_cycles = (
        SubCycle.objects.select_related("invoice", "contract")
        .filter(invoice__isnull=False, start__lte=as_of_date)
        .exclude(invoice__currency=ledger.currency)
        .exclude(invoice__status="void")
    )
    for cyc in sub_cycles:
        if not _site_allowed(cyc.contract.site_id):
            continue
        doc = cyc.invoice
        paid_tx = (
            BillingReceipt.objects.filter(invoice=doc, created_at__date__lte=as_of_date)
            .aggregate(total=Sum("amount"))["total"]
            or ZERO
        )
        open_tx = doc.total - paid_tx
        if open_tx <= ZERO:
            continue
        carrying_base = convert_to_base(open_tx, cyc.exchange_rate or Decimal("1"))
        b = _bucket(doc.currency)
        b["ar_open_tx"] += open_tx
        b["ar_carrying_base"] += carrying_base

    # Ensure all active foreign currencies are represented even if zero open balance
    for cur_code in Currency.objects.filter(active=True).exclude(code=ledger.currency).values_list("code", flat=True):
        _bucket(cur_code)

    by_currency = []
    total_ar_carrying = ZERO
    total_ar_revalued = ZERO
    total_ap_carrying = ZERO
    total_ap_revalued = ZERO
    total_unrealized = ZERO

    for code in sorted(buckets):
        b = buckets[code]
        try:
            spot_rate = resolve_rate(ledger, code, as_of_date, rate_type=ExchangeRate.RateType.SPOT)
            missing_rate = False
        except Problem:
            spot_rate = None
            missing_rate = True

        ar_revalued = convert_to_base(b["ar_open_tx"], spot_rate) if spot_rate is not None else b["ar_carrying_base"]
        ap_revalued = convert_to_base(b["ap_open_tx"], spot_rate) if spot_rate is not None else b["ap_carrying_base"]

        ar_unrealized = ar_revalued - b["ar_carrying_base"]
        ap_unrealized = ap_revalued - b["ap_carrying_base"]
        net_unrealized = ar_unrealized - ap_unrealized

        net_open_tx = b["ar_open_tx"] - b["ap_open_tx"]
        net_carrying_base = b["ar_carrying_base"] - b["ap_carrying_base"]
        net_revalued_base = ar_revalued - ap_revalued

        total_ar_carrying += b["ar_carrying_base"]
        total_ar_revalued += ar_revalued
        total_ap_carrying += b["ap_carrying_base"]
        total_ap_revalued += ap_revalued
        total_unrealized += net_unrealized

        by_currency.append({
            "currency": code,
            "spot_rate": str(spot_rate) if spot_rate is not None else None,
            "missing_rate": missing_rate,
            "ar_open_tx": str(b["ar_open_tx"]),
            "ar_carrying_base": str(b["ar_carrying_base"]),
            "ar_revalued_base": str(ar_revalued),
            "ap_open_tx": str(b["ap_open_tx"]),
            "ap_carrying_base": str(b["ap_carrying_base"]),
            "ap_revalued_base": str(ap_revalued),
            "net_open_tx": str(net_open_tx),
            "net_carrying_base": str(net_carrying_base),
            "net_revalued_base": str(net_revalued_base),
            "unrealized_fx_gain_loss": str(net_unrealized),
        })

    # 4. Realized & Posted Unrealized FX from General Ledger
    fx_lines = Line.objects.filter(
        entry__ledger=ledger,
        entry__posted_at__isnull=False,
        entry__date__lte=as_of_date,
        account__code__in=("FX-GAIN", "FX-LOSS", "FX-UNREALIZED"),
    )
    if start_date is not None:
        fx_lines = fx_lines.filter(entry__date__gte=start_date)
    if site_filter is not None:
        fx_lines = fx_lines.filter(site_id=site_filter)
    elif allowed_sites is not None and None not in allowed_sites:
        scoped_ids = [s for s in allowed_sites if s is not None]
        fx_lines = fx_lines.filter(Q(site_id__in=scoped_ids) | Q(site_id__isnull=True))

    by_code = {
        row["account__code"]: (row["total"] or ZERO)
        for row in fx_lines.values("account__code").annotate(total=Sum("amount"))
    }
    # Credit balances in FX-GAIN are negative in signed Line.amount -> negate to represent positive gain
    realized_gain = -by_code.get("FX-GAIN", ZERO)
    realized_loss = by_code.get("FX-LOSS", ZERO)
    net_realized = realized_gain - realized_loss
    posted_unrealized = -by_code.get("FX-UNREALIZED", ZERO)

    return {
        "base_currency": ledger.currency,
        "as_of_date": as_of_date.isoformat(),
        "start_date": start_date.isoformat() if start_date else None,
        "by_currency": by_currency,
        "fx_summary": {
            "realized_gain": str(realized_gain),
            "realized_loss": str(realized_loss),
            "net_realized_fx": str(net_realized),
            "posted_unrealized_fx": str(posted_unrealized),
        },
        "totals": {
            "ar_carrying_base": str(total_ar_carrying),
            "ar_revalued_base": str(total_ar_revalued),
            "ap_carrying_base": str(total_ap_carrying),
            "ap_revalued_base": str(total_ap_revalued),
            "net_carrying_base": str(total_ar_carrying - total_ap_carrying),
            "net_revalued_base": str(total_ar_revalued - total_ap_revalued),
            "unrealized_fx_gain_loss": str(total_unrealized),
        },
    }


DEFAULT_PURPOSE_CANDIDATES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("ar_control", ("1300", "SALES-AR"), ("asset",)),
    ("ap_control", ("2200", "AP-CONTROL"), ("liability",)),
    ("inventory_asset", ("1200", "INV-TRANSIT"), ("asset",)),
    ("fixed_assets_cost", ("1500",), ("asset",)),
    ("fixed_assets_accum_depr", ("1590",), ("asset",)),
    ("eosb_liability", ("2600", "EOSB-CONTROL"), ("liability",)),
    ("associate_investment", ("1600",), ("asset",)),
    ("associate_dividend_receivable", ("1650",), ("asset",)),
    ("bank_cash", ("1110", "1100"), ("asset",)),
    ("vat_output", ("2300",), ("liability",)),
    ("share_capital", ("3900",), ("equity",)),
)


def sync_control_account_mappings(
    ledger: Ledger,
    *,
    actor: str = "system",
    overwrite: bool = False,
) -> dict[str, str]:
    """Ensure canonical AccountPurposeMapping records exist for standard COA accounts."""
    from .models import AccountPurposeMapping

    synced: dict[str, str] = {}
    for purpose, codes, kinds in DEFAULT_PURPOSE_CANDIDATES:
        existing = AccountPurposeMapping.objects.filter(ledger=ledger, purpose=purpose).select_related("account").first()
        if existing and not overwrite:
            if purpose in CONTROL_ACCOUNT_PURPOSES and not existing.account.control:
                Account.objects.filter(pk=existing.account_id).update(control=True)
            synced[purpose] = existing.account.code
            continue

        acc = (
            Account.objects.filter(
                ledger=ledger,
                code__in=codes,
                kind__in=kinds,
                active=True,
                detail=True,
            )
            .order_by("code", "id")
            .first()
        )
        if acc is None:
            continue

        AccountPurposeMapping.objects.update_or_create(
            ledger=ledger,
            purpose=purpose,
            defaults={
                "account": acc,
                "notes": f"v2.35.5 canonical semantic purpose binding ({purpose})",
                "updated_by": actor[:150],
            },
        )
        synced[purpose] = acc.code
    return synced
