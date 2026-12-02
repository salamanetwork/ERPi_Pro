from decimal import Decimal
import json
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum
from accounting.models import Entry, Line

ZERO = Decimal("0.00")
FX_ADJUSTMENT_CODES = {
    "FX-REALIZED",
    "FX-UNREALIZED-GAIN",
    "FX-UNREALIZED-LOSS",
}


class Command(BaseCommand):
    help = (
        "Audit historical journal lines for Orphan FX Balances "
        "(FC == 0.00 with non-zero base currency, or unbalanced entries)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--ledger",
            type=int,
            default=None,
            help="Filter audit to a specific ledger ID.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            help="Output structured JSON report.",
        )
        parser.add_argument(
            "--fail-on-orphan",
            action="store_true",
            help="Exit with non-zero status code if any orphan FX balance is detected.",
        )

    def handle(self, *args, **options):
        ledger_id = options["ledger"]
        as_json = options["json"]
        fail_on_orphan = options["fail_on_orphan"]

        line_qs = Line.objects.select_related("account", "account__ledger", "entry")
        entry_qs = Entry.objects.select_related("ledger")

        if ledger_id is not None:
            line_qs = line_qs.filter(account__ledger_id=ledger_id)
            entry_qs = entry_qs.filter(ledger_id=ledger_id)

        # 1. Account-level Zero-Orphan Invariant (grouped by Ledger, Account, Entry Currency)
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

            net_base = (row["net_base"] or ZERO).quantize(Decimal("0.01"))
            net_tx = (row["net_tx"] or ZERO).quantize(Decimal("0.01"))

            # Invariant: net_tx == 0.00 <=> net_base == 0.00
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

        # 2. Entry-level base balance check (every entry must sum to 0.00 in base currency)
        unbalanced_entries = []
        entry_totals = (
            entry_qs.annotate(base_sum=Sum("lines__amount"))
            .exclude(base_sum=ZERO)
            .values("id", "ledger_id", "posted_at", "description", "base_sum")
        )
        for ent in entry_totals:
            base_sum = (ent["base_sum"] or ZERO).quantize(Decimal("0.01"))
            if base_sum != ZERO:
                unbalanced_entries.append(
                    {
                        "entry_id": ent["id"],
                        "ledger_id": ent["ledger_id"],
                        "posted_at": str(ent["posted_at"]),
                        "description": ent["description"],
                        "base_imbalance": str(base_sum),
                    }
                )

        # 3. Suspicious single FX lines (FC == 0 with base != 0 on non-FX-adjustment accounts)
        suspicious_lines = []
        bad_lines = (
            line_qs.exclude(account__code__in=FX_ADJUSTMENT_CODES)
            .filter(transaction_amount=ZERO)
            .exclude(amount=ZERO)
            .exclude(entry__currency__isnull=True)
            .exclude(entry__currency="")
        )
        for ln in bad_lines:
            if ln.entry.currency != ln.account.ledger.currency:
                suspicious_lines.append(
                    {
                        "line_id": ln.id,
                        "entry_id": ln.entry_id,
                        "ledger_id": ln.account.ledger_id,
                        "account_code": ln.account.code,
                        "currency": ln.entry.currency,
                        "transaction_amount": str(ln.transaction_amount),
                        "base_amount": str(ln.amount),
                    }
                )

        report = {
            "status": "CLEAN"
            if not (account_orphans or unbalanced_entries or suspicious_lines)
            else "ORPHANS_DETECTED",
            "account_orphans_count": len(account_orphans),
            "unbalanced_entries_count": len(unbalanced_entries),
            "suspicious_fx_lines_count": len(suspicious_lines),
            "account_orphans": account_orphans,
            "unbalanced_entries": unbalanced_entries,
            "suspicious_fx_lines": suspicious_lines,
        }

        if as_json:
            self.stdout.write(json.dumps(report, indent=2))
        else:
            self.stdout.write(
                f"=== ERPi Pro Orphan FX Audit ({report['status']}) ==="
            )
            self.stdout.write(
                f"Account FX Orphans   : {report['account_orphans_count']}"
            )
            self.stdout.write(
                f"Unbalanced Entries   : {report['unbalanced_entries_count']}"
            )
            self.stdout.write(
                f"Suspicious FX Lines  : {report['suspicious_fx_lines_count']}"
            )
            for item in account_orphans:
                self.stdout.write(
                    self.style.WARNING(
                        f"  [ORPHAN] Ledger #{item['ledger_id']} | {item['account_code']} ({item['account_name']}): "
                        f"{item['net_transaction_amount']} {item['currency']} vs "
                        f"{item['net_base_amount']} {item['base_currency']}"
                    )
                )
            for ent in unbalanced_entries:
                self.stdout.write(
                    self.style.ERROR(
                        f"  [UNBALANCED] Entry #{ent['entry_id']} (Ledger #{ent['ledger_id']}, {ent['posted_at']}): "
                        f"imbalance = {ent['base_imbalance']}"
                    )
                )

        if fail_on_orphan and report["status"] != "CLEAN":
            raise CommandError(
                f"Orphan FX audit failed: {len(account_orphans)} account orphans, "
                f"{len(unbalanced_entries)} unbalanced entries."
            )
