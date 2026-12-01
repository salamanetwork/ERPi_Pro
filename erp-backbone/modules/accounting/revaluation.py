from decimal import Decimal
from django.db.models import Sum

from backbone.access import audit
from backbone.http import Problem
from .models import (
    Entry,
    ExchangeRate,
    FxRevaluationLine,
    FxRevaluationRun,
    Line,
    Period,
    SupplierInvoice,
)


def execute_period_fx_revaluation(
    ledger,
    period,
    as_of_date,
    actor,
    *,
    dry_run=False,
    auto_reverse_next_period=True,
    notes="",
):
    from .payables import ZERO, control, exposure, transaction_exposure
    from .services import convert_to_base, posted_entry, resolve_rate

    if as_of_date < period.start or as_of_date > period.end:
        raise Problem("finance_date_outside_period", 409)
    if period.closed_at:
        raise Problem("finance_period_closed", 409)

    if not dry_run and FxRevaluationRun.objects.filter(
        ledger=ledger, period=period, status=FxRevaluationRun.Status.POSTED
    ).exists():
        raise Problem("finance_fx_revaluation_already_posted", 409)

    items = []
    line_specs = []
    values = []
    from .models import Account

    ap_control = None
    fx_gain_acct = None
    fx_loss_acct = None

    def _fx_gain_account():
        nonlocal fx_gain_acct
        if fx_gain_acct is None:
            fx_gain_acct = (
                Account.objects.filter(ledger=ledger, code="FX-UNREALIZED-GAIN", active=True, detail=True).first()
                or Account.objects.filter(ledger=ledger, code="FX-UNREALIZED", active=True, detail=True).first()
                or control(ledger, "FX-UNREALIZED-GAIN", "revenue")
            )
        return fx_gain_acct

    def _fx_loss_account():
        nonlocal fx_loss_acct
        if fx_loss_acct is None:
            fx_loss_acct = (
                Account.objects.filter(ledger=ledger, code="FX-UNREALIZED-LOSS", active=True, detail=True).first()
                or Account.objects.filter(ledger=ledger, code="FX-UNREALIZED", active=True, detail=True).first()
                or control(ledger, "FX-UNREALIZED-LOSS", "expense")
            )
        return fx_loss_acct

    # 1. Open Foreign AP (SupplierInvoice)
    open_invoices = (
        SupplierInvoice.objects.select_for_update()
        .filter(status="posted", entry__date__lte=as_of_date)
        .exclude(currency=ledger.currency)
        .order_by("site_id", "currency", "pk")
    )
    for inv in open_invoices:
        if inv.reversal_entry_id and inv.reversal_entry.date <= as_of_date:
            continue
        tx_rem = transaction_exposure(inv, as_of_date)[2]
        if tx_rem <= ZERO:
            continue
        carrying_base = exposure(inv, as_of_date)[2]
        closing_rate = resolve_rate(ledger, inv.currency, as_of_date, rate_type=ExchangeRate.RateType.CLOSING)
        revalued_base = convert_to_base(tx_rem, closing_rate)
        # Positive diff => AP liability increased => unrealized FX loss (debit FX-UNREALIZED, credit AP)
        diff = revalued_base - carrying_base
        book_rate = (carrying_base / tx_rem).quantize(Decimal("0.00000001"))
        if ap_control is None:
            ap_control = control(ledger, "AP-CONTROL", "liability")
        items.append({
            "kind": "ap",
            "invoice_id": inv.pk,
            "number": inv.document_number,
            "site_id": inv.site_id,
            "currency": inv.currency,
            "open_tx_amount": str(tx_rem),
            "carrying_base_amount": str(carrying_base),
            "closing_rate": str(closing_rate),
            "revalued_base_amount": str(revalued_base),
            "unrealized_fx_diff": str(diff),
        })
        line_specs.append({
            "source_kind": FxRevaluationLine.SourceKind.AP_INVOICE,
            "source_id": inv.pk,
            "source_reference": inv.document_number,
            "site_id": inv.site_id,
            "account": ap_control,
            "currency": inv.currency,
            "foreign_balance": tx_rem,
            "book_rate": book_rate,
            "closing_rate": closing_rate,
            "carrying_base_amount": carrying_base,
            "revalued_base_amount": revalued_base,
            "unrealized_delta": -diff,
        })
        if diff:
            fx_acct = _fx_loss_account() if diff > ZERO else _fx_gain_account()
            values.append((fx_acct, diff, inv.site_id, None, ZERO))
            values.append((ap_control, -diff, inv.site_id, None, ZERO))

    # 2. Open Foreign AR (SalesDocument)
    from sales.models import Document as SalesDocument

    open_ar = (
        SalesDocument.objects.select_for_update(of=("self",))
        .filter(
            kind="invoice",
            postingevent__posting__state="posted",
            postingevent__posting__entry__date__lte=as_of_date,
        )
        .exclude(currency=ledger.currency)
        .select_related("postingevent__posting__entry__rule")
        .order_by("site_id", "currency", "pk")
    )
    for ar_inv in open_ar:
        settled_tx = ZERO
        for adj in SalesDocument.objects.filter(
            customer_id=ar_inv.customer_id,
            site_id=ar_inv.site_id,
            kind__in=("credit", "receipt"),
            postingevent__posting__state="posted",
            postingevent__posting__entry__date__lte=as_of_date,
        ):
            if adj.kind == "credit" and adj.source_id == ar_inv.pk:
                settled_tx += adj.amount
            elif adj.kind == "receipt":
                settled_tx += sum(
                    (Decimal(line["amount"]) for line in adj.lines if int(line["invoice_id"]) == ar_inv.pk),
                    ZERO,
                )
        open_tx = ar_inv.amount - settled_tx
        if open_tx <= ZERO:
            continue
        book_rate = ar_inv.exchange_rate or Decimal("1.00000000")
        carrying_base = convert_to_base(open_tx, book_rate)
        closing_rate = resolve_rate(ledger, ar_inv.currency, as_of_date, rate_type=ExchangeRate.RateType.CLOSING)
        revalued_base = convert_to_base(open_tx, closing_rate)
        # Positive diff => AR asset increased => unrealized FX gain
        diff = revalued_base - carrying_base
        ar_rule = getattr(ar_inv.postingevent.posting.entry, "rule", None)
        ar_account = ar_rule.offset if ar_rule and ar_rule.offset_id else control(ledger, "AR-CONTROL", "asset")
        items.append({
            "kind": "ar",
            "invoice_id": ar_inv.pk,
            "number": ar_inv.number,
            "site_id": ar_inv.site_id,
            "currency": ar_inv.currency,
            "open_tx_amount": str(open_tx),
            "carrying_base_amount": str(carrying_base),
            "closing_rate": str(closing_rate),
            "revalued_base_amount": str(revalued_base),
            "unrealized_fx_diff": str(diff),
        })
        line_specs.append({
            "source_kind": FxRevaluationLine.SourceKind.AR_INVOICE,
            "source_id": ar_inv.pk,
            "source_reference": ar_inv.number,
            "site_id": ar_inv.site_id,
            "account": ar_account,
            "currency": ar_inv.currency,
            "foreign_balance": open_tx,
            "book_rate": book_rate,
            "closing_rate": closing_rate,
            "carrying_base_amount": carrying_base,
            "revalued_base_amount": revalued_base,
            "unrealized_delta": diff,
        })
        if diff:
            fx_acct = _fx_gain_account() if diff > ZERO else _fx_loss_account()
            values.append((ar_account, diff, ar_inv.site_id, None, ZERO))
            values.append((fx_acct, -diff, ar_inv.site_id, None, ZERO))

    # 3. Foreign-Currency Bank / Cash Accounts (BankProfile)
    from bank_reconciliation.models import BankProfile

    bank_profiles = (
        BankProfile.objects.filter(account__ledger=ledger)
        .exclude(currency=ledger.currency)
        .select_related("account")
        .order_by("site_id", "currency", "pk")
    )
    for profile in bank_profiles:
        agg = Line.objects.filter(
            account=profile.account,
            site_id=profile.site_id,
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=as_of_date,
        ).aggregate(base_sum=Sum("amount"), tx_sum=Sum("transaction_amount"))
        carrying_base = agg["base_sum"] or ZERO
        open_tx = (agg["tx_sum"] or ZERO).quantize(Decimal("0.01"))
        if open_tx == ZERO:
            continue
        closing_rate = resolve_rate(ledger, profile.currency, as_of_date, rate_type=ExchangeRate.RateType.CLOSING)
        revalued_base = convert_to_base(open_tx, closing_rate)
        diff = revalued_base - carrying_base
        book_rate = (carrying_base / open_tx).quantize(Decimal("0.00000001"))
        items.append({
            "kind": "bank",
            "profile_id": profile.pk,
            "number": f"{profile.name} ({profile.last_four})",
            "site_id": profile.site_id,
            "currency": profile.currency,
            "open_tx_amount": str(open_tx),
            "carrying_base_amount": str(carrying_base),
            "closing_rate": str(closing_rate),
            "revalued_base_amount": str(revalued_base),
            "unrealized_fx_diff": str(diff),
        })
        line_specs.append({
            "source_kind": FxRevaluationLine.SourceKind.BANK_ACCOUNT,
            "source_id": profile.pk,
            "source_reference": f"{profile.name} ({profile.last_four})",
            "site_id": profile.site_id,
            "account": profile.account,
            "currency": profile.currency,
            "foreign_balance": open_tx,
            "book_rate": book_rate,
            "closing_rate": closing_rate,
            "carrying_base_amount": carrying_base,
            "revalued_base_amount": revalued_base,
            "unrealized_delta": diff,
        })
        if diff:
            fx_acct = _fx_gain_account() if diff > ZERO else _fx_loss_account()
            values.append((profile.account, diff, profile.site_id, None, ZERO))
            values.append((fx_acct, -diff, profile.site_id, None, ZERO))

    # 4. Open Foreign-Currency Payroll Liabilities (PayrollRun / Payslip)
    from collections import defaultdict
    from hr.models import Payment as PayrollPayment, PayrollRun

    posted_runs = (
        PayrollRun.objects.filter(
            state="posted",
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=as_of_date,
        )
        .prefetch_related("slips")
        .order_by("site_id", "month", "pk")
    )
    pay_net_acct = None
    for prun in posted_runs:
        if prun.reversal_id and prun.reversal.date <= as_of_date:
            continue
        slips = list(prun.slips.all())
        total_run_base_net = sum((s.net for s in slips), ZERO)
        if total_run_base_net <= ZERO:
            continue
        paid_as_of = sum(
            PayrollPayment.objects.filter(
                run=prun,
                entry__posted_at__isnull=False,
                entry__date__lte=as_of_date,
            ).values_list("amount", flat=True),
            ZERO,
        )
        unpaid_base_total = total_run_base_net - paid_as_of
        if unpaid_base_total <= ZERO:
            continue
        unpaid_share = unpaid_base_total / total_run_base_net
        by_ccy_tx = defaultdict(lambda: ZERO)
        by_ccy_base = defaultdict(lambda: ZERO)
        for s in slips:
            snap = s.snapshot or {}
            ccy = (snap.get("currency") or ledger.currency).upper()
            if ccy == ledger.currency:
                continue
            tx_net = Decimal(str(snap.get("tx_net") or "0.00"))
            by_ccy_tx[ccy] += tx_net
            by_ccy_base[ccy] += s.net
        for ccy, total_tx in sorted(by_ccy_tx.items()):
            open_tx = (total_tx * unpaid_share).quantize(Decimal("0.01"))
            if open_tx <= ZERO:
                continue
            carrying_base = (by_ccy_base[ccy] * unpaid_share).quantize(Decimal("0.01"))
            closing_rate = resolve_rate(ledger, ccy, as_of_date, rate_type=ExchangeRate.RateType.CLOSING)
            revalued_base = convert_to_base(open_tx, closing_rate)
            # Liability: positive diff => liability increased => unrealized FX loss
            diff = revalued_base - carrying_base
            book_rate = (carrying_base / open_tx).quantize(Decimal("0.00000001"))
            if pay_net_acct is None:
                pay_net_acct = (
                    Account.objects.filter(ledger=ledger, code="PAY-NET", active=True, detail=True).first()
                    or control(ledger, "PAY-NET", "liability")
                )
            ref_label = f"PAY-{prun.pk:04d} ({prun.month.strftime('%Y-%m')})"
            items.append({
                "kind": "payroll",
                "run_id": prun.pk,
                "number": ref_label,
                "site_id": prun.site_id,
                "currency": ccy,
                "open_tx_amount": str(open_tx),
                "carrying_base_amount": str(carrying_base),
                "closing_rate": str(closing_rate),
                "revalued_base_amount": str(revalued_base),
                "unrealized_fx_diff": str(diff),
            })
            line_specs.append({
                "source_kind": FxRevaluationLine.SourceKind.PAYROLL_LIABILITY,
                "source_id": prun.pk,
                "source_reference": ref_label,
                "site_id": prun.site_id,
                "account": pay_net_acct,
                "currency": ccy,
                "foreign_balance": open_tx,
                "book_rate": book_rate,
                "closing_rate": closing_rate,
                "carrying_base_amount": carrying_base,
                "revalued_base_amount": revalued_base,
                "unrealized_delta": -diff,
            })
            if diff:
                fx_acct = _fx_loss_account() if diff > ZERO else _fx_gain_account()
                values.append((fx_acct, diff, prun.site_id, None, ZERO))
                values.append((pay_net_acct, -diff, prun.site_id, None, ZERO))

    # 5. Open Foreign-Currency Employee Expense Claims (ExpenseClaim)
    from expenses.models import ExpenseClaim, Settlement as ExpenseSettlement

    open_claims = (
        ExpenseClaim.objects.select_for_update()
        .filter(
            method="out_of_pocket",
            status__in=("posted", "partially_reimbursed"),
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=as_of_date,
        )
        .exclude(currency=ledger.currency)
        .order_by("site_id", "currency", "pk")
    )
    emp_pay_acct = None
    for claim in open_claims:
        settled_qs = ExpenseSettlement.objects.filter(
            claim=claim,
            entry__posted_at__isnull=False,
            entry__date__lte=as_of_date,
        )
        settled_tx = sum((s.amount for s in settled_qs), ZERO)
        open_tx = claim.gross - settled_tx
        if open_tx <= ZERO:
            continue
        book_rate = claim.exchange_rate or Decimal("1.00000000")
        settled_carrying = sum((convert_to_base(s.amount, book_rate) for s in settled_qs), ZERO)
        carrying_base = (claim.base_gross or convert_to_base(claim.gross, book_rate)) - settled_carrying
        closing_rate = resolve_rate(ledger, claim.currency, as_of_date, rate_type=ExchangeRate.RateType.CLOSING)
        revalued_base = convert_to_base(open_tx, closing_rate)
        # Liability: positive diff => employee payable increased => unrealized FX loss
        diff = revalued_base - carrying_base
        if emp_pay_acct is None:
            emp_pay_acct = (
                Account.objects.filter(ledger=ledger, code="EMP-PAY", active=True, detail=True).first()
                or control(ledger, "EMP-PAY", "liability")
            )
        ref_label = f"EC-{claim.pk}"
        items.append({
            "kind": "expense",
            "claim_id": claim.pk,
            "number": ref_label,
            "site_id": claim.site_id,
            "currency": claim.currency,
            "open_tx_amount": str(open_tx),
            "carrying_base_amount": str(carrying_base),
            "closing_rate": str(closing_rate),
            "revalued_base_amount": str(revalued_base),
            "unrealized_fx_diff": str(diff),
        })
        line_specs.append({
            "source_kind": FxRevaluationLine.SourceKind.EXPENSE_CLAIM,
            "source_id": claim.pk,
            "source_reference": ref_label,
            "site_id": claim.site_id,
            "account": emp_pay_acct,
            "currency": claim.currency,
            "foreign_balance": open_tx,
            "book_rate": book_rate,
            "closing_rate": closing_rate,
            "carrying_base_amount": carrying_base,
            "revalued_base_amount": revalued_base,
            "unrealized_delta": -diff,
        })
        if diff:
            fx_acct = _fx_loss_account() if diff > ZERO else _fx_gain_account()
            values.append((fx_acct, diff, claim.site_id, None, ZERO))
            values.append((emp_pay_acct, -diff, claim.site_id, None, ZERO))

    total_gain = sum((spec["unrealized_delta"] for spec in line_specs if spec["unrealized_delta"] > ZERO), ZERO)
    total_loss = sum((abs(spec["unrealized_delta"]) for spec in line_specs if spec["unrealized_delta"] < ZERO), ZERO)
    net_delta = sum((spec["unrealized_delta"] for spec in line_specs), ZERO)
    total_diff = sum((Decimal(item["unrealized_fx_diff"]) for item in items), ZERO)

    entry_id = None
    entry_number = None
    reversal_entry_id = None
    reversal_entry_number = None
    run_id = None
    run_number = None

    if not dry_run and line_specs:
        username = actor.get_username() if hasattr(actor, "get_username") else str(actor)
        entry = None
        reversal_entry = None
        if values:
            entry = posted_entry(
                ledger,
                period,
                as_of_date,
                username,
                f"IAS 21 Period-End FX Revaluation ({as_of_date.isoformat()})",
                "fx_revaluation",
                values,
                source_date=as_of_date,
            )
            entry_id = entry.pk
            entry_number = entry.number

            if auto_reverse_next_period:
                next_period = (
                    Period.objects.filter(ledger=ledger, start__gt=period.end, closed_at__isnull=True)
                    .order_by("start")
                    .first()
                )
                if next_period is not None:
                    rev_values = [(acct, -amt, sid, cid, -tx_amt) for acct, amt, sid, cid, tx_amt in values]
                    reversal_entry = posted_entry(
                        ledger,
                        next_period,
                        next_period.start,
                        username,
                        f"Auto-Reversal: IAS 21 FX Revaluation ({as_of_date.isoformat()})",
                        "fx_revaluation",
                        rev_values,
                        source_date=next_period.start,
                        reversal_of=entry,
                    )
                    reversal_entry_id = reversal_entry.pk
                    reversal_entry_number = reversal_entry.number

        run = FxRevaluationRun.objects.create(
            ledger=ledger,
            period=period,
            as_of_date=as_of_date,
            status=FxRevaluationRun.Status.POSTED,
            auto_reverse_next_period=auto_reverse_next_period,
            notes=notes[:500],
            total_unrealized_gain=total_gain,
            total_unrealized_loss=total_loss,
            net_unrealized_delta=net_delta,
            entry=entry,
            reversal_entry=reversal_entry,
            created_by=username,
            posted_by=username,
            posted_at=entry.posted_at if entry else None,
        )
        FxRevaluationLine.objects.bulk_create([
            FxRevaluationLine(run=run, **spec) for spec in line_specs
        ])
        run_id = run.pk
        run_number = run.number
        audit(actor, "accounting.fx.revalue", f"{run.number} / {as_of_date.isoformat()} / net={net_delta}")

    return {
        "run_id": run_id,
        "run_number": run_number,
        "as_of_date": as_of_date.isoformat(),
        "period_id": period.pk,
        "dry_run": dry_run,
        "auto_reverse_next_period": auto_reverse_next_period,
        "entry_id": entry_id,
        "entry_number": entry_number,
        "reversal_entry_id": reversal_entry_id,
        "reversal_entry_number": reversal_entry_number,
        "total_unrealized_gain": str(total_gain),
        "total_unrealized_loss": str(total_loss),
        "net_unrealized_delta": str(net_delta),
        "total_unrealized_fx_diff": str(total_diff),
        "items": items,
    }
