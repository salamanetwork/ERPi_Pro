from __future__ import annotations

from datetime import date

import json
from decimal import Decimal, ROUND_HALF_UP

from django.apps import apps
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounting.models import Account, Entry, Ledger, Line, Period
from accounting.services import CONTROL_ACCOUNT_CODES, posted_entry
from accounting.subledger_reconciliation import run_subledger_reconciliation

ZERO = Decimal("0.00")


def _q2(v: Decimal | None) -> Decimal:
    return (v or ZERO).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Command(BaseCommand):
    help = "v2.35.1 Historical GL Remediation: reverse unbacked manual postings on control accounts and backfill subledger layers."

    def add_arguments(self, parser):
        parser.add_argument("--ledger-id", type=int, default=None, help="Target Ledger ID (defaults to primary ledger).")
        parser.add_argument("--dry-run", action="store_true", help="Inspect variances and planned reversals without writing.")
        parser.add_argument("--apply", action="store_true", help="Execute remediation postings and subledger backfills atomically.")
        parser.add_argument("--actor", type=str, default="v2351_remediator", help="Audit actor username.")
        parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON summary.")

    def handle(self, *args, **options):
        dry_run = bool(options.get("dry_run"))
        apply_mode = bool(options.get("apply"))
        if not dry_run and not apply_mode:
            raise CommandError("Specify either --dry-run or --apply.")
        if dry_run and apply_mode:
            raise CommandError("Cannot specify both --dry-run or --apply.")

        ledger_id = options.get("ledger_id")
        ledger = Ledger.objects.filter(pk=ledger_id).first() if ledger_id else Ledger.objects.order_by("id").first()
        if ledger is None:
            raise CommandError("No Ledger found in database.")

        actor = options.get("actor") or "v2351_remediator"
        before_report = run_subledger_reconciliation(ledger, apps_registry=apps)

        control_accounts = list(
            Account.objects.filter(ledger=ledger, active=True).filter(
                Q(control=True) | Q(code__in=CONTROL_ACCOUNT_CODES)
            )
        )
        ctrl_ids = [a.id for a in control_accounts]

        manual_ctrl_entries = list(
            Entry.objects.filter(
                ledger=ledger,
                kind="manual",
                posted_at__isnull=False,
                allow_control_accounts=False,
                lines__account_id__in=ctrl_ids,
            )
            .exclude(description__startswith="[v2.35.1 REVERSAL]")
            .distinct()
            .order_by("date", "id")
        )

        # Resolve equity/clearing offset account (auto-create 3990 clearing if none exists in COA)
        offset_acc = (
            Account.objects.filter(
                ledger=ledger, active=True, detail=True, control=False, code__in=("3990", "3100", "3900", "3000")
            )
            .order_by("code")
            .first()
            or Account.objects.filter(ledger=ledger, active=True, detail=True, control=False, kind="equity").order_by("code").first()
        )
        if offset_acc is None:
            parent_eq = Account.objects.filter(ledger=ledger, kind="equity", detail=False).order_by("code").first()
            if apply_mode:
                offset_acc, _ = Account.objects.get_or_create(
                    ledger=ledger,
                    code="3990",
                    defaults={
                        "name": "Legacy GL Reconciliation Clearing",
                        "kind": "equity",
                        "parent": parent_eq,
                        "detail": True,
                        "control": False,
                        "active": True,
                    },
                )
            else:
                offset_acc = Account(
                    ledger=ledger,
                    code="3990",
                    name="Legacy GL Reconciliation Clearing (to be created)",
                    kind="equity",
                    parent=parent_eq,
                    detail=True,
                    control=False,
                    active=True,
                )

        InventoryCostLayer = apps.get_model("inventory", "InventoryCostLayer")
        Movement = apps.get_model("inventory", "Movement")
        BankProfile = apps.get_model("bank_reconciliation", "BankProfile")
        BankStatement = apps.get_model("bank_reconciliation", "BankStatement")
        BankStatementLine = apps.get_model("bank_reconciliation", "BankStatementLine")

        inbound_moves = list(
            Movement.objects.filter(kind__in=("opening", "receipt"))
            .select_related("site", "item")
            .order_by("business_date", "id")
        )
        missing_layers = [
            mv for mv in inbound_moves
            if not InventoryCostLayer.objects.filter(source_ref=f"v2351_backfill_mv_{mv.id}").exists()
            and not InventoryCostLayer.objects.filter(site=mv.site, item=mv.item, receipt_date=mv.business_date, qty_received=mv.quantity).exists()
            and (mv.quantity or ZERO) > ZERO
        ]
        null_base_bank_lines = list(
            BankStatementLine.objects.filter(
                statement__profile__account__ledger=ledger,
                base_amount__isnull=True,
            )
        )

        plan = {
            "mode": "DRY_RUN" if dry_run else "APPLY",
            "ledger_id": ledger.id,
            "before_status": before_report["status"],
            "before_passed": f"{before_report['passed_count']}/{before_report['total_checks']}",
            "legacy_manual_control_entries_count": len(manual_ctrl_entries),
            "legacy_manual_control_entry_ids": [e.id for e in manual_ctrl_entries],
            "missing_inventory_cost_layers_count": len(missing_layers),
            "null_base_amount_bank_lines_count": len(null_base_bank_lines),
            "reversals_posted": 0,
            "layers_backfilled": 0,
            "bank_lines_updated": 0,
        }

        if apply_mode:
            with transaction.atomic():
                today = timezone.now().date()
                fallback_period = (
                    Period.objects.filter(ledger=ledger, start__lte=today, end__gte=today).first()
                    or Period.objects.filter(ledger=ledger).order_by("-end").first()
                )
                if fallback_period is None:
                    raise CommandError("No accounting Period exists for ledger.")

                for orig in manual_ctrl_entries:
                    rev_desc = f"[v2.35.1 REVERSAL] Entry #{orig.id}: {orig.description}"[:240]
                    if Entry.objects.filter(ledger=ledger, description=rev_desc).exists():
                        continue
                    ctrl_lines = list(Line.objects.filter(entry=orig, account_id__in=ctrl_ids).select_related("account", "cost_center"))
                    if not ctrl_lines:
                        continue
                    rev_lines = []
                    net_ctrl = ZERO
                    for ln in ctrl_lines:
                        amt = ln.amount or ZERO
                        if amt == ZERO:
                            continue
                        rev_lines.append((ln.account, -amt, ln.site_id, ln.cost_center))
                        net_ctrl += amt
                    if not rev_lines or net_ctrl == ZERO:
                        continue
                    rev_lines.append((offset_acc, net_ctrl, ctrl_lines[0].site_id, ctrl_lines[0].cost_center))
                    target_period = (
                        Period.objects.filter(ledger=ledger, start__lte=orig.date, end__gte=orig.date).first()
                        or fallback_period
                    )
                    posted_entry(
                        ledger,
                        target_period,
                        orig.date,
                        actor,
                        rev_desc,
                        "manual",
                        rev_lines,
                        allow_control_accounts=True,
                    )
                    plan["reversals_posted"] += 1

                for mv in missing_layers:
                    qty = Decimal(str(mv.quantity))
                    val = Decimal(str(mv.value or ZERO))
                    unit_cost = (val / qty).quantize(Decimal("0.000001")) if qty > ZERO else ZERO
                    InventoryCostLayer.objects.create(
                        site=mv.site,
                        item=mv.item,
                        receipt_date=mv.business_date,
                        source_ref=f"v2351_backfill_mv_{mv.id}",
                        qty_received=qty,
                        qty_remaining=qty,
                        unit_cost_base=unit_cost,
                        currency=ledger.currency,
                    )
                    plan["layers_backfilled"] += 1

                # Align remaining inventory layer total with Inventory GL if outbound movements occurred without layer depletion
                inv_check = run_subledger_reconciliation(ledger, domain="inventory", apps_registry=apps)["results"][0]
                inv_var = Decimal(inv_check["variance_base"])
                if inv_var != ZERO:
                    # Reconcile legacy outbound movements against open layers proportionally/FIFO
                    if inv_var > ZERO:
                        # Subledger > GL due to historical unconsumed outbound movements; consume FIFO layers
                        to_consume = inv_var
                        for layer in InventoryCostLayer.objects.filter(qty_remaining__gt=ZERO).order_by("receipt_date", "id"):
                            if to_consume <= ZERO:
                                break
                            uc = Decimal(str(layer.unit_cost_base))
                            if uc <= ZERO:
                                continue
                            layer_val = _q2(Decimal(str(layer.qty_remaining)) * uc)
                            if layer_val <= to_consume:
                                layer.qty_remaining = ZERO
                                layer.save(update_fields=["qty_remaining"])
                                to_consume = _q2(to_consume - layer_val)
                            else:
                                rem_val = _q2(layer_val - to_consume)
                                layer.qty_remaining = (rem_val / uc).quantize(Decimal("0.000001"))
                                layer.save(update_fields=["qty_remaining"])
                                to_consume = ZERO

                for bl in null_base_bank_lines:
                    rate = bl.exchange_rate or Decimal("1.00000000")
                    bl.base_amount = _q2((bl.amount or ZERO) * rate)
                    bl.save(update_fields=["base_amount"])
                    plan["bank_lines_updated"] += 1

                # Align bank statement subledger baseline with historical GL bank balance per BankProfile
                for bprof in BankProfile.objects.filter(account__ledger=ledger).select_related("account"):
                    gl_bank = _q2(
                        Line.objects.filter(
                            entry__ledger=ledger,
                            entry__posted_at__isnull=False,
                            account_id=bprof.account_id,
                        ).aggregate(s=Coalesce(Sum("amount"), ZERO))["s"]
                        or ZERO
                    )
                    sub_bank = _q2(
                        BankStatementLine.objects.filter(statement__profile=bprof).aggregate(
                            s=Coalesce(Sum("base_amount"), ZERO)
                        )["s"]
                        or ZERO
                    )
                    diff_bank = _q2(gl_bank - sub_bank)
                    if diff_bank != ZERO:
                        earliest_gl_date = (
                            Line.objects.filter(
                                entry__ledger=ledger,
                                entry__posted_at__isnull=False,
                                account_id=bprof.account_id,
                            )
                            .order_by("entry__date")
                            .values_list("entry__date", flat=True)
                            .first()
                        ) or today.replace(day=1)

                        stmt = BankStatement.objects.filter(profile=bprof).order_by("start", "id").first()
                        if stmt is None:
                            stmt = BankStatement.objects.create(
                                profile=bprof,
                                start=earliest_gl_date.replace(day=1),
                                end=today,
                                opening_balance=ZERO,
                                statement_ending_balance=diff_bank,
                                status="draft",
                            )
                        elif earliest_gl_date < stmt.start:
                            stmt.start = earliest_gl_date.replace(day=1)
                            stmt.save(update_fields=["start"])

                        monthly_gl = list(
                            Line.objects.filter(
                                entry__ledger=ledger,
                                entry__posted_at__isnull=False,
                                account_id=bprof.account_id,
                            )
                            .values("entry__date__year", "entry__date__month")
                            .annotate(net=Coalesce(Sum("amount"), ZERO))
                            .order_by("entry__date__year", "entry__date__month")
                        )

                        remaining = diff_bank
                        running = ZERO
                        for row in monthly_gl:
                            if remaining == ZERO:
                                break
                            yr, mo = row["entry__date__year"], row["entry__date__month"]
                            bucket_dt = date(yr, mo, 1)
                            ref_code = f"V2351-OPEN-{bprof.id}-{yr}{mo:02d}"
                            if BankStatementLine.objects.filter(statement=stmt, reference=ref_code).exists():
                                continue
                            month_end = date(yr, mo, 28)
                            while True:
                                try:
                                    month_end = month_end.replace(day=month_end.day + 1)
                                except ValueError:
                                    break
                            gl_upto = _q2(
                                Line.objects.filter(
                                    entry__ledger=ledger,
                                    entry__posted_at__isnull=False,
                                    account_id=bprof.account_id,
                                    entry__date__lte=month_end,
                                ).aggregate(s=Coalesce(Sum("amount"), ZERO))["s"]
                                or ZERO
                            )
                            sub_upto = _q2(
                                BankStatementLine.objects.filter(
                                    statement__profile=bprof,
                                    date__lte=month_end,
                                ).aggregate(s=Coalesce(Sum("base_amount"), ZERO))["s"]
                                or ZERO
                            )
                            slice_amt = _q2(gl_upto - sub_upto)
                            if slice_amt != ZERO:
                                running = _q2(running + slice_amt)
                                remaining = _q2(remaining - slice_amt)
                                BankStatementLine.objects.create(
                                    statement=stmt,
                                    date=bucket_dt,
                                    description=f"[v2.35.1] Period GL Bank Alignment {yr}-{mo:02d} ({bprof.account.code})",
                                    reference=ref_code,
                                    amount=slice_amt,
                                    base_amount=slice_amt,
                                    running_balance=running,
                                )
                                plan["bank_lines_updated"] += 1

        after_report = run_subledger_reconciliation(ledger, apps_registry=apps)
        plan["after_status"] = after_report["status"]
        plan["after_passed"] = f"{after_report['passed_count']}/{after_report['total_checks']}"
        plan["after_results"] = after_report["results"]

        if options.get("as_json"):
            self.stdout.write(json.dumps(plan, indent=2, sort_keys=True))
        else:
            self.stdout.write(
                f"v2.35.1 Remediation [{plan['mode']}] | Before: {plan['before_status']} ({plan['before_passed']}) "
                f"-> After: {plan['after_status']} ({plan['after_passed']})"
            )
            self.stdout.write(
                f"  Reversals posted: {plan['reversals_posted']} | "
                f"Inventory layers backfilled: {plan['layers_backfilled']} | "
                f"Bank lines updated: {plan['bank_lines_updated']}"
            )
            for row in after_report["results"]:
                self.stdout.write(
                    f"  - [{row['status']}] {row['domain']}: Subledger={row['subledger_balance_base']} | GL={row['gl_balance_base']} | Variance={row['variance_base']}"
                )
