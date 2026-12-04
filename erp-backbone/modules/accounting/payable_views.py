from backbone.extensions import invoke_extension
from collections import defaultdict
from decimal import Decimal
from unicodedata import normalize

from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.utils import timezone
from django.views.decorators.cache import never_cache

from backbone.access import audit, visible
from backbone.http import Problem, body, endpoint, identifier, once, require, string
from backbone.services.documents import archive_rows, reject_archived
from inventory.models import Movement
from purchasing.models import PurchaseOrder
from purchasing.money import check_total, decimal_value
from .models import (
    Account, Accrual, InvoiceMatch, SettlementAllocation, SupplierInvoice,
    SupplierPrepayment, SupplierPrepaymentAllocation, SupplierPrepaymentApplication,
    SupplierPrepaymentRefund, SupplierSettlement,
)
from .payables import prorate, ZERO, control, exposure, match_preview, parse_lines, posting_drafts, posting_period, posting_reviewers, transaction_exposure
from .services import convert_to_base, ledger_lock, posted_entry, resolve_rate
from .views import day_field



def require_ap(user, action="view", site=...):
    require(user, "ap.view", site)
    if action != "view":
        require(user, "ap." + action, site)


def source(user, key):
    row = visible(PurchaseOrder.objects.filter(status="issued"), user, "ap.view").filter(pk=key).first()
    if row is None:
        raise Problem("ap_order_unavailable", 404)
    return row


def find(user, pk, lock=False):
    rows = visible(SupplierInvoice.objects.all(), user, "ap.view")
    if lock:
        rows = rows.select_for_update()
    row = rows.select_related("supplier", "order", "entry").filter(pk=pk) if not lock else rows.filter(pk=pk)
    row = row.first()
    if row is None:
        raise Problem("not_found", 404)
    return row


def serialize(row, detail=False):
    result = {"id": row.pk, "number": row.document_number, "supplier_number": row.supplier_number,
              "supplier_id": row.supplier_id, "supplier": row.snapshot.get("supplier", row.supplier.name),
              "site_id": row.site_id, "order_id": row.order_id, "order": row.order.number,
              "currency": row.currency, "exchange_rate": str(row.exchange_rate),
              "invoice_date": row.invoice_date.isoformat(), "due_date": row.due_date.isoformat(),
              "status": row.status, "revision": row.revision,
              "transaction_total": str(row.transaction_total), "total": str(row.total),
              "declared_total": str(row.declared_total),
              "posting_date": row.entry.date.isoformat() if row.entry_id else None, "entry_id": row.entry_id,
              "reversal_entry_id": row.reversal_entry_id}
    if row.status == "posted":
        _, _, open_bal = exposure(row)
        result["balance"] = str(open_bal)
    elif row.status == "reversed":
        result["balance"] = str(ZERO)
    if detail:
        paid, credited, balance = exposure(row)
        if row.status == "reversed":
            balance = ZERO
        result.update(lines=row.draft_lines, match=row.snapshot.get("match", []),
                      paid=str(paid), credited=str(credited), balance=str(balance),
                      settlements=[{"kind": alloc.settlement.kind, "reference": alloc.settlement.reference,
                          "entry_id": alloc.settlement.entry_id, "amount": str(alloc.amount),
                          "date": alloc.settlement.entry.date.isoformat(), "reason": alloc.settlement.reason,
                          "return_id": alloc.return_movement_id}
                          for alloc in row.allocations.select_related("settlement__entry").order_by("pk")]
                      + [{"kind": "prepayment", "reference": app.prepayment.reference,
                          "entry_id": app.entry_id, "amount": str(app.amount),
                          "date": app.entry.date.isoformat(), "reason": app.prepayment.reason,
                          "return_id": None}
                          for app in row.prepayment_applications.select_related("prepayment", "entry").order_by("pk")])
    return result


def invoice_fields(data):
    number = string(data, "supplier_number", 100)
    number_key = normalize("NFKC", number).casefold()
    if len(number_key) > 300 or any(ord(char) < 32 for char in number):
        raise Problem("invalid_supplier_number")
    day, due = day_field(data, "invoice_date"), day_field(data, "due_date")
    if due < day:
        raise Problem("ap_due_before_invoice")
    return {"supplier_number": number, "supplier_number_key": number_key, "invoice_date": day,
            "due_date": due, "draft_lines": parse_lines(data),
            "declared_total": decimal_value(data.get("declared_total"), 15, 2, "declared_total")}


def validated_fields(order, data):
    fields = invoice_fields(data)
    if any("ap_invalid_receipt" in result["issues"] for result, _ in match_preview(order, fields["draft_lines"])):
        raise Problem("ap_invalid_receipt", 409)
    return fields


def save_number(callback):
    try:
        with transaction.atomic():
            return callback()
    except IntegrityError as failure:
        if getattr(getattr(failure.__cause__, "diag", None), "constraint_name", None) == "ap_supplier_invoice_number":
            raise Problem("ap_duplicate_invoice", 409) from None
        raise


@never_cache
@endpoint("GET", "POST", module="supplier_invoices")
def invoices(request):
    user = request.user
    require_ap(user)
    if request.method == "GET":
        rows = visible(SupplierInvoice.objects.select_related("supplier", "order", "entry"), user, "ap.view")
        if "page_size" in request.GET:
            from backbone.services.pagination import operational_page
            return operational_page(request,rows.exclude(pk__in=archive_rows("si").values("object_id")).order_by("-id"),serialize,['supplier_number', 'supplier__name', 'status'])
        return {"items": [serialize(row) for row in rows.exclude(pk__in=archive_rows("si").values("object_id")).order_by("-id")]}
    data = body(request)
    order = source(user, identifier(data.get("order_id"), "order"))
    require_ap(user, "create", order.site_id)

    def create():
        from backbone.site_admin import require_active_site
        from purchasing.orders import active_supplier

        require_active_site(order.site_id, lock=True)
        active_supplier(order.supplier_id)
        fields = validated_fields(order, data)
        row = save_number(lambda: SupplierInvoice.objects.create(order=order, supplier=order.supplier,
                          site_id=order.site_id, currency=order.currency, created_by=user, **fields))
        audit(user, "ap.invoice.create", f"{row.document_number} / {order.number}")
        return serialize(row, True)

    return once(request, "ap.invoice.create", data, create)


@never_cache
@endpoint("GET", "PATCH", module="supplier_invoices")
def invoice(request, pk):
    user = request.user
    if request.method == "GET":
        row = find(user, pk)
        reject_archived("si", row)
        result = {**serialize(row, True), "can_post": posting_drafts(user).filter(pk=row.pk).exists()}
        if user.is_superuser and row.status == "draft":
            result["posting_routing"] = {"site_id": row.site_id, "created_by": row.created_by.get_username(),
                                         "eligible_reviewers": posting_reviewers(row)}
        return result
    data = body(request)
    with transaction.atomic():
        row = find(user, pk, lock=True)
        require_ap(user, "create", row.site_id)
        draft(row, data)
        for key, value in validated_fields(row.order, data).items():
            setattr(row, key, value)
        row.revision += 1
        save_number(row.save)
        audit(user, "ap.invoice.edit", f"{row.document_number} / rev {row.revision}")
        return serialize(row, True)


def draft(row, data):
    reject_archived("si", row)
    if row.status != "draft" or identifier(data.get("revision"), "revision") != row.revision:
        raise Problem("revision_conflict", 409)


@never_cache
@endpoint("GET", module="supplier_invoices")
def orders(request):
    user = request.user
    require_ap(user)
    qs = PurchaseOrder.objects.exclude(status__in=["draft", "cancelled", "void"])
    if request.GET.get("require_receipt") == "1":
        qs = qs.filter(receipt__status="confirmed")
    rows = visible(qs.distinct(), user, "ap.view").order_by("-id")
    return {"items": [{"id": row.pk, "number": row.number,
                       "supplier": row.snapshot["supplier"]["name"], "supplier_id": row.supplier_id, "site_id": row.site_id,
                       "currency": getattr(row, "currency", None) or row.snapshot.get("currency") or "AED",
                       "exchange_rate": str(getattr(row, "exchange_rate", "1.00000000") or "1.00000000")} for row in rows]}


@never_cache
@endpoint("GET", module="supplier_invoices")
def receipts(request, pk):
    order = source(request.user, pk)
    moves = Movement.objects.filter(receipt__order=order, receipt__status="confirmed", kind="receipt").order_by("pk")
    lines = [{"movement_id": move.pk, "quantity": "0.000",
              "unit_price": move.facts["issued_unit_price"]} for move in moves]
    return {"items": [output for output, _ in match_preview(order, lines)]}


@never_cache
@endpoint("POST", module="supplier_invoices")
def match(request, pk):
    row = find(request.user, pk)
    data = body(request)
    draft(row, data)
    day = day_field(data, "posting_date")
    matches = [output for output, _ in match_preview(row.order, row.draft_lines, day)]
    total = sum((Decimal(item["amount"]) for item in matches), ZERO)
    issues = []
    if total != row.declared_total:
        issues.append("ap_total_mismatch")
    if day < row.invoice_date:
        issues.append("ap_before_invoice")
    return {"items": matches, "total": str(total), "declared_total": str(row.declared_total),
            "issues": issues, "matched": not issues and all(not item["issues"] for item in matches)}


@never_cache
@endpoint("POST", module="supplier_invoices")
def post_invoice(request, pk):
    user = request.user
    row = find(user, pk)
    require_ap(user, "post", row.site_id)
    data = body(request)
    day = day_field(data, "posting_date")

    def commit():
        current = find(user, pk, lock=True)
        draft(current, data)
        if current.created_by_id == user.pk:
            raise Problem("ap_separate_poster", 403)
        if day < current.invoice_date:
            raise Problem("ap_before_invoice", 409)
        # Stock takes PO -> site -> ledger. Do not acquire a PO/site lock after the ledger.
        ledger = ledger_lock()
        period = posting_period(ledger, day)
        checked = match_preview(current.order, current.draft_lines, day, lock=True)
        for output, _ in checked:
            if output["issues"]:
                raise Problem(output["issues"][0], 409)
        invoke_extension("project_purchase_new",current.order_id,
                         [accrual.receipt_movement.facts.get("po_line_id") for _,accrual in checked])
        tx_total = sum((Decimal(output["transaction_amount"]) for output, _ in checked), ZERO)
        grni_total = sum((Decimal(output["base_amount"]) for output, _ in checked), ZERO)
        check_total(tx_total)
        if tx_total != current.declared_total:
            raise Problem("ap_total_mismatch", 409)
        if not tx_total:
            raise Problem("ap_zero_invoice", 409)
        inv_currency = current.currency or current.order.currency
        if inv_currency == ledger.currency:
            inv_rate = Decimal("1.00000000")
            ap_base_total = tx_total
        else:
            if data.get("exchange_rate") is not None:
                inv_rate = decimal_value(data.get("exchange_rate"), 18, 8, "exchange_rate")
                if inv_rate <= 0:
                    raise Problem("invalid_exchange_rate", 400)
            else:
                inv_rate = resolve_rate(ledger, inv_currency, day)
            # IFRIC 22 para 8-9: Measure covered portion at historical supplier prepayment exchange rate
            # and persist permanent rate-allocation reservations inside the posting transaction.
            from django.db.models import Sum
            open_prepayments = list(
                SupplierPrepayment.objects.select_for_update()
                .filter(
                    supplier_id=current.supplier_id,
                    site_id=current.site_id,
                    currency=inv_currency,
                    entry__date__lte=day,
                    reversed_entry__isnull=True,
                )
                .filter(Q(purchase_order_id=current.order_id) | Q(purchase_order_id__isnull=True))
                .order_by("entry__date", "pk")
            )

            # Prioritize prepayments dedicated to this PO before general supplier prepayments
            open_prepayments.sort(key=lambda d: (0 if d.purchase_order_id == current.order_id else 1, d.entry.date, d.pk))
            remaining_to_cover = tx_total
            covered_base = ZERO
            reserved_tranches = []
            for dep in open_prepayments:
                if remaining_to_cover <= ZERO:
                    break
                applied_tx = dep.applications.aggregate(v=Sum("transaction_amount"))["v"] or ZERO
                reserved_tx = (
                    dep.rate_allocations.exclude(invoice_id=current.pk).aggregate(v=Sum("transaction_amount"))["v"]
                    or ZERO
                )
                refunded_tx = dep.refunds.aggregate(v=Sum("transaction_amount"))["v"] or ZERO
                consumed_tx = max(applied_tx, reserved_tx) + refunded_tx
                avail_tx = dep.transaction_amount - consumed_tx
                if avail_tx <= ZERO:
                    continue
                take_tx = min(remaining_to_cover, avail_tx)
                tranche_base = convert_to_base(take_tx, dep.exchange_rate)
                covered_base += tranche_base
                remaining_to_cover -= take_tx
                reserved_tranches.append((dep, take_tx, dep.exchange_rate, tranche_base))
            ap_base_total = covered_base + (convert_to_base(remaining_to_cover, inv_rate) if remaining_to_cover else ZERO)
        ap = control(ledger, "AP-CONTROL", "liability")
        values = [
            (accrual.account, Decimal(output["base_amount"]), current.site_id, None, Decimal(output["transaction_amount"]))
            for output, accrual in checked
        ]
        values.append((ap, -ap_base_total, current.site_id, None, -tx_total))
        fx_diff = ap_base_total - grni_total
        if fx_diff:
            fx_realized = control(ledger, "FX-REALIZED", "expense")
            values.append((fx_realized, fx_diff, current.site_id, None, ZERO))
        entry = posted_entry(ledger, period, day, user.get_username(), f"Supplier invoice {current.document_number}",
                             "ap_invoice", values, source_date=current.invoice_date)
        for output, accrual in checked:
            tx_amt = Decimal(output["transaction_amount"])
            base_amt = Decimal(output["base_amount"])
            InvoiceMatch.objects.create(invoice=current, accrual=accrual, quantity=output["quantity"],
                                        transaction_amount=tx_amt, amount=base_amt)
            accrual.remaining -= base_amt
            accrual.save(update_fields=["remaining"])
        alloc_records = []
        if inv_currency != ledger.currency:
            for dep, take_tx, dep_rate, tranche_base in reserved_tranches:
                SupplierPrepaymentAllocation.objects.update_or_create(
                    prepayment=dep,
                    invoice=current,
                    defaults={
                        "purchase_order": current.order,
                        "transaction_amount": take_tx,
                        "consumed_transaction_amount": ZERO,
                        "exchange_rate": dep_rate,
                        "base_amount": tranche_base,
                        "status": SupplierPrepaymentAllocation.Status.RESERVED,
                    },
                )
                alloc_records.append({
                    "prepayment_id": dep.pk,
                    "prepayment_number": dep.document_number,
                    "transaction_amount": str(take_tx),
                    "exchange_rate": str(dep_rate),
                    "base_amount": str(tranche_base),
                })
        current.status, current.currency, current.exchange_rate = "posted", inv_currency, inv_rate
        current.transaction_total, current.total, current.entry = tx_total, ap_base_total, entry
        current.revision += 1
        current.snapshot = {"supplier": current.order.snapshot["supplier"]["name"], "currency": inv_currency,
                            "exchange_rate": str(inv_rate), "match": [output for output, _ in checked],
                            "ifric22_allocations": alloc_records}
        current.save(update_fields=["status", "currency", "exchange_rate", "transaction_total", "total", "entry", "revision", "snapshot"])
        audit(user, "ap.invoice.post", f"{current.document_number} / {current.order.number} / {entry.number}")
        return serialize(current, True)

    return once(request, "ap.invoice.post", {"id": pk, **data}, commit)


def settlement_data(row):
    return {"id": row.pk, "kind": row.kind, "reference": row.reference,
            "currency": row.currency, "exchange_rate": str(row.exchange_rate),
            "transaction_total": str(row.transaction_total), "total": str(row.total),
            "entry_id": row.entry_id, "date": row.entry.date.isoformat()}


def post_settlement(user, ledger, period, day, kind, invoice, data, allocations, debit, credit,
                    currency_code="AED", rate=Decimal("1.00000000"), bank_base_total=None):
    reference = string(data, "reference", 100)
    reason = string(data, "reason", 1000, required=kind == "credit")
    if SupplierSettlement.objects.filter(supplier=invoice.supplier, kind=kind, reference=reference).exists():
        raise Problem("ap_duplicate_settlement", 409)
    ap_base_total = sum((row["amount"] for row in allocations), ZERO)
    tx_total = sum((row.get("transaction_amount", row["amount"]) for row in allocations), ZERO)
    if bank_base_total is None:
        bank_base_total = ap_base_total
    check_total(ap_base_total)
    check_total(bank_base_total)
    if ap_base_total <= 0 or tx_total <= 0:
        raise Problem("ap_zero_settlement", 409)
    lines = [
        (debit, ap_base_total, invoice.site_id, None, tx_total),
        (credit, -bank_base_total, invoice.site_id, None, -tx_total),
    ]
    fx_diff = bank_base_total - ap_base_total
    if fx_diff:
        fx_realized = control(ledger, "FX-REALIZED", "expense")
        lines.append((fx_realized, fx_diff, invoice.site_id, None, ZERO))
    entry = posted_entry(ledger, period, day, user.get_username(), f"Supplier {kind} {reference}",
                         "ap_" + kind, lines)
    settlement = SupplierSettlement.objects.create(
        supplier=invoice.supplier, site_id=invoice.site_id, currency=currency_code, exchange_rate=rate,
        kind=kind, reference=reference, reason=reason, transaction_total=tx_total, total=bank_base_total, entry=entry
    )
    SettlementAllocation.objects.bulk_create([
        SettlementAllocation(
            settlement=settlement,
            invoice=row["invoice"],
            transaction_amount=row.get("transaction_amount", row["amount"]),
            amount=row["amount"],
            return_movement=row.get("return_movement"),
            match=row.get("match"),
        )
        for row in allocations
    ])
    audit(user, "ap." + kind, f"{reference} / {invoice.supplier.code} / {entry.number}")
    return settlement_data(settlement)


@never_cache
@endpoint("POST", module="supplier_invoices")
def payments(request):
    user = request.user
    data = body(request)
    day = day_field(data, "posting_date")
    lines = data.get("allocations")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise Problem("invalid_lines")
    amounts = {}
    for line in lines:
        if not isinstance(line, dict):
            raise Problem("invalid_lines")
        key = identifier(line.get("invoice_id"), "invoice")
        amount = decimal_value(line.get("amount"), 15, 2, "amount")
        if key in amounts or amount <= 0:
            raise Problem("invalid_lines")
        amounts[key] = amount
    initial = find(user, next(iter(amounts)))
    require_ap(user, "pay", initial.site_id)

    def commit():
        invoices = [find(user, pk, lock=True) for pk in sorted(amounts)]
        ledger = ledger_lock()
        period = posting_period(ledger, day)
        pay_currency = invoices[0].currency or ledger.currency
        if pay_currency == ledger.currency:
            pay_rate = Decimal("1.00000000")
        elif data.get("exchange_rate") is not None:
            pay_rate = decimal_value(data.get("exchange_rate"), 18, 8, "exchange_rate")
            if pay_rate <= 0:
                raise Problem("invalid_exchange_rate", 400)
        else:
            pay_rate = resolve_rate(ledger, pay_currency, day)
        allocations = []
        for row in invoices:
            require_ap(user, "pay", row.site_id)
            if row.supplier_id != initial.supplier_id or row.site_id != initial.site_id:
                raise Problem("ap_payment_scope", 409)
            if (row.currency or ledger.currency) != pay_currency:
                raise Problem("ap_payment_currency_mismatch", 409)
            if row.status != "posted" or not row.entry_id or day < row.entry.date:
                raise Problem("ap_before_invoice", 409)
            tx_rem = transaction_exposure(row)[2]
            base_rem = exposure(row)[2]
            tx_alloc = amounts[row.pk]
            if tx_alloc > tx_rem:
                raise Problem("ap_balance_conflict", 409)
            if pay_currency == ledger.currency:
                ap_base_alloc = tx_alloc
            elif tx_alloc == tx_rem:
                ap_base_alloc = base_rem
            else:
                ap_base_alloc = min(base_rem, convert_to_base(tx_alloc, row.exchange_rate))
            allocations.append({"invoice": row, "transaction_amount": tx_alloc, "amount": ap_base_alloc})
        tx_total = sum((item["transaction_amount"] for item in allocations), ZERO)
        bank_base_total = tx_total if pay_currency == ledger.currency else convert_to_base(tx_total, pay_rate)
        bank = Account.objects.filter(ledger=ledger, code="1100", kind="asset", detail=True, active=True, control=False).first()
        if not bank:
            raise Problem("finance_account_unavailable", 409)
        return post_settlement(user, ledger, period, day, "payment", invoices[0], data, allocations,
                               control(ledger, "AP-CONTROL", "liability"), bank,
                               currency_code=pay_currency, rate=pay_rate, bank_base_total=bank_base_total)

    return once(request, "ap.payment", data, commit)


def open_credits(row):
    if row.status != "posted":
        return
    matches = {match.pk: match for match in row.matches.all()}
    credited = set(row.allocations.filter(settlement__kind="credit").values_list("return_movement_id", "match_id"))
    movements = Movement.objects.filter(original__accrual__in=[match.accrual_id for match in matches.values()],
                                       kind="return").select_related("receipt", "posting__entry").order_by("pk")
    for move in movements:
        for part in move.facts.get("ap_return_parts", []):
            match = matches.get(part["match_id"])
            if match and (move.pk, match.pk) not in credited and Decimal(part["amount"]) > 0:
                yield move, match, part


@never_cache
@endpoint("GET", "POST", module="supplier_invoices")
def credits(request, pk):
    user = request.user
    row = find(user, pk)
    if request.method == "GET":
        items = []
        for move, match, part in open_credits(row):
            base_amt = Decimal(part["amount"])
            tx_amt = (
                prorate(match.transaction_amount, Decimal(part["quantity"]), match.quantity)
                if match.transaction_amount and match.quantity
                else base_amt
            )
            items.append({
                "movement_id": move.pk,
                "receipt": move.receipt.number,
                "match_id": match.pk,
                "currency": row.currency or "AED",
                "transaction_amount": str(tx_amt),
                "amount": part["amount"],
                "quantity": part["quantity"],
                "ready": hasattr(move, "posting") and bool(move.posting.entry_id),
            })
        return {"items": items}
    require_ap(user, "credit", row.site_id)
    data = body(request)
    day = day_field(data, "posting_date")
    move_id = identifier(data.get("movement_id"), "movement")

    def commit():
        current = find(user, pk, lock=True)
        ledger = ledger_lock()
        period = posting_period(ledger, day)
        inv_currency = current.currency or ledger.currency
        is_fx = inv_currency != ledger.currency
        if not is_fx:
            credit_rate = Decimal("1.00000000")
        elif data.get("exchange_rate") is not None:
            credit_rate = decimal_value(data.get("exchange_rate"), 18, 8, "exchange_rate")
            if credit_rate <= 0:
                raise Problem("invalid_exchange_rate", 400)
        else:
            credit_rate = resolve_rate(ledger, inv_currency, day)
        allocations = []
        for move, match, part in open_credits(current):
            if move.pk != move_id:
                continue
            if not hasattr(move, "posting") or not move.posting.entry_id:
                raise Problem("ap_return_not_posted", 409)
            if day < max(current.entry.date, move.posting.entry.date):
                raise Problem("ap_before_source", 409)
            base_amt = Decimal(part["amount"])
            tx_amt = (
                prorate(match.transaction_amount, Decimal(part["quantity"]), match.quantity)
                if is_fx and match.transaction_amount and match.quantity
                else base_amt
            )
            allocations.append({
                "invoice": current,
                "return_movement": move,
                "match": match,
                "transaction_amount": tx_amt,
                "amount": base_amt,
            })
        if not allocations:
            raise Problem("ap_credit_unavailable", 409)
        declared = decimal_value(data.get("amount"), 15, 2, "amount")
        expected_declared = sum((item["transaction_amount"] if is_fx else item["amount"] for item in allocations), ZERO)
        if declared != expected_declared:
            raise Problem("ap_total_mismatch", 409)
        tx_total = sum((item["transaction_amount"] for item in allocations), ZERO)
        ap_base_total = sum((item["amount"] for item in allocations), ZERO)
        credit_base_total = convert_to_base(tx_total, credit_rate) if is_fx else ap_base_total
        return post_settlement(
            user, ledger, period, day, "credit", current, data, allocations,
            control(ledger, "AP-CONTROL", "liability"), control(ledger, "AP-RETURNS", "asset"),
            currency_code=inv_currency, rate=credit_rate, bank_base_total=credit_base_total,
        )

    return once(request, "ap.credit", {"id": pk, **data}, commit)


@never_cache
@endpoint("POST", module="supplier_invoices")
def reverse_invoice(request, pk):
    user = request.user
    row = find(user, pk)
    require_ap(user, "post", row.site_id)
    data = body(request)
    day = day_field(data, "posting_date")
    reason = string(data, "reason", 1000)

    def commit():
        row = find(user, pk, lock=True)
        if row.revision != identifier(data.get("revision"), "revision") or row.status != "posted":
            raise Problem("revision_conflict", 409)
        if row.created_by_id == user.pk:
            raise Problem("ap_separate_poster", 403)
        ledger = ledger_lock()
        period = posting_period(ledger, day)
        if day < row.entry.date:
            raise Problem("ap_before_invoice", 409)
        if row.allocations.exists() or row.prepayment_applications.exists():
            raise Problem("ap_reverse_settled", 409)
        row.prepayment_rate_allocations.filter(status=SupplierPrepaymentAllocation.Status.RESERVED).delete()
        matches = list(row.matches.select_related("accrual").order_by("accrual_id"))
        ids = [match.pk for match in matches]
        source_ids = [match.accrual.receipt_movement_id for match in matches]
        for move in Movement.objects.filter(original_id__in=source_ids):
            if any(part["match_id"] in ids for part in move.facts.get("ap_return_parts", [])):
                raise Problem("ap_reverse_returned", 409)
        balances = Accrual.objects.select_for_update().in_bulk([match.accrual_id for match in matches])
        entry = posted_entry(ledger, period, day, user.get_username(), f"Reverse {row.document_number}: {reason}",
                             "ap_reverse", [(line.account, -line.amount, line.site_id, None)
                             for line in row.entry.lines.select_related("account")], reversal_of=row.entry)
        for match in matches:
            accrual = balances[match.accrual_id]
            accrual.remaining += match.amount
            accrual.save(update_fields=["remaining"])
        row.status, row.reversal_entry, row.revision = "reversed", entry, row.revision + 1
        row.save(update_fields=["status", "reversal_entry", "revision"])
        audit(user, "ap.invoice.reverse", f"{row.document_number} / {entry.number} / {reason}")
        return serialize(row, True)

    return once(request, "ap.invoice.reverse", {"id": pk, **data}, commit)


@never_cache
@endpoint("GET", module="supplier_invoices")
def aging(request):
    user = request.user
    require_ap(user)
    day = day_field(request.GET, "as_of")
    rows = visible(SupplierInvoice.objects.filter(entry__date__lte=day).filter(
                       Q(reversal_entry__isnull=True) | Q(reversal_entry__date__gt=day)).select_related("supplier", "order", "entry"),
                   user, "ap.view")
    for key in ("site", "supplier"):
        value = request.GET.get(key)
        if value:
            if not value.isascii() or not value.isdecimal() or len(value) > 18:
                raise Problem("invalid_filter")
            rows = rows.filter(**{key + "_id": int(value)})
    from .payables import transaction_exposure
    totals = defaultdict(lambda: ZERO)
    currency_totals = defaultdict(lambda: ZERO)
    items = []
    for row in rows.order_by("due_date", "pk"):
        paid, credited, balance = exposure(row, day)
        if not balance:
            continue
        _, _, tx_balance = transaction_exposure(row, day)
        cur = row.currency or "AED"
        days = (day - row.due_date).days
        bucket = ("credit" if balance < 0 else "current" if days <= 0 else "1-30" if days <= 30
                  else "31-60" if days <= 60 else "61-90" if days <= 90 else "90+")
        totals[bucket] += balance
        currency_totals[cur] += tx_balance
        items.append({**serialize(row), "paid": str(paid), "credited": str(credited),
                      "balance": str(balance), "tx_balance": str(tx_balance), "bucket": bucket})
    return {"as_of": day.isoformat(), "items": items, "total": str(sum(totals.values(), ZERO)),
            "buckets": {key: str(value) for key, value in totals.items()},
            "currency_totals": {key: str(value) for key, value in currency_totals.items()}}


def _prepayment_balances(row, *, exclude_invoice_ids=None):
    from django.db.models import F, Sum
    ledger_currency = (
        row.entry.ledger.currency
        if getattr(row, "entry_id", None) and getattr(row.entry, "ledger_id", None)
        else "AED"
    )
    is_fx_row = row.currency != ledger_currency
    use_annotations = (
        exclude_invoice_ids is None
        and hasattr(row, "ann_applied_tx")
        and hasattr(row, "ann_applied_base")
        and hasattr(row, "ann_refunded_tx")
        and hasattr(row, "ann_refunded_base")
        and hasattr(row, "ann_reserved_tx")
        and hasattr(row, "ann_reserved_base")
    )
    if use_annotations:
        applied_tx = row.ann_applied_tx or ZERO
        applied_base = row.ann_applied_base or ZERO
        refunded_tx = row.ann_refunded_tx or ZERO
        refunded_base = row.ann_refunded_base or ZERO
        reserved_tx = row.ann_reserved_tx or ZERO
        reserved_base = (row.ann_reserved_base or ZERO) if is_fx_row else reserved_tx
    else:
        applied_tx = row.applications.aggregate(v=Sum("transaction_amount"))["v"] or ZERO
        applied_base = row.applications.aggregate(v=Sum("amount"))["v"] or ZERO
        refunded_tx = row.refunds.aggregate(v=Sum("transaction_amount"))["v"] or ZERO
        refunded_base = row.refunds.aggregate(v=Sum("amount"))["v"] or ZERO
        res_qs = row.rate_allocations.filter(status=SupplierPrepaymentAllocation.Status.RESERVED)
        if exclude_invoice_ids:
            res_qs = res_qs.exclude(invoice_id__in=list(exclude_invoice_ids))
        reserved_tx = ZERO
        reserved_base = ZERO
        for alloc_tx, alloc_consumed, alloc_base, alloc_rate in res_qs.values_list(
            "transaction_amount", "consumed_transaction_amount", "base_amount", "exchange_rate"
        ):
            rem_res_tx = max(ZERO, alloc_tx - alloc_consumed)
            if rem_res_tx <= ZERO:
                continue
            reserved_tx += rem_res_tx
            if not is_fx_row:
                reserved_base += rem_res_tx
            elif alloc_consumed == ZERO:
                reserved_base += alloc_base
            else:
                reserved_base += convert_to_base(rem_res_tx, alloc_rate)
    is_reversed = bool(row.reversed_entry_id)
    rem_tx = ZERO if is_reversed else max(ZERO, row.transaction_amount - applied_tx - refunded_tx)
    rem_base = ZERO if (is_reversed or rem_tx <= ZERO) else max(ZERO, row.amount - applied_base - refunded_base)
    avail_tx = ZERO if is_reversed else max(ZERO, row.transaction_amount - applied_tx - refunded_tx - reserved_tx)
    avail_base = ZERO if (is_reversed or avail_tx <= ZERO) else max(ZERO, row.amount - applied_base - refunded_base - reserved_base)
    return {
        "is_reversed": is_reversed,
        "applied_tx": applied_tx,
        "applied_base": applied_base,
        "refunded_tx": refunded_tx,
        "refunded_base": refunded_base,
        "reserved_tx": reserved_tx,
        "reserved_base": reserved_base,
        "rem_tx": rem_tx,
        "rem_base": rem_base,
        "avail_tx": avail_tx,
        "avail_base": avail_base,
    }


def serialize_prepayment(row):
    bal = _prepayment_balances(row)
    status_val = "reversed" if bal["is_reversed"] else ("applied" if bal["rem_tx"] <= ZERO else "open")
    return {
        "id": row.pk,
        "number": row.document_number,
        "supplier_id": row.supplier_id,
        "supplier": row.supplier.name,
        "site_id": row.site_id,
        "purchase_order_id": row.purchase_order_id,
        "purchase_order_number": row.purchase_order.number if row.purchase_order_id else None,
        "reference": row.reference,
        "reason": row.reason,
        "status": status_val,
        "currency": row.currency,
        "exchange_rate": str(row.exchange_rate),
        "transaction_amount": str(row.transaction_amount),
        "amount": str(row.amount),
        "applied_transaction_amount": str(bal["applied_tx"]),
        "applied_amount": str(bal["applied_base"]),
        "refunded_transaction_amount": str(bal["refunded_tx"]),
        "refunded_amount": str(bal["refunded_base"]),
        "reserved_transaction_amount": str(bal["reserved_tx"]),
        "reserved_amount": str(bal["reserved_base"]),
        "available_transaction_amount": str(bal["avail_tx"]),
        "available_amount": str(bal["avail_base"]),
        "remaining_transaction_amount": str(bal["rem_tx"]),
        "remaining_amount": str(bal["rem_base"]),
        "posting_date": row.entry.date.isoformat() if row.entry_id else None,
        "entry_id": row.entry_id,
        "reversed_entry_id": row.reversed_entry_id,
    }


def _resolve_prepay_po(po_raw, supplier_id, site_id, currency):
    if po_raw in (None, "", 0, "0"):
        return None
    po_id = identifier(po_raw, "order")
    po = PurchaseOrder.objects.filter(pk=po_id).first()
    if po is None:
        raise Problem("invalid_order")
    if po.supplier_id != supplier_id or po.site_id != site_id:
        raise Problem("ap_order_mismatch", 409)
    po_cur = (getattr(po, "currency", None) or po.snapshot.get("currency") or "AED").upper()
    if po_cur != currency:
        raise Problem("ap_currency_mismatch", 409)
    return po


@never_cache
@endpoint("GET", "POST", module="supplier_invoices")
def prepayments(request):
    user = request.user
    require_ap(user)
    if request.method == "GET":
        from django.db.models import F, Q, Sum, Value, DecimalField, Subquery, OuterRef
        from django.db.models.functions import Coalesce
        dec_field = DecimalField(max_digits=26, decimal_places=2)
        zero_val = Value(ZERO, output_field=dec_field)
        applied_tx_sq = (
            SupplierPrepaymentApplication.objects.filter(prepayment=OuterRef("pk"))
            .values("prepayment")
            .annotate(total=Sum("transaction_amount"))
            .values("total")
        )
        applied_base_sq = (
            SupplierPrepaymentApplication.objects.filter(prepayment=OuterRef("pk"))
            .values("prepayment")
            .annotate(total=Sum("amount"))
            .values("total")
        )
        refunded_tx_sq = (
            SupplierPrepaymentRefund.objects.filter(prepayment=OuterRef("pk"))
            .values("prepayment")
            .annotate(total=Sum("transaction_amount"))
            .values("total")
        )
        refunded_base_sq = (
            SupplierPrepaymentRefund.objects.filter(prepayment=OuterRef("pk"))
            .values("prepayment")
            .annotate(total=Sum("amount"))
            .values("total")
        )
        from django.db.models import Case, When
        from django.db.models.functions import Round

        reserved_tx_sq = (
            SupplierPrepaymentAllocation.objects.filter(
                prepayment=OuterRef("pk"),
                status=SupplierPrepaymentAllocation.Status.RESERVED,
            )
            .values("prepayment")
            .annotate(total=Sum(F("transaction_amount") - F("consumed_transaction_amount")))
            .values("total")
        )
        reserved_base_sq = (
            SupplierPrepaymentAllocation.objects.filter(
                prepayment=OuterRef("pk"),
                status=SupplierPrepaymentAllocation.Status.RESERVED,
            )
            .values("prepayment")
            .annotate(
                total=Sum(
                    Case(
                        When(consumed_transaction_amount=ZERO, then=F("base_amount")),
                        default=Round(
                            (F("transaction_amount") - F("consumed_transaction_amount")) * F("exchange_rate"),
                            2,
                        ),
                        output_field=dec_field,
                    )
                )
            )
            .values("total")
        )
        qs = visible(
            SupplierPrepayment.objects.select_related("supplier", "entry", "entry__ledger", "purchase_order").annotate(
                ann_applied_tx=Coalesce(Subquery(applied_tx_sq, output_field=dec_field), zero_val),
                ann_applied_base=Coalesce(Subquery(applied_base_sq, output_field=dec_field), zero_val),
                ann_refunded_tx=Coalesce(Subquery(refunded_tx_sq, output_field=dec_field), zero_val),
                ann_refunded_base=Coalesce(Subquery(refunded_base_sq, output_field=dec_field), zero_val),
                ann_reserved_tx=Coalesce(Subquery(reserved_tx_sq, output_field=dec_field), zero_val),
                ann_reserved_base=Coalesce(Subquery(reserved_base_sq, output_field=dec_field), zero_val),
                settled_tx=(
                    Coalesce(Subquery(applied_tx_sq, output_field=dec_field), zero_val)
                    + Coalesce(Subquery(refunded_tx_sq, output_field=dec_field), zero_val)
                ),
            ).order_by("-id"),
            user,
            "ap.view",
        )
        q = (request.GET.get("q") or "").strip()
        if q:
            q_filter = (
                Q(reference__icontains=q)
                | Q(reason__icontains=q)
                | Q(supplier__name__icontains=q)
                | Q(purchase_order__number__icontains=q)
            )
            digits = "".join(ch for ch in q if ch.isdigit())
            if digits:
                q_filter |= Q(pk=int(digits))
            qs = qs.filter(q_filter)
        st = (request.GET.get("status") or "all").strip().lower()
        if st == "open":
            qs = qs.filter(reversed_entry__isnull=True, settled_tx__lt=F("transaction_amount"))
        elif st == "applied":
            qs = qs.filter(reversed_entry__isnull=True, settled_tx__gte=F("transaction_amount"))
        elif st == "reversed":
            qs = qs.filter(reversed_entry__isnull=False)
        try:
            page = max(1, int(request.GET.get("page") or 1))
        except ValueError:
            page = 1
        try:
            page_size = min(100, max(5, int(request.GET.get("page_size") or 25)))
        except ValueError:
            page_size = 25
        total = qs.count()
        pages = max(1, (total + page_size - 1) // page_size)
        page = min(page, pages)
        offset = (page - 1) * page_size
        items = [serialize_prepayment(row) for row in qs[offset:offset + page_size]]
        return {"items": items, "total": total, "page": page, "page_size": page_size, "pages": pages}

    data = body(request)
    site_id = identifier(data.get("site_id"), "site")
    require_ap(user, "pay", site_id)
    from purchasing.models import Supplier
    from purchasing.orders import active_supplier
    from .models import Currency
    supplier_id = identifier(data.get("supplier_id"), "supplier")
    day = day_field(data, "posting_date")
    reference = string(data, "reference", 100)
    reason = string(data, "reason", 1000, required=False)
    tx_amount = decimal_value(data.get("amount"), 15, 2, "amount")
    if tx_amount <= 0:
        raise Problem("ap_amount_too_small", 409)

    def commit():
        from backbone.site_admin import require_active_site
        require_active_site(site_id, lock=True)
        supplier = Supplier.objects.filter(pk=supplier_id).first()
        if supplier is None:
            raise Problem("invalid_supplier")
        active_supplier(supplier.pk)
        if SupplierPrepayment.objects.filter(supplier_id=supplier.pk, reference__iexact=reference).exists():
            raise Problem("ap_duplicate_prepayment", 409)
        ledger = ledger_lock()
        period = posting_period(ledger, day)
        code = (string(data, "currency", 3) if "currency" in data else (ledger.currency or "AED")).upper()
        po = _resolve_prepay_po(data.get("purchase_order_id"), supplier.pk, site_id, code)
        if code == ledger.currency:
            rate = Decimal("1.00000000")
            base_amount = tx_amount
            tx_signed = ZERO
        else:
            if not Currency.objects.filter(code=code, active=True).exists():
                raise Problem("currency_disabled_or_unknown", 400)
            if data.get("exchange_rate") is not None:
                rate = decimal_value(data.get("exchange_rate"), 18, 8, "exchange_rate")
                if rate <= 0:
                    raise Problem("invalid_exchange_rate", 400)
            else:
                rate = resolve_rate(ledger, code, day)
            base_amount = convert_to_base(tx_amount, rate)
            tx_signed = tx_amount
        bank = Account.objects.filter(
            ledger=ledger, code="1100", kind="asset", detail=True, active=True, control=False
        ).first()
        if bank is None:
            raise Problem("finance_account_unavailable", 409)
        prepay_acct = control(ledger, "AP-PREPAY", "asset")
        memo = f"Supplier prepayment {reference}" + (f" ({po.number})" if po else "")
        try:
            with transaction.atomic():
                entry = posted_entry(
                    ledger, period, day, user.get_username(),
                    memo,
                    "ap_prepay",
                    [
                        (prepay_acct, base_amount, site_id, None, tx_signed),
                        (bank, -base_amount, site_id, None, -tx_signed),
                    ],
                    currency=code,
                    exchange_rate=rate,
                )
                row = SupplierPrepayment.objects.create(
                    supplier=supplier,
                    site_id=site_id,
                    purchase_order=po,
                    reference=reference,
                    reason=reason,
                    currency=code,
                    exchange_rate=rate,
                    transaction_amount=tx_amount,
                    amount=base_amount,
                    entry=entry,
                )
        except IntegrityError as failure:
            if getattr(getattr(failure.__cause__, "diag", None), "constraint_name", None) == "ap_supplier_prepayment_reference":
                raise Problem("ap_duplicate_prepayment", 409) from None
            raise
        audit(user, "ap.prepayment", f"{row.document_number} / {entry.number}")
        return serialize_prepayment(row)

    return once(request, "ap.prepayment", data, commit)


@never_cache
@endpoint("PATCH", module="supplier_invoices")
def edit_prepayment(request, pk):
    user = request.user
    prepay = visible(SupplierPrepayment.objects.all(), user, "ap.view").filter(pk=pk).first()
    if prepay is None:
        raise Problem("not_found", 404)
    require_ap(user, "pay", prepay.site_id)
    data = body(request)
    reference = string(data, "reference", 100) if "reference" in data else prepay.reference
    reason = string(data, "reason", 1000, required=False) if "reason" in data else prepay.reason
    with transaction.atomic():
        deposit = SupplierPrepayment.objects.select_for_update().filter(pk=pk).first()
        if deposit.reversed_entry_id:
            raise Problem("ap_prepayment_already_reversed", 409)
        if deposit.reversed_entry_id or deposit.applications.exists() or deposit.refunds.exists():
            raise Problem("ap_prepayment_locked", 409)
        if reference.lower() != deposit.reference.lower() and SupplierPrepayment.objects.filter(
            supplier_id=deposit.supplier_id, reference__iexact=reference
        ).exclude(pk=deposit.pk).exists():
            raise Problem("ap_duplicate_prepayment", 409)
        if "purchase_order_id" in data:
            po = _resolve_prepay_po(data.get("purchase_order_id"), deposit.supplier_id, deposit.site_id, deposit.currency)
            deposit.purchase_order = po
        deposit.reference = reference
        deposit.reason = reason
        deposit.save(update_fields=["reference", "reason", "purchase_order"])
        audit(user, "ap.prepayment.edit", f"{deposit.document_number} / {deposit.reference}")
        return serialize_prepayment(deposit)


@never_cache
@endpoint("POST", module="supplier_invoices")
def reverse_prepayment(request, pk):
    user = request.user
    prepay = visible(SupplierPrepayment.objects.all(), user, "ap.view").filter(pk=pk).first()
    if prepay is None:
        raise Problem("not_found", 404)
    require_ap(user, "pay", prepay.site_id)
    data = body(request) if request.body else {}
    day = day_field(data, "posting_date") if data.get("posting_date") else timezone.localdate()
    reason = string(data, "reason", 1000, required=False) or "Void / reverse unused prepayment"

    def commit():
        deposit = SupplierPrepayment.objects.select_for_update().filter(pk=pk).first()
        if deposit.reversed_entry_id:
            raise Problem("ap_prepayment_already_reversed", 409)
        if deposit.applications.exists() or deposit.refunds.exists() or deposit.rate_allocations.exists():
            raise Problem("ap_prepayment_locked", 409)
        ledger = ledger_lock()
        period = posting_period(ledger, day)
        if day < deposit.entry.date:
            raise Problem("ap_before_source", 409)
        bank = Account.objects.filter(
            ledger=ledger, code="1100", kind="asset", detail=True, active=True, control=False
        ).first()
        if bank is None:
            raise Problem("finance_account_unavailable", 409)
        prepay_acct = control(ledger, "AP-PREPAY", "asset")
        is_fx = deposit.currency != ledger.currency
        tx_signed = deposit.transaction_amount if is_fx else ZERO
        with transaction.atomic():
            rev_entry = posted_entry(
                ledger, period, day, user.get_username(),
                f"Reverse prepayment {deposit.document_number} ({deposit.reference}): {reason}",
                "ap_prepay_void",
                [
                    (bank, deposit.amount, deposit.site_id, None, tx_signed),
                    (prepay_acct, -deposit.amount, deposit.site_id, None, -tx_signed),
                ],
                currency=deposit.currency,
                exchange_rate=deposit.exchange_rate,
            )
            deposit.reversed_entry = rev_entry
            if reason and not deposit.reason:
                deposit.reason = reason
            deposit.save(update_fields=["reversed_entry", "reason"])
        audit(user, "ap.prepayment.reverse", f"{deposit.document_number} / {rev_entry.number}")
        return serialize_prepayment(deposit)

    return once(request, "ap.prepayment.reverse", {"pk": pk, **data}, commit)




@never_cache
@endpoint("POST", module="supplier_invoices")
def refund_prepayment(request, pk):
    user = request.user
    prepay = visible(SupplierPrepayment.objects.all(), user, "ap.view").filter(pk=pk).first()
    if prepay is None:
        raise Problem("not_found", 404)
    require_ap(user, "pay", prepay.site_id)
    data = body(request)
    day = day_field(data, "posting_date")
    reference = string(data, "reference", 100)
    reason = string(data, "reason", 1000, required=False) or ""
    tx_refund = decimal_value(data.get("amount"), 15, 2, "amount")
    if tx_refund <= 0:
        raise Problem("ap_amount_too_small", 409)
    bank_id = identifier(data.get("bank_account_id"), "bank_account") if data.get("bank_account_id") else None

    def commit():
        from django.db.models import Sum
        deposit = SupplierPrepayment.objects.select_for_update().filter(pk=pk).first()
        if deposit.reversed_entry_id:
            raise Problem("ap_prepayment_already_reversed", 409)
        if SupplierPrepaymentRefund.objects.filter(prepayment=deposit, reference__iexact=reference).exists():
            raise Problem("ap_duplicate_prepayment_refund", 409)
        ledger = ledger_lock()
        period = posting_period(ledger, day)
        if day < deposit.entry.date:
            raise Problem("ap_before_source", 409)

        bal = _prepayment_balances(deposit)
        rem_tx = bal["avail_tx"]
        rem_base = bal["avail_base"]

        if tx_refund > rem_tx:
            if bal["reserved_tx"] > ZERO and tx_refund <= bal["rem_tx"]:
                raise Problem("ap_prepayment_reserved_for_invoice", 409)
            raise Problem("ap_prepayment_insufficient", 409)

        if bank_id:
            bank = Account.objects.filter(
                ledger=ledger, pk=bank_id, kind="asset", detail=True, active=True, control=False
            ).first()
        else:
            bank = Account.objects.filter(
                ledger=ledger, code="1100", kind="asset", detail=True, active=True, control=False
            ).first()
        if bank is None:
            raise Problem("finance_account_unavailable", 409)

        is_fx = deposit.currency != ledger.currency
        if not is_fx:
            refund_rate = Decimal("1.00000000")
            bank_base = tx_refund
            prepay_base = tx_refund
            tx_signed = ZERO
        else:
            if data.get("exchange_rate") is not None:
                refund_rate = decimal_value(data.get("exchange_rate"), 18, 8, "exchange_rate")
                if refund_rate <= 0:
                    raise Problem("invalid_exchange_rate", 400)
            else:
                refund_rate = resolve_rate(ledger, deposit.currency, day)
            bank_base = convert_to_base(tx_refund, refund_rate)
            prepay_base = rem_base if tx_refund == rem_tx else convert_to_base(tx_refund, deposit.exchange_rate)
            tx_signed = tx_refund

        prepay_acct = control(ledger, "AP-PREPAY", "asset")
        entry_lines = [
            (bank, bank_base, deposit.site_id, None, tx_signed),
            (prepay_acct, -prepay_base, deposit.site_id, None, -tx_signed),
        ]
        fx_diff = prepay_base - bank_base
        if fx_diff:
            fx_realized = control(ledger, "FX-REALIZED", "expense")
            entry_lines.append((fx_realized, fx_diff, deposit.site_id, None, ZERO))

        memo = f"Refund supplier prepayment {deposit.document_number} ({reference})" + (f": {reason}" if reason else "")
        try:
            with transaction.atomic():
                rev_entry = posted_entry(
                    ledger, period, day, user.get_username(),
                    memo,
                    "ap_prepay_refund",
                    entry_lines,
                    currency=deposit.currency,
                    exchange_rate=refund_rate,
                )
                SupplierPrepaymentRefund.objects.create(
                    prepayment=deposit,
                    bank_account=bank,
                    reference=reference,
                    reason=reason,
                    exchange_rate=refund_rate,
                    transaction_amount=tx_refund,
                    amount=bank_base,
                    entry=rev_entry,
                )
        except IntegrityError as failure:
            if getattr(getattr(failure.__cause__, "diag", None), "constraint_name", None) == "ap_supplier_prepayment_refund_reference":
                raise Problem("ap_duplicate_prepayment_refund", 409) from None
            raise
        audit(user, "ap.prepayment.refund", f"{deposit.document_number} / {rev_entry.number}")
        return serialize_prepayment(deposit)

    return once(request, "ap.prepayment.refund", {"pk": pk, **data}, commit)


@never_cache
@endpoint("POST", module="supplier_invoices")
def apply_prepayment(request, pk):
    user = request.user
    data = body(request)
    day = day_field(data, "posting_date")
    lines = data.get("allocations")
    if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
        raise Problem("invalid_lines")
    amounts = {}
    for line in lines:
        if not isinstance(line, dict):
            raise Problem("invalid_lines")
        key = identifier(line.get("invoice_id"), "invoice")
        amount = decimal_value(line.get("amount"), 15, 2, "amount")
        if key in amounts or amount <= 0:
            raise Problem("invalid_lines")
        amounts[key] = amount

    prepay = visible(SupplierPrepayment.objects.all(), user, "ap.view").filter(pk=pk).first()
    if prepay is None:
        raise Problem("not_found", 404)
    require_ap(user, "pay", prepay.site_id)

    def commit():
        from django.db.models import Sum
        deposit = SupplierPrepayment.objects.select_for_update().filter(pk=pk).first()
        invoices = [find(user, inv_pk, lock=True) for inv_pk in sorted(amounts)]
        ledger = ledger_lock()
        period = posting_period(ledger, day)
        if day < deposit.entry.date:
            raise Problem("ap_before_source", 409)
        is_fx = deposit.currency != ledger.currency
        bal = _prepayment_balances(deposit, exclude_invoice_ids=list(amounts.keys()))
        rem_tx_deposit = bal["avail_tx"]
        allocations = []
        total_tx = ZERO
        total_inv_base = ZERO
        total_dep_base = ZERO
        for row in invoices:
            require_ap(user, "pay", row.site_id)
            if row.supplier_id != deposit.supplier_id or row.site_id != deposit.site_id:
                raise Problem("ap_payment_scope", 409)
            if (row.currency or ledger.currency) != deposit.currency:
                raise Problem("ap_payment_currency_mismatch", 409)
            if row.status != "posted" or not row.entry_id or day < row.entry.date:
                raise Problem("ap_before_invoice", 409)
            tx_rem = transaction_exposure(row)[2]
            base_rem = exposure(row)[2]
            tx_alloc = amounts[row.pk]
            if tx_alloc > tx_rem:
                raise Problem("ap_balance_conflict", 409)
            # IAS 21.16 & IFRIC 22: Clear carrying AP base cleanly and settle non-monetary prepayment at historical rate.
            dep_base_alloc = convert_to_base(tx_alloc, deposit.exchange_rate) if is_fx else tx_alloc
            if not is_fx:
                inv_base_alloc = tx_alloc
            elif tx_alloc == tx_rem:
                inv_base_alloc = base_rem
            elif dep_base_alloc <= base_rem and (base_rem - dep_base_alloc) == convert_to_base(tx_rem - tx_alloc, row.exchange_rate):
                inv_base_alloc = dep_base_alloc
            else:
                inv_base_alloc = (base_rem * tx_alloc / tx_rem).quantize(Decimal("0.01"))
            allocations.append((row, tx_alloc, inv_base_alloc))
            total_tx += tx_alloc
            total_inv_base += inv_base_alloc
            total_dep_base += dep_base_alloc
        if total_tx <= 0 or total_tx > rem_tx_deposit:
            raise Problem("ap_prepayment_insufficient", 409)
        ap_acct = control(ledger, "AP-CONTROL", "liability")
        prepay_acct = control(ledger, "AP-PREPAY", "asset")
        tx_signed = total_tx if is_fx else ZERO
        entry_lines = [
            (ap_acct, total_inv_base, deposit.site_id, None, tx_signed),
            (prepay_acct, -total_dep_base, deposit.site_id, None, -tx_signed),
        ]
        fx_diff = total_dep_base - total_inv_base
        if fx_diff:
            fx_realized = control(ledger, "FX-REALIZED", "expense")
            entry_lines.append((fx_realized, fx_diff, deposit.site_id, None, ZERO))
        entry = posted_entry(
            ledger, period, day, user.get_username(),
            f"Apply supplier prepayment {deposit.document_number}",
            "ap_prepay_apply",
            entry_lines,
            currency=deposit.currency,
            exchange_rate=deposit.exchange_rate,
        )
        for row, tx_alloc, base_alloc in allocations:
            app_obj = SupplierPrepaymentApplication.objects.create(
                prepayment=deposit,
                invoice=row,
                transaction_amount=tx_alloc,
                amount=base_alloc,
                entry=entry,
            )
            alloc_row = (
                SupplierPrepaymentAllocation.objects.select_for_update()
                .filter(prepayment=deposit, invoice=row)
                .first()
            )
            if alloc_row is not None:
                rem_res = max(ZERO, alloc_row.transaction_amount - alloc_row.consumed_transaction_amount)
                consume_now = min(rem_res, tx_alloc)
                alloc_row.consumed_transaction_amount += consume_now
                alloc_row.application = app_obj
                if alloc_row.consumed_transaction_amount >= alloc_row.transaction_amount:
                    alloc_row.status = SupplierPrepaymentAllocation.Status.APPLIED
                else:
                    alloc_row.status = SupplierPrepaymentAllocation.Status.RESERVED
                alloc_row.save(update_fields=["consumed_transaction_amount", "application", "status"])
        audit(user, "ap.prepayment.apply", f"{deposit.document_number} / {entry.number}")
        return serialize_prepayment(deposit)

    return once(request, "ap.prepayment.apply", {"id": pk, **data}, commit)
