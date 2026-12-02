import csv
import io
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from itertools import combinations
from django.db.models import Q, Sum
from backbone.http import Problem, string, identifier
from accounting.models import Account, ExchangeRate, Line
from accounting.services import ledger_lock, period_for, posted_entry
from .models import BankMatch, BankStatementLine, ClearedLine
from .ofx_parser import parse_ofx_bytes

ZERO = Decimal("0.00")


def money(value, key):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or abs(amount) >= 10**18 or amount != amount.quantize(Decimal(".01")):
            raise ValueError()
        return amount
    except (InvalidOperation, ValueError):
        raise Problem("invalid_amount", field=key)


def day(value, key):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise Problem("invalid_date", field=key)


def balances(statement):
    sums = statement.lines.aggregate(total=Sum("amount"), cleared=Sum("amount", filter=Q(match__isnull=False)))
    computed = statement.opening_balance + (sums["total"] or ZERO)
    cleared = sums["cleared"] or ZERO
    fx_total = (
        BankMatch.objects.filter(statement=statement).aggregate(total=Sum("realized_fx_gain_loss"))["total"] or ZERO
    )
    return {
        **{
            k: format(v, ".2f")
            for k, v in dict(
                opening=statement.opening_balance,
                closing=statement.statement_ending_balance,
                computed_ending_balance=computed,
                cleared=cleared,
                integrity_difference=statement.statement_ending_balance - computed,
                difference=statement.statement_ending_balance - statement.opening_balance - cleared,
            ).items()
        },
        "realized_fx_total": format(fx_total, ".2f"),
    }


def _fx_realized_account(ledger):
    acct = (
        Account.objects.filter(ledger=ledger, code="FX-REALIZED", active=True, detail=True).first()
        or Account.objects.filter(ledger=ledger, code="FX-REALIZED-GAIN", active=True, detail=True).first()
    )
    if acct:
        return acct
    acct, _ = Account.objects.get_or_create(
        ledger=ledger,
        code="FX-REALIZED",
        defaults={
            "name": "Realized FX Gain/Loss",
            "kind": "expense",
                        "detail": True,
            "control": False,
            "active": True,
        },
    )
    return acct


def _spot_rate(ledger, from_currency, on_date):
    if not from_currency or from_currency == ledger.currency:
        return Decimal("1.00000000")
    spot = (
        ExchangeRate.objects.filter(
            ledger=ledger,
            from_currency=from_currency,
            to_currency=ledger.currency,
            rate_type="SPOT",
            effective_date__lte=on_date,
        )
        .order_by("-effective_date", "-id")
        .values_list("rate", flat=True)
        .first()
    )
    return Decimal(str(spot)).quantize(Decimal("0.00000001")) if spot else None


def prepare_lines(statement, rows):
    previous = statement.lines.order_by("-id").first()
    last = previous.date if previous else statement.start
    balance = Decimal(balances(statement)["computed_ending_balance"])
    prepared = []
    for i, row in enumerate(rows, 1):
        try:
            when = day(row.get("date"), "date")
            if not last <= when <= statement.end:
                raise Problem("date_outside_statement", field="date")
            amount = money(row.get("amount"), "amount")
            if not amount:
                raise Problem("invalid_amount", field="amount")
            balance += amount
            running = row.get("running_balance")
            if running not in (None, "") and money(running, "running_balance") != balance:
                raise Problem("running_balance_mismatch", field="running_balance")
            rate = Decimal("1.00000000")
            if row.get("exchange_rate") not in (None, ""):
                try:
                    rate = Decimal(str(row["exchange_rate"])).quantize(Decimal("0.00000001"))
                    if not rate.is_finite() or rate <= 0:
                        raise ValueError()
                except (InvalidOperation, ValueError):
                    raise Problem("invalid_exchange_rate", field=f"rows.{i}.exchange_rate") from None
            base_amt = (amount * rate).quantize(Decimal("0.01"))
            prepared.append(
                BankStatementLine(
                    statement=statement,
                    date=when,
                    description=string(row, "description", 300),
                    reference=string(row, "reference", 150, required=False),
                    exchange_rate=rate,
                    amount=amount,
                    base_amount=base_amt,
                    running_balance=balance if running not in (None, "") else None,
                )
            )
            last = when
        except Problem as error:
            raise Problem(error.code, field=f"rows.{i}.{next(iter(error.fields), 'value')}") from None
    return prepared


def csv_rows(content, mapping):
    try:
        reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
        columns = reader.fieldnames or []
        if not columns or len(columns) > 40 or len(set(columns)) != len(columns) or any(not c.strip() for c in columns):
            raise Problem("invalid_csv_header")
        if mapping is None:
            return columns, []
        allowed_keys = {"date", "description", "reference", "amount", "debit", "credit", "running_balance", "exchange_rate"}
        if not isinstance(mapping, dict) or not set(mapping.keys()) <= allowed_keys or any(v not in columns for v in mapping.values()):
            raise Problem("invalid_column_mapping")
        if not {"date", "description"} <= mapping.keys() or not (("amount" in mapping) ^ bool({"debit", "credit"} & mapping.keys())):
            raise Problem("invalid_column_mapping")
        if len(set(mapping.values())) != len(mapping):
            raise Problem("invalid_column_mapping")
        rows = []
        for i, raw in enumerate(reader, 1):
            if i > 5000 or None in raw or None in raw.values():
                raise Problem("invalid_csv_row", field=f"rows.{i}")
            row = {key: raw[col].strip() for key, col in mapping.items()}
            if "amount" not in row:
                debit = money(row.get("debit") or 0, f"rows.{i}.debit")
                credit = money(row.get("credit") or 0, f"rows.{i}.credit")
                if min(debit, credit) < 0 or debit and credit:
                    raise Problem("invalid_debit_credit", field=f"rows.{i}")
                row["amount"] = credit - debit
            rows.append(row)
        if not rows:
            raise Problem("empty_csv")
        return columns, rows
    except (csv.Error, UnicodeError):
        raise Problem("invalid_csv")


def ofx_rows(content, statement):
    parsed = parse_ofx_bytes(content, statement)
    return parsed["currency"], parsed["ledger_balance"], parsed["rows"]


def eligible(s):
    return Line.objects.filter(
        account_id=s.profile.account_id,
        site_id=s.profile.site_id,
        entry__ledger_id=s.profile.account.ledger_id,
        entry__posted_at__isnull=False,
        entry__date__lte=s.end,
        clearedline__isnull=True,
    )


def source(line):
    entry = line.entry
    payment = getattr(entry, "settlement", None)
    ap = getattr(entry, "supplier_settlement", None)
    sale = getattr(getattr(entry, "posting", None), "sale", None)
    if payment:
        return payment.reference, payment.claim.employee.name
    if ap:
        return ap.reference, ap.supplier.name
    if sale:
        return sale.document.number, sale.document.customer.name
    return entry.number, ""


def id_list(data, key):
    values = data.get(key)
    if not isinstance(values, list) or not 1 <= len(values) <= 500:
        raise Problem("invalid_selection", field=key)
    ids = [identifier(x, key) for x in values]
    if len(set(ids)) != len(ids):
        raise Problem("duplicate_selection", field=key)
    return ids


def _line_base_amount(line):
    if line.base_amount is not None:
        return line.base_amount
    return (line.amount * line.exchange_rate).quantize(Decimal("0.01"))


def match(s, bank_ids, gl_ids, user):
    bank = list(s.lines.filter(pk__in=bank_ids, match=None).order_by("pk").select_for_update())
    list(
        Line.objects.filter(pk__in=gl_ids, site_id=s.profile.site_id, account_id=s.profile.account_id)
        .order_by("pk")
        .select_for_update()
        .values_list("pk", flat=True)
    )
    gl = list(eligible(s).filter(pk__in=gl_ids))
    if len(bank) != len(bank_ids) or len(gl) != len(gl_ids):
        raise Problem("line_unavailable", 409)
    if min(len(bank), len(gl)) != 1:
        raise Problem("match_total_mismatch", 409)

    bank_total = sum(_line_base_amount(x) for x in bank)
    gl_total = sum(x.amount for x in gl)
    fx_diff = (bank_total - gl_total).quantize(Decimal("0.01"))

    ledger = s.profile.account.ledger
    is_foreign = bool(s.profile.currency and s.profile.currency != ledger.currency)
    fx_entry = None
    cleared_extra = []

    if fx_diff != ZERO:
        if not is_foreign:
            raise Problem("match_total_mismatch", 409)
        post_date = max(x.date for x in bank)
        if not ledger.activated_at or (ledger.cutoff and post_date < ledger.cutoff):
            raise Problem("finance_not_active", 409)
        fx_realized = _fx_realized_account(ledger)
        if not fx_realized.active or not s.profile.account.active:
            raise Problem("inactive_account", 409)
        site = s.profile.site_id
        fx_entry = posted_entry(
            ledger,
            period_for(ledger, post_date),
            post_date,
            user.username,
            f"Bank statement {s.pk} realized FX difference",
            "bank_fx",
            [(s.profile.account, fx_diff, site, None), (fx_realized, -fx_diff, site, None)],
        )
        cleared_extra.append(fx_entry.lines.get(account=s.profile.account))

    group = BankMatch.objects.create(
        statement=s,
        actor=user,
        realized_fx_gain_loss=fx_diff if is_foreign else ZERO,
        fx_posting_entry=fx_entry,
    )
    ClearedLine.objects.bulk_create([ClearedLine(match=group, line=x) for x in (gl + cleared_extra)])
    s.lines.filter(pk__in=bank_ids).update(match=group)
    return group


def unmatch(s, group, user):
    if group.fx_posting_entry_id:
        orig = group.fx_posting_entry
        ledger = orig.ledger
        if not ledger.activated_at or (ledger.cutoff and orig.date < ledger.cutoff):
            raise Problem("finance_not_active", 409)
        rev_lines = [
            (line.account, -line.amount, line.site_id, None)
            for line in orig.lines.select_related("account").all()
        ]
        posted_entry(
            ledger,
            period_for(ledger, orig.date),
            orig.date,
            user.username,
            f"Reversal of {orig.number} (Bank statement {s.pk} unmatch)",
            "bank_fx_rev",
            rev_lines,
        )
        group.realized_fx_gain_loss = ZERO
        group.save(update_fields=["realized_fx_gain_loss"])
    s.lines.filter(match=group).update(match=None)
    ClearedLine.objects.filter(match=group).delete()


def adjust(s, data, user):
    ledger = ledger_lock()
    bank = s.lines.select_for_update().filter(pk=identifier(data.get("line_id"), "line_id"), match=None).first()
    if not bank:
        raise Problem("line_unavailable", 409)
    if not ledger.activated_at or ledger.cutoff and bank.date < ledger.cutoff:
        raise Problem("finance_not_active", 409)
    kind = data.get("kind")
    is_foreign = bool(s.profile.currency and s.profile.currency != ledger.currency)
    bank_base = _line_base_amount(bank)

    if kind == "rounding":
        gl_ids = id_list(data, "gl_ids")
        existing = list(eligible(s).filter(pk__in=gl_ids))
        if len(existing) != len(gl_ids):
            raise Problem("line_unavailable", 409)
        diff_amount = bank_base - sum(x.amount for x in existing)
        if not diff_amount or abs(diff_amount) > s.profile.tolerance:
            raise Problem("outside_tolerance", 409)
        offset = s.profile.charges if diff_amount < 0 else s.profile.interest
        if not offset.active or not s.profile.account.active:
            raise Problem("inactive_account", 409)
        site = s.profile.site_id
        entry = posted_entry(
            ledger,
            period_for(ledger, bank.date),
            bank.date,
            user.username,
            f"Bank statement {s.pk} / rounding: {bank.description}",
            "bank_adj",
            [(s.profile.account, diff_amount, site, None), (offset, -diff_amount, site, None)],
        )
        match(s, [bank.pk], gl_ids + [entry.lines.get(account=s.profile.account).pk], user)
        return entry.pk

    if kind != ("fee" if bank.amount < 0 else "interest"):
        raise Problem("invalid_adjustment", field="kind")
    offset = s.profile.charges if bank.amount < 0 else s.profile.interest
    if not offset.active or not s.profile.account.active:
        raise Problem("inactive_account", 409)

    site = s.profile.site_id
    spot = _spot_rate(ledger, s.profile.currency, bank.date) if is_foreign else None
    if is_foreign and spot and spot != bank.exchange_rate:
        spot_base = (bank.amount * spot).quantize(Decimal("0.01"))
        fx_diff = (bank_base - spot_base).quantize(Decimal("0.01"))
        fx_realized = _fx_realized_account(ledger)
        if not fx_realized.active:
            raise Problem("inactive_account", 409)
        entry_lines = [(s.profile.account, bank_base, site, None), (offset, -spot_base, site, None)]
        if fx_diff != ZERO:
            entry_lines.append((fx_realized, -fx_diff, site, None))
        entry = posted_entry(
            ledger,
            period_for(ledger, bank.date),
            bank.date,
            user.username,
            f"Bank statement {s.pk} / {kind} (FX): {bank.description}",
            "bank_adj",
            entry_lines,
        )
        group = match(s, [bank.pk], [entry.lines.get(account=s.profile.account).pk], user)
        if fx_diff != ZERO:
            group.realized_fx_gain_loss = fx_diff
            group.save(update_fields=["realized_fx_gain_loss"])
        return entry.pk

    entry = posted_entry(
        ledger,
        period_for(ledger, bank.date),
        bank.date,
        user.username,
        f"Bank statement {s.pk} / {kind}: {bank.description}",
        "bank_adj",
        [(s.profile.account, bank_base, site, None), (offset, -bank_base, site, None)],
    )
    match(s, [bank.pk], [entry.lines.get(account=s.profile.account).pk], user)
    return entry.pk


def _score_candidate(bank_line, gl_line, tolerance):
    bank_base = _line_base_amount(bank_line)
    amt_diff = abs(gl_line.amount - bank_base)
    if amt_diff > tolerance:
        return None
    amount_score = 60 if amt_diff == ZERO else max(35, int(60 - (amt_diff / max(tolerance, Decimal("0.01"))) * 25))

    day_diff = abs((gl_line.entry.date - bank_line.date).days)
    if day_diff > 7:
        return None
    date_score = 20 if day_diff == 0 else (15 if day_diff <= 3 else 8)

    ref, party = source(gl_line)
    haystack = f"{gl_line.entry.description} {ref} {party}".lower()
    ref_score = 0
    if bank_line.reference and bank_line.reference.lower() in haystack:
        ref_score = 20
    else:
        tokens = [w.lower() for w in bank_line.description.split() if len(w) >= 3][:6]
        if any(tok in haystack for tok in tokens):
            ref_score = 12

    return amount_score + date_score + ref_score


def auto_suggest_matches(statement):
    tolerance = max(statement.profile.tolerance or ZERO, Decimal("0.01"))
    unmatched_bank = list(statement.lines.filter(match=None).order_by("date", "id"))
    gl_pool = list(
        eligible(statement).select_related(
            "entry__settlement__claim__employee",
            "entry__supplier_settlement__supplier",
            "entry__posting__sale__document__customer",
        )
    )
    suggestions = []
    for b in unmatched_bank:
        bank_base = _line_base_amount(b)
        scored = []
        for g in gl_pool:
            score = _score_candidate(b, g, tolerance)
            if score is not None:
                ref, party = source(g)
                scored.append(
                    {
                        "score": score,
                        "match_type": "1:1",
                        "gl_ids": [g.pk],
                        "gl_total": format(g.amount, ".2f"),
                        "fx_diff": format((bank_base - g.amount).quantize(Decimal("0.01")), ".2f"),
                        "entries": [
                            {
                                "id": g.pk,
                                "entry": g.entry_id,
                                "date": str(g.entry.date),
                                "description": g.entry.description,
                                "reference": ref,
                                "party": party,
                                "amount": format(g.amount, ".2f"),
                            }
                        ],
                    }
                )

        # Also check 1:N combinations (2 or 3 GL lines within +/- 3 days) when no exact 100-score 1:1 exists
        if not any(item["score"] >= 95 for item in scored):
            near_gl = [g for g in gl_pool if abs((g.entry.date - b.date).days) <= 3][:15]
            for r in (2, 3):
                for combo in combinations(near_gl, r):
                    combo_sum = sum(x.amount for x in combo)
                    if abs(combo_sum - bank_base) <= tolerance:
                        scored.append(
                            {
                                "score": 82 if combo_sum == bank_base else 74,
                                "match_type": f"1:{r}",
                                "gl_ids": [x.pk for x in combo],
                                "gl_total": format(combo_sum, ".2f"),
                                "fx_diff": format((bank_base - combo_sum).quantize(Decimal("0.01")), ".2f"),
                                "entries": [
                                    {
                                        "id": x.pk,
                                        "entry": x.entry_id,
                                        "date": str(x.entry.date),
                                        "description": x.entry.description,
                                        "reference": source(x)[0],
                                        "party": source(x)[1],
                                        "amount": format(x.amount, ".2f"),
                                    }
                                    for x in combo
                                ],
                            }
                        )
                        break

        scored.sort(key=lambda item: (-item["score"], item["gl_ids"]))
        if scored:
            suggestions.append(
                {
                    "bank_line_id": b.pk,
                    "date": str(b.date),
                    "description": b.description,
                    "reference": b.reference,
                    "amount": format(b.amount, ".2f"),
                    "base_amount": format(bank_base, ".2f"),
                    "candidates": scored[:5],
                }
            )
    return suggestions
