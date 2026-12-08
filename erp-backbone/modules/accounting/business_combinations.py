from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from backbone.access import audit
from backbone.http import Problem
from .models import Account, BusinessCombination, Entry, Line, Period
from .services import ledger_lock, require_postable

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


@transaction.atomic
def create_business_combination(
    *,
    ledger_id: int,
    code: str,
    acquiree_name: str,
    acquisition_date,
    consideration_transferred_base,
    identifiable_net_assets_fv_base,
    user,
    ownership_acquired_pct="100.0000",
    non_controlling_interest_base="0.00",
    notes: str = "",
):
    ledger = ledger_lock()
    consid = _q2(consideration_transferred_base)
    nci = _q2(non_controlling_interest_base)
    net_assets = _q2(identifiable_net_assets_fv_base)
    diff = _q2(consid + nci - net_assets)
    goodwill = diff if diff > ZERO else ZERO
    bargain = (-diff) if diff < ZERO else ZERO

    obj, _ = BusinessCombination.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "acquiree_name": acquiree_name,
            "acquisition_date": acquisition_date,
            "ownership_acquired_pct": Decimal(ownership_acquired_pct),
            "consideration_transferred_base": consid,
            "non_controlling_interest_base": nci,
            "identifiable_net_assets_fv_base": net_assets,
            "goodwill_base": goodwill,
            "bargain_purchase_gain_base": bargain,
            "notes": notes,
        },
    )
    audit(user, "accounting.ifrs3.combination.upsert", f"BusinessCombination:{obj.id}")
    return obj


@transaction.atomic
def post_business_combination(combination_id: int, period: Period, user, reason: str | None = None):
    ledger = ledger_lock()
    obj = BusinessCombination.objects.get(pk=combination_id, ledger=ledger)
    if obj.status == BusinessCombination.STATUS_POSTED:
        if obj.entry_id is None and _q2(obj.identifiable_net_assets_fv_base + obj.goodwill_base) != ZERO:
            raise Problem("finance_orphan_posted_record", 409)
        return obj

    total_debits = _q2(obj.identifiable_net_assets_fv_base + obj.goodwill_base)
    guard = require_postable(total_debits, allow_zero=True, reason_if_zero=reason or obj.notes)

    entry = None
    audit_reason = ""
    if guard["action"] == "requires_entry":
        asset_acc = Account.objects.filter(ledger=ledger, detail=True, kind="asset").order_by("code").first()
        if not asset_acc:
            raise Problem("finance_missing_required_account", 409)
        counter_acc = (
            Account.objects.filter(ledger=ledger, detail=True, kind__in=("equity", "liability", "revenue", "income"))
            .exclude(id=asset_acc.id)
            .order_by("code")
            .first()
        )
        if not counter_acc:
            raise Problem("finance_missing_required_account", 409)

        entry = Entry.objects.create(
            ledger=ledger,
            period=period,
            date=obj.acquisition_date if period.start <= obj.acquisition_date <= period.end else period.end,
            description=f"IFRS 3 Acquisition Accounting: {obj.acquiree_name} ({obj.code})",
            kind="adjustment",
            created_by=getattr(user, "username", "") or "system",
            posted_by=getattr(user, "username", "") or "system",
            posted_at=timezone.now(),
        )
        Line.objects.create(entry=entry, account=asset_acc, amount=total_debits)
        Line.objects.create(entry=entry, account=counter_acc, amount=-total_debits)
    else:
        audit_reason = guard["reason"]

    obj.status = BusinessCombination.STATUS_POSTED
    obj.entry = entry
    obj.audit_reason = audit_reason
    obj.posted_by = getattr(user, "username", "") or "system"
    obj.posted_at = timezone.now()
    obj.save(update_fields=["status", "entry", "audit_reason", "posted_by", "posted_at"])
    audit(user, "accounting.ifrs3.combination.post", f"BusinessCombination:{obj.id}")
    return obj
