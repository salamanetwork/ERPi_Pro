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


def _consume_customer_prepayment_tranches(ledger, doc, requested_fc):
    """IFRIC 22 para 8-9: Lock eligible customer prepayments, compute available FX tranches via CustomerPrepaymentAllocation,
    and persist permanent RESERVED allocation rows so no subsequent invoice can ever reuse consumed tranches."""
    from django.db.models import Q, Sum
    from .models import CustomerPrepaymentAllocation, Document

    if doc.currency == ledger.currency or requested_fc <= ZERO:
        return []

    order_id = doc.order_id
    if not order_id and doc.source_id:
        src = Document.objects.filter(pk=doc.source_id).values("kind", "pk", "order_id").first()
        if src:
            order_id = src["pk"] if src["kind"] == "order" else src["order_id"]

    from django.db.models import Case, IntegerField, Value, When

    order_filter = (Q(order_id=order_id) | Q(order_id__isnull=True)) if order_id else Q(order_id__isnull=True)
    deposits = list(
        Document.objects.select_for_update()
        .filter(
            order_filter,
            kind="prepayment",
            site_id=doc.site_id,
            customer_id=doc.customer_id,
            currency=doc.currency,
            postingevent__posting__state="posted",
            date__lte=doc.date,
        )
        .annotate(
            order_priority=Case(
                When(order_id=order_id, then=Value(0)) if order_id else When(pk__isnull=True, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        )
        .order_by("order_priority", "date", "pk")
    )
    if not deposits:
        return []

    tranches = []
    remaining_needed = requested_fc
    for dep in deposits:
        if remaining_needed <= ZERO:
            break
        reserved_fc = (
            CustomerPrepaymentAllocation.objects.filter(
                prepayment=dep,
                status__in=(
                    CustomerPrepaymentAllocation.Status.RESERVED,
                    CustomerPrepaymentAllocation.Status.APPLIED,
                ),
            )
            .exclude(invoice=doc)
            .aggregate(v=Sum("transaction_amount"))["v"]
            or ZERO
        )
        usable_fc = dep.amount - reserved_fc
        if usable_fc <= ZERO:
            continue
        take_fc = min(remaining_needed, usable_fc)
        dep_rate = dep.exchange_rate or Decimal("1")
        take_base = convert_to_base(take_fc, dep_rate)
        CustomerPrepaymentAllocation.objects.update_or_create(
            prepayment=dep,
            invoice=doc,
            defaults={
                "exchange_rate": dep_rate,
                "transaction_amount": take_fc,
                "consumed_transaction_amount": ZERO,
                "base_amount": take_base,
                "status": CustomerPrepaymentAllocation.Status.RESERVED,
            },
        )
        tranches.append((take_fc, dep_rate))
        remaining_needed -= take_fc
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
            tranches = _consume_customer_prepayment_tranches(ledger, doc, tx_amount)
            covered_fc = sum((t_fc for t_fc, _ in tranches), ZERO)
            covered_base = sum((convert_to_base(t_fc, t_rate) for t_fc, t_rate in tranches), ZERO)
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
        if is_fx and covered_fc:
            # IFRIC 22: Covered non-monetary slice adjusts Revenue measurement, never FX-REALIZED.
            covered_source_base = convert_to_base(covered_fc, source_rate)
            revenue_adj = covered_base - covered_source_base
            if revenue_adj:
                lines.append(((original.revenue or rule.revenue), -revenue_adj, ZERO))
            uncovered_source_base = base_source - covered_source_base
            uncovered_inv_base = invoice_ar_base - covered_base
            fx_diff = uncovered_inv_base - uncovered_source_base
        else:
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
        from django.db.models import F, Sum
        from .models import CustomerPrepaymentAllocation, Document

        prepay_acct = control(ledger, "SALES-PREPAY", "liability")
        deposit = Document.objects.select_for_update().get(pk=doc.source_id)
        target_inv_ids = [int(ln["invoice_id"]) for ln in doc.lines]
        reserved_for_others = (
            CustomerPrepaymentAllocation.objects.filter(
                prepayment=deposit,
                status=CustomerPrepaymentAllocation.Status.RESERVED,
            )
            .exclude(invoice_id__in=target_inv_ids)
            .aggregate(v=Sum(F("transaction_amount") - F("consumed_transaction_amount")))["v"]
            or ZERO
        )
        prior_applied = ZERO
        for prev_app in Document.objects.filter(
            source=deposit,
            kind="prepay_apply",
            postingevent__posting__state="posted",
        ).exclude(pk=doc.pk):
            prior_applied += sum((Decimal(str(ln["amount"])) for ln in prev_app.lines), ZERO)
        requested_apply = sum((Decimal(str(ln["amount"])) for ln in doc.lines), ZERO)
        if requested_apply > (deposit.amount - prior_applied - reserved_for_others):
            raise Problem("sales_prepayment_insufficient", 409)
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
                alloc_row = CustomerPrepaymentAllocation.objects.filter(
                    prepayment=deposit, invoice=inv
                ).first()
                reserved_rem_tx = (
                    max(ZERO, alloc_row.transaction_amount - alloc_row.consumed_transaction_amount)
                    if alloc_row is not None
                    else ZERO
                )
                if alloc_tx == rem_tx:
                    inv_alloc_base = rem_base
                elif alloc_tx <= reserved_rem_tx and dep_alloc_base <= rem_base:
                    # IFRIC 22: Allocated slice was measured at this prepayment's historical rate at invoice posting.
                    inv_alloc_base = dep_alloc_base
                elif reserved_rem_tx > ZERO and alloc_tx > reserved_rem_tx and dep_alloc_base <= rem_base:
                    # Split between reserved historical slice and unreserved remainder.
                    covered_part = convert_to_base(reserved_rem_tx, dep_rate)
                    unreserved_tx = alloc_tx - reserved_rem_tx
                    rem_unreserved_tx = rem_tx - reserved_rem_tx
                    rem_unreserved_base = rem_base - covered_part
                    unreserved_base = (
                        rem_unreserved_base
                        if unreserved_tx == rem_unreserved_tx
                        else (rem_unreserved_base * unreserved_tx / rem_unreserved_tx).quantize(Decimal("0.01"))
                    )
                    inv_alloc_base = covered_part + unreserved_base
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
        applied_by_inv = {}
        for ln in updated_lines:
            inv_pk = int(ln["invoice_id"])
            applied_by_inv[inv_pk] = applied_by_inv.get(inv_pk, ZERO) + Decimal(str(ln["amount"]))
        for inv_pk, apply_tx in applied_by_inv.items():
            alloc_row = (
                CustomerPrepaymentAllocation.objects.select_for_update()
                .filter(prepayment=deposit, invoice_id=inv_pk)
                .first()
            )
            if alloc_row is not None:
                rem_res = max(ZERO, alloc_row.transaction_amount - alloc_row.consumed_transaction_amount)
                alloc_row.consumed_transaction_amount += min(rem_res, apply_tx)
                alloc_row.apply_document = doc
                if alloc_row.consumed_transaction_amount >= alloc_row.transaction_amount:
                    alloc_row.status = CustomerPrepaymentAllocation.Status.APPLIED
                else:
                    alloc_row.status = CustomerPrepaymentAllocation.Status.RESERVED
                alloc_row.save(update_fields=["consumed_transaction_amount", "apply_document", "status"])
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
            if doc.kind == "invoice":
                from accounting.provisions import apply_invoice_warranty_provision

                net_sales_base = sum(
                    (-amount for account, amount, _ in values if account.id != rule.offset_id and amount < ZERO),
                    ZERO,
                )
                if net_sales_base > ZERO:
                    apply_invoice_warranty_provision(
                        row.ledger, period, day, doc.number, net_sales_base, actor, site_id=doc.site_id
                    )
    except Problem as failure:
        row.error = failure.code
        row.save(update_fields=["error"])
    return row
