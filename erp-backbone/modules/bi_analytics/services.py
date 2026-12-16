from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Q, Sum
from django.utils import timezone

from accounting.models import Account, LeaseScheduleLine, Line, SupplierInvoice
from backbone.models import OutboxEvent, Site
from sales.models import Document as SalesDocument
from .models import ExecutiveSnapshot, KpiThreshold


def _q2(val) -> Decimal:
    if val is None:
        return Decimal("0.00")
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def compute_site_kpis(site_id=None, as_of: date | None = None, currency: str = "AED") -> dict:
    as_of = as_of or timezone.localdate()
    month_start = as_of.replace(day=1)

    line_qs = Line.objects.filter(entry__posted_at__isnull=False, entry__date__lte=as_of)
    if site_id is not None:
        line_qs = line_qs.filter(site_id=site_id)

    # Cash & Bank balances (asset accounts with cash/bank naming or control)
    cash_qs = line_qs.filter(
        account__kind="asset",
    ).filter(
        Q(account__name__icontains="cash") | Q(account__name__icontains="bank") | Q(account__code__startswith="10")
    )
    cash_balance = _q2(cash_qs.aggregate(total=Sum("amount"))["total"])

    # Accounts Receivable & Accounts Payable from posted lines
    ar_qs = line_qs.filter(account__kind="asset").filter(
        Q(account__name__icontains="receivable") | Q(account__code__startswith="11")
    )
    ar_balance = _q2(ar_qs.aggregate(total=Sum("amount"))["total"])

    ap_qs = line_qs.filter(account__kind="liability").filter(
        Q(account__name__icontains="payable") | Q(account__code__startswith="20")
    )
    ap_balance = _q2(-(ap_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")))

    # MTD Revenue & Operating Profit
    mtd_qs = line_qs.filter(entry__date__gte=month_start)
    rev_raw = mtd_qs.filter(account__kind="revenue").aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    revenue_mtd = _q2(-rev_raw)
    exp_raw = mtd_qs.filter(account__kind="expense").aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    operating_expense_mtd = _q2(exp_raw)
    operating_profit_mtd = _q2(revenue_mtd - operating_expense_mtd)

    operating_margin_pct = (
        _q2((operating_profit_mtd / revenue_mtd) * Decimal("100"))
        if revenue_mtd > Decimal("0.00")
        else Decimal("0.00")
    )
    quick_ratio = (
        _q2((cash_balance + ar_balance) / ap_balance)
        if ap_balance > Decimal("0.00")
        else Decimal("0.00")
    )
    dso_days = (
        _q2((ar_balance / revenue_mtd) * Decimal("30"))
        if revenue_mtd > Decimal("0.00")
        else Decimal("0.00")
    )
    daily_burn = (operating_expense_mtd / Decimal(max(as_of.day, 1))) if operating_expense_mtd > 0 else Decimal("0.00")
    cash_runway_days = _q2(cash_balance / daily_burn) if daily_burn > 0 else Decimal("999.00")

    return {
        "site_id": site_id,
        "as_of": as_of.isoformat(),
        "currency": currency,
        "cash_balance": str(cash_balance),
        "ar_balance": str(ar_balance),
        "ap_balance": str(ap_balance),
        "revenue_mtd": str(revenue_mtd),
        "operating_expense_mtd": str(operating_expense_mtd),
        "operating_profit_mtd": str(operating_profit_mtd),
        "operating_margin_pct": str(operating_margin_pct),
        "quick_ratio": str(quick_ratio),
        "dso_days": str(dso_days),
        "cash_runway_days": str(cash_runway_days),
    }


def forecast_cashflow(site_ids=None, horizon_days: int = 90, as_of: date | None = None) -> dict:
    as_of = as_of or timezone.localdate()
    horizon_days = max(1, min(int(horizon_days), 365))
    end_date = as_of + timedelta(days=horizon_days)

    # Opening cash across permitted sites
    if site_ids is None:
        opening_cash = Decimal(compute_site_kpis(None, as_of)["cash_balance"])
    else:
        opening_cash = sum((Decimal(compute_site_kpis(sid, as_of)["cash_balance"]) for sid in site_ids), Decimal("0.00"))

    # Expected AR inflows from open/posted customer invoices
    ar_docs = SalesDocument.objects.filter(
        kind="invoice",
        status__in=["posted", "issued", "open"],
        due__isnull=False,
        due__gte=as_of,
        due__lte=end_date,
    )
    if site_ids is not None:
        ar_docs = ar_docs.filter(site_id__in=site_ids)

    # Expected AP outflows from open supplier invoices
    ap_docs = SupplierInvoice.objects.filter(
        status__in=["posted", "approved", "open"],
        due_date__isnull=False,
        due_date__gte=as_of,
        due_date__lte=end_date,
    )
    if site_ids is not None:
        ap_docs = ap_docs.filter(site_id__in=site_ids)

    # Scheduled IFRS 16 lease payments
    lease_lines = LeaseScheduleLine.objects.filter(
        posted_entry__isnull=True,
        due_date__gte=as_of,
        due_date__lte=end_date,
    )
    if site_ids is not None:
        lease_lines = lease_lines.filter(contract__site_id__in=site_ids)

    buckets = [
        {"label": "0-30d", "start": as_of, "end": as_of + timedelta(days=30)},
        {"label": "31-60d", "start": as_of + timedelta(days=31), "end": as_of + timedelta(days=60)},
        {"label": "61-90d", "start": as_of + timedelta(days=61), "end": as_of + timedelta(days=90)},
    ]

    running_cash = _q2(opening_cash)
    series = []
    for b in buckets:
        if b["start"] > end_date:
            break
        b_end = min(b["end"], end_date)
        inflow = _q2(ar_docs.filter(due__gte=b["start"], due__lte=b_end).aggregate(t=Sum("amount"))["t"])
        ap_out = _q2(ap_docs.filter(due_date__gte=b["start"], due_date__lte=b_end).aggregate(t=Sum("total"))["t"])
        lease_out = _q2(lease_lines.filter(due_date__gte=b["start"], due_date__lte=b_end).aggregate(t=Sum("lease_payment"))["t"])
        outflow = _q2(ap_out + lease_out)
        net = _q2(inflow - outflow)
        running_cash = _q2(running_cash + net)
        series.append({
            "bucket": b["label"],
            "from_date": b["start"].isoformat(),
            "to_date": b_end.isoformat(),
            "projected_inflow": str(inflow),
            "projected_outflow": str(outflow),
            "net_cashflow": str(net),
            "projected_closing_cash": str(running_cash),
        })

    return {
        "as_of": as_of.isoformat(),
        "horizon_days": horizon_days,
        "opening_cash": str(_q2(opening_cash)),
        "closing_cash": str(running_cash),
        "buckets": series,
    }


def evaluate_thresholds(kpis: dict, site_id=None) -> list:
    qs = KpiThreshold.objects.filter(is_active=True).filter(Q(site_id=site_id) | Q(site__isnull=True))
    breaches = []
    for t in qs:
        raw_val = kpis.get(t.metric_key)
        if raw_val is None:
            continue
        actual = Decimal(str(raw_val))
        violated = (t.comparator == "lt" and actual < t.threshold_value) or (
            t.comparator == "gt" and actual > t.threshold_value
        )
        if violated:
            breach = {
                "threshold_id": t.pk,
                "metric_key": t.metric_key,
                "comparator": t.comparator,
                "threshold_value": str(t.threshold_value),
                "actual_value": str(actual),
                "site_id": site_id,
            }
            breaches.append(breach)
            OutboxEvent.objects.get_or_create(
                key=f"bi.threshold.breached:{t.pk}:{site_id or 0}:{kpis['as_of']}",
                defaults={
                    "module": "bi_analytics",
                    "object_id": t.pk,
                    "event": "bi.threshold.breached",
                },
            )
    return breaches


def capture_snapshot(site_id=None, as_of: date | None = None, currency: str = "AED") -> ExecutiveSnapshot:
    as_of = as_of or timezone.localdate()
    kpis = compute_site_kpis(site_id=site_id, as_of=as_of, currency=currency)
    fc = forecast_cashflow(site_ids=None if site_id is None else [site_id], horizon_days=30, as_of=as_of)
    first_bucket = fc["buckets"][0] if fc["buckets"] else {}

    snap, _ = ExecutiveSnapshot.objects.update_or_create(
        site_id=site_id,
        snapshot_date=as_of,
        currency=currency,
        defaults={
            "cash_balance": Decimal(kpis["cash_balance"]),
            "ar_balance": Decimal(kpis["ar_balance"]),
            "ap_balance": Decimal(kpis["ap_balance"]),
            "revenue_mtd": Decimal(kpis["revenue_mtd"]),
            "operating_profit_mtd": Decimal(kpis["operating_profit_mtd"]),
            "projected_inflow_30d": Decimal(first_bucket.get("projected_inflow", "0.00")),
            "projected_outflow_30d": Decimal(first_bucket.get("projected_outflow", "0.00")),
            "metrics_payload": kpis,
        },
    )
    OutboxEvent.objects.get_or_create(
        key=f"bi.snapshot.generated:{snap.pk}:{as_of.isoformat()}",
        defaults={"module": "bi_analytics", "object_id": snap.pk, "event": "bi.snapshot.generated"},
    )
    return snap


def benchmark_sites(site_ids=None, as_of: date | None = None) -> list:
    as_of = as_of or timezone.localdate()
    sites_qs = Site.objects.filter(active=True).order_by("id")
    if site_ids is not None:
        sites_qs = sites_qs.filter(id__in=site_ids)
    rows = []
    for s in sites_qs:
        kpis = compute_site_kpis(site_id=s.pk, as_of=as_of)
        kpis["site_name"] = s.name
        rows.append(kpis)
    return rows
