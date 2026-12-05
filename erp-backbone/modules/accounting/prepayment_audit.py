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
            if resolved is None:
                raise ValueError(f"Site '{raw}' not found.")
            return resolved
        return _resolve_site_filter(registry, site_name=raw)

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


def _resolve_audit_date_bounds(apps_registry, *, period_id=None, date_from=None, date_to=None):
    from datetime import date
    from django.utils.dateparse import parse_date

    def _to_date(val, label):
        if not val:
            return None
        if isinstance(val, date):
            return val
        parsed = parse_date(str(val))
        if parsed is None:
            raise ValueError(f"Invalid {label}: {val}")
        return parsed

    resolved_from = _to_date(date_from, "date_from")
    resolved_to = _to_date(date_to, "date_to")
    period_meta = None

    if period_id not in (None, ""):
        try:
            pid = int(period_id)
        except (TypeError, ValueError):
            raise ValueError(f"Invalid period_id: {period_id}")
        Period = apps_registry.get_model("accounting", "Period")
        period = Period.objects.filter(pk=pid).first()
        if period is None:
            raise ValueError(f"Unknown period_id: {pid}")
        period_meta = {
            "id": period.id,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
        }
        resolved_from = max(resolved_from, period.start) if resolved_from else period.start
        resolved_to = min(resolved_to, period.end) if resolved_to else period.end

    if resolved_from and resolved_to and resolved_from > resolved_to:
        raise ValueError("date_from cannot exceed date_to")

    return resolved_from, resolved_to, period_meta


def build_carrying_provenance_report(
    apps_registry,
    *,
    site=None,
    site_id=None,
    site_name=None,
    source_filter=None,
    exceptions_only=False,
    period_id=None,
    date_from=None,
    date_to=None,
    limit=None,
    offset=0,
):
    """
    Stream SupplierPrepaymentApplication records entry-by-entry and classify
    the provenance of `prepayment_carrying_amount` into:
      - direct_gl_line
      - proportional_allocation
      - ambiguous_gl_lines
      - recomputed_fallback
    """
    from decimal import Decimal, ROUND_HALF_UP
    from itertools import groupby

    zero = Decimal("0.00")
    q2 = Decimal("0.01")

    def _q2(val):
        return (val or zero).quantize(q2, rounding=ROUND_HALF_UP)

    SupplierPrepaymentApplication = apps_registry.get_model("accounting", "SupplierPrepaymentApplication")
    Line = apps_registry.get_model("accounting", "Line")

    resolved_site_id = _resolve_site_filter(
        apps_registry,
        site=site,
        site_id=site_id,
        site_name=site_name,
    )

    qs = (
        SupplierPrepaymentApplication.objects.select_related("prepayment", "invoice", "entry")
        .order_by("entry_id", "id")
    )
    resolved_from, resolved_to, period_meta = _resolve_audit_date_bounds(
        apps_registry,
        period_id=period_id,
        date_from=date_from,
        date_to=date_to,
    )
    if resolved_site_id is not None:
        qs = qs.filter(prepayment__site_id=resolved_site_id)
    if resolved_from is not None:
        qs = qs.filter(entry__date__gte=resolved_from)
    if resolved_to is not None:
        qs = qs.filter(entry__date__lte=resolved_to)

    counts = {
        "direct_gl_line": 0,
        "proportional_allocation": 0,
        "ambiguous_gl_lines": 0,
        "recomputed_fallback": 0,
    }
    exceptions = []
    filtered_records = []
    matched_total = 0

    for entry_id, group_iter in groupby(qs.iterator(chunk_size=250), key=lambda a: a.entry_id):
        group = list(group_iter)
        credit_lines = list(
            Line.objects.filter(
                entry_id=entry_id,
                account__code="AP-PREPAY",
                amount__lt=zero,
            ).order_by("id")
        )
        group_carrying_sum = _q2(sum((_q2(a.prepayment_carrying_amount) for a in group), zero))
        candidate_line_ids = [ln.id for ln in credit_lines]

        if len(credit_lines) > 1:
            classification = "ambiguous_gl_lines"
            gl_credit_total = _q2(sum((abs(_q2(ln.amount)) for ln in credit_lines), zero))
            exceptions.append(
                {
                    "entry_id": entry_id,
                    "entry_number": f"JE-{entry_id:06d}",
                    "reason": "multiple_ap_prepay_credit_lines",
                    "candidate_line_ids": candidate_line_ids,
                    "gl_credit_total": str(gl_credit_total),
                    "recorded_carrying_total": str(group_carrying_sum),
                    "application_ids": [a.id for a in group],
                }
            )
        elif len(credit_lines) == 1:
            gl_credit_amt = abs(_q2(credit_lines[0].amount))
            if group_carrying_sum == gl_credit_amt:
                classification = "direct_gl_line" if len(group) == 1 else "proportional_allocation"
            else:
                classification = "recomputed_fallback"
                exceptions.append(
                    {
                        "entry_id": entry_id,
                        "entry_number": f"JE-{entry_id:06d}",
                        "reason": "carrying_sum_differs_from_single_gl_line",
                        "gl_line_id": credit_lines[0].id,
                        "gl_credit_amount": str(gl_credit_amt),
                        "recorded_carrying_total": str(group_carrying_sum),
                        "application_ids": [a.id for a in group],
                    }
                )
        else:
            classification = "recomputed_fallback"
            exceptions.append(
                {
                    "entry_id": entry_id,
                    "entry_number": f"JE-{entry_id:06d}",
                    "reason": "missing_ap_prepay_credit_line",
                    "recorded_carrying_total": str(group_carrying_sum),
                    "application_ids": [a.id for a in group],
                }
            )

        is_exception = classification in ("ambiguous_gl_lines", "recomputed_fallback")

        for app_obj in group:
            counts[classification] += 1
            if source_filter and classification != source_filter:
                continue
            if exceptions_only and not is_exception:
                continue

            if matched_total >= offset and (limit is None or len(filtered_records) < limit):
                recomputed_val = _q2(app_obj.transaction_amount * app_obj.prepayment.exchange_rate)
                filtered_records.append(
                    {
                        "application_id": app_obj.id,
                        "entry_id": entry_id,
                        "entry_number": f"JE-{entry_id:06d}",
                        "prepayment_id": app_obj.prepayment_id,
                        "prepayment_number": f"VP-{app_obj.prepayment_id:06d}",
                        "invoice_id": app_obj.invoice_id,
                        "invoice_number": getattr(app_obj.invoice, "supplier_number", f"INV-{app_obj.invoice_id}"),
                        "currency": app_obj.prepayment.currency,
                        "transaction_amount": str(_q2(app_obj.transaction_amount)),
                        "invoice_base_amount": str(_q2(app_obj.amount)),
                        "carrying_amount": str(_q2(app_obj.prepayment_carrying_amount)),
                        "recomputed_reference": str(recomputed_val),
                        "candidate_line_ids": candidate_line_ids,
                        "source": classification,
                        "is_exception": is_exception,
                    }
                )
            matched_total += 1

    total_applications = sum(counts.values())
    status = "CLEAN" if not exceptions else "EXCEPTIONS_FOUND"
    return {
        "status": status,
        "site_id": resolved_site_id,
        "filters": {
            "period": period_meta,
            "date_from": resolved_from.isoformat() if resolved_from else None,
            "date_to": resolved_to.isoformat() if resolved_to else None,
        },
        "total_applications": total_applications,
        "filtered_total": matched_total,
        "summary": counts,
        "exceptions_count": len(exceptions),
        "exceptions": exceptions,
        "records": filtered_records,
    }


def list_fx_adjustment_links(
    apps_registry, *, site_id=None, prepayment_id=None, period_id=None, date_from=None, date_to=None, limit=200
):
    """
    Return explicit FX adjustment links (FxAdjustmentLink) for audit UI and API reporting.
    """
    from decimal import Decimal, ROUND_HALF_UP
    from django.db.models import Q

    zero = Decimal("0.00")
    q2 = Decimal("0.01")
    FxAdjustmentLink = apps_registry.get_model("accounting", "FxAdjustmentLink")

    qs = (
        FxAdjustmentLink.objects.select_related(
            "entry",
            "supplier_prepayment",
            "supplier_prepayment_application__prepayment",
            "supplier_prepayment_refund__prepayment",
        )
        .prefetch_related("entry__lines__account")
        .order_by("-id")
    )
    if site_id is not None:
        qs = qs.filter(
            Q(supplier_prepayment__site_id=site_id)
            | Q(supplier_prepayment_application__prepayment__site_id=site_id)
            | Q(supplier_prepayment_refund__prepayment__site_id=site_id)
        )
    resolved_from, resolved_to, _ = _resolve_audit_date_bounds(
        apps_registry,
        period_id=period_id,
        date_from=date_from,
        date_to=date_to,
    )
    if prepayment_id is not None:
        qs = qs.filter(
            Q(supplier_prepayment_id=prepayment_id)
            | Q(supplier_prepayment_application__prepayment_id=prepayment_id)
            | Q(supplier_prepayment_refund__prepayment_id=prepayment_id)
        )
    if resolved_from is not None:
        qs = qs.filter(entry__date__gte=resolved_from)
    if resolved_to is not None:
        qs = qs.filter(entry__date__lte=resolved_to)

    items = []
    for link in qs[:limit]:
        prep_obj = (
            link.supplier_prepayment
            or (link.supplier_prepayment_refund.prepayment if link.supplier_prepayment_refund_id else None)
            or (link.supplier_prepayment_application.prepayment if link.supplier_prepayment_application_id else None)
        )
        prep_id = prep_obj.id if prep_obj is not None else None
        refund_id = link.supplier_prepayment_refund_id
        app_id = link.supplier_prepayment_application_id

        if refund_id:
            target_type = "refund"
        elif app_id:
            target_type = "application"
        else:
            target_type = "prepayment"

        base_amt = zero
        if link.entry_id:
            for ln in link.entry.lines.all():
                if getattr(ln.account, "code", None) == "AP-PREPAY":
                    base_amt += ln.amount or zero

        note_text = getattr(link, "note", "") or ""
        source_kind = "backfill" if "backfill" in note_text.lower() else "explicit"

        items.append(
            {
                "id": link.id,
                "entry_id": link.entry_id,
                "entry_number": f"JE-{link.entry_id:06d}",
                "entry_date": link.entry.date.isoformat() if getattr(link.entry, "date", None) else None,
                "entry_description": getattr(link.entry, "description", ""),
                "prepayment_id": prep_id,
                "prepayment_number": f"VP-{prep_id:06d}" if prep_id else "—",
                "refund_id": refund_id,
                "refund_number": f"VPR-{refund_id:06d}" if refund_id else None,
                "application_id": app_id,
                "target_type": target_type,
                "base_amount": str(base_amt.quantize(q2, rounding=ROUND_HALF_UP)),
                "source": source_kind,
                "notes": note_text,
                "created_at": link.created_at.isoformat() if getattr(link, "created_at", None) else None,
            }
        )
    return items

