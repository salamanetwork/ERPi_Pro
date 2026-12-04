import json
from django.core.management.base import BaseCommand
from accounting.prepayment_audit import audit_and_repair_prepayments


class Command(BaseCommand):
    help = "Audit (and optionally --repair) historical prepayment allocations against actual posted applications."

    def add_arguments(self, parser):
        parser.add_argument(
            "--repair",
            action="store_true",
            help="Safely repair historical discrepancies where no subsequent cash refund exists.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Emit machine-readable JSON output.",
        )

    def handle(self, *args, **options):
        repair = bool(options["repair"])
        report = audit_and_repair_prepayments(repair=repair)

        if options["as_json"]:
            self.stdout.write(json.dumps(report, indent=2, ensure_ascii=False))
            return

        mode = "REPAIR" if repair else "READ-ONLY AUDIT"
        self.stdout.write(self.style.NOTICE(f"=== Prepayment Allocation Audit ({mode}) ==="))
        for domain in ("ap", "ar"):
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
