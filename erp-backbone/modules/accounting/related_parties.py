from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from backbone.access import audit
from .models import Period, RelatedParty, RelatedPartyTransaction
from .services import ledger_lock

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


@transaction.atomic
def upsert_related_party(
    *,
    ledger_id: int,
    code: str,
    name: str,
    user,
    relationship_type: str = RelatedParty.REL_KMP,
    tax_id: str = "",
    active: bool = True,
):
    ledger = ledger_lock()
    obj, _ = RelatedParty.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "name": name,
            "relationship_type": relationship_type,
            "tax_id": tax_id,
            "active": bool(active),
        },
    )
    audit(user, "accounting.ias24.party.upsert", f"RelatedParty:{obj.id}")
    return obj


@transaction.atomic
def record_related_party_transaction(
    *,
    ledger_id: int,
    period: Period,
    related_party_id: int,
    transaction_date,
    description: str,
    transaction_amount_base,
    user,
    nature: str = RelatedPartyTransaction.NATURE_GOODS_SERVICES,
    outstanding_balance_base="0.00",
    arms_length: bool = True,
):
    ledger = ledger_lock()
    party = RelatedParty.objects.get(pk=related_party_id, ledger=ledger)
    tx = RelatedPartyTransaction.objects.create(
        ledger=ledger,
        period=period,
        related_party=party,
        transaction_date=transaction_date,
        nature=nature,
        description=description,
        transaction_amount_base=_q2(transaction_amount_base),
        outstanding_balance_base=_q2(outstanding_balance_base),
        arms_length=bool(arms_length),
    )
    audit(user, "accounting.ias24.tx.create", f"RelatedPartyTransaction:{tx.id}")
    return tx


def get_related_party_disclosure_report(ledger, period: Period):
    txs = RelatedPartyTransaction.objects.select_related("related_party").filter(
        ledger=ledger, period=period
    ).order_by("-transaction_date", "-id")
    by_category = {}
    total_volume = ZERO
    total_outstanding = ZERO

    for tx in txs:
        cat = tx.related_party.relationship_type
        entry = by_category.setdefault(cat, {"relationship_type": cat, "volume_base": ZERO, "outstanding_base": ZERO, "count": 0})
        entry["volume_base"] = _q2(entry["volume_base"] + tx.transaction_amount_base)
        entry["outstanding_base"] = _q2(entry["outstanding_base"] + tx.outstanding_balance_base)
        entry["count"] += 1
        total_volume = _q2(total_volume + tx.transaction_amount_base)
        total_outstanding = _q2(total_outstanding + tx.outstanding_balance_base)

    return {
        "period_id": period.id,
        "transactions_count": txs.count(),
        "total_transaction_volume_base": f"{total_volume:.2f}",
        "total_outstanding_balance_base": f"{total_outstanding:.2f}",
        "by_relationship_type": [
            {
                "relationship_type": k,
                "count": v["count"],
                "volume_base": f"{v['volume_base']:.2f}",
                "outstanding_base": f"{v['outstanding_base']:.2f}",
            }
            for k, v in by_category.items()
        ],
    }
