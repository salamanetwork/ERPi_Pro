from decimal import Decimal, ROUND_HALF_UP

from django.apps import apps as django_apps
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from backbone.access import audit
from backbone.http import Problem
from .models import Account, ECLProvisionRule, ECLRun, Line
from .services import ledger_lock, posted_entry

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def get_or_create_ecl_rule(ledger):
    rule, _ = ECLProvisionRule.objects.get_or_create(
        ledger=ledger,
        defaults={
            "rate_current": Decimal("0.0050"),
            "rate_1_30": Decimal("0.0200"),
            "rate_31_60": Decimal("0.0500"),
            "rate_61_90": Decimal("0.1500"),
            "rate_90_plus": Decimal("0.5000"),
            "active": True,
        },
    )
    return rule


def _current_ecl_allowance_balance(ledger, as_of_date):
    """
    Allowance is a contra-asset (credit balance). In Line.base_amount, credits are negative.
    Returns positive credit allowance balance.
    """
    agg = (
        Line.objects.filter(
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=as_of_date,
            account__code="AR-ECL-ALLOWANCE",
        ).aggregate(total=Sum("amount"))["total"]
        or ZERO
    )
    return _q2(-agg)


def preview_period_ecl(ledger, period):
    Document = django_apps.get_model("sales", "Document")
    rule = get_or_create_ecl_rule(ledger)
    as_of_date = period.end

    invoices = list(
        Document.objects.filter(kind="invoice", status="posted", date__lte=as_of_date)
        .select_related("customer")
        .order_by("id")
    )
    invoice_ids = [inv.id for inv in invoices]
    settled_map = {}
    if invoice_ids:
        children = (
            Document.objects.filter(
                source_id__in=invoice_ids,
                kind__in=("receipt", "return", "credit", "prepay_apply"),
                status="posted",
                date__lte=as_of_date,
            )
            .values("source_id")
            .annotate(settled=Sum("amount"))
        )
        settled_map = {row["source_id"]: Decimal(row["settled"] or ZERO) for row in children}

    buckets = {
        "current": {"gross_base": ZERO, "rate": Decimal(rule.rate_current), "ecl_base": ZERO, "count": 0},
        "days_1_30": {"gross_base": ZERO, "rate": Decimal(rule.rate_1_30), "ecl_base": ZERO, "count": 0},
        "days_31_60": {"gross_base": ZERO, "rate": Decimal(rule.rate_31_60), "ecl_base": ZERO, "count": 0},
        "days_61_90": {"gross_base": ZERO, "rate": Decimal(rule.rate_61_90), "ecl_base": ZERO, "count": 0},
        "days_90_plus": {"gross_base": ZERO, "rate": Decimal(rule.rate_90_plus), "ecl_base": ZERO, "count": 0},
    }

    for inv in invoices:
        open_txn = Decimal(inv.amount or ZERO) - settled_map.get(inv.id, ZERO)
        if open_txn <= ZERO:
            continue
        open_base = _q2(open_txn * Decimal(inv.exchange_rate or Decimal("1")))
        due_date = inv.due or inv.date
        overdue_days = (as_of_date - due_date).days

        if overdue_days <= 0:
            key = "current"
        elif overdue_days <= 30:
            key = "days_1_30"
        elif overdue_days <= 60:
            key = "days_31_60"
        elif overdue_days <= 90:
            key = "days_61_90"
        else:
            key = "days_90_plus"

        buckets[key]["gross_base"] += open_base
        buckets[key]["count"] += 1

    gross_total = ZERO
    required_allowance = ZERO
    serialized_buckets = {}
    for key, b in buckets.items():
        b_gross = _q2(b["gross_base"])
        b_ecl = _q2(b_gross * b["rate"])
        gross_total += b_gross
        required_allowance += b_ecl
        serialized_buckets[key] = {
            "count": b["count"],
            "gross_base": str(b_gross),
            "rate": str(b["rate"]),
            "ecl_base": str(b_ecl),
        }

    existing_allowance = _current_ecl_allowance_balance(ledger, as_of_date)
    net_adjustment = _q2(required_allowance - existing_allowance)
    existing_run = ECLRun.objects.filter(ledger=ledger, period=period).first()

    return {
        "period_id": period.id,
        "as_of_date": as_of_date.isoformat(),
        "currency": ledger.currency,
        "gross_receivables_base": str(_q2(gross_total)),
        "required_allowance_base": str(_q2(required_allowance)),
        "existing_allowance_base": str(_q2(existing_allowance)),
        "net_adjustment_base": str(_q2(net_adjustment)),
        "buckets": serialized_buckets,
        "existing_run": {
            "id": existing_run.id,
            "status": existing_run.status,
            "entry_id": existing_run.entry_id,
        }
        if existing_run
        else None,
    }


def _resolve_ecl_accounts(ledger):
    exp_acc = Account.objects.filter(
        ledger=ledger, code="ECL-EXPENSE", detail=True, active=True, kind="expense"
    ).first()
    allow_acc = Account.objects.filter(
        ledger=ledger, code="AR-ECL-ALLOWANCE", detail=True, active=True, kind="asset"
    ).first()
    if exp_acc is None or allow_acc is None:
        raise Problem("finance_account_unavailable", 409)
    return exp_acc, allow_acc


@transaction.atomic
def execute_period_ecl_run(ledger_id, period, user):
    ledger = ledger_lock()
    if period.closed_at is not None:
        raise Problem("finance_period_closed", 409)

    existing = ECLRun.objects.select_for_update().filter(ledger=ledger, period=period).first()
    if existing and existing.status == ECLRun.STATUS_POSTED:
        raise Problem("ecl_period_already_posted", 409)

    preview = preview_period_ecl(ledger, period)
    net_adj = Decimal(preview["net_adjustment_base"])

    run = existing or ECLRun(ledger=ledger, period=period)
    run.as_of_date = period.end
    run.gross_receivables_base = Decimal(preview["gross_receivables_base"])
    run.required_allowance_base = Decimal(preview["required_allowance_base"])
    run.existing_allowance_base = Decimal(preview["existing_allowance_base"])
    run.net_adjustment_base = net_adj
    run.bucket_breakdown = preview["buckets"]
    run.created_by = user.get_username()

    if net_adj != ZERO:
        exp_acc, allow_acc = _resolve_ecl_accounts(ledger)
        # Positive net_adj => Debit ECL-EXPENSE, Credit AR-ECL-ALLOWANCE (-net_adj)
        # Negative net_adj => Credit ECL-EXPENSE (net_adj), Debit AR-ECL-ALLOWANCE (-net_adj)
        entry = posted_entry(
            ledger,
            period,
            period.end,
            user.get_username(),
            f"IFRS 9 ECL Allowance ({period.start.strftime('%Y-%m')})",
            "ifrs9_ecl",
            [(exp_acc, net_adj, None, None), (allow_acc, -net_adj, None, None)],
        )
        run.entry = entry

    run.status = ECLRun.STATUS_POSTED
    run.posted_by = user.get_username()
    run.posted_at = timezone.now()
    run.save()
    audit(user, "accounting.ecl.post", f"ECLRun:{run.id}")
    return run
