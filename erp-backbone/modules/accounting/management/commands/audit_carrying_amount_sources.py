import json
from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError

from accounting.prepayment_audit import _resolve_site_filter

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val: Decimal) -> Decimal:
    return (val or ZERO).quantize(Q2, rounding=ROUND_HALF_UP)


class Command(BaseCommand):
    help = (
        "Classify and report the provenance of SupplierPrepaymentApplication.prepayment_carrying_amount "
        "(direct GL line, proportional multi-invoice allocation, ambiguous GL lines, or recomputed fallback) "
        "using low-memory entry-by-entry streaming."
    )

    def add_arguments(self, parser):
        parser.add_argument("--site", type=str, default=None, help="Filter by site ID or exact site name.")
        parser.add_argument("--site-id", type=str, default=None, help="Filter by numeric site ID.")
        parser.add_argument("--site-name", type=str, default=None, help="Filter by exact site name.")
        parser.add_argument("--json", action="store_true", help="Output structured JSON report.")
        parser.add_argument(
            "--fail-on-exceptions",
            action="store_true",
            help="Exit with CommandError if ambiguous GL lines or recomputed fallbacks exist.",
        )

    def handle(self, *args, **options):
        SupplierPrepaymentApplication = apps.get_model("accounting", "SupplierPrepaymentApplication")
        Line = apps.get_model("accounting", "Line")

        site_id = _resolve_site_filter(
            apps,
            site=options.get("site"),
            site_id=options.get("site_id"),
            site_name=options.get("site_name"),
        )

        qs = (
            SupplierPrepaymentApplication.objects.select_related("prepayment", "invoice", "entry")
            .order_by("entry_id", "id")
        )
        if site_id is not None:
            qs = qs.filter(prepayment__site_id=site_id)

        counts = {
            "direct_gl_line": 0,
            "proportional_allocation": 0,
            "ambiguous_gl_lines": 0,
            "recomputed_fallback": 0,
        }
        exceptions = []
        records = []

        # Stream entry-by-entry after deterministic (entry_id, id) ordering
        for entry_id, group_iter in groupby(qs.iterator(chunk_size=250), key=lambda a: a.entry_id):
            group = list(group_iter)
            credit_lines = list(
                Line.objects.filter(
                    entry_id=entry_id,
                    account__code="AP-PREPAY",
                    amount__lt=ZERO,
                ).order_by("id")
            )
            group_carrying_sum = _q2(sum((_q2(a.prepayment_carrying_amount) for a in group), ZERO))

            if len(credit_lines) > 1:
                classification = "ambiguous_gl_lines"
                gl_credit_total = _q2(sum((abs(_q2(ln.amount)) for ln in credit_lines), ZERO))
                exceptions.append(
                    {
                        "entry_id": entry_id,
                        "entry_number": f"JE-{entry_id:06d}",
                        "reason": "multiple_ap_prepay_credit_lines",
                        "candidate_line_ids": [ln.id for ln in credit_lines],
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

            for app_obj in group:
                counts[classification] += 1
                recomputed_val = _q2(app_obj.transaction_amount * app_obj.prepayment.exchange_rate)
                records.append(
                    {
                        "application_id": app_obj.id,
                        "entry_id": entry_id,
                        "entry_number": f"JE-{entry_id:06d}",
                        "prepayment_number": f"VP-{app_obj.prepayment_id:06d}",
                        "invoice_id": app_obj.invoice_id,
                        "transaction_amount": str(_q2(app_obj.transaction_amount)),
                        "invoice_base_amount": str(_q2(app_obj.amount)),
                        "carrying_amount": str(_q2(app_obj.prepayment_carrying_amount)),
                        "recomputed_reference": str(recomputed_val),
                        "source": classification,
                    }
                )

        total_applications = sum(counts.values())
        status = "CLEAN" if not exceptions else "EXCEPTIONS_FOUND"
        payload = {
            "status": status,
            "site_id": site_id,
            "total_applications": total_applications,
            "summary": counts,
            "exceptions_count": len(exceptions),
            "exceptions": exceptions,
            "records": records,
        }

        if options["json"]:
            self.stdout.write(json.dumps(payload, indent=2))
        else:
            self.stdout.write(f"=== Carrying Amount Provenance Audit ({status}) ===")
            self.stdout.write(f"Total Applications       : {total_applications}")
            self.stdout.write(f"- direct_gl_line         : {counts['direct_gl_line']}")
            self.stdout.write(f"- proportional_allocation: {counts['proportional_allocation']}")
            self.stdout.write(f"- ambiguous_gl_lines     : {counts['ambiguous_gl_lines']}")
            self.stdout.write(f"- recomputed_fallback    : {counts['recomputed_fallback']}")
            self.stdout.write(f"Exceptions Count         : {len(exceptions)}")

        if options["fail_on_exceptions"] and exceptions:
            raise CommandError(f"Carrying amount provenance audit found {len(exceptions)} exception(s).")
