from decimal import Decimal

from django.db import transaction

from accounting.models import Posting, Reference
from accounting.payables import ZERO, control
from accounting.services import compute_realized_fx_on_settlement, convert_to_base, period_for, posted_entry, rule_for
from backbone.http import Problem


def originating_rule(document):
    try:
        rule = document.postingevent.posting.entry.rule
    except AttributeError:
        rule = None
    if rule is None:
        raise Problem("sales_originating_rule_missing", 409)
    return rule


def cost_on_source(doc):
    return any(Decimal(line["cost"]) for line in doc.lines)


def _invoice_ar_base_total(inv, ledger_currency):
    if inv.currency == ledger_currency:
        return inv.amount
    snap = inv.snapshot or {}
    if "ifric22_base_total" in snap:
        return Decimal(str(snap["ifric22_base_total"]))
    try:
        rule = originating_rule(inv)
        entry = inv.postingevent.posting.entry
        ar_total = sum(
            (ln.amount for ln in entry.lines.all() if ln.account_id == rule.offset_id),
            ZERO,
        )
        if ar_total:
            return ar_total
    except Exception:
        pass
    return convert_to_base(inv.amount, inv.exchange_rate or Decimal("1"))


def _available_customer_prepayment_tranches(ledger, doc):
    """IFRIC 22 para 8-9: Return FIFO (remaining_fc, historical_rate) tranches for prior open customer prepayments."""
    from .models import Document

    if doc.currency == ledger.currency:
        return []
    deposits = list(
        Document.objects.filter(
            customer_id=doc.customer_id,
            site_id=doc.site_id,
            currency=doc.currency,
            kind="prepayment",
            date__lte=doc.date,
            postingevent__posting__state="posted",
        ).order_by("date", "pk")
    )
    if not deposits:
        return []
    prior_invoices = list(
        Document.objects.filter(
            customer_id=doc.customer_id,
            site_id=doc.site_id,
            currency=doc.currency,
            kind="invoice",
            postingevent__posting__state="posted",
        )
        .exclude(pk=doc.pk)
        .order_by("date", "pk")
    )
    already_reserved_fc = sum(
        (
            Decimal(str((inv.snapshot or {}).get("ifric22_covered_fc", "0")))
            for inv in prior_invoices
        ),
        ZERO,
    )
    tranches = []
    for dep in deposits:
        dep_fc = dep.amount
        if already_reserved_fc >= dep_fc:
            already_reserved_fc -= dep_fc
            continue
        usable_fc = dep_fc - already_reserved_fc
        already_reserved_fc = ZERO
        dep_rate = dep.exchange_rate or Decimal("1")
        tranches.append((usable_fc, dep_rate))
    return tranches


def _prior_invoice_settlements(inv, exclude_doc_id, fallback_rate):
    from .models import Document

    prior_tx = ZERO
    prior_base = ZERO
    for adj in Document.objects.filter(
        customer_id=inv.customer_id,
        site_id=inv.site_id,
        kind__in=("credit", "receipt", "prepay_apply"),
        postingevent__posting__state="posted",
    ).exclude(pk=exclude_doc_id):
        if adj.kind == "credit" and adj.source_id == inv.pk:
            prior_tx += adj.amount
            snap = adj.snapshot or {}
            if "ar_credit_base" in snap:
                prior_base += Decimal(str(snap["ar_credit_base"]))
            else:
                prior_base += convert_to_base(adj.amount, fallback_rate)
        elif adj.kind in ("receipt", "prepay_apply"):
            for prev_line in adj.lines:
                if int(prev_line["invoice_id"]) == inv.pk:
                    p_tx = Decimal(prev_line["amount"])
                    prior_tx += p_tx
                    if "ar_base_amount" in prev_line:
                        prior_base += Decimal(str(prev_line["ar_base_amount"]))
                    else:
                        prior_base += convert_to_base(p_tx, fallback_rate)
    return prior_tx, prior_base


def sales_lines(ledger, doc):
    rule_kind = "sales_receipt" if doc.kind in ("prepayment", "prepay_apply") else "sales_" + doc.kind
    rule = rule_for(ledger, rule_kind, doc.date)
    tx_amount = doc.amount
    rate = doc.exchange_rate or Decimal("1")
    is_fx = doc.currency != ledger.currency
    base_amount = convert_to_base(tx_amount, rate) if is_fx else tx_amount
    tx_val = tx_amount if is_fx else ZERO

    if doc.kind == "delivery":
        stock = rule_for(ledger, "receipt", doc.date).inventory
        cost = sum((Decimal(line["cost"]) for line in doc.lines), Decimal(0))
        return rule, [
            (rule.offset, base_amount, tx_val),
            (rule.revenue, -base_amount, -tx_val),
            (rule.variance, cost, ZERO),
            (stock, -cost, ZERO),
        ]

    original = originating_rule(doc.source) if doc.source_id else None
    if doc.kind == "invoice":
        source_rate = doc.source.exchange_rate or Decimal("1")
        base_source = convert_to_base(tx_amount, source_rate) if is_fx else tx_amount
        # IFRIC 22 para 8-9: Measure covered portion at historical prepayment exchange rate.
        covered_fc = ZERO
        covered_base = ZERO
        if is_fx:
            remaining_to_cover = tx_amount
            for tranche_fc, tranche_rate in _available_customer_prepayment_tranches(ledger, doc):
                if remaining_to_cover <= ZERO:
                    break
                take_fc = min(remaining_to_cover, tranche_fc)
                covered_fc += take_fc
                covered_base += convert_to_base(take_fc, tranche_rate)
                remaining_to_cover -= take_fc
            uncovered_fc = tx_amount - covered_fc
            invoice_ar_base = covered_base + (convert_to_base(uncovered_fc, rate) if uncovered_fc else ZERO)
            snap = dict(doc.snapshot or {})
            snap["ifric22_covered_fc"] = str(covered_fc)
            snap["ifric22_base_total"] = str(invoice_ar_base)
            doc.snapshot = snap
            doc.save(update_fields=["snapshot"])
        else:
            invoice_ar_base = base_amount

        lines = [
            (rule.offset, invoice_ar_base, tx_val),
            (original.offset, -base_source, -tx_val),
        ]
        fx_diff = invoice_ar_base - base_source
        if fx_diff:
            fx_realized = control(ledger, "FX-REALIZED", "expense")
            lines.append((fx_realized, -fx_diff, ZERO))
        return rule, lines

    if doc.kind == "prepayment":
        prepay_acct = control(ledger, "SALES-PREPAY", "liability")
        return rule, [
            (rule.inventory, base_amount, tx_val),
            (prepay_acct, -base_amount, -tx_val),
        ]

    if doc.kind == "prepay_apply":
        # IAS 21.16 & IFRIC 22: Settle non-monetary prepayment at historical rate and clear AR carrying base cleanly.
        prepay_acct = control(ledger, "SALES-PREPAY", "liability")
        deposit = doc.source
        dep_rate = deposit.exchange_rate or Decimal("1")
        lines = []
        total_dep_base = ZERO
        total_applied_tx = ZERO
        total_fx_diff = ZERO
        updated_lines = []
        for raw_line in doc.lines:
            line = dict(raw_line)
            inv = doc.allocations[int(line["invoice_id"])]
            inv_rate = inv.exchange_rate or Decimal("1")
            alloc_tx = Decimal(line["amount"])
            dep_alloc_base = convert_to_base(alloc_tx, dep_rate) if is_fx else alloc_tx
            if is_fx:
                inv_base_total = _invoice_ar_base_total(inv, ledger.currency)
                prior_tx, prior_base = _prior_invoice_settlements(inv, doc.pk, inv_rate)
                rem_tx = inv.amount - prior_tx
                rem_base = inv_base_total - prior_base
                if alloc_tx == rem_tx:
                    inv_alloc_base = rem_base
                elif dep_alloc_base <= rem_base and (rem_base - dep_alloc_base) == convert_to_base(rem_tx - alloc_tx, inv_rate):
                    inv_alloc_base = dep_alloc_base
                else:
                    inv_alloc_base = (rem_base * alloc_tx / rem_tx).quantize(Decimal("0.01"))
                line["ar_base_amount"] = str(inv_alloc_base)
            else:
                inv_alloc_base = alloc_tx
            updated_lines.append(line)
            alloc_tx_signed = -alloc_tx if is_fx else ZERO
            lines.append((originating_rule(inv).offset, -inv_alloc_base, alloc_tx_signed))
            total_dep_base += dep_alloc_base
            total_applied_tx += alloc_tx if is_fx else ZERO
            total_fx_diff += dep_alloc_base - inv_alloc_base
        if updated_lines != doc.lines:
            doc.lines = updated_lines
            doc.save(update_fields=["lines"])
        lines.insert(0, (prepay_acct, total_dep_base, total_applied_tx))
        if total_fx_diff:
            fx_realized = control(ledger, "FX-REALIZED", "expense")
            lines.append((fx_realized, -total_fx_diff, ZERO))
        return rule, lines

    if doc.kind == "receipt":
        lines = [(rule.inventory, base_amount, tx_val)]
        total_alloc_base = ZERO
        updated_lines = []
        for raw_line in doc.lines:
            line = dict(raw_line)
            inv = doc.allocations[int(line["invoice_id"])]
            inv_rate = inv.exchange_rate or Decimal("1")
            alloc_tx = Decimal(line["amount"])
            if is_fx:
                inv_base_total = _invoice_ar_base_total(inv, ledger.currency)
                prior_tx, prior_base = _prior_invoice_settlements(inv, doc.pk, inv_rate)
                rem_tx = inv.amount - prior_tx
                rem_base = inv_base_total - prior_base
                if alloc_tx == rem_tx:
                    alloc_base = rem_base
                else:
                    alloc_base = (rem_base * alloc_tx / rem_tx).quantize(Decimal("0.01"))
                line["ar_base_amount"] = str(alloc_base)
            else:
                alloc_base = alloc_tx
            updated_lines.append(line)
            alloc_tx_signed = -alloc_tx if is_fx else ZERO
            lines.append((originating_rule(inv).offset, -alloc_base, alloc_tx_signed))
            total_alloc_base += alloc_base
        if updated_lines != doc.lines:
            doc.lines = updated_lines
            doc.save(update_fields=["lines"])
        fx_diff = base_amount - total_alloc_base
        if fx_diff:
            fx_realized = control(ledger, "FX-REALIZED", "expense")
            lines.append((fx_realized, -fx_diff, ZERO))
        return rule, lines

    if doc.kind == "credit":
        inv = doc.source
        delivery = originating_rule(inv.source if inv.source_id else inv)
        inv_rate = inv.exchange_rate or Decimal("1")
        if is_fx:
            inv_base_total = _invoice_ar_base_total(inv, ledger.currency)
            prior_tx, prior_base = _prior_invoice_settlements(inv, doc.pk, inv_rate)
            if prior_tx + tx_amount == inv.amount:
                ar_credit_base = inv_base_total - prior_base
            else:
                ar_credit_base = base_amount
            rev_base = (inv_base_total * tx_amount / inv.amount).quantize(Decimal("0.01"))
            snap = dict(doc.snapshot or {})
            snap["ar_credit_base"] = str(ar_credit_base)
            doc.snapshot = snap
            doc.save(update_fields=["snapshot"])
        else:
            ar_credit_base = tx_amount
            rev_base = tx_amount
        lines = [
            (delivery.revenue, rev_base, tx_val),
            (original.offset, -ar_credit_base, -tx_val),
        ]
        fx_diff = ar_credit_base - rev_base
        if fx_diff:
            fx_realized = control(ledger, "FX-REALIZED", "expense")
            lines.append((fx_realized, fx_diff, ZERO))
        return rule, lines

    shipped = doc.source.source.source if doc.source.kind == "credit" else doc.source
    original = originating_rule(shipped)
    stock = (shipped.postingevent.posting.entry.lines.get(amount__lt=0, account__kind="asset").account
             if cost_on_source(shipped) else original.inventory)
    cost = sum((Decimal(line["cost"]) for line in doc.lines), Decimal(0))
    return rule, [
        (stock, cost, ZERO),
        (original.variance, -cost, ZERO),
        (original.revenue, base_amount, tx_val),
        (original.offset, -base_amount, -tx_val),
    ]


def process_sales(row, actor, override, note):
    event = row.sale
    doc = event.document
    try:
        with transaction.atomic():
            day = override or doc.date
            if day < row.ledger.cutoff or day < doc.date:
                raise Problem("finance_before_cutoff", 409)
            dependencies = list(Posting.objects.filter(sale__in=event.prerequisites.all()).select_related("entry"))
            if len(dependencies) != event.prerequisites.count() or any(dep.state != "posted" for dep in dependencies):
                raise Problem("finance_sales_source_pending", 409)
            if any(day < dep.entry.date for dep in dependencies):
                raise Problem("finance_before_original", 409)
            period = period_for(row.ledger, day)
            if doc.kind in ("receipt", "prepay_apply"):
                from .models import Document

                invoice_ids = [int(line["invoice_id"]) for line in doc.lines]
                allocations = Document.objects.in_bulk(invoice_ids)
                if len(allocations) != len(set(invoice_ids)):
                    raise Problem("sales_receipt_invalid_allocation", 409)
                doc.allocations = allocations
            rule, values = sales_lines(row.ledger, doc)
            if not any(amount for _, amount, _ in values):
                row.state, row.error = "zero", ""
                row.save(update_fields=["state", "error"])
                return row
            center = Reference.objects.filter(pk=doc.snapshot.get("cost_center_id"),
                                              ledger=row.ledger, kind="cost_center").first()
            row.entry = posted_entry(
                row.ledger, period, day, actor, f"Sales {doc.kind} / {doc.number}",
                doc.kind,
                [(account, amount, doc.site_id, center if account.kind == "expense" else None, tx_amount)
                 for account, amount, tx_amount in values],
                source_date=doc.date, rule=rule, posting_note=note,
                original_entry=dependencies[0].entry if len(dependencies) == 1 else None,
                currency=doc.currency,
                exchange_rate=doc.exchange_rate,
            )
            row.state, row.error = "posted", ""
            row.save(update_fields=["entry", "state", "error"])
    except Problem as failure:
        row.error = failure.code
        row.save(update_fields=["error"])
    return row
