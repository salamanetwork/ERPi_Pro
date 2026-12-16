import csv
import json
from datetime import date
from decimal import Decimal
from django.http import HttpResponse
from django.utils import timezone

from backbone.access import audit, has_permission, preload_scopes, scopes
from backbone.http import Problem, endpoint
from .models import KpiThreshold
from .services import benchmark_sites, capture_snapshot, compute_site_kpis, evaluate_thresholds, forecast_cashflow


def _body(request):
    if not request.body:
        return {}
    return json.loads(request.body.decode("utf-8"))


def _require_perm(user, perm, site_id=None):
    preload_scopes(user)
    if user.is_superuser:
        return
    if not has_permission(user, perm, site_id if site_id is not None or perm == "bi.configure" else ...):
        raise Problem("forbidden", 403)


def _permitted_site_ids(user, perm):
    preload_scopes(user)
    if user.is_superuser:
        return None
    allowed = scopes(user, perm)
    if None in allowed:
        return None
    return sorted(sid for sid in allowed if sid is not None)


@endpoint("GET")
def executive_summary(request):
    site_param = request.GET.get("site_id")
    site_id = int(site_param) if site_param else None
    _require_perm(request.user, "bi.view", site_id)
    permitted = _permitted_site_ids(request.user, "bi.view")

    if site_id is None and permitted is not None:
        if len(permitted) == 1:
            site_id = permitted[0]
        else:
            # Aggregate across user's permitted sites only
            per_site = [compute_site_kpis(sid) for sid in permitted]
            totals = {
                key: str(sum((Decimal(r[key]) for r in per_site), Decimal("0.00")))
                for key in ("cash_balance", "ar_balance", "ap_balance", "revenue_mtd", "operating_expense_mtd", "operating_profit_mtd")
            }
            totals["site_id"] = None
            totals["permitted_site_ids"] = permitted
            totals["as_of"] = timezone.localdate().isoformat()
            totals["currency"] = "AED"
            return {"kpis": totals, "breaches": []}

    kpis = compute_site_kpis(site_id=site_id)
    breaches = evaluate_thresholds(kpis, site_id=site_id)
    return {"kpis": kpis, "breaches": breaches}


@endpoint("GET")
def cashflow_forecast(request):
    site_param = request.GET.get("site_id")
    site_id = int(site_param) if site_param else None
    horizon = int(request.GET.get("horizon_days", "90"))
    _require_perm(request.user, "bi.view", site_id)
    permitted = _permitted_site_ids(request.user, "bi.view")
    target_sites = [site_id] if site_id is not None else permitted
    return forecast_cashflow(site_ids=target_sites, horizon_days=horizon)


@endpoint("GET")
def site_comparison(request):
    _require_perm(request.user, "bi.view")
    permitted = _permitted_site_ids(request.user, "bi.view")
    return {"sites": benchmark_sites(site_ids=permitted)}


@endpoint("POST")
def create_snapshot(request):
    data = _body(request)
    site_id = data.get("site_id")
    site_id = int(site_id) if site_id is not None else None
    _require_perm(request.user, "bi.configure", site_id)
    snap = capture_snapshot(site_id=site_id, currency=data.get("currency", "AED"))
    audit(request.user, "bi.snapshot.created", f"ExecutiveSnapshot:{snap.pk}")
    return {"id": snap.pk, "snapshot_date": snap.snapshot_date.isoformat(), "metrics": snap.metrics_payload}, 201


@endpoint("GET", "POST")
def thresholds(request):
    if request.method == "GET":
        _require_perm(request.user, "bi.view")
        permitted = _permitted_site_ids(request.user, "bi.view")
        qs = KpiThreshold.objects.all()
        if permitted is not None:
            qs = qs.filter(site_id__in=permitted)
        return {
            "items": [
                {
                    "id": t.pk,
                    "site_id": t.site_id,
                    "metric_key": t.metric_key,
                    "comparator": t.comparator,
                    "threshold_value": str(t.threshold_value),
                    "is_active": t.is_active,
                }
                for t in qs
            ]
        }

    data = _body(request)
    site_id = data.get("site_id")
    site_id = int(site_id) if site_id is not None else None
    _require_perm(request.user, "bi.configure", site_id)
    metric_key = data.get("metric_key")
    comparator = data.get("comparator", "lt")
    if metric_key not in dict(KpiThreshold.METRIC_CHOICES) or comparator not in {"lt", "gt"}:
        raise Problem("invalid_threshold_spec", 400)

    obj, _ = KpiThreshold.objects.update_or_create(
        site_id=site_id,
        metric_key=metric_key,
        defaults={
            "comparator": comparator,
            "threshold_value": Decimal(str(data["threshold_value"])),
            "is_active": bool(data.get("is_active", True)),
            "updated_by": request.user,
        },
    )
    audit(request.user, "bi.threshold.saved", f"KpiThreshold:{obj.pk}")
    return {"id": obj.pk, "metric_key": obj.metric_key, "threshold_value": str(obj.threshold_value)}, 201


@endpoint("GET")
def export_summary_csv(request):
    _require_perm(request.user, "bi.export")
    permitted = _permitted_site_ids(request.user, "bi.view")
    rows = benchmark_sites(site_ids=permitted)
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="executive_bi_{date.today().isoformat()}.csv"'
    writer = csv.writer(resp)
    writer.writerow(["site_id", "site_name", "cash_balance", "ar_balance", "ap_balance", "revenue_mtd", "operating_profit_mtd", "operating_margin_pct"])
    for r in rows:
        writer.writerow([
            r.get("site_id"), r.get("site_name"), r.get("cash_balance"),
            r.get("ar_balance"), r.get("ap_balance"), r.get("revenue_mtd"),
            r.get("operating_profit_mtd"), r.get("operating_margin_pct"),
        ])
    return resp
