from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.utils.dateparse import parse_date

from accounting.models import Ledger
from accounting.subledger_reconciliation import DEFAULT_TOLERANCE, run_subledger_reconciliation


class Command(BaseCommand):
    help = "Audit Subledger-to-GL reconciliation invariants across all 10 financial domains."

    def add_arguments(self, parser):
        parser.add_argument("--ledger-id", type=int, default=None, help="Target Ledger ID (defaults to primary ledger).")
        parser.add_argument("--as-of", type=str, default=None, help="As-of date YYYY-MM-DD.")
        parser.add_argument("--site-id", type=int, default=None, help="Optional site ID filter.")
        parser.add_argument(
            "--domain",
            type=str,
            default="all",
            help="Domain filter: all, ar, ap, inventory, fixed_assets, eosb, bank_cash, associate_investments, dividend_receivable, sales_revenue, sales_vat_output.",
        )
        parser.add_argument(
            "--tolerance",
            type=str,
            default=str(DEFAULT_TOLERANCE),
            help="Allowed base-currency rounding tolerance (default: 0.01).",
        )
        parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON output.")
        parser.add_argument(
            "--fail-on-variance",
            action="store_true",
            help="Exit with CommandError if any subledger-to-GL variance exceeds tolerance.",
        )

    def handle(self, *args, **options):
        ledger_id = options.get("ledger_id")
        if ledger_id is not None:
            ledger = Ledger.objects.filter(pk=ledger_id).first()
            if ledger is None:
                raise CommandError(f"Ledger id={ledger_id} not found.")
        else:
            ledger = Ledger.objects.order_by("id").first()
            if ledger is None:
                raise CommandError("No Ledger configured in database.")

        as_of_raw = options.get("as_of")
        as_of = None
        if as_of_raw:
            as_of = parse_date(as_of_raw)
            if as_of is None:
                raise CommandError(f"Invalid --as-of date '{as_of_raw}'. Expected YYYY-MM-DD.")

        try:
            tolerance = Decimal(str(options.get("tolerance") or DEFAULT_TOLERANCE))
        except InvalidOperation as exc:
            raise CommandError(f"Invalid --tolerance '{options.get('tolerance')}'.") from exc

        try:
            report = run_subledger_reconciliation(
                ledger,
                as_of=as_of,
                site_id=options.get("site_id"),
                domain=options.get("domain") or "all",
                tolerance=tolerance,
                apps_registry=apps,
            )
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        if options.get("as_json"):
            self.stdout.write(json.dumps(report, indent=2, sort_keys=True))
        else:
            self.stdout.write(
                f"Subledger Reconciliation [{report['status']}] | "
                f"Passed: {report['passed_count']}/{report['total_checks']} | "
                f"Tolerance: {report['tolerance_base']}"
            )
            for row in report["results"]:
                self.stdout.write(
                    f"  - [{row['status']}] {row['domain']}: "
                    f"Subledger={row['subledger_balance_base']} | "
                    f"GL={row['gl_balance_base']} | "
                    f"Variance={row['variance_base']}"
                )

        if options.get("fail_on_variance") and report["failed_count"] > 0:
            raise CommandError(
                f"Subledger reconciliation detected {report['failed_count']} variance(s) exceeding tolerance {report['tolerance_base']}."
            )
