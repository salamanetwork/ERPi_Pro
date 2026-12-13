import json
from datetime import date
from decimal import Decimal
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from accounting.models import Account, AccountPurposeMapping, Entry, Line

PHANTOM_ENTRY_IDS = frozenset([3, 133, 137, 139, 143, 145, 149, 151, 155, 157, 161, 163, 167, 169])
TARGET_ENTRY_IDS = sorted(PHANTOM_ENTRY_IDS)
REVERSAL_PREFIX = "[v2.35.4 REVERSAL]"
OPENING_SOURCE = "v2354_revenue_vat_correction"


def resolve_purpose(ledger_id: int, purpose: str, fallback_code: str) -> Account:
    mapping = (
        AccountPurposeMapping.objects.filter(ledger_id=ledger_id, purpose=purpose)
        .select_related("account")
        .first()
    )
    if mapping and mapping.account_id:
        return mapping.account
    acc = Account.objects.filter(ledger_id=ledger_id, code=fallback_code).first()
    if not acc:
        raise CommandError(f"Unable to resolve account for purpose={purpose!r} (fallback={fallback_code!r}) on ledger {ledger_id}")
    return acc


class Command(BaseCommand):
    help = "Idempotently reverse phantom revenue and VAT output lines into clearing via AccountPurposeMapping."

    def add_arguments(self, parser):
        group = parser.add_mutually_exclusive_group(required=True)
        group.add_argument("--dry-run", action="store_true", help="Preview reversals without writing to DB.")
        group.add_argument("--execute", action="store_true", help="Execute idempotent reversals.")
        group.add_argument("--verify", action="store_true", help="Verify pre/post ledger state as JSON.")

    def _get_ledger_id(self):
        first = Entry.objects.filter(pk__in=TARGET_ENTRY_IDS).first()
        if first:
            return first.ledger_id
        acc = Account.objects.filter(code="3990").first()
        return acc.ledger_id if acc else 1

    def _resolve_control_accounts(self, ledger_id: int) -> tuple[Account, Account]:
        vat_acc = resolve_purpose(ledger_id, "vat_output", "2300")
        ar_acc = resolve_purpose(ledger_id, "ar_control", "1300")
        return vat_acc, ar_acc

    def _sum_account_ids(self, ledger_id: int, account_ids: list[int], target_only: bool = False) -> Decimal:
        qs = Line.objects.filter(
            entry__ledger_id=ledger_id,
            account_id__in=account_ids,
        )
        if target_only:
            qs = qs.filter(
                Q(entry_id__in=TARGET_ENTRY_IDS)
                | Q(entry__reversal_of_id__in=TARGET_ENTRY_IDS, entry__opening_balance_source=OPENING_SOURCE)
            )
        return (qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")).quantize(Decimal("0.01"))

    def _sum_codes(self, ledger_id: int, codes: list[str], target_only: bool = False) -> Decimal:
        qs = Line.objects.filter(
            entry__ledger_id=ledger_id,
            account__code__in=codes,
        )
        if target_only:
            qs = qs.filter(
                Q(entry_id__in=TARGET_ENTRY_IDS)
                | Q(entry__reversal_of_id__in=TARGET_ENTRY_IDS, entry__opening_balance_source=OPENING_SOURCE)
            )
        return (qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")).quantize(Decimal("0.01"))

    def _compute_state(self, ledger_id: int):
        vat_acc, ar_acc = self._resolve_control_accounts(ledger_id)
        return {
            "revenue_gl_4300_4400": f"{self._sum_codes(ledger_id, ['4300', '4400']):.2f}",
            "vat_output_gl_2300": f"{self._sum_account_ids(ledger_id, [vat_acc.id]):.2f}",
            "phantom_revenue_net_4300_4400": f"{self._sum_codes(ledger_id, ['4300', '4400'], target_only=True):.2f}",
            "phantom_vat_net_2300": f"{self._sum_account_ids(ledger_id, [vat_acc.id], target_only=True):.2f}",
            "ar_control_1300": f"{self._sum_account_ids(ledger_id, [ar_acc.id]):.2f}",
            "clearing_3990": f"{self._sum_codes(ledger_id, ['3990']):.2f}",
        }

    def _inspect_targets(self, ledger_id: int):
        vat_acc, ar_acc = self._resolve_control_accounts(ledger_id)
        plans = []
        skipped = []
        missing = []

        entries_by_id = Entry.objects.in_bulk(PHANTOM_ENTRY_IDS)
        for eid in TARGET_ENTRY_IDS:
            orig = entries_by_id.get(eid)
            if not orig:
                missing.append(eid)
                continue

            ref_tag = f"{REVERSAL_PREFIX} Entry #{eid}"
            already = Entry.objects.filter(
                ledger_id=orig.ledger_id,
                description__startswith=ref_tag,
            ).exists()
            if already:
                skipped.append(eid)
                continue

            rev_lines = []
            vat_lines = []
            ar_total = Decimal("0.00")
            for ln in orig.lines.select_related("account").all():
                acc_kind = (ln.account.kind or "").strip().lower()
                if acc_kind == "revenue":
                    rev_lines.append((ln.account, -ln.amount, ln.cost_center_id))
                elif ln.account_id == vat_acc.id:
                    vat_lines.append((ln.account, -ln.amount, ln.cost_center_id))
                elif ln.account_id == ar_acc.id:
                    ar_total += ln.amount

            clearing_credit = -ar_total
            plans.append({
                "orig": orig,
                "ref_tag": ref_tag,
                "rev_lines": rev_lines,
                "vat_lines": vat_lines,
                "clearing_credit": clearing_credit,
            })

        return plans, skipped, missing

    def handle(self, *args, **options):
        ledger_id = self._get_ledger_id()
        plans, skipped, missing = self._inspect_targets(ledger_id)

        if options["verify"]:
            actual = self._compute_state(ledger_id)
            legit_rev = (Decimal(actual["revenue_gl_4300_4400"]) - Decimal(actual["phantom_revenue_net_4300_4400"])).quantize(Decimal("0.01"))
            legit_vat = (Decimal(actual["vat_output_gl_2300"]) - Decimal(actual["phantom_vat_net_2300"])).quantize(Decimal("0.01"))
            expected = {
                "revenue_gl_4300_4400": f"{legit_rev:.2f}",
                "vat_output_gl_2300": f"{legit_vat:.2f}",
                "phantom_revenue_net_4300_4400": "0.00",
                "phantom_vat_net_2300": "0.00",
                "ar_control_1300": "0.00",
                "clearing_3990": "-2200000.00",
            }
            drift = actual != expected
            if len(skipped) == len(TARGET_ENTRY_IDS) and not drift:
                status = "COMPLETE"
            elif len(plans) == len(TARGET_ENTRY_IDS) and len(missing) == 0:
                status = "READY"
            else:
                status = "DRIFT"

            payload = {
                "mode": "verify",
                "as_of": str(date.today()),
                "expected_state": expected,
                "actual_state": actual,
                "drift_detected": drift,
                "entries_reversed": len(skipped),
                "entries_skipped_already_reversed": len(skipped),
                "entries_pending": len(plans),
                "status": status,
            }
            self.stdout.write(json.dumps(payload, indent=2))
            if status not in ("READY", "COMPLETE"):
                raise CommandError(f"Verification reported status={status}")
            return

        if options["dry_run"]:
            if missing:
                raise CommandError(f"Missing target entries: {missing}")
            preview = []
            for p in plans:
                orig = p["orig"]
                preview.append({
                    "original_entry_id": orig.id,
                    "original_date": str(orig.date),
                    "reference": f"{p['ref_tag']}: Phantom revenue correction",
                    "dr_revenue": str(sum(x[1] for x in p["rev_lines"])),
                    "dr_vat_2300": str(sum(x[1] for x in p["vat_lines"])),
                    "cr_clearing_3990": str(p["clearing_credit"]),
                })
            self.stdout.write(json.dumps({
                "mode": "dry-run",
                "pending_count": len(plans),
                "already_reversed_count": len(skipped),
                "pre_state": self._compute_state(ledger_id),
                "planned_reversals": preview,
            }, indent=2))
            return

        if options["execute"]:
            if missing:
                raise CommandError(f"Missing target entries: {missing}")
            clearing_acc = Account.objects.get(ledger_id=ledger_id, code="3990")
            now = timezone.now()
            created_ids = []

            with transaction.atomic():
                for p in plans:
                    orig = p["orig"]
                    desc = (
                        f"{p['ref_tag']}: Phantom revenue correction "
                        f"(orig_id={orig.id}, orig_date={orig.date}, orig_ar={-p['clearing_credit']:.2f})"
                    )
                    rev_entry = Entry(
                        ledger_id=orig.ledger_id,
                        period_id=orig.period_id,
                        date=orig.date,
                        source_date=orig.source_date or orig.date,
                        description=desc,
                        kind="opening_balance",
                        opening_balance_source=OPENING_SOURCE,
                        reversal_of=orig,
                        created_by="v2.35.4-remediation",
                        posted_by="v2.35.4-remediation",
                        posted_at=now,
                    )
                    rev_entry.clean()
                    rev_entry.save()

                    lines_to_create = []
                    for acc, amt, cc_id in p["rev_lines"] + p["vat_lines"]:
                        lines_to_create.append(Line(
                            entry=rev_entry,
                            account=acc,
                            amount=amt,
                            cost_center_id=cc_id,
                        ))
                    lines_to_create.append(Line(
                        entry=rev_entry,
                        account=clearing_acc,
                        amount=p["clearing_credit"],
                    ))
                    for _ln in lines_to_create:
                        _ln.save()
                    created_ids.append(rev_entry.id)

            self.stdout.write(json.dumps({
                "mode": "execute",
                "executed_at": now.isoformat(),
                "entries_reversed_now": len(created_ids),
                "entries_skipped_already_reversed": len(skipped),
                "created_entry_ids": created_ids,
                "post_state": self._compute_state(ledger_id),
            }, indent=2))
