from datetime import date
from decimal import Decimal
import json

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum, Q

from accounting.models import (
    Currency,
    Entry,
    FxRevaluationLine,
    Line,
    SupplierInvoice,
    SupplierPrepayment,
)
from accounting.services import convert_to_base

ZERO = Decimal("0.00")
FX_ADJUSTMENT_CODES = {
    "FX-REALIZED",
    "FX-UNREALIZED-GAIN",
    "FX-UNREALIZED-LOSS",
}


def _quantum_for(currency_code: str, cache: dict) -> Decimal:
    code = (currency_code or "AED").upper()
    if code not in cache:
        places = (
            Currency.objects.filter(code=code)
            .values_list("decimal_places", flat=True)
            .first()
        )
        if places is None:
            places = 2
        cache[code] = Decimal("10") ** (-int(places))
    return cache[code]



class Command(BaseCommand):
    help = (
        "Audit historical journal lines and closed FX documents for Orphan FX Balances "
        "(FC == 0 with non-zero base currency, offsetting document variances, or unbalanced entries)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--ledger",
            type=int,
            default=None,
            help="Filter audit to a specific ledger ID.",
        )
        parser.add_argument(
            "--as-of",
            type=str,
            default=None,
            help="Cutoff posting date (YYYY-MM-DD) for period-close auditing.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            help="Output structured JSON report.",
        )
        parser.add_argument(
            "--fail-on-orphan",
            action="store_true",
            help="Exit with non-zero status code if critical FX errors (or review warnings with --strict) are detected.",
        )
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Treat review warnings (base-only adjustments) as blocking errors when used with --fail-on-orphan.",
        )

    def _audit_ap_documents(self, as_of: date | None, q_cache: dict) -> list[dict]:
        orphans = []
        inv_qs = SupplierInvoice.objects.select_related("supplier", "site", "entry").filter(
            status="posted",
            entry__isnull=False,
        )
        if as_of is not None:
            inv_qs = inv_qs.filter(entry__date__lte=as_of)

        for inv in inv_qs:
            ledger_curr = inv.entry.ledger.currency
            if not inv.currency or inv.currency == ledger_curr:
                continue
            tx_q = _quantum_for(inv.currency, q_cache)
            base_q = _quantum_for(ledger_curr, q_cache)

            settle_qs = inv.allocations.filter(settlement__entry__isnull=False)
            prepay_qs = inv.prepayment_applications.filter(entry__isnull=False)
            if as_of is not None:
                settle_qs = settle_qs.filter(settlement__entry__date__lte=as_of)
                prepay_qs = prepay_qs.filter(entry__date__lte=as_of)

            settled_tx = settle_qs.aggregate(v=Sum("transaction_amount"))["v"] or ZERO
            settled_base = settle_qs.aggregate(v=Sum("amount"))["v"] or ZERO
            prepay_tx = prepay_qs.aggregate(v=Sum("transaction_amount"))["v"] or ZERO
            prepay_base = prepay_qs.aggregate(v=Sum("amount"))["v"] or ZERO

            # Include active (non-reversed) unrealized revaluation deltas up to as_of
            reval_delta = ZERO
            reval_qs = FxRevaluationLine.objects.filter(source_kind="ap_invoice", source_id=inv.pk, run__entry__isnull=False)
            if as_of is not None:
                reval_qs = reval_qs.filter(run__as_of_date__lte=as_of)
            for rline in reval_qs.select_related("run", "run__reversal_entry"):
                rev = rline.run.reversal_entry
                if rev is None or (as_of is not None and rev.date > as_of):
                    reval_delta += rline.unrealized_fx_diff

            open_tx = (inv.transaction_total - settled_tx - prepay_tx).quantize(tx_q)
            open_base = (inv.total + reval_delta - settled_base - prepay_base).quantize(base_q)

            if (open_tx == ZERO and open_base != ZERO) or (open_tx != ZERO and open_base == ZERO):
                orphans.append(
                    {
                        "module": "AP",
                        "document_type": "supplier_invoice",
                        "document_id": inv.pk,
                        "document_number": inv.document_number,
                        "site_id": inv.site_id,
                        "party_type": "supplier",
                        "party_id": inv.supplier_id,
                        "party_name": inv.supplier.name,
                        "currency": inv.currency,
                        "base_currency": ledger_curr,
                        "open_transaction_amount": str(open_tx),
                        "open_base_amount": str(open_base),
                    }
                )


        # Also check closed/fully consumed supplier prepayments
        prep_qs = SupplierPrepayment.objects.select_related("supplier", "site", "entry").filter(
            entry__isnull=False,
            reversed_entry__isnull=True,
        )
        if as_of is not None:
            prep_qs = prep_qs.filter(entry__date__lte=as_of)

        for dep in prep_qs:
            ledger_curr = dep.entry.ledger.currency
            if not dep.currency or dep.currency == ledger_curr:
                continue
            tx_q = _quantum_for(dep.currency, q_cache)
            base_q = _quantum_for(ledger_curr, q_cache)

            app_qs = dep.applications.filter(entry__isnull=False)
            ref_qs = dep.refunds.filter(entry__isnull=False)
            if as_of is not None:
                app_qs = app_qs.filter(entry__date__lte=as_of)
                ref_qs = ref_qs.filter(entry__date__lte=as_of)

            app_tx = app_qs.aggregate(v=Sum("transaction_amount"))["v"] or ZERO
            app_carrying_base = sum(
                (
                    (a.prepayment_carrying_amount if a.prepayment_carrying_amount else convert_to_base(a.transaction_amount, dep.exchange_rate))
                    for a in app_qs
                ),
                ZERO,
            )
            ref_tx = ref_qs.aggregate(v=Sum("transaction_amount"))["v"] or ZERO
            ref_carrying_base = sum(
                (
                    (r.prepayment_carrying_amount if r.prepayment_carrying_amount else convert_to_base(r.transaction_amount, dep.exchange_rate))
                    for r in ref_qs
                ),
                ZERO,
            )

            # Three-way reconciliation:
            # 1) Sub-ledger carrying balance: dep.amount - app_carrying_base - ref_carrying_base
            # 2) GL AP-PREPAY net balance across dep.entry + application entries + refund entries + linked fx_adjustment entries
            # 3) Entry-grouped counterpart parity (non-canceling per-entry drift list)
            FxAdjustmentLink = apps.get_model("accounting", "FxAdjustmentLink")

            related_entry_ids = {dep.entry_id}
            app_list = list(app_qs)
            ref_list = list(ref_qs)
            app_ids = [a.id for a in app_list]
            ref_ids = [r.id for r in ref_list]
            related_entry_ids.update(a.entry_id for a in app_list)
            related_entry_ids.update(r.entry_id for r in ref_list)

            # Resolve explicit fx_adjustment links first, then legacy unlinked description fallback
            explicit_links_qs = FxAdjustmentLink.objects.select_related("entry").filter(
                entry__ledger_id=dep.entry.ledger_id,
                entry__kind="fx_adjustment",
            ).filter(
                Q(supplier_prepayment_id=dep.id)
                | Q(supplier_prepayment_application_id__in=app_ids)
                | Q(supplier_prepayment_refund_id__in=ref_ids)
            )
            if as_of is not None:
                explicit_links_qs = explicit_links_qs.filter(entry__date__lte=as_of)

            explicit_links = list(explicit_links_qs)
            explicit_adj_entry_ids = {lnk.entry_id for lnk in explicit_links}
            adj_by_app_id: dict[int, set[int]] = {}
            adj_by_ref_id: dict[int, set[int]] = {}
            prepay_level_adj_ids: set[int] = set()
            for lnk in explicit_links:
                if lnk.supplier_prepayment_application_id:
                    adj_by_app_id.setdefault(lnk.supplier_prepayment_application_id, set()).add(lnk.entry_id)
                elif lnk.supplier_prepayment_refund_id:
                    adj_by_ref_id.setdefault(lnk.supplier_prepayment_refund_id, set()).add(lnk.entry_id)
                elif lnk.supplier_prepayment_id:
                    prepay_level_adj_ids.add(lnk.entry_id)

            legacy_adj_qs = Entry.objects.filter(
                ledger_id=dep.entry.ledger_id,
                kind="fx_adjustment",
                description__contains=dep.document_number,
                fx_adjustment_link__isnull=True,
            )
            if as_of is not None:
                legacy_adj_qs = legacy_adj_qs.filter(date__lte=as_of)
            legacy_adj_ids = set(legacy_adj_qs.values_list("id", flat=True))

            all_adj_entry_ids = explicit_adj_entry_ids | legacy_adj_ids
            related_entry_ids.update(all_adj_entry_ids)

            gl_prepay_net = (
                Line.objects.filter(entry_id__in=related_entry_ids, account__code="AP-PREPAY")
                .aggregate(v=Sum("amount"))["v"]
                or ZERO
            ).quantize(base_q)

            open_tx = (dep.transaction_amount - app_tx - ref_tx).quantize(tx_q)
            open_base = (dep.amount - app_carrying_base - ref_carrying_base).quantize(base_q)
            three_way_gl_drift = (gl_prepay_net - open_base).quantize(base_q)

            # Group expected FX by entry_id so multi-invoice entries are compared once per entry
            counterpart_drift_entries = []
            app_expected_by_entry: dict[int, Decimal] = {}
            app_adj_entries_by_entry: dict[int, set[int]] = {}
            for a in app_list:
                c_amt = a.prepayment_carrying_amount if a.prepayment_carrying_amount else convert_to_base(a.transaction_amount, dep.exchange_rate)
                exp = (c_amt - a.amount).quantize(base_q)
                app_expected_by_entry[a.entry_id] = (app_expected_by_entry.get(a.entry_id, ZERO) + exp).quantize(base_q)
                if a.id in adj_by_app_id:
                    app_adj_entries_by_entry.setdefault(a.entry_id, set()).update(adj_by_app_id[a.id])

            for entry_id, expected_fx in sorted(app_expected_by_entry.items()):
                check_entry_ids = {entry_id} | app_adj_entries_by_entry.get(entry_id, set())
                fx_posted = (
                    Line.objects.filter(entry_id__in=check_entry_ids, account__code="FX-REALIZED")
                    .aggregate(v=Sum("amount"))["v"]
                    or ZERO
                ).quantize(base_q)
                drift = (fx_posted - expected_fx).quantize(base_q)
                if drift != ZERO:
                    counterpart_drift_entries.append(
                        {
                            "scope": "application_entry",
                            "entry_id": entry_id,
                            "expected_fx": str(expected_fx),
                            "posted_fx": str(fx_posted),
                            "drift": str(drift),
                        }
                    )

            ref_expected_by_entry: dict[int, Decimal] = {}
            ref_adj_entries_by_entry: dict[int, set[int]] = {}
            for r in ref_list:
                c_amt = r.prepayment_carrying_amount if r.prepayment_carrying_amount else convert_to_base(r.transaction_amount, dep.exchange_rate)
                exp = (c_amt - r.amount).quantize(base_q)
                ref_expected_by_entry[r.entry_id] = (ref_expected_by_entry.get(r.entry_id, ZERO) + exp).quantize(base_q)
                if r.id in adj_by_ref_id:
                    ref_adj_entries_by_entry.setdefault(r.entry_id, set()).update(adj_by_ref_id[r.id])
                elif legacy_adj_ids and len(ref_list) == 1:
                    ref_adj_entries_by_entry.setdefault(r.entry_id, set()).update(legacy_adj_ids)

            for entry_id, expected_fx in sorted(ref_expected_by_entry.items()):
                check_entry_ids = {entry_id} | ref_adj_entries_by_entry.get(entry_id, set())
                fx_posted = (
                    Line.objects.filter(entry_id__in=check_entry_ids, account__code="FX-REALIZED")
                    .aggregate(v=Sum("amount"))["v"]
                    or ZERO
                ).quantize(base_q)
                drift = (fx_posted - expected_fx).quantize(base_q)
                if drift != ZERO:
                    counterpart_drift_entries.append(
                        {
                            "scope": "refund_entry",
                            "entry_id": entry_id,
                            "expected_fx": str(expected_fx),
                            "posted_fx": str(fx_posted),
                            "drift": str(drift),
                        }
                    )

            # Prepayment-level or multi-refund legacy adjustments check
            unassigned_prepay_adj_ids = prepay_level_adj_ids | (legacy_adj_ids if len(ref_list) != 1 else set())
            if unassigned_prepay_adj_ids:
                adj_fx_posted = (
                    Line.objects.filter(entry_id__in=unassigned_prepay_adj_ids, account__code="FX-REALIZED")
                    .aggregate(v=Sum("amount"))["v"]
                    or ZERO
                ).quantize(base_q)
                adj_ap_posted = (
                    Line.objects.filter(entry_id__in=unassigned_prepay_adj_ids, account__code="AP-PREPAY")
                    .aggregate(v=Sum("amount"))["v"]
                    or ZERO
                ).quantize(base_q)
                if (adj_fx_posted + adj_ap_posted).quantize(base_q) != ZERO:
                    counterpart_drift_entries.append(
                        {
                            "scope": "prepayment_adjustment",
                            "entry_ids": sorted(unassigned_prepay_adj_ids),
                            "drift": str((adj_fx_posted + adj_ap_posted).quantize(base_q)),
                        }
                    )

            counterpart_drift = sum((Decimal(item["drift"]) for item in counterpart_drift_entries), ZERO).quantize(base_q)
            counterpart_abs_drift = sum((abs(Decimal(item["drift"])) for item in counterpart_drift_entries), ZERO).quantize(base_q)

            has_orphan = (open_tx == ZERO and open_base != ZERO) or (open_tx != ZERO and open_base == ZERO)
            has_three_way_drift = (three_way_gl_drift != ZERO) or bool(counterpart_drift_entries)
            if has_orphan or has_three_way_drift:
                orphans.append(
                    {
                        "module": "AP",
                        "document_type": "supplier_prepayment",
                        "document_id": dep.pk,
                        "document_number": dep.document_number,
                        "site_id": dep.site_id,
                        "party_type": "supplier",
                        "party_id": dep.supplier_id,
                        "party_name": dep.supplier.name,
                        "currency": dep.currency,
                        "base_currency": ledger_curr,
                        "open_transaction_amount": str(open_tx),
                        "open_base_amount": str(open_base),
                        "gl_ap_prepay_balance": str(gl_prepay_net),
                        "three_way_gl_drift": str(three_way_gl_drift),
                        "counterpart_fx_drift": str(counterpart_drift),
                        "counterpart_abs_fx_drift": str(counterpart_abs_drift),
                        "counterpart_drift_entries": counterpart_drift_entries,
                    }
                )
        return orphans

    def _audit_ar_documents(self, as_of: date | None, q_cache: dict) -> list[dict]:
        if not apps.is_installed("sales"):
            return []
        Document = apps.get_model("sales", "Document")
        FxRevaluationLine = apps.get_model("accounting", "FxRevaluationLine")

        orphans = []
        inv_qs = Document.objects.select_related("customer", "site", "postingevent__posting__entry").filter(
            kind="invoice",
            postingevent__posting__state="posted",
            postingevent__posting__entry__isnull=False,
        )
        if as_of is not None:
            inv_qs = inv_qs.filter(postingevent__posting__entry__date__lte=as_of)


        for inv in inv_qs:
            entry = inv.postingevent.posting.entry
            ledger_curr = entry.ledger.currency
            if not inv.currency or inv.currency == ledger_curr:
                continue
            tx_q = _quantum_for(inv.currency, q_cache)
            base_q = _quantum_for(ledger_curr, q_cache)

            ar_line = (
                entry.lines.filter(account__code="SALES-AR")
                .aggregate(base_v=Sum("amount"), tx_v=Sum("transaction_amount"))
            )
            inv_base_total = ar_line["base_v"] or ZERO
            inv_tx_total = ar_line["tx_v"] or inv.amount

            settled_tx = ZERO
            settled_base = ZERO
            adj_qs = Document.objects.select_related("postingevent__posting__entry").filter(
                customer_id=inv.customer_id,
                site_id=inv.site_id,
                kind__in=("credit", "receipt", "prepay_apply"),
                postingevent__posting__state="posted",
                postingevent__posting__entry__isnull=False,
            )
            if as_of is not None:
                adj_qs = adj_qs.filter(postingevent__posting__entry__date__lte=as_of)

            for adj in adj_qs:
                if adj.kind == "credit" and adj.source_id == inv.pk:
                    settled_tx += adj.amount
                    snap = adj.snapshot or {}
                    if "ar_credit_base" in snap:
                        settled_base += Decimal(str(snap["ar_credit_base"]))
                    else:
                        settled_base += convert_to_base(adj.amount, inv.exchange_rate or Decimal("1"))
                elif adj.kind in ("receipt", "prepay_apply"):
                    for ln in adj.lines:
                        if int(ln["invoice_id"]) == inv.pk:
                            p_tx = Decimal(str(ln["amount"]))
                            settled_tx += p_tx
                            if "ar_base_amount" in ln:
                                settled_base += Decimal(str(ln["ar_base_amount"]))
                            else:
                                settled_base += convert_to_base(p_tx, inv.exchange_rate or Decimal("1"))

            reval_delta = ZERO
            reval_qs = FxRevaluationLine.objects.filter(
                source_kind="ar_invoice",
                source_id=inv.pk,
                run__entry__isnull=False,
            )
            if as_of is not None:
                reval_qs = reval_qs.filter(run__as_of_date__lte=as_of)
            for rline in reval_qs.select_related("run", "run__reversal_entry"):
                rev = rline.run.reversal_entry
                if rev is None or (as_of is not None and rev.date > as_of):
                    reval_delta += rline.unrealized_fx_diff

            open_tx = (inv_tx_total - settled_tx).quantize(tx_q)
            open_base = (inv_base_total + reval_delta - settled_base).quantize(base_q)

            if (open_tx == ZERO and open_base != ZERO) or (open_tx != ZERO and open_base == ZERO):
                orphans.append(
                    {
                        "module": "AR",
                        "document_type": "sales_invoice",
                        "document_id": inv.pk,
                        "document_number": inv.number,
                        "site_id": inv.site_id,
                        "party_type": "customer",
                        "party_id": inv.customer_id,
                        "party_name": inv.customer.name,
                        "currency": inv.currency,
                        "base_currency": ledger_curr,
                        "open_transaction_amount": str(open_tx),
                        "open_base_amount": str(open_base),
                    }
                )
        return orphans


    def handle(self, *args, **options):
        ledger_id = options["ledger"]
        as_of_raw = options["as_of"]
        as_json = options["json"]
        fail_on_orphan = options["fail_on_orphan"]
        strict = options["strict"]

        as_of = None
        if as_of_raw:
            try:
                as_of = date.fromisoformat(as_of_raw)
            except ValueError as exc:
                raise CommandError(f"Invalid --as-of date '{as_of_raw}'. Expected YYYY-MM-DD.") from exc

        q_cache: dict[str, Decimal] = {}
        line_qs = Line.objects.select_related("account", "account__ledger", "entry")
        entry_qs = Entry.objects.select_related("ledger")

        if ledger_id is not None:
            line_qs = line_qs.filter(account__ledger_id=ledger_id)
            entry_qs = entry_qs.filter(ledger_id=ledger_id)
        if as_of is not None:
            line_qs = line_qs.filter(entry__date__lte=as_of)
            entry_qs = entry_qs.filter(date__lte=as_of)

        # 1. CRITICAL: Account-level Zero-Orphan Invariant (grouped by Ledger, Account, Entry Currency)
        account_rows = (
            line_qs.exclude(account__code__in=FX_ADJUSTMENT_CODES)
            .values(
                "account__ledger_id",
                "account__ledger__currency",
                "account__code",
                "account__name",
                "entry__currency",
            )
            .annotate(
                net_base=Sum("amount"),
                net_tx=Sum("transaction_amount"),
            )
            .order_by("account__ledger_id", "account__code", "entry__currency")
        )

        account_orphans = []
        for row in account_rows:
            base_curr = row["account__ledger__currency"]
            tx_curr = row["entry__currency"] or base_curr
            if tx_curr == base_curr:
                continue

            base_q = _quantum_for(base_curr, q_cache)
            tx_q = _quantum_for(tx_curr, q_cache)
            net_base = (row["net_base"] or ZERO).quantize(base_q)
            net_tx = (row["net_tx"] or ZERO).quantize(tx_q)

            if (net_tx == ZERO and net_base != ZERO) or (net_tx != ZERO and net_base == ZERO):
                account_orphans.append(
                    {
                        "ledger_id": row["account__ledger_id"],
                        "account_code": row["account__code"],
                        "account_name": row["account__name"],
                        "currency": tx_curr,
                        "base_currency": base_curr,
                        "net_transaction_amount": str(net_tx),
                        "net_base_amount": str(net_base),
                    }
                )

        # 2. CRITICAL: Entry-level base balance check (every entry must sum to 0 in base currency)
        unbalanced_entries = []
        entry_totals = (
            entry_qs.annotate(base_sum=Sum("lines__amount"))
            .exclude(base_sum=ZERO)
            .values("id", "ledger_id", "ledger__currency", "date", "posted_at", "description", "base_sum")
        )
        for ent in entry_totals:
            base_q = _quantum_for(ent["ledger__currency"], q_cache)
            base_sum = (ent["base_sum"] or ZERO).quantize(base_q)
            if base_sum != ZERO:
                unbalanced_entries.append(
                    {
                        "entry_id": ent["id"],
                        "ledger_id": ent["ledger_id"],

                        "date": str(ent["date"]),
                        "posted_at": str(ent["posted_at"]),
                        "description": ent["description"],
                        "base_imbalance": str(base_sum),
                    }
                )

        # 3. CRITICAL: Document-level reconciliation (detects offsetting +30 / -30 closed document orphans)
        document_orphans = self._audit_ap_documents(as_of, q_cache) + self._audit_ar_documents(as_of, q_cache)
        if ledger_id is not None:
            # Filter document orphans by ledger if requested
            ledger_entry_ids = set(entry_qs.values_list("id", flat=True))
            filtered_docs = []
            for item in document_orphans:
                if item["document_type"] == "supplier_invoice":
                    eid = SupplierInvoice.objects.filter(pk=item["document_id"]).values_list("entry_id", flat=True).first()
                elif item["document_type"] == "supplier_prepayment":
                    eid = SupplierPrepayment.objects.filter(pk=item["document_id"]).values_list("entry_id", flat=True).first()
                else:
                    Document = apps.get_model("sales", "Document")
                    eid = Document.objects.filter(pk=item["document_id"]).values_list("postingevent__posting__entry_id", flat=True).first()
                if eid in ledger_entry_ids:
                    filtered_docs.append(item)
            document_orphans = filtered_docs

        # 4. REVIEW WARNINGS: Base-only adjustments on non-FX-adjustment accounts (e.g., revaluation lines)
        review_warnings = []
        base_only_lines = (
            line_qs.exclude(account__code__in=FX_ADJUSTMENT_CODES)
            .exclude(entry__kind="fx_adjustment")
            .filter(transaction_amount=ZERO)
            .exclude(amount=ZERO)
            .exclude(entry__currency__isnull=True)
            .exclude(entry__currency="")
        )
        for ln in base_only_lines:
            base_curr = ln.account.ledger.currency
            if ln.entry.currency != base_curr:
                base_q = _quantum_for(base_curr, q_cache)
                q_amt = ln.amount.quantize(base_q)
                if q_amt == ZERO:
                    continue
                review_warnings.append(
                    {
                        "line_id": ln.id,
                        "entry_id": ln.entry_id,
                        "entry_date": str(ln.entry.date),
                        "source_type": ln.entry.kind,
                        "ledger_id": ln.account.ledger_id,
                        "account_code": ln.account.code,
                        "currency": ln.entry.currency,
                        "transaction_amount": str(ln.transaction_amount),
                        "base_amount": str(q_amt),
                        "classification": "base_only_adjustment",
                    }
                )

        has_critical = bool(account_orphans or unbalanced_entries or document_orphans)
        has_warnings = bool(review_warnings)
        if has_critical:
            status = "CRITICAL_ERRORS"
        elif has_warnings:
            status = "REVIEW_REQUIRED"
        else:
            status = "CLEAN"


        report = {
            "status": status,
            "as_of": as_of.isoformat() if as_of else None,
            "critical_errors_count": len(account_orphans) + len(unbalanced_entries) + len(document_orphans),
            "review_warnings_count": len(review_warnings),
            "account_orphans_count": len(account_orphans),
            "document_orphans_count": len(document_orphans),
            "unbalanced_entries_count": len(unbalanced_entries),
            "suspicious_fx_lines_count": len(review_warnings),
            "account_orphans": account_orphans,
            "document_orphans": document_orphans,
            "unbalanced_entries": unbalanced_entries,
            "review_warnings": review_warnings,
            "suspicious_fx_lines": review_warnings,
        }

        if as_json:
            self.stdout.write(json.dumps(report, indent=2))
        else:
            as_of_label = f" as of {report['as_of']}" if report["as_of"] else ""
            self.stdout.write(f"=== ERPi Pro Orphan FX Audit ({report['status']}{as_of_label}) ===")
            self.stdout.write(f"Critical Errors      : {report['critical_errors_count']}")
            self.stdout.write(f"  - Account Orphans  : {report['account_orphans_count']}")
            self.stdout.write(f"  - Document Orphans : {report['document_orphans_count']}")
            self.stdout.write(f"  - Unbalanced Entry : {report['unbalanced_entries_count']}")
            self.stdout.write(f"Review Warnings      : {report['review_warnings_count']}")
            for item in account_orphans:
                self.stdout.write(
                    self.style.ERROR(
                        f"  [CRITICAL:ACCOUNT] Ledger #{item['ledger_id']} | {item['account_code']} ({item['account_name']}): "
                        f"{item['net_transaction_amount']} {item['currency']} vs "
                        f"{item['net_base_amount']} {item['base_currency']}"
                    )
                )
            for doc_item in document_orphans:
                self.stdout.write(
                    self.style.ERROR(
                        f"  [CRITICAL:DOCUMENT] {doc_item['module']} {doc_item['document_number']} ({doc_item['party_name']}): "
                        f"open_tx={doc_item['open_transaction_amount']} {doc_item['currency']}, "
                        f"open_base={doc_item['open_base_amount']} {doc_item['base_currency']}"
                    )
                )
            for ent in unbalanced_entries:
                self.stdout.write(
                    self.style.ERROR(
                        f"  [CRITICAL:UNBALANCED] Entry #{ent['entry_id']} (Ledger #{ent['ledger_id']}, {ent['date']}): "
                        f"imbalance = {ent['base_imbalance']}"
                    )
                )
            for warn in review_warnings:
                self.stdout.write(
                    self.style.WARNING(
                        f"  [REVIEW:BASE_ONLY] Entry #{warn['entry_id']} ({warn['source_type']}, {warn['entry_date']}) | "
                        f"{warn['account_code']}: 0.00 {warn['currency']} vs {warn['base_amount']}"
                    )
                )

        if fail_on_orphan and (has_critical or (strict and has_warnings)):
            raise CommandError(
                f"Orphan FX audit failed ({status}): "
                f"{len(account_orphans)} account orphans, "
                f"{len(document_orphans)} document orphans, "
                f"{len(unbalanced_entries)} unbalanced entries, "
                f"{len(review_warnings)} review warnings."
            )
