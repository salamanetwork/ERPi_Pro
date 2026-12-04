from decimal import Decimal
from django.apps import apps as django_apps
from django.db import transaction
from django.db.models import Q, Sum

ZERO = Decimal("0.00")
DEFAULT_BATCH_SIZE = 200


def _chunked(seq, size: int):
    step = max(1, int(size))
    for i in range(0, len(seq), step):
        yield seq[i : i + step]


def _resolve_site_filter(registry, *, site=None, site_id=None, site_name=None):
    Site = registry.get_model("backbone", "Site")
    provided = [
        name
        for name, val in (("site", site), ("site_id", site_id), ("site_name", site_name))
        if val is not None
    ]
    if len(provided) > 1:
        raise ValueError("Specify only one of site, site_id, or site_name.")

    if site_id is not None:
        if isinstance(site_id, bool):
            raise ValueError("Invalid site_id.")
        raw_id = str(site_id).strip()
        if not raw_id or not raw_id.isdigit():
            raise ValueError(f"Invalid site_id '{site_id}'. Expected a positive integer.")
        resolved = Site.objects.filter(id=int(raw_id)).values_list("id", flat=True).first()
        if resolved is None:
            raise ValueError(f"Site with id={raw_id} not found.")
        return resolved

    if site_name is not None:
        raw_name = str(site_name).strip()
        if not raw_name:
            raise ValueError("site_name cannot be empty or whitespace.")
        matches = list(Site.objects.filter(name__iexact=raw_name).values_list("id", flat=True)[:2])
        if not matches:
            raise ValueError(f"Site with name '{raw_name}' not found.")
        if len(matches) > 1:
            raise ValueError(f"Ambiguous site_name '{raw_name}'; use --site-id instead.")
        return matches[0]

    if site is not None:
        raw = str(site).strip()
        if not raw:
            raise ValueError("site filter cannot be empty or whitespace.")
        if raw.isdigit():
            resolved = Site.objects.filter(id=int(raw)).values_list("id", flat=True).first()
        else:
            resolved = Site.objects.filter(name__iexact=raw).values_list("id", flat=True).first()
        if resolved is None:
            raise ValueError(f"Site '{raw}' not found.")
        return resolved

    return None


def _reconcile_ap(registry, *, repair: bool, report: dict, site_id=None, batch_size: int = DEFAULT_BATCH_SIZE):
    SupplierPrepayment = registry.get_model("accounting", "SupplierPrepayment")
    SupplierPrepaymentAllocation = registry.get_model("accounting", "SupplierPrepaymentAllocation")
    SupplierPrepaymentApplication = registry.get_model("accounting", "SupplierPrepaymentApplication")
    SupplierPrepaymentRefund = registry.get_model("accounting", "SupplierPrepaymentRefund")

    prepay_qs = SupplierPrepayment.objects.order_by("id")
    if site_id is not None:
        prepay_qs = prepay_qs.filter(site_id=site_id)

    prepay_ids = list(prepay_qs.values_list("id", flat=True))
    if not prepay_ids:
        return

    for batch_ids in _chunked(prepay_ids, batch_size):
        if repair:
            with transaction.atomic():
                _process_ap_batch(
                    batch_ids,
                    repair=True,
                    report=report,
                    SupplierPrepayment=SupplierPrepayment,
                    SupplierPrepaymentAllocation=SupplierPrepaymentAllocation,
                    SupplierPrepaymentApplication=SupplierPrepaymentApplication,
                    SupplierPrepaymentRefund=SupplierPrepaymentRefund,
                )
        else:
            _process_ap_batch(
                batch_ids,
                repair=False,
                report=report,
                SupplierPrepayment=SupplierPrepayment,
                SupplierPrepaymentAllocation=SupplierPrepaymentAllocation,
                SupplierPrepaymentApplication=SupplierPrepaymentApplication,
                SupplierPrepaymentRefund=SupplierPrepaymentRefund,
            )


def _process_ap_batch(
    batch_ids,
    *,
    repair: bool,
    report: dict,
    SupplierPrepayment,
    SupplierPrepaymentAllocation,
    SupplierPrepaymentApplication,
    SupplierPrepaymentRefund,
):
    if repair:
        # Lock parent prepayments first, then allocations in deterministic ID order
        # to match operational lock ordering and prevent TOCTOU stale writes.
        list(
            SupplierPrepayment.objects.filter(id__in=batch_ids)
            .order_by("id")
            .select_for_update()
            .values_list("id", flat=True)
        )
        allocs = list(
            SupplierPrepaymentAllocation.objects.filter(prepayment_id__in=batch_ids)
            .order_by("id")
            .select_for_update()
        )
    else:
        allocs = list(
            SupplierPrepaymentAllocation.objects.filter(prepayment_id__in=batch_ids).order_by("id")
        )

    if not allocs:
        return

    ap_actual_map = {}
    for row in (
        SupplierPrepaymentApplication.objects.filter(prepayment_id__in=batch_ids)
        .values("prepayment_id", "invoice_id")
        .annotate(total_tx=Sum("transaction_amount"))
    ):
        ap_actual_map[(row["prepayment_id"], row["invoice_id"])] = row["total_tx"] or ZERO

    ap_refunded_prepays = set(
        SupplierPrepaymentRefund.objects.filter(prepayment_id__in=batch_ids)
        .values_list("prepayment_id", flat=True)
        .distinct()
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


def _reconcile_ar(registry, *, repair: bool, report: dict, site_id=None, batch_size: int = DEFAULT_BATCH_SIZE):
    CustomerPrepaymentAllocation = registry.get_model("sales", "CustomerPrepaymentAllocation")
    Document = registry.get_model("sales", "Document")

    prepay_qs = Document.objects.filter(kind="prepayment").order_by("id")
    if site_id is not None:
        prepay_qs = prepay_qs.filter(site_id=site_id)

    prepay_ids = list(prepay_qs.values_list("id", flat=True))
    if not prepay_ids:
        return

    for batch_ids in _chunked(prepay_ids, batch_size):
        if repair:
            with transaction.atomic():
                _process_ar_batch(
                    batch_ids,
                    repair=True,
                    report=report,
                    CustomerPrepaymentAllocation=CustomerPrepaymentAllocation,
                    Document=Document,
                )
        else:
            _process_ar_batch(
                batch_ids,
                repair=False,
                report=report,
                CustomerPrepaymentAllocation=CustomerPrepaymentAllocation,
                Document=Document,
            )


def _process_ar_batch(
    batch_ids,
    *,
    repair: bool,
    report: dict,
    CustomerPrepaymentAllocation,
    Document,
):
    if repair:
        list(
            Document.objects.filter(kind="prepayment", id__in=batch_ids)
            .order_by("id")
            .select_for_update()
            .values_list("id", flat=True)
        )
        allocs = list(
            CustomerPrepaymentAllocation.objects.filter(prepayment_id__in=batch_ids)
            .order_by("id")
            .select_for_update()
        )
    else:
        allocs = list(
            CustomerPrepaymentAllocation.objects.filter(prepayment_id__in=batch_ids).order_by("id")
        )

    if not allocs:
        return

    ar_actual_map = {}
    posted_applies = Document.objects.filter(
        kind="prepay_apply",
        source_id__in=batch_ids,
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
            source_id__in=batch_ids,
            postingevent__posting__state="posted",
        )
        .values_list("source_id", flat=True)
        .distinct()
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


def audit_and_repair_prepayments(
    *,
    repair=False,
    apps_registry=None,
    site=None,
    site_id=None,
    site_name=None,
    all_sites: bool = False,
    require_explicit_scope: bool = False,
    domain: str = "all",
    batch_size: int = DEFAULT_BATCH_SIZE,
):
    """
    Reconciles SupplierPrepaymentAllocation (AP) and CustomerPrepaymentAllocation (AR)
    against actual posted prepayment applications per (prepayment_id, invoice_id).

    Processes prepayments in deterministic ID chunks (`batch_size`) so each batch
    holds `select_for_update()` locks only for a short atomic transaction.
    """
    registry = apps_registry if apps_registry is not None else django_apps
    normalized_domain = (domain or "all").strip().lower()
    if normalized_domain not in ("all", "ap", "ar"):
        raise ValueError(f"Unsupported domain '{domain}'. Expected one of: all, ap, ar.")

    resolved_site_id = _resolve_site_filter(
        registry, site=site, site_id=site_id, site_name=site_name
    )
    if all_sites and resolved_site_id is not None:
        raise ValueError("Cannot combine --all-sites with a specific site filter.")
    if require_explicit_scope and repair and resolved_site_id is None and not all_sites:
        raise ValueError(
            "Refusing cross-site --repair without explicit scope: specify --site-id, --site-name, or pass --all-sites."
        )

    report = {
        "ap": {"checked": 0, "discrepancies": [], "repaired": 0, "manual_review": []},
        "ar": {"checked": 0, "discrepancies": [], "repaired": 0, "manual_review": []},
        "meta": {
            "site_id": resolved_site_id,
            "domain": normalized_domain,
            "batch_size": max(1, int(batch_size)),
        },
    }

    if normalized_domain in ("all", "ap"):
        _reconcile_ap(registry, repair=bool(repair), report=report, site_id=resolved_site_id, batch_size=batch_size)
    if normalized_domain in ("all", "ar"):
        _reconcile_ar(registry, repair=bool(repair), report=report, site_id=resolved_site_id, batch_size=batch_size)

    return report
