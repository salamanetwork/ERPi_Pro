from datetime import date
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import F, Sum

from accounting.models import (
    Account,
    AssociateDividendDeclaration,
    AssociateInvestment,
    Ledger,
    Line,
    Period,
)

ZERO = Decimal("0.00")


class Command(BaseCommand):
    help = "Audit pre-v2.33.2 ASSOC-DIV-RECV GL balances against AssociateDividendDeclaration records."

    def add_arguments(self, parser):
        parser.add_argument("--as-of", default=date.today().isoformat(), help="Cutoff date (YYYY-MM-DD)")
        parser.add_argument(
            "--allow-opening",
            action="store_true",
            help="Create documented opening-balance AssociateDividendDeclaration records for unmigrated GL balances.",
        )
        parser.add_argument(
            "--reason",
            default="",
            help="Mandatory audit reason when --allow-opening is supplied.",
        )

    def handle(self, *args, **options):
        as_of = date.fromisoformat(str(options["as_of"]))
        allow_opening = bool(options["allow_opening"])
        reason = str(options.get("reason") or "").strip()

        if allow_opening and not reason:
            raise CommandError("--allow-opening requires a non-empty --reason")

        mismatches = []
        for ledger in Ledger.objects.all().order_by("id"):
            recv_acc = Account.objects.filter(ledger=ledger, code="ASSOC-DIV-RECV").first()
            if recv_acc is None:
                continue

            gl_sum = (
                Line.objects.filter(
                    account=recv_acc,
                    entry__posted_at__isnull=False,
                    entry__date__lte=as_of,
                ).aggregate(total=Sum("amount"))["total"]
                or ZERO
            )
            api_open = (
                AssociateDividendDeclaration.objects.filter(
                    ledger=ledger,
                    declared_date__lte=as_of,
                ).aggregate(open_sum=Sum(F("declared_amount_base") - F("collected_amount_base")))["open_sum"]
                or ZERO
            )
            diff = (gl_sum - api_open).quantize(Decimal("0.01"))
            if abs(diff) > Decimal("0.01"):
                mismatches.append((ledger, recv_acc, gl_sum, api_open, diff))
                self.stderr.write(
                    f"MISMATCH ledger={ledger.id}: GL(ASSOC-DIV-RECV)={gl_sum:.2f}, API_open={api_open:.2f}, diff={diff:.2f}"
                )

                if allow_opening and diff > ZERO:
                    period = (
                        Period.objects.filter(ledger=ledger, start__lte=as_of, end__gte=as_of).first()
                        or Period.objects.filter(ledger=ledger).order_by("-end").first()
                    )
                    associates = list(AssociateInvestment.objects.filter(ledger=ledger).order_by("id"))
                    if period is None or not associates:
                        raise CommandError(
                            f"Cannot create opening declaration for ledger={ledger.id}: missing period or associate record"
                        )
                    target_assoc = associates[0]
                    with transaction.atomic():
                        AssociateDividendDeclaration.objects.create(
                            ledger=ledger,
                            associate=target_assoc,
                            period=period,
                            declared_date=as_of,
                            declared_amount_base=diff,
                            collected_amount_base=ZERO,
                            status=AssociateDividendDeclaration.STATUS_OPEN,
                            declaration_entry=None,
                            is_opening_balance=True,
                            audit_reason=reason,
                            notes=f"Opening migration reconciliation ({reason})",
                            created_by="system:migration_audit",
                        )
                    self.stdout.write(
                        f"RECONCILED ledger={ledger.id}: created opening declaration for associate={target_assoc.code} amount={diff:.2f}"
                    )

        if mismatches and not allow_opening:
            raise CommandError(
                f"Associate dividend migration audit failed with {len(mismatches)} mismatch(es). "
                "Re-run with --allow-opening --reason '...' after verifying historical GL lines."
            )

        self.stdout.write(f"OK: associate dividend migration audit clean as of {as_of.isoformat()}.")
