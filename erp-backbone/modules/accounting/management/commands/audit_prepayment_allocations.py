import json
from django.core.management.base import BaseCommand, CommandError
from accounting.prepayment_audit import DEFAULT_BATCH_SIZE, audit_and_repair_prepayments


class Command(BaseCommand):
    help = "Audit (and optionally --repair) historical prepayment allocations against actual posted applications."

    def add_arguments(self, parser):
        parser.add_argument(
            "--repair",
            action="store_true",
            help="Safely repair historical discrepancies where no subsequent cash refund exists.",
        )
        parser.add_argument(
            "--site-id",
            type=int,
            default=None,
            help="Filter audit/repair to a single Site by numeric ID.",
        )
        parser.add_argument(
            "--site-name",
            type=str,
            default=None,
            help="Filter audit/repair to a single Site by exact case-insensitive name.",
        )
        parser.add_argument(
            "--site",
            type=str,
            default=None,
            help="Deprecated alias for --site-id / --site-name (rejects empty values).",
        )
        parser.add_argument(
            "--all-sites",
            action="store_true",
            help="Explicitly authorize cross-site execution when running --repair without a site filter.",
        )
        parser.add_argument(
            "--domain",
            type=str,
            choices=("all", "ap", "ar"),
            default="all",
            help="Restrict audit/repair to 'ap', 'ar', or 'all' (default: all).",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=DEFAULT_BATCH_SIZE,
            help=f"Number of parent prepayments locked per atomic batch (default: {DEFAULT_BATCH_SIZE}).",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Emit machine-readable JSON output.",
        )

    def handle(self, *args, **options):
        repair = bool(options["repair"])
        try:
            report = audit_and_repair_prepayments(
                repair=repair,
                site=options["site"],
                site_id=options["site_id"],
                site_name=options["site_name"],
                all_sites=bool(options["all_sites"]),
                require_explicit_scope=True,
                domain=options["domain"],
                batch_size=options["batch_size"],
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        if options["as_json"]:
            self.stdout.write(json.dumps(report, indent=2, ensure_ascii=False))
            return

        mode = "REPAIR" if repair else "READ-ONLY AUDIT"
        meta = report["meta"]
        scope = f"site={meta['site_id'] or 'ALL'} domain={meta['domain']} batch_size={meta['batch_size']}"
        self.stdout.write(self.style.NOTICE(f"=== Prepayment Allocation Audit ({mode} | {scope}) ==="))
        domains = ("ap", "ar") if meta["domain"] == "all" else (meta["domain"],)
        for domain in domains:
            sec = report[domain]
            self.stdout.write(
                f"[{domain.upper()}] checked={sec['checked']} "
                f"discrepancies={len(sec['discrepancies'])} "
                f"repaired={sec['repaired']} "
                f"manual_review={len(sec['manual_review'])}"
            )
            for d in sec["discrepancies"]:
                self.stdout.write(
                    f"  - alloc#{d['allocation_id']} prepay={d['prepayment_id']} inv={d['invoice_id']}: "
                    f"stored=({d['stored_consumed_tx']}, {d['stored_status']}) -> "
                    f"actual=({d['actual_applied_tx']}, {d['expected_status']}) / alloc={d['allocated_tx']}"
                )
            for m in sec["manual_review"]:
                self.stdout.write(
                    self.style.WARNING(
                        f"  ! MANUAL REVIEW alloc#{m['allocation_id']} prepay={m['prepayment_id']}: {m['reason']}"
                    )
                )
