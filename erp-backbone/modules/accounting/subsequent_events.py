from decimal import Decimal, ROUND_HALF_UP
from django.db import transaction
from django.utils import timezone
from .engine_base import FinancialEngine
from .models import AccountPurposeMapping, Period, SubsequentEvent
from .services import ledger_lock, resolve_active_account

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")

# IAS 10 Adjusting Event Template Registry: template_key -> (debit_purpose, debit_kinds, credit_purpose, credit_kinds, label)
IAS10_EVENT_TEMPLATES = {
    "legal_settlement": (
        "subsequent_event_legal_expense",
        ("expense",),
        "subsequent_event_legal_liability",
        ("liability",),
        "Legal Settlement Provision",
    ),
    "customer_bankruptcy": (
        "subsequent_event_bad_debt_expense",
        ("expense",),
        "subsequent_event_ar_allowance",
        ("asset", "liability"),
        "Post-Period Customer Insolvency Allowance",
    ),
    "inventory_nrv_writedown": (
        "subsequent_event_inventory_writedown_expense",
        ("expense",),
        "subsequent_event_inventory_allowance",
        ("asset", "liability"),
        "Post-Period Inventory NRV Write-Down",
    ),
    "bonus_profit_sharing": (
        "subsequent_event_bonus_expense",
        ("expense",),
        "subsequent_event_bonus_payable",
        ("liability",),
        "Post-Period Employee Bonus Obligation",
    ),
    "default": (
        "subsequent_event_adjusting_expense",
        ("expense",),
        "subsequent_event_adjusting_liability",
        ("liability",),
        "Adjusting Subsequent Event",
    ),
}


def _q2(val):
    return Decimal(val).quantize(Q2, rounding=ROUND_HALF_UP)


def select_ias10_entry_template(event: SubsequentEvent, template_key: str | None = None) -> tuple[str, tuple[str, ...], str, tuple[str, ...], str]:
    key = (template_key or "").strip().lower()
    if not key:
        desc_upper = (event.description or "").upper()
        for candidate in IAS10_EVENT_TEMPLATES:
            if candidate != "default" and f"[TEMPLATE:{candidate.upper()}]" in desc_upper:
                key = candidate
                break
    return IAS10_EVENT_TEMPLATES.get(key, IAS10_EVENT_TEMPLATES["default"])


@transaction.atomic
def upsert_subsequent_event(
    *,
    ledger_id: int,
    period: Period,
    code: str,
    title: str,
    event_date,
    user,
    event_type: str = SubsequentEvent.TYPE_NON_ADJUSTING,
    financial_impact_base="0.00",
    description: str = "",
    template_key: str | None = None,
):
    ledger = ledger_lock()
    final_desc = description or ""
    if template_key and template_key.strip().lower() in IAS10_EVENT_TEMPLATES:
        tag = f"[TEMPLATE:{template_key.strip().upper()}]"
        if tag not in final_desc.upper():
            final_desc = f"{tag} {final_desc}".strip()

    obj, _ = SubsequentEvent.objects.update_or_create(
        ledger=ledger,
        code=code,
        defaults={
            "period": period,
            "title": title,
            "event_date": event_date,
            "event_type": event_type,
            "financial_impact_base": _q2(financial_impact_base),
            "description": final_desc,
        },
    )
    FinancialEngine.audit_event(user, "accounting.ias10.event.upsert", f"SubsequentEvent:{obj.id}")
    return obj


@transaction.atomic
def resolve_subsequent_event(event_id: int, user, template_key: str | None = None):
    ledger = ledger_lock()
    ev = FinancialEngine.lock_records(SubsequentEvent.objects.select_related("period")).get(pk=event_id, ledger=ledger)
    if ev.status == SubsequentEvent.STATUS_RESOLVED:
        return ev

    entry = None
    if ev.event_type == SubsequentEvent.TYPE_ADJUSTING and ev.financial_impact_base != ZERO:
        FinancialEngine.validate_period(ledger, ev.period, ev.period.end)
        dr_purpose, dr_kinds, cr_purpose, cr_kinds, tpl_label = select_ias10_entry_template(ev, template_key)

        # Fallback to default adjusting purposes when specific template purpose is not explicitly mapped
        if not AccountPurposeMapping.objects.filter(ledger=ledger, purpose=dr_purpose).exists():
            dr_purpose = "subsequent_event_adjusting_expense"
        if not AccountPurposeMapping.objects.filter(ledger=ledger, purpose=cr_purpose).exists():
            cr_purpose = "subsequent_event_adjusting_liability"

        exp_acc = resolve_active_account(
            ledger,
            purpose=dr_purpose,
            kinds=dr_kinds,
            required=True,
        )
        liab_acc = resolve_active_account(
            ledger,
            purpose=cr_purpose,
            kinds=cr_kinds,
            exclude_ids=(exp_acc.id,),
            required=True,
        )
        amt = _q2(ev.financial_impact_base)
        FinancialEngine.guard_postable(amt, allow_zero=False)
        entry = FinancialEngine.post_journal(
            ledger,
            ev.period,
            ev.period.end,
            user,
            f"IAS 10 {tpl_label}: {ev.title} ({ev.code})",
            "adjustment",
            [(exp_acc, amt), (liab_acc, -amt)],
        )

    ev.status = SubsequentEvent.STATUS_RESOLVED
    ev.entry = entry
    ev.resolved_by = getattr(user, "username", "") or "system"
    ev.resolved_at = timezone.now()
    ev.save(update_fields=["status", "entry", "resolved_by", "resolved_at"])
    FinancialEngine.audit_event(user, "accounting.ias10.event.resolve", f"SubsequentEvent:{ev.id}")
    return ev
