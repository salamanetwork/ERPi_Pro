from datetime import date
from decimal import Decimal
from django.db.models import Sum
from backbone.models import Site
from accounting.models import Account, IntercompanyEliminationRule, Line

ZERO = Decimal("0.00")


def _q2(val: Decimal | None) -> Decimal:
    return (val or ZERO).quantize(Decimal("0.01"))


def build_consolidated_statements(
    ledger,
    *,
    statement: str,
    start: date | None = None,
    end: date,
    site_ids: list[int] | None = None,
    allowed_sites=None,
) -> dict:
    sites_qs = Site.objects.filter(active=True).order_by("id")
    if allowed_sites is not None and None not in allowed_sites:
        scoped_ids = [s for s in allowed_sites if s is not None]
        sites_qs = sites_qs.filter(id__in=scoped_ids)
    if site_ids:
        sites_qs = sites_qs.filter(id__in=site_ids)
    sites = list(sites_qs)
    selected_site_ids = [s.id for s in sites]

    if statement == "income_statement":
        if start is None:
            start = end.replace(day=1)
        qs = Line.objects.filter(
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__gte=start,
            entry__date__lte=end,
            site_id__in=selected_site_ids,
        )
        target_kinds = ("revenue", "expense")
        rule_kind = IntercompanyEliminationRule.KIND_INCOME_STATEMENT
    else:
        statement = "balance_sheet"
        qs = Line.objects.filter(
            entry__ledger=ledger,
            entry__posted_at__isnull=False,
            entry__date__lte=end,
            site_id__in=selected_site_ids,
        )
        target_kinds = ("asset", "liability", "equity")
        rule_kind = IntercompanyEliminationRule.KIND_BALANCE_SHEET

    accounts = list(Account.objects.filter(ledger=ledger, detail=True, kind__in=target_kinds).order_by("code"))
    rules = list(
        IntercompanyEliminationRule.objects.filter(
            ledger=ledger, active=True, elimination_kind=rule_kind
        ).select_related("source_account", "reciprocal_account")
    )

    # Pre-aggregate (account_id, site_id) -> raw debit-positive sum
    raw_map: dict[tuple[int, int], Decimal] = {}
    for row in qs.values("account_id", "site_id").annotate(total=Sum("amount")):
        raw_map[(row["account_id"], row["site_id"])] = _q2(row["total"])

    # Compute elimination adjustments per account_id
    elim_by_account: dict[int, Decimal] = {}
    elimination_entries = []
    unreconciled_ic_delta = ZERO

    for rule in rules:
        src_acc = rule.source_account
        rec_acc = rule.reciprocal_account
        src_raw = _q2(sum((raw_map.get((src_acc.id, sid), ZERO) for sid in selected_site_ids), ZERO))
        rec_raw = _q2(sum((raw_map.get((rec_acc.id, sid), ZERO) for sid in selected_site_ids), ZERO))
        # Natural display sign: debit-positive for asset/expense, credit-positive (-raw) for liability/equity/revenue
        src_disp = src_raw if src_acc.kind in ("asset", "expense") else _q2(-src_raw)
        rec_disp = rec_raw if rec_acc.kind in ("asset", "expense") else _q2(-rec_raw)
        elim_amount = _q2(min(abs(src_disp), abs(rec_disp)))
        delta = _q2(src_disp - rec_disp)
        unreconciled_ic_delta = _q2(unreconciled_ic_delta + delta)

        if elim_amount > ZERO:
            src_sign = Decimal("-1.00") if src_disp >= ZERO else Decimal("1.00")
            rec_sign = Decimal("-1.00") if rec_disp >= ZERO else Decimal("1.00")
            elim_by_account[src_acc.id] = _q2(elim_by_account.get(src_acc.id, ZERO) + (src_sign * elim_amount))
            elim_by_account[rec_acc.id] = _q2(elim_by_account.get(rec_acc.id, ZERO) + (rec_sign * elim_amount))

        elimination_entries.append({
            "rule_id": rule.id,
            "code": rule.code,
            "name": rule.name,
            "source_account_code": src_acc.code,
            "source_account_name": src_acc.name,
            "source_balance": str(src_disp),
            "reciprocal_account_code": rec_acc.code,
            "reciprocal_account_name": rec_acc.name,
            "reciprocal_balance": str(rec_disp),
            "eliminated_amount": str(elim_amount),
            "unreconciled_delta": str(delta),
        })

    sections: dict[str, list[dict]] = {k: [] for k in target_kinds}
    section_totals: dict[str, dict[str, Decimal]] = {
        k: {"combined": ZERO, "eliminations": ZERO, "consolidated": ZERO} for k in target_kinds
    }

    for acc in accounts:
        by_site = {}
        combined = ZERO
        for s in sites:
            raw_val = raw_map.get((acc.id, s.id), ZERO)
            disp_val = raw_val if acc.kind in ("asset", "expense") else _q2(-raw_val)
            by_site[str(s.id)] = str(disp_val)
            combined = _q2(combined + disp_val)
        elim_val = _q2(elim_by_account.get(acc.id, ZERO))
        consolidated = _q2(combined + elim_val)
        if combined == ZERO and elim_val == ZERO:
            continue

        sections[acc.kind].append({
            "account_id": acc.id,
            "code": acc.code,
            "name": acc.name,
            "kind": acc.kind,
            "by_site": by_site,
            "combined": str(combined),
            "eliminations": str(elim_val),
            "consolidated": str(consolidated),
        })
        section_totals[acc.kind]["combined"] = _q2(section_totals[acc.kind]["combined"] + combined)
        section_totals[acc.kind]["eliminations"] = _q2(section_totals[acc.kind]["eliminations"] + elim_val)
        section_totals[acc.kind]["consolidated"] = _q2(section_totals[acc.kind]["consolidated"] + consolidated)

    if statement == "income_statement":
        totals_payload = {
            "revenue": {k: str(v) for k, v in section_totals["revenue"].items()},
            "expenses": {k: str(v) for k, v in section_totals["expense"].items()},
            "net_income": {
                k: str(_q2(section_totals["revenue"][k] - section_totals["expense"][k]))
                for k in ("combined", "eliminations", "consolidated")
            },
        }
    else:
        totals_payload = {
            "assets": {k: str(v) for k, v in section_totals["asset"].items()},
            "liabilities": {k: str(v) for k, v in section_totals["liability"].items()},
            "equity": {k: str(v) for k, v in section_totals["equity"].items()},
            "liabilities_and_equity": {
                k: str(_q2(section_totals["liability"][k] + section_totals["equity"][k]))
                for k in ("combined", "eliminations", "consolidated")
            },
        }

    return {
        "report": "consolidated_statements",
        "standard": "IFRS 10",
        "statement": statement,
        "currency": ledger.currency,
        "start": start.isoformat() if start else None,
        "end": end.isoformat(),
        "entities": [{"id": s.id, "name": s.name} for s in sites],
        "sections": sections,
        "eliminations": elimination_entries,
        "unreconciled_intercompany_delta": str(unreconciled_ic_delta),
        "is_intercompany_reconciled": unreconciled_ic_delta == ZERO,
        "totals": totals_payload,
    }
