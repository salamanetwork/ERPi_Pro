from decimal import Decimal
from django.apps import apps as django_apps
from django.db import transaction
from django.db.models import Sum

ZERO = Decimal("0.00")


def _reconcile_ap(registry, *, repair: bool, report: dict):
    SupplierPrepayment = registry.get_model("accounting", "SupplierPrepayment")
    SupplierPrepaymentAllocation = registry.get_model("accounting", "SupplierPrepaymentAllocation")
    SupplierPrepaymentApplication = registry.get_model("accounting", "SupplierPrepaymentApplication")
    SupplierPrepaymentRefund = registry.get_model("accounting", "SupplierPrepaymentRefund")

    if repair:
        # Lock parent prepayments first, then allocations in deterministic ID order
        # to match operational lock ordering and prevent TOCTOU stale writes.
        list(SupplierPrepayment.objects.order_by("id").select_for_update().values_list("id", flat=True))
        allocs = list(SupplierPrepaymentAllocation.objects.order_by("id").select_for_update())
    else:
        allocs = list(SupplierPrepaymentAllocation.objects.order_by("id"))

    ap_actual_map = {}
    for row in (
        SupplierPrepaymentApplication.objects.values("prepayment_id", "invoice_id")
        .annotate(total_tx=Sum("transaction_amount"))
    ):
        ap_actual_map[(row["prepayment_id"], row["invoice_id"])] = row["total_tx"] or ZERO

    ap_refunded_prepays = set(
        SupplierPrepaymentRefund.objects.values_list("prepayment_id", flat=True).distinct()
    )

    for alloc in allocs:
        report["ap"]["checked"] += 1
        actual_consumed = ap_actual_map.get((alloc.prepayment_id, alloc.invoice_id), ZERO)
        expected_status = "applied" if actual_consumed >= alloc.transaction_amount else "reserved"

        if actual_consumed < ZERO or actual_consumed > alloc.transaction_amount:
            report["ap"]["manual_review"].append({
                "allocation_id": alloc.id,
                "prepayment_id": alloc.prepayment_id,
                "invoice_id": alloc.invoice_id,
                "allocated_tx": str(alloc.transaction_amount),
                "stored_consumed_tx": str(alloc.consumed_transaction_amount),
                "actual_applied_tx": str(actual_consumed),
                "reason": "actual_applied_exceeds_allocation_bounds",
            })
            continue

        has_diff = (
            alloc.consumed_transaction_amount != actual_consumed
            or alloc.status != expected_status
        )
        if not has_diff:
            continue

        item = {
            "allocation_id": alloc.id,
            "prepayment_id": alloc.prepayment_id,
            "invoice_id": alloc.invoice_id,
            "allocated_tx": str(alloc.transaction_amount),
            "stored_consumed_tx": str(alloc.consumed_transaction_amount),
            "actual_applied_tx": str(actual_consumed),
            "stored_status": alloc.status,
            "expected_status": expected_status,
        }
        report["ap"]["discrepancies"].append(item)

        if alloc.prepayment_id in ap_refunded_prepays:
            report["ap"]["manual_review"].append({
                **item,
                "reason": "subsequent_refund_exists_requires_finance_review",
            })
            continue

        if repair:
            alloc.consumed_transaction_amount = actual_consumed
            alloc.status = expected_status
            alloc.save(update_fields=["consumed_transaction_amount", "status"])
            report["ap"]["repaired"] += 1


def _reconcile_ar(registry, *, repair: bool, report: dict):
    CustomerPrepaymentAllocation = registry.get_model("sales", "CustomerPrepaymentAllocation")
    Document = registry.get_model("sales", "Document")

    if repair:
        list(
            Document.objects.filter(kind="prepayment")
            .order_by("id")
            .select_for_update()
            .values_list("id", flat=True)
        )
        allocs = list(CustomerPrepaymentAllocation.objects.order_by("id").select_for_update())
    else:
        allocs = list(CustomerPrepaymentAllocation.objects.order_by("id"))

    ar_actual_map = {}
    posted_applies = Document.objects.filter(
        kind="prepay_apply",
        postingevent__posting__state="posted",
    ).distinct()
    for doc in posted_applies:
        if not doc.source_id:
            continue
        for ln in (doc.lines or []):
            inv_id = ln.get("invoice_id")
            if inv_id is None:
                continue
            key = (int(doc.source_id), int(inv_id))
            ar_actual_map[key] = ar_actual_map.get(key, ZERO) + Decimal(str(ln.get("amount", "0")))

    ar_refunded_prepays = set(
        Document.objects.filter(
            kind__in=("prepay_refund", "refund"),
            source_id__isnull=False,
            postingevent__posting__state="posted",
        ).values_list("source_id", flat=True).distinct()
    )

    for alloc in allocs:
        report["ar"]["checked"] += 1
        actual_consumed = ar_actual_map.get((alloc.prepayment_id, alloc.invoice_id), ZERO)
        expected_status = "applied" if actual_consumed >= alloc.transaction_amount else "reserved"

        if actual_consumed < ZERO or actual_consumed > alloc.transaction_amount:
            report["ar"]["manual_review"].append({
                "allocation_id": alloc.id,
                "prepayment_id": alloc.prepayment_id,
                "invoice_id": alloc.invoice_id,
                "allocated_tx": str(alloc.transaction_amount),
                "stored_consumed_tx": str(alloc.consumed_transaction_amount),
                "actual_applied_tx": str(actual_consumed),
                "reason": "actual_applied_exceeds_allocation_bounds",
            })
            continue

        has_diff = (
            alloc.consumed_transaction_amount != actual_consumed
            or alloc.status != expected_status
        )
        if not has_diff:
            continue

        item = {
            "allocation_id": alloc.id,
            "prepayment_id": alloc.prepayment_id,
            "invoice_id": alloc.invoice_id,
            "allocated_tx": str(alloc.transaction_amount),
            "stored_consumed_tx": str(alloc.consumed_transaction_amount),
            "actual_applied_tx": str(actual_consumed),
            "stored_status": alloc.status,
            "expected_status": expected_status,
        }
        report["ar"]["discrepancies"].append(item)

        if alloc.prepayment_id in ar_refunded_prepays:
            report["ar"]["manual_review"].append({
                **item,
                "reason": "subsequent_refund_exists_requires_finance_review",
            })
            continue

        if repair:
            alloc.consumed_transaction_amount = actual_consumed
            alloc.status = expected_status
            alloc.save(update_fields=["consumed_transaction_amount", "status"])
            report["ar"]["repaired"] += 1


def audit_and_repair_prepayments(*, repair=False, apps_registry=None):
    """
    Reconciles SupplierPrepaymentAllocation (AP) and CustomerPrepaymentAllocation (AR)
    against actual posted prepayment applications per (prepayment_id, invoice_id).

    When `repair=True`, parent prepayments and allocation rows are locked via
    `select_for_update()` BEFORE reading applications and refunds so concurrent
    postings cannot be overwritten by stale pre-lock snapshots.
    """
    registry = apps_registry if apps_registry is not None else django_apps
    report = {
        "ap": {"checked": 0, "discrepancies": [], "repaired": 0, "manual_review": []},
        "ar": {"checked": 0, "discrepancies": [], "repaired": 0, "manual_review": []},
    }

    if repair:
        with transaction.atomic():
            _reconcile_ap(registry, repair=True, report=report)
        with transaction.atomic():
            _reconcile_ar(registry, repair=True, report=report)
    else:
        _reconcile_ap(registry, repair=False, report=report)
        _reconcile_ar(registry, repair=False, report=report)

    return report
