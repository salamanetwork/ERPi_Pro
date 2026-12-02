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
        lines = [
            (rule.offset, base_amount, tx_val),
            (original.offset, -base_source, -tx_val),
        ]
        fx_diff = base_amount - base_source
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
        # IAS 21.16: Customer prepayments are non-monetary items settled at historical prepayment rate without FX gain/loss.
        prepay_acct = control(ledger, "SALES-PREPAY", "liability")
        deposit = doc.source
        dep_rate = deposit.exchange_rate or Decimal("1")
        lines = []
        total_applied_base = ZERO
        total_applied_tx = ZERO
        for line in doc.lines:
            inv = doc.allocations[int(line["invoice_id"])]
            alloc_tx = Decimal(line["amount"])
            alloc_base = convert_to_base(alloc_tx, dep_rate) if is_fx else alloc_tx
            alloc_tx_signed = -alloc_tx if is_fx else ZERO
            lines.append((originating_rule(inv).offset, -alloc_base, alloc_tx_signed))
            total_applied_base += alloc_base
            total_applied_tx += alloc_tx if is_fx else ZERO
        lines.insert(0, (prepay_acct, total_applied_base, total_applied_tx))
        return rule, lines

    if doc.kind in ("receipt", "prepay_apply"):
        from .models import Document

        lines = [(rule.inventory, base_amount, tx_val)]
        total_alloc_base = ZERO
        for line in doc.lines:
            inv = doc.allocations[int(line["invoice_id"])]
            inv_rate = inv.exchange_rate or Decimal("1")
            alloc_tx = Decimal(line["amount"])
            if is_fx:
                inv_base_total = convert_to_base(inv.amount, inv_rate)
                prior_tx = ZERO
                prior_base = ZERO
                for adj in Document.objects.filter(
                    customer_id=inv.customer_id,
                    site_id=inv.site_id,
                    kind__in=("credit", "receipt", "prepay_apply"),
                    postingevent__posting__state="posted",
                ).exclude(pk=doc.pk):
                    if adj.kind == "credit" and adj.source_id == inv.pk:
                        prior_tx += adj.amount
                        prior_base += convert_to_base(adj.amount, adj.exchange_rate or Decimal("1"))
                    elif adj.kind == "receipt":
                        for prev_line in adj.lines:
                            if int(prev_line["invoice_id"]) == inv.pk:
                                p_tx = Decimal(prev_line["amount"])
                                prior_tx += p_tx
                                prior_base += convert_to_base(p_tx, inv_rate)
                    elif adj.kind == "prepay_apply":
                        dep_rate = (adj.source.exchange_rate or Decimal("1")) if adj.source_id else inv_rate
                        for prev_line in adj.lines:
                            if int(prev_line["invoice_id"]) == inv.pk:
                                p_tx = Decimal(prev_line["amount"])
                                prior_tx += p_tx
                                prior_base += convert_to_base(p_tx, dep_rate)
                if prior_tx + alloc_tx == inv.amount:
                    alloc_base = inv_base_total - prior_base
                else:
                    alloc_base = convert_to_base(alloc_tx, inv_rate)
            else:
                alloc_base = alloc_tx
            alloc_tx_signed = -alloc_tx if is_fx else ZERO
            lines.append((originating_rule(inv).offset, -alloc_base, alloc_tx_signed))
            total_alloc_base += alloc_base
        fx_diff = base_amount - total_alloc_base
        if fx_diff:
            fx_realized = control(ledger, "FX-REALIZED", "expense")
            lines.append((fx_realized, -fx_diff, ZERO))
        return rule, lines

    if doc.kind == "credit":
        delivery = originating_rule(doc.source.source if doc.source.source_id else doc.source)
        source_rate = doc.source.exchange_rate or Decimal("1")
        base_source = convert_to_base(tx_amount, source_rate) if is_fx else tx_amount
        lines = [
            (delivery.revenue, base_source, tx_val),
            (original.offset, -base_amount, -tx_val),
        ]
        if is_fx:
            fx_amount = compute_realized_fx_on_settlement(
                original_rate=source_rate,
                settlement_rate=rate,
                foreign_amount=tx_amount,
                is_asset=True,
            )
            if fx_amount:
                fx_realized = control(ledger, "FX-REALIZED", "expense")
                lines.append((fx_realized, -fx_amount, ZERO))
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
