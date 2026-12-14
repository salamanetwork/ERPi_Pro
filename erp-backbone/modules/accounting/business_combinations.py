from decimal import Decimal, ROUND_HALF_UP
from django.db import IntegrityError, transaction
from django.utils import timezone
from backbone.access import audit
from backbone.http import Problem
from .engine_base import FinancialEngine
from .models import Account, AccountPurposeMapping, BusinessCombination, Period
from .services import ledger_lock, require_postable, resolve_active_account

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")

PURPOSE_NET_ASSETS = "business_combination_net_assets"
PURPOSE_GOODWILL = "business_combination_goodwill"
PURPOSE_BARGAIN_GAIN = "business_combination_bargain_gain"
PURPOSE_CONSIDERATION = "business_combination_consideration"
PURPOSE_NCI = "business_combination_nci"

# Legacy combined purposes kept as backwards-compatible fallback if discrete purposes are unmapped
LEGACY_PURPOSE_NET_ASSETS_GW = "business_combination_net_assets_and_goodwill"
LEGACY_PURPOSE_COUNTERPARTY = "business_combination_consideration_counterparty"


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def _has_purpose(ledger, purpose: str) -> bool:
    return AccountPurposeMapping.objects.filter(ledger=ledger, purpose=purpose).exists()



IFRS3_DEFAULT_SPECS = {
    PURPOSE_NET_ASSETS: ("1860", "Business Combination Net Assets Holding", "asset", "1000"),
    PURPOSE_GOODWILL: ("1800", "Goodwill", "asset", "1000"),
    PURPOSE_BARGAIN_GAIN: ("BC-BARGAIN-GAIN", "Bargain Purchase Gain (IFRS 3)", "revenue", "4000"),
    PURPOSE_CONSIDERATION: ("BC-CONSIDERATION", "Business Combination Consideration Payable", "liability", "2000"),
    PURPOSE_NCI: ("NCI-EQUITY", "Non-Controlling Interest (NCI)", "equity", "3000"),
}


def _ensure_ifrs3_purpose_account(ledger, purpose: str):
    spec = IFRS3_DEFAULT_SPECS.get(purpose)
    if spec is None:
        return
    code, name, kind, parent_code = spec
    parent = Account.objects.filter(ledger=ledger, code=parent_code, detail=False).first()
    try:
        with transaction.atomic():
            acc, _ = Account.objects.get_or_create(
                ledger=ledger,
                code=code,
                defaults={
                    "name": name,
                    "kind": kind,
                    "parent": parent,
                    "detail": True,
                    "control": False,
                    "active": True,
                },
            )
    except IntegrityError:
        acc = Account.objects.get(ledger=ledger, code=code)
    try:
        with transaction.atomic():
            AccountPurposeMapping.objects.get_or_create(
                ledger=ledger,
                purpose=purpose,
                defaults={"account": acc, "notes": "Auto-provisioned IFRS 3 purpose account"},
            )
    except IntegrityError:
        pass


def _resolve_combination_account(ledger, primary_purpose: str, fallback_purpose: str | None, kinds: tuple[str, ...]):
    if _has_purpose(ledger, primary_purpose):
        return resolve_active_account(ledger, purpose=primary_purpose, kinds=kinds, required=True)
    if fallback_purpose and _has_purpose(ledger, fallback_purpose):
        return resolve_active_account(ledger, purpose=fallback_purpose, kinds=kinds, required=True)
    _ensure_ifrs3_purpose_account(ledger, primary_purpose)
    return resolve_active_account(ledger, purpose=primary_purpose, kinds=kinds, required=True)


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
    obj = FinancialEngine.lock_records(BusinessCombination.objects).get(pk=combination_id, ledger=ledger)
    if obj.status == BusinessCombination.STATUS_POSTED:
        if obj.entry_id is None and _q2(obj.identifiable_net_assets_fv_base + obj.goodwill_base) != ZERO:
            raise Problem("finance_orphan_posted_record", 409)
        return obj

    net_assets = _q2(obj.identifiable_net_assets_fv_base)
    goodwill = _q2(obj.goodwill_base)
    bargain = _q2(obj.bargain_purchase_gain_base)
    consid = _q2(obj.consideration_transferred_base)
    nci = _q2(obj.non_controlling_interest_base)

    total_debits = _q2(net_assets + goodwill)
    guard = require_postable(total_debits, allow_zero=True, reason_if_zero=reason)

    entry = None
    audit_reason = ""
    if guard["action"] == "requires_entry":
        journal_lines = []
        if net_assets != ZERO:
            na_acc = _resolve_combination_account(
                ledger, PURPOSE_NET_ASSETS, LEGACY_PURPOSE_NET_ASSETS_GW, ("asset",)
            )
            journal_lines.append((na_acc, net_assets))
        if goodwill > ZERO:
            gw_acc = _resolve_combination_account(
                ledger, PURPOSE_GOODWILL, LEGACY_PURPOSE_NET_ASSETS_GW, ("asset",)
            )
            journal_lines.append((gw_acc, goodwill))
        if consid != ZERO:
            consid_acc = _resolve_combination_account(
                ledger,
                PURPOSE_CONSIDERATION,
                LEGACY_PURPOSE_COUNTERPARTY,
                ("equity", "liability", "asset"),
            )
            journal_lines.append((consid_acc, -consid))
        if nci > ZERO:
            nci_acc = _resolve_combination_account(
                ledger,
                PURPOSE_NCI,
                LEGACY_PURPOSE_COUNTERPARTY,
                ("equity", "liability"),
            )
            journal_lines.append((nci_acc, -nci))
        if bargain > ZERO:
            bargain_acc = _resolve_combination_account(
                ledger,
                PURPOSE_BARGAIN_GAIN,
                LEGACY_PURPOSE_COUNTERPARTY,
                ("income", "revenue", "equity"),
            )
            journal_lines.append((bargain_acc, -bargain))

        entry_date = obj.acquisition_date if period.start <= obj.acquisition_date <= period.end else period.end
        entry = FinancialEngine.post_journal(
            ledger,
            period,
            entry_date,
            user,
            f"IFRS 3 Acquisition Accounting: {obj.acquiree_name} ({obj.code})",
            "adjustment",
            journal_lines,
        )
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
