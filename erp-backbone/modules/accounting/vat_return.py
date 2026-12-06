from datetime import date
from decimal import Decimal
from django.db.models import Q, Sum
from accounting.models import Account, Line, Reference, TaxReturnFiling

ZERO = Decimal("0.00")


def _q2(val: Decimal | None) -> Decimal:
    return (val or ZERO).quantize(Decimal("0.01"))


def _classify_tax_account(acc: Account) -> str | None:
    code = (acc.code or "").upper()
    name = (acc.name or "").lower()
    if "REVERSE-CHARGE" in code or "RCM" in code or "reverse charge" in name:
        return "reverse_charge"
    if acc.kind == "liability" and ("VAT" in code or "TAX" in code or "vat" in name or "output tax" in name or "sales tax" in name):
        return "output"
    if acc.kind == "asset" and ("VAT" in code or "EXP-TAX" in code or "TAX" in code or "vat" in name or "input tax" in name or "recoverable" in name):
        return "input"
    return None


def build_vat_return_report(
    ledger,
    *,
    start: date,
    end: date,
    allowed_sites=None,
    site_filter: int | None = None,
) -> dict:
    qs = Line.objects.filter(
        entry__ledger=ledger,
        entry__posted_at__isnull=False,
        entry__date__gte=start,
        entry__date__lte=end,
    ).select_related("entry", "account", "site")

    if allowed_sites is not None and None not in allowed_sites:
        scoped_ids = [s for s in allowed_sites if s is not None]
        qs = qs.filter(Q(site_id__in=scoped_ids) | Q(site_id__isnull=True))
    if site_filter is not None:
        qs = qs.filter(site_id=site_filter)

    tax_accounts = {}
    for acc in Account.objects.filter(ledger=ledger, detail=True):
        bucket = _classify_tax_account(acc)
        if bucket:
            tax_accounts[acc.id] = (acc, bucket)

    output_vat = ZERO
    input_vat = ZERO
    reverse_charge_vat = ZERO
    account_breakdown = []
    audit_lines = []

    for acc_id, (acc, bucket) in sorted(tax_accounts.items(), key=lambda kv: kv[1][0].code):
        acc_lines = list(qs.filter(account_id=acc_id).order_by("entry__date", "entry_id", "id"))
        if not acc_lines:
            continue
        raw_sum = _q2(sum((ln.amount for ln in acc_lines), ZERO))
        # Output VAT is credit-normal (-raw_sum); Input VAT is debit-normal (+raw_sum)
        normalized = _q2(-raw_sum) if bucket in ("output", "reverse_charge") else _q2(raw_sum)
        if bucket == "output":
            output_vat = _q2(output_vat + normalized)
        elif bucket == "input":
            input_vat = _q2(input_vat + normalized)
        elif bucket == "reverse_charge":
            reverse_charge_vat = _q2(reverse_charge_vat + normalized)

        account_breakdown.append({
            "account_id": acc.id,
            "code": acc.code,
            "name": acc.name,
            "bucket": bucket,
            "lines_count": len(acc_lines),
            "tax_amount": str(normalized),
        })
        for ln in acc_lines[:200]:
            signed_tax = _q2(-ln.amount) if bucket in ("output", "reverse_charge") else _q2(ln.amount)
            audit_lines.append({
                "line_id": ln.id,
                "entry_id": ln.entry_id,
                "entry_number": ln.entry.number,
                "date": ln.entry.date.isoformat(),
                "description": ln.entry.description,
                "account_code": acc.code,
                "account_name": acc.name,
                "bucket": bucket,
                "site_id": ln.site_id,
                "site_name": ln.site.name if ln.site_id else None,
                "tax_amount": str(signed_tax),
            })

    # Taxable base approximation from revenue & expense lines in the period
    standard_rated_sales = _q2(
        -(qs.filter(account__kind="revenue").aggregate(t=Sum("amount"))["t"] or ZERO)
    )
    standard_rated_expenses = _q2(
        qs.filter(account__kind="expense").aggregate(t=Sum("amount"))["t"] or ZERO
    )
    net_vat_payable = _q2(output_vat + reverse_charge_vat - input_vat)

    tax_refs = [
        {
            "id": r.id,
            "code": r.code,
            "name": r.name,
            "rate": str(r.rate) if r.rate is not None else "0.0000",
            "starts": r.starts.isoformat() if r.starts else None,
        }
        for r in Reference.objects.filter(ledger=ledger, kind="tax").order_by("code", "-starts")
    ]

    filings_qs = TaxReturnFiling.objects.filter(ledger=ledger, date_from__lte=end, date_to__gte=start)
    if site_filter is not None:
        filings_qs = filings_qs.filter(Q(site_id=site_filter) | Q(site_id__isnull=True))
    existing_filings = [
        {
            "id": f.id,
            "date_from": f.date_from.isoformat(),
            "date_to": f.date_to.isoformat(),
            "status": f.status,
            "tax_authority": f.tax_authority,
            "filing_reference": f.filing_reference,
            "net_vat_payable": str(f.net_vat_payable),
            "filed_by": f.filed_by,
            "filed_at": f.filed_at.isoformat() if f.filed_at else None,
        }
        for f in filings_qs[:20]
    ]

    boxes = [
        {"box": "1", "label": "Standard-rated sales & outputs", "base_amount": str(standard_rated_sales), "vat_amount": str(output_vat)},
        {"box": "2", "label": "Reverse charge supplies & imports", "base_amount": "0.00", "vat_amount": str(reverse_charge_vat)},
        {"box": "3", "label": "Total output & reverse-charge VAT due", "base_amount": str(standard_rated_sales), "vat_amount": str(_q2(output_vat + reverse_charge_vat))},
        {"box": "4", "label": "Recoverable input VAT on expenses & purchases", "base_amount": str(standard_rated_expenses), "vat_amount": str(input_vat)},
        {"box": "5", "label": "Net VAT payable / (refundable)", "base_amount": str(_q2(standard_rated_sales - standard_rated_expenses)), "vat_amount": str(net_vat_payable)},
    ]

    return {
        "report": "vat_return",
        "currency": ledger.currency,
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "site_id": site_filter,
        "summary": {
            "standard_rated_sales": str(standard_rated_sales),
            "standard_rated_expenses": str(standard_rated_expenses),
            "output_vat": str(output_vat),
            "reverse_charge_vat": str(reverse_charge_vat),
            "input_vat": str(input_vat),
            "net_vat_payable": str(net_vat_payable),
            "audit_lines_count": len(audit_lines),
        },
        "boxes": boxes,
        "accounts": account_breakdown,
        "tax_references": tax_refs,
        "filings": existing_filings,
        "audit_lines": audit_lines,
    }
