import json

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError

from accounting.prepayment_audit import build_carrying_provenance_report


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
        payload = build_carrying_provenance_report(
            apps,
            site=options.get("site"),
            site_id=options.get("site_id"),
            site_name=options.get("site_name"),
        )
        counts = payload["summary"]
        exceptions = payload["exceptions"]

        if options["json"]:
            self.stdout.write(json.dumps(payload, indent=2))
        else:
            self.stdout.write(f"=== Carrying Amount Provenance Audit ({payload['status']}) ===")
            self.stdout.write(f"Total Applications       : {payload['total_applications']}")
            self.stdout.write(f"- direct_gl_line         : {counts['direct_gl_line']}")
            self.stdout.write(f"- proportional_allocation: {counts['proportional_allocation']}")
            self.stdout.write(f"- ambiguous_gl_lines     : {counts['ambiguous_gl_lines']}")
            self.stdout.write(f"- recomputed_fallback    : {counts['recomputed_fallback']}")
            self.stdout.write(f"Exceptions Count         : {len(exceptions)}")

        if options["fail_on_exceptions"] and exceptions:
            raise CommandError(f"Carrying amount provenance audit found {len(exceptions)} exception(s).")
