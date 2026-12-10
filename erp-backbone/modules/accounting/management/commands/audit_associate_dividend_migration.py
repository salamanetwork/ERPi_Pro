from datetime import date
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q, Sum

from accounting.models import (
    Account,
    AccountPurposeMapping,
    AssociateDividendDeclaration,
    AssociateDividendReceipt,
    AssociateInvestment,
    Ledger,
    Line,
    Period,
)

ZERO = Decimal("0.00")


def _parse_allocations(raw: str | None) -> dict[str, Decimal]:
    if not raw or not raw.strip():
        return {}
    result: dict[str, Decimal] = {}
    for token in raw.split(","):
        part = token.strip()
        if not part:
            continue
        if ":" not in part:
            raise CommandError(f"Invalid --allocations entry '{part}'. Expected 'associate_code_or_id:amount'.")
        key_str, amt_str = part.split(":", 1)
        key = key_str.strip()
        if not key:
            raise CommandError(f"Empty associate identifier in --allocations '{part}'.")
        try:
            amt = Decimal(amt_str.strip()).quantize(Decimal("0.01"))
        except InvalidOperation as exc:
            raise CommandError(f"Invalid amount in --allocations '{part}': {exc}") from exc
        if amt <= ZERO:
            raise CommandError(f"Allocation amount for '{key}' must be positive.")
        result[key] = (result.get(key, ZERO) + amt).quantize(Decimal("0.01"))
    return result


def _compute_asof_balances(ledger: Ledger, as_of: date) -> tuple[Decimal, Decimal, list[int]]:
    account_ids: set[int] = set(
        Account.objects.filter(ledger=ledger, code="ASSOC-DIV-RECV").values_list("id", flat=True)
    )
    mapped_id = (
        AccountPurposeMapping.objects.filter(
            ledger=ledger, purpose="associate_dividend_receivable"
        )
        .values_list("account_id", flat=True)
        .first()
    )
    if mapped_id:
        account_ids.add(mapped_id)
    decl_acc_ids = (
        AssociateDividendDeclaration.objects.filter(
            ledger=ledger, receivable_account__isnull=False
        )
        .values_list("receivable_account_id", flat=True)
        .distinct()
    )
    account_ids.update(decl_acc_ids)

    gl_sum = ZERO
    if account_ids:
        gl_sum = (
            Line.objects.filter(
                account_id__in=account_ids,
                entry__ledger=ledger,
                entry__posted_at__isnull=False,
                entry__date__lte=as_of,
            ).aggregate(total=Sum("amount"))["total"]
            or ZERO
        )

    declared_asof = (
        AssociateDividendDeclaration.objects.filter(
            ledger=ledger,
            declared_date__lte=as_of,
        ).aggregate(total=Sum("declared_amount_base"))["total"]
        or ZERO
    )
    received_asof = (
        AssociateDividendReceipt.objects.filter(
            ledger=ledger,
            declaration__declared_date__lte=as_of,
        )
        .filter(
            Q(receipt_entry__date__lte=as_of)
            | Q(receipt_entry__isnull=True, receipt_date__lte=as_of)
        )
        .aggregate(total=Sum("amount_base"))["total"]
        or ZERO
    )
    api_open = (declared_asof - received_asof).quantize(Decimal("0.01"))
    return gl_sum.quantize(Decimal("0.01")), api_open, sorted(account_ids)


class Command(BaseCommand):
    help = "Audit pre-v2.33.2 associate dividend receivable GL balances against point-in-time declaration/receipt records."

    def add_arguments(self, parser):
        parser.add_argument("--as-of", default=date.today().isoformat(), help="Cutoff date (YYYY-MM-DD)")
        parser.add_argument("--ledger", type=int, default=None, help="Optional Ledger ID filter")
        parser.add_argument(
            "--allow-opening",
            action="store_true",
            help="Create documented opening-balance AssociateDividendDeclaration records for positive pre-migration diffs.",
        )
        parser.add_argument(
            "--allocations",
            default="",
            help="Explicit associate distribution 'code_or_id:amount,...' required when multiple associates exist.",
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
        allocations = _parse_allocations(options.get("allocations"))

        if allow_opening and not reason:
            raise CommandError("--allow-opening requires a non-empty --reason")

        ledgers = Ledger.objects.all().order_by("id")
        if options.get("ledger") is not None:
            ledgers = ledgers.filter(id=int(options["ledger"]))

        mismatches = []
        for ledger in ledgers:
            gl_sum, api_open, account_ids = _compute_asof_balances(ledger, as_of)
            diff = (gl_sum - api_open).quantize(Decimal("0.01"))

            if diff == ZERO:
                continue

            if not allow_opening:
                mismatches.append((ledger, gl_sum, api_open, diff))
                self.stderr.write(
                    f"MISMATCH ledger={ledger.id}: GL_recv={gl_sum:.2f}, API_open={api_open:.2f}, diff={diff:.2f}"
                )
                continue

            if diff < ZERO:
                raise CommandError(
                    f"Cannot auto-reconcile negative migration diff on ledger={ledger.id}: "
                    f"GL_recv={gl_sum:.2f} < API_open={api_open:.2f} (diff={diff:.2f})."
                )

            period = Period.objects.filter(ledger=ledger, start__lte=as_of, end__gte=as_of).first()
            if period is None:
                raise CommandError(
                    f"Cannot create opening declaration for ledger={ledger.id}: no Period covers cutoff date {as_of.isoformat()}."
                )

            associates = list(AssociateInvestment.objects.filter(ledger=ledger).order_by("id"))
            if not associates:
                raise CommandError(
                    f"Cannot create opening declaration for ledger={ledger.id}: no AssociateInvestment records found."
                )

            by_id = {str(a.id): a for a in associates}
            by_code = {a.code: a for a in associates}

            if allocations:
                plan = []
                for key, amt in allocations.items():
                    target = by_code.get(key) or by_id.get(key)
                    if target is None:
                        raise CommandError(
                            f"Unknown associate '{key}' in --allocations for ledger={ledger.id}."
                        )
                    plan.append((target, amt))
                alloc_total = sum((amt for _, amt in plan), ZERO).quantize(Decimal("0.01"))
                if alloc_total != diff:
                    raise CommandError(
                        f"Allocation sum ({alloc_total:.2f}) does not equal ledger={ledger.id} diff ({diff:.2f})."
                    )
            elif len(associates) == 1:
                plan = [(associates[0], diff)]
            else:
                codes = ", ".join(f"{a.code}(id={a.id})" for a in associates)
                raise CommandError(
                    f"Ledger={ledger.id} has multiple associates [{codes}] and diff={diff:.2f}; "
                    "pass explicit --allocations 'code_or_id:amount,...'."
                )

            recv_acc = (
                Account.objects.filter(id=account_ids[0]).first()
                if len(account_ids) == 1
                else Account.objects.filter(ledger=ledger, code="ASSOC-DIV-RECV").first()
            )

            with transaction.atomic():
                for target_assoc, amt in plan:
                    AssociateDividendDeclaration.objects.create(
                        ledger=ledger,
                        associate=target_assoc,
                        period=period,
                        declared_date=as_of,
                        declared_amount_base=amt,
                        collected_amount_base=ZERO,
                        status=AssociateDividendDeclaration.STATUS_OPEN,
                        declaration_entry=None,
                        receivable_account=recv_acc,
                        is_opening_balance=True,
                        audit_reason=reason,
                        notes=f"Opening migration reconciliation ({reason})",
                        created_by="system:migration_audit",
                    )

            gl_after, api_after, _ = _compute_asof_balances(ledger, as_of)
            diff_after = (gl_after - api_after).quantize(Decimal("0.01"))
            if diff_after != ZERO:
                raise CommandError(
                    f"Post-reconciliation verification failed on ledger={ledger.id}: "
                    f"GL_recv={gl_after:.2f}, API_open={api_after:.2f}, remaining_diff={diff_after:.2f}."
                )

            summary = ", ".join(f"{a.code}={amt:.2f}" for a, amt in plan)
            self.stdout.write(
                f"RECONCILED ledger={ledger.id}: created opening declaration(s) [{summary}] total={diff:.2f}"
            )

        if mismatches:
            raise CommandError(
                f"Associate dividend migration audit failed with {len(mismatches)} mismatch(es). "
                "Re-run with --allow-opening --reason '...' after verifying historical GL lines."
            )

        self.stdout.write(f"OK: associate dividend migration audit clean as of {as_of.isoformat()}.")
