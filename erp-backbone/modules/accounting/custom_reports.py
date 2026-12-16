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
from backbone.http import Problem, endpoint
from .models import Account, CustomReportTemplate, Ledger, Line

VALID_KINDS = frozenset({"asset", "liability", "equity", "revenue", "income", "expense"})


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
    if not has_permission(user, perm, None if perm == "accounting.setup" else ...):
        raise Problem("forbidden", 403)


def report_scope(user, site_id):
    if user is None:
        raise Problem("forbidden", 403)
    allowed = {None} if user.is_superuser else scopes(user, "accounting.view")
    if not allowed or (site_id is not None and None not in allowed and site_id not in allowed):
        raise Problem("forbidden", 403)
    if site_id is not None:
        return [site_id]
    return None if None in allowed else list(allowed)


def resolve_ledger(currency):
    # accounting.services activates the canonical ledger at pk=1.
    ledger = Ledger.objects.filter(pk=1, activated_at__isnull=False).first()
    if not ledger or (currency and ledger.currency != currency):
        raise Problem("report_ledger_currency_mismatch", 409)
    return ledger


def evaluate_custom_report(template: CustomReportTemplate, *, date_from: date, date_to: date, site_id: int | None = None, user=None) -> dict:
    permitted = report_scope(user, site_id)
    if date_from > date_to:
        raise Problem("invalid_date_range", 400)
    ledger = resolve_ledger(template.currency)
    accounts = Account.objects.filter(detail=True, ledger=ledger).order_by("code")
    kinds = list(template.account_kinds or [])
    if any(k not in VALID_KINDS for k in kinds):
        raise Problem("invalid_account_kind", 400)
    if "revenue" in kinds and "income" not in kinds:
        kinds.append("income")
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
        entry__ledger=ledger,
        entry__date__lte=date_to,
        account__in=accounts,
    )
    if permitted is not None:
        lines = lines.filter(site_id__in=permitted)
    if template.cost_center_code:
        lines = lines.filter(cost_center__code=template.cost_center_code, cost_center__ledger=ledger)

    period = Q(entry__date__gte=date_from)
    totals_by_acc = {
        row["account_id"]: row
        for row in lines.order_by().values("account_id").annotate(
            opening=Sum("amount", filter=Q(entry__date__lt=date_from)),
            debits=Sum("amount", filter=period & Q(amount__gt=0)),
            credits=Sum("amount", filter=period & Q(amount__lt=0)),
        )
    }
    rows = []
    grand_debit = Decimal("0.00")
    grand_credit = Decimal("0.00")
    net_total = Decimal("0.00")

    pnl = bool(kinds) and set(kinds) <= {"income", "revenue", "expense"}
    opening_total = Decimal("0.00")
    for acc in accounts.filter(pk__in=totals_by_acc):
        values = totals_by_acc[acc.pk]
        if pnl and values["debits"] is None and values["credits"] is None:
            continue
        opening = Decimal("0.00") if pnl else _q2(values["opening"])
        debit = _q2(values["debits"])
        credit = _q2(values["credits"]).copy_abs()
        # P&L templates measure activity only. Ledger balances are debit-positive.
        raw = debit - credit
        natural = raw + opening
        if pnl:
            natural = -raw
        grand_debit += debit
        grand_credit += credit
        opening_total += opening
        net_total += natural
        rows.append({
            "opening": f"{opening:.2f}",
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
            "currency": ledger.currency,
            "ledger_id": ledger.pk,
            "basis": "period_result" if pnl else "signed_closing",
            "cost_center_code": template.cost_center_code,
        },
        "period": {"from": date_from.isoformat(), "to": date_to.isoformat(), "site_id": site_id},
        "rows": rows,
        "totals": {
            "opening": f"{opening_total:.2f}",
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
        ["Account Code", "Account Name", "Kind", "IFRS 18", "Opening (Dr+)", "Debit", "Credit", "Balance"],
    ]
    for r in report["rows"]:
        sheet_rows.append([
            r["code"],
            r["name"],
            r["kind"],
            r["ifrs18_category"],
            Decimal(r["opening"]),
            Decimal(r["debit"]),
            Decimal(r["credit"]),
            Decimal(r["balance"]),
        ])
    sheet_rows.append([
        "TOTAL",
        "",
        "",
        "",
        Decimal(report["totals"]["opening"]),
        Decimal(report["totals"]["debit"]),
        Decimal(report["totals"]["credit"]),
        Decimal(report["totals"]["net_balance"]),
    ])

    xml_rows = []
    for r_idx, row in enumerate(sheet_rows, start=1):
        cells = []
        for c_idx, val in enumerate(row):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, Decimal)):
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


def render_pdf_bytes(report: dict) -> bytes:
    """Rasterize shaped Arabic and Latin text one page at a time using Pillow."""
    from pathlib import Path
    from PIL import Image, ImageDraw, ImageFont, features

    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    if not font_path.exists():
        font_path = Path(__file__).resolve().parents[1] / "subscriptions" / "fonts" / "DejaVuSans.ttf"
    if not font_path.exists() or not features.check("raqm"):
        raise Problem("report_requires_dejavu_and_raqm", 503)
    font = ImageFont.truetype(str(font_path), 21)
    template = report["template"]
    period = report["period"]
    rows = report["rows"]
    output = io.BytesIO()
    limit = 30
    pages = max(1, (len(rows) + limit - 1) // limit)
    rendered_pages = []
    for page in range(pages):
        image = Image.new("RGB", (1800, 1320), "white")
        draw = ImageDraw.Draw(image)

        def cell(x, y, width, value, right=False):
            label = str(value)
            length = font.getlength(label)
            face = font
            if length > width:
                face = font.font_variant(size=max(6, int(21 * width / length)))
            draw.text((x + width if right else x, y), label, font=face, fill="#142536",
                      anchor="rt" if right else "lt")

        cell(40, 30, 1700, f"{template['name_en']}  {template['name_ar']}")
        cell(40, 70, 1700, f"{period['from']} - {period['to']}   {template['currency']}   "
             f"{template['basis']}   |   {page + 1}/{pages}")
        columns = [("code", "Code", 180), ("name", "Account", 480),
                   ("opening", "Opening (Dr+)", 260), ("debit", "Debit", 260),
                   ("credit", "Credit", 260), ("balance", "Balance", 260)]

        def line(y, row=None):
            x = 40
            for key, title, width in columns:
                cell(x, y, width - 12, title if row is None else row[key], x >= 700)
                x += width

        line(120)
        for index, row in enumerate(rows[page * limit:(page + 1) * limit]):
            line(164 + index * 36, row)
        if page == pages - 1:
            line(1260, {**report["totals"], "code": "TOTAL", "name": "",
                        "balance": report["totals"]["net_balance"]})
        rendered_pages.append(image)
    try:
        rendered_pages[0].save(
            output,
            format="PDF",
            save_all=True,
            append_images=rendered_pages[1:],
            resolution=150,
            quality=92,
        )
    finally:
        for img in rendered_pages:
            img.close()
    return output.getvalue()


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

    ledger = resolve_ledger((data.get("currency") or "").strip().upper())
    tpl = CustomReportTemplate.objects.create(
        name_en=name_en,
        name_ar=(data.get("name_ar") or "").strip(),
        description=(data.get("description") or "").strip(),
        currency=ledger.currency,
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
    try:
        site_id = int(site_param) if site_param else None
    except ValueError:
        raise Problem("invalid_site", 400)
    fmt = (request.GET.get("format") or "json").lower()

    report = evaluate_custom_report(tpl, date_from=date_from, date_to=date_to, site_id=site_id, user=request.user)
    filename_base = f"custom_report_{tpl.pk}_{date_to.isoformat()}"

    if fmt == "csv":
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{filename_base}.csv"'
        resp.write("\ufeff")
        writer = csv.writer(resp)
        writer.writerow(["Account Code", "Account Name", "Kind", "IFRS 18", "Opening (Dr+)", "Debit", "Credit", "Balance"])
        for r in report["rows"]:
            writer.writerow([r["code"], r["name"], r["kind"], r["ifrs18_category"], r["opening"], r["debit"], r["credit"], r["balance"]])
        writer.writerow(["TOTAL", "", "", "", report["totals"]["opening"], report["totals"]["debit"], report["totals"]["credit"], report["totals"]["net_balance"]])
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
