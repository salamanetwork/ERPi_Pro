import calendar
import hashlib
import json
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.utils import timezone

from backbone.access import audit
from backbone.http import Problem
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
from .models import Account, Accrual, Currency, Entry, ExchangeRate, Ledger, Line, Period, Posting, Reference, Rule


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


def write_lines(entry, values):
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
    Line.objects.bulk_create([
        Line(entry=entry, account=account, amount=amount, transaction_amount=tx_amount, site_id=site, cost_center=center)
        for account, amount, site, center, tx_amount in normalized
    ])


def posted_entry(ledger, period, day, user, description, kind, values, **extra):
    entry = Entry.objects.create(ledger=ledger, period=period, date=day, description=description,
                                 kind=kind, created_by=user, posted_by=user, posted_at=timezone.now(), **extra)
    write_lines(entry, values)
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


def revalue_period_fx(ledger, period, as_of_date, actor, dry_run=False):
    from .models import SupplierInvoice
    from .payables import ZERO, control, exposure, transaction_exposure

    if as_of_date < period.start or as_of_date > period.end:
        raise Problem("finance_date_outside_period", 409)
    if period.closed_at:
        raise Problem("finance_period_closed", 409)

    open_invoices = (
        SupplierInvoice.objects.select_for_update()
        .filter(status="posted", entry__date__lte=as_of_date)
        .exclude(currency=ledger.currency)
        .order_by("site_id", "currency", "pk")
    )
    items = []
    values = []
    ap_control = None
    fx_unrealized = None

    for inv in open_invoices:
        if inv.reversal_entry_id and inv.reversal_entry.date <= as_of_date:
            continue
        tx_rem = transaction_exposure(inv, as_of_date)[2]
        if tx_rem <= ZERO:
            continue
        carrying_base = exposure(inv, as_of_date)[2]
        closing_rate = resolve_rate(ledger, inv.currency, as_of_date, rate_type=ExchangeRate.RateType.CLOSING)
        revalued_base = convert_to_base(tx_rem, closing_rate)
        # Positive diff => liability increased in functional currency => unrealized FX loss (debit FX-UNREALIZED, credit AP)
        diff = revalued_base - carrying_base
        items.append({
            "invoice_id": inv.pk,
            "number": inv.document_number,
            "site_id": inv.site_id,
            "currency": inv.currency,
            "open_tx_amount": str(tx_rem),
            "carrying_base_amount": str(carrying_base),
            "closing_rate": str(closing_rate),
            "revalued_base_amount": str(revalued_base),
            "unrealized_fx_diff": str(diff),
        })
        if diff:
            if ap_control is None:
                ap_control = control(ledger, "AP-CONTROL", "liability")
                fx_unrealized = control(ledger, "FX-UNREALIZED", "expense")
            values.append((fx_unrealized, diff, inv.site_id, None, ZERO))
            values.append((ap_control, -diff, inv.site_id, None, ZERO))

    from sales.models import Document as SalesDocument

    open_ar = (
        SalesDocument.objects.select_for_update(of=("self",))
        .filter(
            kind="invoice",
            postingevent__posting__state="posted",
            postingevent__posting__entry__date__lte=as_of_date,
        )
        .exclude(currency=ledger.currency)
        .select_related("postingevent__posting__entry__rule")
        .order_by("site_id", "currency", "pk")
    )
    for ar_inv in open_ar:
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
        closing_rate = resolve_rate(ledger, ar_inv.currency, as_of_date, rate_type=ExchangeRate.RateType.CLOSING)
        revalued_base = convert_to_base(open_tx, closing_rate)
        # For AR asset: positive diff => asset increased in functional currency => unrealized FX gain
        diff = revalued_base - carrying_base
        items.append({
            "kind": "ar",
            "invoice_id": ar_inv.pk,
            "number": ar_inv.number,
            "site_id": ar_inv.site_id,
            "currency": ar_inv.currency,
            "open_tx_amount": str(open_tx),
            "carrying_base_amount": str(carrying_base),
            "closing_rate": str(closing_rate),
            "revalued_base_amount": str(revalued_base),
            "unrealized_fx_diff": str(diff),
        })
        if diff:
            ar_rule = getattr(ar_inv.postingevent.posting.entry, "rule", None)
            ar_account = ar_rule.offset if ar_rule and ar_rule.offset_id else control(ledger, "AR-CONTROL", "asset")
            if fx_unrealized is None:
                fx_unrealized = control(ledger, "FX-UNREALIZED", "expense")
            values.append((ar_account, diff, ar_inv.site_id, None, ZERO))
            values.append((fx_unrealized, -diff, ar_inv.site_id, None, ZERO))

    total_diff = sum((Decimal(item["unrealized_fx_diff"]) for item in items), ZERO)
    entry_id = None
    entry_number = None
    if not dry_run and values:
        entry = posted_entry(
            ledger,
            period,
            as_of_date,
            actor.get_username() if hasattr(actor, "get_username") else str(actor),
            f"IAS 21 Period-End FX Revaluation ({as_of_date.isoformat()})",
            "fx_revaluation",
            values,
            source_date=as_of_date,
        )
        entry_id = entry.pk
        entry_number = entry.number
        audit(actor, "accounting.fx.revalue", f"{as_of_date.isoformat()} / {entry.number} / {total_diff}")

    return {
        "as_of_date": as_of_date.isoformat(),
        "period_id": period.pk,
        "dry_run": dry_run,
        "entry_id": entry_id,
        "entry_number": entry_number,
        "total_unrealized_fx_diff": str(total_diff),
        "items": items,
    }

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
