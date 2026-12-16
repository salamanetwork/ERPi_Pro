import csv
import io
import json
import zipfile
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from xml.sax.saxutils import escape

from django.db.models import Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache

from backbone.access import audit, has_permission, preload_scopes, scopes
from backbone.company_profile import branding
from backbone.http import Problem, endpoint
from .models import Account, CustomReportTemplate, Line

VALID_KINDS = frozenset({"asset", "liability", "equity", "revenue", "expense"})


def _q2(val) -> Decimal:
    if val is None:
        return Decimal("0.00")
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _body(request):
    if not request.body:
        return {}
    return json.loads(request.body.decode("utf-8"))


def _require_accounting(user, perm="accounting.view"):
    preload_scopes(user)
    if user.is_superuser:
        return
    if not has_permission(user, perm, ...):
        raise Problem("forbidden", 403)


def evaluate_custom_report(template: CustomReportTemplate, *, date_from: date, date_to: date, site_id: int | None = None, user=None) -> dict:
    accounts = Account.objects.filter(detail=True, active=True).order_by("code")
    kinds = [k for k in (template.account_kinds or []) if k in VALID_KINDS]
    if kinds:
        accounts = accounts.filter(kind__in=kinds)

    prefixes = [str(p).strip() for p in (template.account_code_prefixes or []) if str(p).strip()]
    if prefixes:
        q_pref = Q()
        for pref in prefixes:
            q_pref |= Q(code__startswith=pref)
        accounts = accounts.filter(q_pref)

    lines = Line.objects.filter(
        entry__posted_at__isnull=False,
        entry__date__gte=date_from,
        entry__date__lte=date_to,
        account__in=accounts,
    )
    if site_id is not None:
        lines = lines.filter(site_id=site_id)
    elif user is not None and not user.is_superuser:
        allowed = scopes(user, "accounting.view")
        if None not in allowed:
            lines = lines.filter(site_id__in=[s for s in allowed if s is not None])

    if template.cost_center_code:
        lines = lines.filter(reference__code=template.cost_center_code)

    totals_by_acc = {
        row["account_id"]: _q2(row["net"])
        for row in lines.values("account_id").annotate(net=Sum("amount"))
    }

    rows = []
    grand_debit = Decimal("0.00")
    grand_credit = Decimal("0.00")
    net_total = Decimal("0.00")

    for acc in accounts:
        raw = totals_by_acc.get(acc.pk, Decimal("0.00"))
        debit = raw if raw > Decimal("0.00") else Decimal("0.00")
        credit = -raw if raw < Decimal("0.00") else Decimal("0.00")
        natural = -raw if acc.kind in ("liability", "equity", "revenue") else raw
        grand_debit += debit
        grand_credit += credit
        net_total += natural
        rows.append({
            "account_id": acc.pk,
            "code": acc.code,
            "name": acc.name,
            "kind": acc.kind,
            "ifrs18_category": acc.ifrs18_category or "",
            "debit": f"{debit:.2f}",
            "credit": f"{credit:.2f}",
            "balance": f"{natural:.2f}",
        })

    return {
        "template": {
            "id": template.pk,
            "name_en": template.name_en,
            "name_ar": template.name_ar,
            "currency": template.currency,
            "cost_center_code": template.cost_center_code,
        },
        "period": {"from": date_from.isoformat(), "to": date_to.isoformat(), "site_id": site_id},
        "rows": rows,
        "totals": {
            "debit": f"{grand_debit:.2f}",
            "credit": f"{grand_credit:.2f}",
            "net_balance": f"{net_total:.2f}",
            "row_count": len(rows),
        },
    }


def _col_letter(idx: int) -> str:
    res = ""
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        res = chr(65 + rem) + res
    return res


def render_xlsx_bytes(report: dict) -> bytes:
    """Generate a valid standard Office Open XML (.xlsx) workbook in memory."""
    title = report["template"]["name_en"]
    period_str = f"Period: {report['period']['from']} to {report['period']['to']} | Currency: {report['template']['currency']}"
    sheet_rows = [
        [title],
        [period_str],
        [],
        ["Account Code", "Account Name", "Kind", "IFRS 18", "Debit", "Credit", "Balance"],
    ]
    for r in report["rows"]:
        sheet_rows.append([
            r["code"],
            r["name"],
            r["kind"],
            r["ifrs18_category"],
            float(r["debit"]),
            float(r["credit"]),
            float(r["balance"]),
        ])
    sheet_rows.append([
        "TOTAL",
        "",
        "",
        "",
        float(report["totals"]["debit"]),
        float(report["totals"]["credit"]),
        float(report["totals"]["net_balance"]),
    ])

    xml_rows = []
    for r_idx, row in enumerate(sheet_rows, start=1):
        cells = []
        for c_idx, val in enumerate(row):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, float)):
                cells.append(f'<c r="{ref}" t="n"><v>{val}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(str(val))}</t></is></c>')
        xml_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(xml_rows)}</sheetData>'
        '</worksheet>'
    )
    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="FinancialReport" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>'
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("xl/workbook.xml", workbook_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def _pdf_escape(text: str) -> str:
    ascii_safe = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in str(text))
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def render_pdf_bytes(report: dict) -> bytes:
    """Generate a valid standard PDF 1.4 financial report document in memory."""
    comp = branding().get("company_name") or "ERPi Pro Enterprise"
    lines = [
        f"{comp} - Custom Financial Report",
        f"Report: {report['template']['name_en']}",
        f"Period: {report['period']['from']} to {report['period']['to']} | Currency: {report['template']['currency']}",
        "-" * 78,
        f"{'Code':<12} {'Account Name':<32} {'Kind':<10} {'Debit':>10} {'Credit':>10} {'Balance':>12}",
        "-" * 78,
    ]
    for r in report["rows"][:45]:
        lines.append(
            f"{r['code'][:11]:<12} {r['name'][:31]:<32} {r['kind'][:9]:<10} {r['debit']:>10} {r['credit']:>10} {r['balance']:>12}"
        )
    lines.append("-" * 78)
    lines.append(
        f"{'TOTAL':<56} {report['totals']['debit']:>10} {report['totals']['credit']:>10} {report['totals']['net_balance']:>12}"
    )

    content_ops = ["BT", "/F1 9 Tf", "40 790 Td", "13 TL"]
    for idx, line in enumerate(lines):
        esc = _pdf_escape(line)
        if idx == 0:
            content_ops.append(f"({esc}) Tj")
        else:
            content_ops.append(f"T* ({esc}) Tj")
    content_ops.append("ET")
    stream_bytes = "\n".join(content_ops).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii") + stream_bytes + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
    ]

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_start = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode("ascii"))
    return bytes(pdf)


def _serialize_template(t: CustomReportTemplate) -> dict:
    return {
        "id": t.pk,
        "name_en": t.name_en,
        "name_ar": t.name_ar,
        "description": t.description,
        "currency": t.currency,
        "account_kinds": t.account_kinds,
        "account_code_prefixes": t.account_code_prefixes,
        "cost_center_code": t.cost_center_code,
        "default_format": t.default_format,
        "is_active": t.is_active,
    }


@never_cache
@endpoint("GET", "POST")
def custom_templates(request):
    if request.method == "GET":
        _require_accounting(request.user, "accounting.view")
        return {"items": [_serialize_template(t) for t in CustomReportTemplate.objects.all()]}

    _require_accounting(request.user, "accounting.setup")
    data = _body(request)
    name_en = (data.get("name_en") or "").strip()
    if not name_en:
        raise Problem("name_en_required", 400)
    kinds = [k for k in (data.get("account_kinds") or []) if k in VALID_KINDS]
    prefixes = [str(p).strip() for p in (data.get("account_code_prefixes") or []) if str(p).strip()]
    fmt = data.get("default_format", "xlsx")
    if fmt not in {"json", "csv", "xlsx", "pdf"}:
        fmt = "xlsx"

    tpl = CustomReportTemplate.objects.create(
        name_en=name_en,
        name_ar=(data.get("name_ar") or "").strip(),
        description=(data.get("description") or "").strip(),
        currency=(data.get("currency") or "AED").strip().upper()[:3] or "AED",
        account_kinds=kinds,
        account_code_prefixes=prefixes,
        cost_center_code=(data.get("cost_center_code") or "").strip()[:24],
        default_format=fmt,
        is_active=bool(data.get("is_active", True)),
        created_by=getattr(request.user, "username", ""),
    )
    audit(request.user, "accounting.custom_report.created", f"CustomReportTemplate:{tpl.pk}")
    return _serialize_template(tpl), 201


@never_cache
@endpoint("PATCH", "DELETE")
def custom_template_detail(request, pk: int):
    _require_accounting(request.user, "accounting.setup")
    tpl = get_object_or_404(CustomReportTemplate, pk=pk)
    if request.method == "DELETE":
        tpl.delete()
        audit(request.user, "accounting.custom_report.deleted", f"CustomReportTemplate:{pk}")
        return {"deleted": True}
    data = _body(request)
    if "name_en" in data:
        tpl.name_en = str(data["name_en"]).strip()
    if "name_ar" in data:
        tpl.name_ar = str(data["name_ar"]).strip()
    if "account_kinds" in data:
        tpl.account_kinds = [k for k in (data["account_kinds"] or []) if k in VALID_KINDS]
    if "account_code_prefixes" in data:
        tpl.account_code_prefixes = [str(p).strip() for p in (data["account_code_prefixes"] or []) if str(p).strip()]
    if "cost_center_code" in data:
        tpl.cost_center_code = str(data["cost_center_code"] or "").strip()[:24]
    if "is_active" in data:
        tpl.is_active = bool(data["is_active"])
    tpl.save()
    return _serialize_template(tpl)


@never_cache
@endpoint("GET")
def run_custom_report(request, pk: int):
    _require_accounting(request.user, "accounting.view")
    tpl = get_object_or_404(CustomReportTemplate, pk=pk)
    today = timezone.localdate()
    try:
        date_from = date.fromisoformat(request.GET.get("from") or today.replace(day=1).isoformat())
        date_to = date.fromisoformat(request.GET.get("to") or today.isoformat())
    except ValueError:
        raise Problem("invalid_date_range", 400)
    site_param = request.GET.get("site_id")
    site_id = int(site_param) if site_param else None
    fmt = (request.GET.get("format") or "json").lower()

    report = evaluate_custom_report(tpl, date_from=date_from, date_to=date_to, site_id=site_id, user=request.user)
    filename_base = f"custom_report_{tpl.pk}_{date_to.isoformat()}"

    if fmt == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{filename_base}.csv"'
        resp.write("\ufeff")
        writer = csv.writer(resp)
        writer.writerow(["Account Code", "Account Name", "Kind", "IFRS 18", "Debit", "Credit", "Balance"])
        for r in report["rows"]:
            writer.writerow([r["code"], r["name"], r["kind"], r["ifrs18_category"], r["debit"], r["credit"], r["balance"]])
        writer.writerow(["TOTAL", "", "", "", report["totals"]["debit"], report["totals"]["credit"], report["totals"]["net_balance"]])
        return resp

    if fmt == "xlsx":
        xlsx_data = render_xlsx_bytes(report)
        resp = HttpResponse(
            xlsx_data,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        resp["Content-Disposition"] = f'attachment; filename="{filename_base}.xlsx"'
        return resp

    if fmt == "pdf":
        pdf_data = render_pdf_bytes(report)
        resp = HttpResponse(pdf_data, content_type="application/pdf")
        resp["Content-Disposition"] = f'attachment; filename="{filename_base}.pdf"'
        return resp

    return report
