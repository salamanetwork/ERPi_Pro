from decimal import Decimal
from django.apps import apps as django_apps
from django.db import transaction
from django.db.models import Sum

ZERO = Decimal("0.00")


def audit_and_repair_prepayments(*, repair=False, apps_registry=None):
    """
    Reconciles SupplierPrepaymentAllocation (AP) and CustomerPrepaymentAllocation (AR)
    against actual posted prepayment applications per (prepayment_id, invoice_id).

    Any allocation where the prepayment already has cash refunds and exhibits a
    discrepancy, or where actual applied exceeds allocated_transaction_amount, is
    flagged under `manual_review` instead of being auto-mutated.
    """
    registry = apps_registry if apps_registry is not None else django_apps
    SupplierPrepaymentAllocation = registry.get_model("accounting", "SupplierPrepaymentAllocation")
    SupplierPrepaymentApplication = registry.get_model("accounting", "SupplierPrepaymentApplication")
    SupplierPrepaymentRefund = registry.get_model("accounting", "SupplierPrepaymentRefund")
    CustomerPrepaymentAllocation = registry.get_model("sales", "CustomerPrepaymentAllocation")
    Document = registry.get_model("sales", "Document")

    report = {
        "ap": {"checked": 0, "discrepancies": [], "repaired": 0, "manual_review": []},
        "ar": {"checked": 0, "discrepancies": [], "repaired": 0, "manual_review": []},
    }

    # --- 1. AP Reconciliation ---
    ap_actual_map = {}
    for row in (
        SupplierPrepaymentApplication.objects.values("prepayment_id", "invoice_id")
        .annotate(total_tx=Sum("transaction_amount"))
    ):
        ap_actual_map[(row["prepayment_id"], row["invoice_id"])] = row["total_tx"] or ZERO

    ap_refunded_prepays = set(
        SupplierPrepaymentRefund.objects.values_list("prepayment_id", flat=True).distinct()
    )

    ap_qs = SupplierPrepaymentAllocation.objects.all().order_by("id")
    if repair:
        ap_qs = ap_qs.select_for_update()

    with transaction.atomic():
        for alloc in ap_qs:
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

    # --- 2. AR Reconciliation ---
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

    ar_qs = CustomerPrepaymentAllocation.objects.all().order_by("id")
    if repair:
        ar_qs = ar_qs.select_for_update()

    with transaction.atomic():
        for alloc in ar_qs:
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

    return report
