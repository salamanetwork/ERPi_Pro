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



def evaluate_period_close_readiness(apps_registry, period):
    """
    Evaluate close readiness for a given accounting Period across 4 audit gates:
    1. Pending postings up to period.end (blocking)
    2. Unposted draft journal entries inside the period (blocking)
    3. Orphan FX & 3-way prepayment FX parity as of period.end (critical -> blocking, review warnings -> warning)
    4. Carrying-amount provenance exceptions within the period (warning)
    """
    from accounting.management.commands.audit_orphan_fx import run_orphan_fx_audit

    Posting = apps_registry.get_model("accounting", "Posting")
    Entry = apps_registry.get_model("accounting", "Entry")

    pending_qs = (
        Posting.objects.filter(ledger=period.ledger, state="pending")
        .filter(Q(movement__business_date__lte=period.end) | Q(sale__document__date__lte=period.end))
        .order_by("id")
    )
    pending_count = pending_qs.count()
    pending_sample = [
        {
            "id": p.id,
            "movement_id": p.movement_id,
            "sale_id": p.sale_id,
            "error": p.error,
        }
        for p in pending_qs[:20]
    ]

    draft_qs = (
        Entry.objects.filter(
            ledger=period.ledger,
            posted_at__isnull=True,
        )
        .filter(Q(period=period) | Q(date__gte=period.start, date__lte=period.end))
        .order_by("date", "id")
    )
    draft_count = draft_qs.count()
    draft_sample = [
        {
            "id": e.id,
            "number": f"JE-{e.id:06d}",
            "date": e.date.isoformat(),
            "kind": e.kind,
            "description": e.description,
        }
        for e in draft_qs[:20]
    ]

    orphan_report = run_orphan_fx_audit(ledger_id=period.ledger_id, as_of=period.end)
    orphan_critical = int(orphan_report["critical_errors_count"])
    orphan_warnings = int(orphan_report["review_warnings_count"])

    provenance_report = build_carrying_provenance_report(
        apps_registry,
        period_id=period.id,
        exceptions_only=True,
        limit=25,
    )
    provenance_exc_count = int(provenance_report["exceptions_count"])

    PeriodModel = apps_registry.get_model("accounting", "Period")
    FxRevaluationRun = apps_registry.get_model("accounting", "FxRevaluationRun")
    LineModel = apps_registry.get_model("accounting", "Line")

    prior_open_qs = PeriodModel.objects.filter(
        ledger_id=period.ledger_id,
        start__lt=period.start,
        closed_at__isnull=True,
    ).order_by("start")
    prior_open_count = prior_open_qs.count()
    prior_open_sample = [
        {"id": p.id, "start": p.start.isoformat(), "end": p.end.isoformat()}
        for p in prior_open_qs[:10]
    ]

    draft_reval_qs = FxRevaluationRun.objects.filter(
        ledger_id=period.ledger_id,
        period_id=period.id,
        status="draft",
    ).order_by("id")
    draft_reval_count = draft_reval_qs.count()
    draft_reval_sample = [
        {
            "id": r.id,
            "number": f"FXR-{r.id:06d}",
            "as_of_date": r.as_of_date.isoformat(),
            "net_unrealized_delta": str(r.net_unrealized_delta),
        }
        for r in draft_reval_qs[:10]
    ]

    has_foreign_lines = LineModel.objects.filter(
        entry__ledger_id=period.ledger_id,
        entry__period_id=period.id,
        entry__posted_at__isnull=False,
        transaction_amount__isnull=False,
    ).exists()
    has_posted_reval = FxRevaluationRun.objects.filter(
        ledger_id=period.ledger_id,
        period_id=period.id,
        status__in=["posted", "reversed"],
    ).exists()
    missing_reval_count = 1 if (has_foreign_lines and not has_posted_reval) else 0

    from .depreciation import preview_period_depreciation
    depr_preview = preview_period_depreciation(apps_registry, period)
    unposted_depr_count = int(depr_preview["assets_count"] or 0)
    unposted_depr_sample = depr_preview["items"][:20]

    from .amortization import preview_period_amortization
    amort_preview = preview_period_amortization(period.ledger, period)
    unposted_amort_count = int(amort_preview["eligible_count"] or 0)
    unposted_amort_sample = amort_preview["items"][:20]

    checks = [
        {
            "key": "prior_open_periods",
            "severity": "blocking",
            "status": "FAIL" if prior_open_count > 0 else "PASS",
            "count": prior_open_count,
            "target_section": "periods",
        },
        {
            "key": "pending_postings",
            "severity": "blocking",
            "status": "FAIL" if pending_count > 0 else "PASS",
            "count": pending_count,
            "target_section": "postings",
        },
        {
            "key": "draft_entries",
            "severity": "blocking",
            "status": "FAIL" if draft_count > 0 else "PASS",
            "count": draft_count,
            "target_section": "journals",
        },
        {
            "key": "unposted_fx_revaluation",
            "severity": "blocking",
            "status": "FAIL" if draft_reval_count > 0 else "PASS",
            "count": draft_reval_count,
            "target_section": "revaluation",
        },
        {
            "key": "orphan_fx",
            "severity": "blocking" if orphan_critical > 0 else "warning",
            "status": "FAIL" if orphan_critical > 0 else ("WARN" if orphan_warnings > 0 else "PASS"),
            "count": orphan_critical + orphan_warnings,
            "critical_count": orphan_critical,
            "warning_count": orphan_warnings,
            "target_section": "revaluation",
        },
        {
            "key": "missing_fx_revaluation",
            "severity": "warning",
            "status": "WARN" if missing_reval_count > 0 else "PASS",
            "count": missing_reval_count,
            "target_section": "revaluation",
        },
        {
            "key": "provenance_exceptions",
            "severity": "warning",
            "status": "WARN" if provenance_exc_count > 0 else "PASS",
            "count": provenance_exc_count,
            "target_section": "prepayments",
        },
        {
            "key": "unposted_period_depreciation",
            "severity": "warning",
            "status": "WARN" if unposted_depr_count > 0 else "PASS",
            "count": unposted_depr_count,
            "total_amount": depr_preview["total_amount"],
            "target_section": "depreciation",
        },
        {
            "key": "unposted_period_amortization",
            "severity": "warning",
            "status": "WARN" if unposted_amort_count > 0 else "PASS",
            "count": unposted_amort_count,
            "total_amount": amort_preview["total_amount"],
            "target_section": "amortization",
        },
    ]

    # Gate 10: Unfiled VAT return warning when tax account activity exists in period
    from accounting.models import TaxReturnFiling, Line as GlLine
    vat_activity_count = GlLine.objects.filter(
        entry__ledger=period.ledger,
        entry__posted_at__isnull=False,
        entry__date__gte=period.start,
        entry__date__lte=period.end,
    ).filter(
        Q(account__code__icontains="VAT") | Q(account__code__icontains="TAX")
    ).count()
    filed_vat_exists = TaxReturnFiling.objects.filter(
        ledger=period.ledger,
        status=TaxReturnFiling.STATUS_FILED,
        date_from__lte=period.end,
        date_to__gte=period.start,
    ).exists()
    unfiled_vat_count = 1 if (vat_activity_count > 0 and not filed_vat_exists) else 0
    checks.append({
        "key": "unfiled_period_vat_return",
        "label": "Unfiled period VAT return",
        "status": "WARN" if unfiled_vat_count else "PASS",
        "blocking": False,
        "count": unfiled_vat_count,
    })

    # Gate 11: IAS 19 End-of-Service Benefits (EOSB) monthly accrual completeness
    EmployeeModel = apps_registry.get_model("hr", "Employee")
    EOSBAccrualRunModel = apps_registry.get_model("hr", "EOSBAccrualRun")
    month_start = period.start.replace(day=1)
    active_emp_count = (
        EmployeeModel.objects.filter(joined__lte=period.end)
        .filter(Q(ended__isnull=True) | Q(ended__gte=month_start))
        .count()
    )
    posted_eosb_exists = EOSBAccrualRunModel.objects.filter(
        period_month=month_start,
        status="posted",
    ).exists()
    unposted_eosb_count = 1 if (active_emp_count > 0 and not posted_eosb_exists) else 0
    checks.append({
        "key": "unposted_period_eosb",
        "label": "Unposted IAS 19 EOSB accrual",
        "status": "WARN" if unposted_eosb_count else "PASS",
        "blocking": False,
        "count": unposted_eosb_count,
    })

    # Gate 12: IFRS 9 Expected Credit Loss (ECL) period allowance completeness
    from .ecl import preview_period_ecl
    ecl_preview = preview_period_ecl(period.ledger, period)
    ecl_existing = ecl_preview.get("existing_run")
    has_open_ar = float(ecl_preview["gross_receivables_base"]) > 0
    unposted_ecl_count = 1 if (has_open_ar and not (ecl_existing and ecl_existing["status"] == "posted")) else 0
    checks.append({
        "key": "unposted_period_ecl",
        "label": "Unposted IFRS 9 ECL allowance",
        "status": "WARN" if unposted_ecl_count else "PASS",
        "blocking": False,
        "count": unposted_ecl_count,
    })

    # Gate 13: IFRS 16 Leases monthly ROU amortization & interest unwinding
    LeaseScheduleLine = apps_registry.get_model("accounting", "LeaseScheduleLine")
    unposted_lease_count = LeaseScheduleLine.objects.filter(
        contract__ledger=period.ledger,
        contract__status="active",
        due_date__gte=period.start,
        due_date__lte=period.end,
        posted_entry__isnull=True,
    ).count()
    checks.append({
        "key": "unposted_period_leases",
        "label": "Unposted IFRS 16 lease ROU amortization & interest",
        "status": "WARN" if unposted_lease_count else "PASS",
        "blocking": False,
        "count": unposted_lease_count,
    })

    # Gate 14: IAS 12 Deferred Tax period movement posting
    DeferredTaxItem = apps_registry.get_model("accounting", "DeferredTaxItem")
    DeferredTaxRun = apps_registry.get_model("accounting", "DeferredTaxRun")
    active_dt_items = DeferredTaxItem.objects.filter(ledger=period.ledger, active=True).count()
    posted_dt_run = DeferredTaxRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unposted_dt_count = active_dt_items if (active_dt_items > 0 and not posted_dt_run) else 0
    checks.append({
        "key": "unposted_period_deferred_tax",
        "label": "Unposted IAS 12 deferred tax run",
        "status": "WARN" if unposted_dt_count else "PASS",
        "blocking": False,
        "count": unposted_dt_count,
    })

    # Gate 15: IAS 2 Inventory NRV valuation run check
    InventoryCostLayer = apps_registry.get_model("inventory", "InventoryCostLayer")
    InventoryNRVValuationRun = apps_registry.get_model("inventory", "InventoryNRVValuationRun")
    open_layers_count = InventoryCostLayer.objects.filter(
        receipt_date__lte=period.end,
        qty_remaining__gt=0,
    ).count()
    posted_nrv_run = InventoryNRVValuationRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unreconciled_nrv_count = open_layers_count if (open_layers_count > 0 and not posted_nrv_run) else 0
    checks.append({
        "key": "unreconciled_inventory_nrv",
        "label": "Unposted IAS 2 inventory NRV valuation run",
        "status": "WARN" if unreconciled_nrv_count else "PASS",
        "blocking": False,
        "count": unreconciled_nrv_count,
    })

    # Gate 16: IAS 37 Provisions review & expired warranty releases
    ProvisionCase = apps_registry.get_model("accounting", "ProvisionCase")
    WarrantyAccrualRecord = apps_registry.get_model("accounting", "WarrantyAccrualRecord")
    unreviewed_cases_count = ProvisionCase.objects.filter(
        ledger=period.ledger,
        status="open",
        recognized_date__lte=period.end,
    ).exclude(last_reviewed_period=period).count()
    expired_warranties_count = WarrantyAccrualRecord.objects.filter(
        ledger=period.ledger,
        status="active",
        expiry_date__lte=period.end,
    ).count()
    unreviewed_provisions_count = unreviewed_cases_count + expired_warranties_count
    checks.append({
        "key": "unreviewed_period_provisions",
        "label": "Unreviewed IAS 37 provisions or unreleased expired warranties",
        "status": "WARN" if unreviewed_provisions_count else "PASS",
        "blocking": False,
        "count": unreviewed_provisions_count,
    })

    # Gate 17: UAE Corporate Tax (IAS 12) period calculation & posting check
    CorporateTaxReturn = apps_registry.get_model("accounting", "CorporateTaxReturn")
    LineModel = apps_registry.get_model("accounting", "Line")
    period_gl_activity_count = LineModel.objects.filter(
        entry__ledger=period.ledger,
        entry__posted_at__isnull=False,
        entry__date__gte=period.start,
        entry__date__lte=period.end,
        account__kind__in=["income", "expense"],
    ).exclude(account__code__in=["CORP-TAX-EXPENSE", "DEFERRED-TAX-EXPENSE"]).count()
    posted_ct_return = CorporateTaxReturn.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    uncalculated_ct_count = 1 if (period_gl_activity_count > 0 and not posted_ct_return) else 0
    checks.append({
        "key": "uncalculated_corporate_tax",
        "label": "Uncalculated UAE Corporate Tax provision for period",
        "status": "WARN" if uncalculated_ct_count else "PASS",
        "blocking": False,
        "count": uncalculated_ct_count,
    })

    # Gate 18: IFRS 15 Contract Revenue POC recognition check
    RevenueContract = apps_registry.get_model("accounting", "RevenueContract")
    ContractRevenueScheduleRun = apps_registry.get_model("accounting", "ContractRevenueScheduleRun")
    active_contracts_count = RevenueContract.objects.filter(
        ledger=period.ledger,
        status="active",
        contract_date__lte=period.end,
    ).count()
    posted_rev_run = ContractRevenueScheduleRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unrecognized_rev_count = active_contracts_count if (active_contracts_count > 0 and not posted_rev_run) else 0
    checks.append({
        "key": "unrecognized_contract_revenue",
        "label": "Unposted IFRS 15 contract POC revenue recognition",
        "status": "WARN" if unrecognized_rev_count else "PASS",
        "blocking": False,
        "count": unrecognized_rev_count,
    })

    # Gate 19: IAS 36 Impairment indicator assessment check
    CashGeneratingUnit = apps_registry.get_model("accounting", "CashGeneratingUnit")
    ImpairmentTestRun = apps_registry.get_model("accounting", "ImpairmentTestRun")
    indicated_cgus_count = CashGeneratingUnit.objects.filter(
        ledger=period.ledger,
        active=True,
        has_impairment_indicator=True,
    ).count()
    posted_imp_run = ImpairmentTestRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unassessed_impairment_count = indicated_cgus_count if (indicated_cgus_count > 0 and not posted_imp_run) else 0
    checks.append({
        "key": "unassessed_asset_impairment",
        "label": "Unassessed IAS 36 asset/CGU impairment indicators",
        "status": "WARN" if unassessed_impairment_count else "PASS",
        "blocking": False,
        "count": unassessed_impairment_count,
    })

    # Gate 20: IAS 23 Borrowing cost capitalization check
    QualifyingAssetProject = apps_registry.get_model("accounting", "QualifyingAssetProject")
    BorrowingCostCapitalizationRun = apps_registry.get_model("accounting", "BorrowingCostCapitalizationRun")
    active_qual_assets_count = QualifyingAssetProject.objects.filter(
        ledger=period.ledger,
        status="active",
        commencement_date__lte=period.end,
    ).count()
    posted_borrowing_run = BorrowingCostCapitalizationRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unposted_borrowing_count = active_qual_assets_count if (active_qual_assets_count > 0 and not posted_borrowing_run) else 0
    checks.append({
        "key": "unposted_borrowing_capitalization",
        "label": "Unposted IAS 23 borrowing cost capitalization for qualifying assets",
        "status": "WARN" if unposted_borrowing_count else "PASS",
        "blocking": False,
        "count": unposted_borrowing_count,
    })


    # Gate 21: IAS 20 Government Grant deferred income amortization check
    GovernmentGrant = apps_registry.get_model("accounting", "GovernmentGrant")
    GovernmentGrantAmortizationRun = apps_registry.get_model("accounting", "GovernmentGrantAmortizationRun")
    active_grants_count = GovernmentGrant.objects.filter(
        ledger=period.ledger,
        status="active",
        grant_date__lte=period.end,
        conditions_met=True,
    ).count()
    posted_grant_run = GovernmentGrantAmortizationRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unamortized_grants_count = active_grants_count if (active_grants_count > 0 and not posted_grant_run) else 0
    checks.append({
        "key": "unamortized_government_grants",
        "label": "Unamortized IAS 20 government grants for period",
        "status": "WARN" if unamortized_grants_count else "PASS",
        "blocking": False,
        "count": unamortized_grants_count,
    })

    # Gate 22: IAS 40 Investment Property fair value / depreciation check
    InvestmentProperty = apps_registry.get_model("accounting", "InvestmentProperty")
    InvestmentPropertyValuationRun = apps_registry.get_model("accounting", "InvestmentPropertyValuationRun")
    active_inv_props_count = InvestmentProperty.objects.filter(
        ledger=period.ledger,
        status="active",
        acquisition_date__lte=period.end,
    ).count()
    posted_inv_prop_run = InvestmentPropertyValuationRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unvalued_inv_props_count = active_inv_props_count if (active_inv_props_count > 0 and not posted_inv_prop_run) else 0
    checks.append({
        "key": "unvalued_investment_properties",
        "label": "Unassessed IAS 40 investment property valuation/depreciation",
        "status": "WARN" if unvalued_inv_props_count else "PASS",
        "blocking": False,
        "count": unvalued_inv_props_count,
    })


    # Gate 23: IFRS 5 Held-for-Sale lower of carrying amount or FVLCTS check
    HeldForSaleAsset = apps_registry.get_model("accounting", "HeldForSaleAsset")
    HeldForSaleValuationRun = apps_registry.get_model("accounting", "HeldForSaleValuationRun")
    active_hfs_count = HeldForSaleAsset.objects.filter(
        ledger=period.ledger,
        status="held_for_sale",
        classification_date__lte=period.end,
    ).count()
    posted_hfs_run = HeldForSaleValuationRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unassessed_hfs_count = active_hfs_count if (active_hfs_count > 0 and not posted_hfs_run) else 0
    checks.append({
        "key": "unassessed_held_for_sale_assets",
        "label": "Unassessed IFRS 5 held-for-sale assets valuation",
        "status": "WARN" if unassessed_hfs_count else "PASS",
        "blocking": False,
        "count": unassessed_hfs_count,
    })

    # Gate 24: IFRS 9 Hedge Accounting effectiveness & MtM check
    HedgingInstrument = apps_registry.get_model("accounting", "HedgingInstrument")
    HedgeEffectivenessRun = apps_registry.get_model("accounting", "HedgeEffectivenessRun")
    active_hedges_count = HedgingInstrument.objects.filter(
        ledger=period.ledger,
        status="active",
        designation_date__lte=period.end,
    ).count()
    posted_hedge_run = HedgeEffectivenessRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unassessed_hedges_count = active_hedges_count if (active_hedges_count > 0 and not posted_hedge_run) else 0
    checks.append({
        "key": "unassessed_hedge_instruments",
        "label": "Unassessed IFRS 9 hedge effectiveness & derivative MtM",
        "status": "WARN" if unassessed_hedges_count else "PASS",
        "blocking": False,
        "count": unassessed_hedges_count,
    })


    # Gate 25: IFRS 2 Share-based Payment vesting expense check
    ShareBasedPaymentPlan = apps_registry.get_model("accounting", "ShareBasedPaymentPlan")
    ShareBasedPaymentRun = apps_registry.get_model("accounting", "ShareBasedPaymentRun")
    active_sbp_count = ShareBasedPaymentPlan.objects.filter(
        ledger=period.ledger,
        status="active",
        grant_date__lte=period.end,
    ).count()
    posted_sbp_run = ShareBasedPaymentRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unvested_sbp_count = active_sbp_count if (active_sbp_count > 0 and not posted_sbp_run) else 0
    checks.append({
        "key": "unvested_share_based_payments",
        "label": "Unposted IFRS 2 share-based payment vesting expense",
        "status": "WARN" if unvested_sbp_count else "PASS",
        "blocking": False,
        "count": unvested_sbp_count,
    })

    # Gate 26: IAS 33 Earnings Per Share (Basic & Diluted) computation check
    EquityShareCapital = apps_registry.get_model("accounting", "EquityShareCapital")
    EarningsPerShareRun = apps_registry.get_model("accounting", "EarningsPerShareRun")
    active_shares_count = EquityShareCapital.objects.filter(
        ledger=period.ledger,
        active=True,
        effective_date__lte=period.end,
    ).count()
    posted_eps_run = EarningsPerShareRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    uncomputed_eps_count = active_shares_count if (active_shares_count > 0 and not posted_eps_run) else 0
    checks.append({
        "key": "uncomputed_earnings_per_share",
        "label": "Uncomputed IAS 33 basic and diluted earnings per share",
        "status": "WARN" if uncomputed_eps_count else "PASS",
        "blocking": False,
        "count": uncomputed_eps_count,
    })

    # Gate 27: IAS 28 Associate Investments Equity Method check
    AssociateInvestment = apps_registry.get_model("accounting", "AssociateInvestment")
    AssociateEquityMethodRun = apps_registry.get_model("accounting", "AssociateEquityMethodRun")
    active_assoc_count = AssociateInvestment.objects.filter(
        ledger=period.ledger, status="active", acquisition_date__lte=period.end
    ).count()
    posted_assoc_run = AssociateEquityMethodRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unprocessed_assoc_count = active_assoc_count if (active_assoc_count > 0 and not posted_assoc_run) else 0
    checks.append({
        "key": "unprocessed_associate_investments",
        "label": "Unposted IAS 28 equity method share of associates",
        "status": "WARN" if unprocessed_assoc_count else "PASS",
        "blocking": False,
        "count": unprocessed_assoc_count,
    })

    # Gate 28: IFRS 3 Unposted Business Combinations in period
    BusinessCombination = apps_registry.get_model("accounting", "BusinessCombination")
    unposted_bc_count = BusinessCombination.objects.filter(
        ledger=period.ledger, status="draft", acquisition_date__lte=period.end
    ).count()
    checks.append({
        "key": "unposted_business_combinations",
        "label": "Unposted IFRS 3 business combination acquisition entries",
        "status": "WARN" if unposted_bc_count else "PASS",
        "blocking": False,
        "count": unposted_bc_count,
    })

    # Gate 29: IAS 19 Employee Benefits Actuarial Valuation check
    ActuarialBenefitPlan = apps_registry.get_model("accounting", "ActuarialBenefitPlan")
    EmployeeBenefitValuationRun = apps_registry.get_model("accounting", "EmployeeBenefitValuationRun")
    active_plans_count = ActuarialBenefitPlan.objects.filter(ledger=period.ledger, active=True).count()
    posted_ias19_run = EmployeeBenefitValuationRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unvalued_ias19_count = active_plans_count if (active_plans_count > 0 and not posted_ias19_run) else 0
    checks.append({
        "key": "unvalued_employee_benefits",
        "label": "Unposted IAS 19 defined benefit valuation run",
        "status": "WARN" if unvalued_ias19_count else "PASS",
        "blocking": False,
        "count": unvalued_ias19_count,
    })

    # Gate 30: IAS 10 Unresolved Adjusting Subsequent Events
    SubsequentEvent = apps_registry.get_model("accounting", "SubsequentEvent")
    unresolved_events_count = SubsequentEvent.objects.filter(
        ledger=period.ledger, period=period, event_type="adjusting", status="open"
    ).count()
    checks.append({
        "key": "unresolved_adjusting_events",
        "label": "Unresolved IAS 10 adjusting events after the reporting period",
        "status": "WARN" if unresolved_events_count else "PASS",
        "blocking": False,
        "count": unresolved_events_count,
    })

    # Gate 31: IAS 41 Biological Assets Fair Value Re-measurement check
    BiologicalAsset = apps_registry.get_model("accounting", "BiologicalAsset")
    BiologicalAssetValuationRun = apps_registry.get_model("accounting", "BiologicalAssetValuationRun")
    active_bio_count = BiologicalAsset.objects.filter(
        ledger=period.ledger, status="active", acquisition_date__lte=period.end
    ).count()
    posted_bio_run = BiologicalAssetValuationRun.objects.filter(
        ledger=period.ledger, period=period, status="posted"
    ).exists()
    unvalued_bio_count = active_bio_count if (active_bio_count > 0 and not posted_bio_run) else 0
    checks.append({
        "key": "unvalued_biological_assets",
        "label": "Unposted IAS 41 biological assets fair value measurement",
        "status": "WARN" if unvalued_bio_count else "PASS",
        "blocking": False,
        "count": unvalued_bio_count,
    })

    # Gate 32: Subledger-to-GL Reconciliation Invariants across all 8 domains
    from .subledger_reconciliation import run_subledger_reconciliation
    subledger_recon_report = run_subledger_reconciliation(
        period.ledger,
        as_of=period.end,
        apps_registry=apps_registry,
    )
    subledger_variance_count = int(subledger_recon_report["failed_count"])
    checks.append({
        "key": "subledger_reconciliation_variances",
        "label": "Subledger-to-GL control account reconciliation variances",
        "status": "WARN" if subledger_variance_count else "PASS",
        "blocking": False,
        "count": subledger_variance_count,
    })

    blockers_count = prior_open_count + pending_count + draft_count + draft_reval_count + orphan_critical
    warnings_count = (
        orphan_warnings
        + missing_reval_count
        + provenance_exc_count
        + unposted_depr_count
        + unposted_amort_count
        + unfiled_vat_count
        + unposted_eosb_count
        + unposted_ecl_count
        + unposted_lease_count
        + unposted_dt_count
        + unreconciled_nrv_count
        + unreviewed_provisions_count
        + uncalculated_ct_count
        + unrecognized_rev_count
        + unassessed_impairment_count
        + unposted_borrowing_count
        + unamortized_grants_count
        + unvalued_inv_props_count
        + unassessed_hfs_count
        + unassessed_hedges_count
        + unvested_sbp_count
        + uncomputed_eps_count
        + unprocessed_assoc_count
        + unposted_bc_count
        + unvalued_ias19_count
        + unresolved_events_count
        + unvalued_bio_count
        + subledger_variance_count
    )

    if blockers_count > 0:
        overall_status = "BLOCKED"
    elif warnings_count > 0:
        overall_status = "WARNINGS"
    else:
        overall_status = "READY"

    return {
        "period": {
            "id": period.id,
            "start": period.start.isoformat(),
            "end": period.end.isoformat(),
            "closed_at": period.closed_at.isoformat() if period.closed_at else None,
        },
        "ledger_activated": bool(period.ledger.activated_at),
        "status": overall_status,
        "can_close": bool(period.ledger.activated_at) and blockers_count == 0 and period.closed_at is None,
        "blockers_count": blockers_count,
        "warnings_count": warnings_count,
        "checks": checks,
        "details": {
            "prior_open_periods": prior_open_sample,
            "unposted_fx_revaluation": draft_reval_sample,
            "pending_postings": pending_sample,
            "draft_entries": draft_sample,
            "orphan_fx": {
                "status": orphan_report["status"],
                "critical_errors_count": orphan_critical,
                "review_warnings_count": orphan_warnings,
                "account_orphans": orphan_report["account_orphans"][:20],
                "document_orphans": orphan_report["document_orphans"][:20],
                "unbalanced_entries": orphan_report["unbalanced_entries"][:20],
                "review_warnings": orphan_report["review_warnings"][:20],
            },
            "provenance_exceptions": provenance_report["exceptions"][:20],
            "unposted_period_depreciation": unposted_depr_sample,
            "unposted_period_amortization": unposted_amort_sample,
            "unfiled_period_vat_return": {"vat_lines_count": vat_activity_count, "filed_return_exists": filed_vat_exists},
            "unposted_period_eosb": {"active_employees_count": active_emp_count, "posted_run_exists": posted_eosb_exists},
            "unposted_period_ecl": {
                "gross_receivables_base": ecl_preview["gross_receivables_base"],
                "required_allowance_base": ecl_preview["required_allowance_base"],
                "posted_run_exists": bool(ecl_existing and ecl_existing["status"] == "posted"),
            },
            "unposted_period_leases": {
                "unposted_installments_count": unposted_lease_count,
            },
            "unposted_period_deferred_tax": {
                "active_items_count": active_dt_items,
                "posted_run_exists": posted_dt_run,
            },
            "unreconciled_inventory_nrv": {
                "open_cost_layers_count": open_layers_count,
                "posted_run_exists": posted_nrv_run,
            },
            "unreviewed_period_provisions": {
                "unreviewed_cases_count": unreviewed_cases_count,
                "expired_warranties_count": expired_warranties_count,
            },
            "uncalculated_corporate_tax": {
                "period_gl_activity_count": period_gl_activity_count,
                "posted_return_exists": posted_ct_return,
            },
            "unrecognized_contract_revenue": {
                "active_contracts_count": active_contracts_count,
                "posted_run_exists": posted_rev_run,
            },
            "unassessed_asset_impairment": {
                "indicated_cgus_count": indicated_cgus_count,
                "posted_run_exists": posted_imp_run,
            },
            "unposted_borrowing_capitalization": {
                "active_qual_assets_count": active_qual_assets_count,
                "posted_run_exists": posted_borrowing_run,
            },
            "unamortized_government_grants": {
                "active_grants_count": active_grants_count,
                "posted_run_exists": posted_grant_run,
            },
            "unvalued_investment_properties": {
                "active_inv_props_count": active_inv_props_count,
                "posted_run_exists": posted_inv_prop_run,
            },
            "unassessed_held_for_sale_assets": {
                "active_hfs_count": active_hfs_count,
                "posted_run_exists": posted_hfs_run,
            },
            "unassessed_hedge_instruments": {
                "active_hedges_count": active_hedges_count,
                "posted_run_exists": posted_hedge_run,
            },
            "unvested_share_based_payments": {
                "active_sbp_count": active_sbp_count,
                "posted_run_exists": posted_sbp_run,
            },
            "subledger_reconciliation_variances": {
                "status": subledger_recon_report["status"],
                "failed_count": subledger_variance_count,
                "failures": subledger_recon_report["failures"][:20],
            },
            "uncomputed_earnings_per_share": {
                "active_shares_count": active_shares_count,
                "posted_run_exists": posted_eps_run,
            },
        },
    }
