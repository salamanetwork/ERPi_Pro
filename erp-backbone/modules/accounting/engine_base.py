from __future__ import annotations

from decimal import Decimal
from django.db.models import QuerySet
from backbone.access import audit
from .models import Entry, Ledger, Period
from .services import (
    derive_period_for_date,
    ledger_lock,
    posted_entry,
    require_postable,
    resolve_active_account,
    validate_entry_period,
)

# Canonical registry of all IFRS/IAS financial calculation & GL posting engines.
REGISTERED_FINANCIAL_ENGINES: tuple[str, ...] = (
    "depreciation.py",
    "amortization.py",
    "revaluation.py",
    "ecl.py",
    "leases.py",
    "deferred_tax.py",
    "corporate_tax.py",
    "provisions.py",
    "ifrs15_contracts.py",
    "impairment.py",
    "borrowing_costs.py",
    "grants.py",
    "investment_property.py",
    "held_for_sale.py",
    "hedge_accounting.py",
    "share_based_payment.py",
    "equity_associates.py",
    "business_combinations.py",
    "employee_benefits.py",
    "subsequent_events.py",
    "agriculture.py",
)

CANONICAL_LOCK_HIERARCHY = """
Canonical Lock Hierarchy (Mandatory across all posting engines):
  Level 1 (Top-Level Ledger): FinancialEngine.lock_ledger() -> ledger_lock()
  Level 2 (Domain Aggregate): FinancialEngine.lock_records(qs) -> qs.select_for_update() ordered by pk
  Level 3 (GL Posting Pipeline via FinancialEngine.post_journal -> posted_entry -> write_lines):
    3a. Period validation & containment guard (validate_entry_period)
    3b. Account validation (active, detail, ledger ownership)
    3c. Entry header creation (Entry.objects.create)
    3d. EntryLine bulk creation (Line.objects.bulk_create)
"""


class FinancialEngine:
    """Unified architectural base contract for all IFRS/IAS posting engines.

    Enforces:
    1. Canonical L1 -> L2 -> L3 pessimistic locking hierarchy for PostgreSQL ACID safety.
    2. Explicit open-period & date-containment validation (`validate_entry_period`).
    3. Postable account resolution & zero-impact `audit_reason` governance (`require_postable`).
    4. Balanced double-entry journal creation exclusively through `posted_entry`.
    5. Immutable audit trail logging (`backbone.access.audit`).
    """

    code: str = "generic"
    LOCK_ORDER_DOC: str = CANONICAL_LOCK_HIERARCHY

    @classmethod
    def lock_ledger(cls) -> Ledger:
        """Level 1 lock: always acquire Ledger lock before any domain or GL records."""
        return ledger_lock()

    @classmethod
    def lock_records(cls, queryset: QuerySet) -> QuerySet:
        """Level 2 lock: acquire domain aggregate row locks after Level 1 Ledger lock."""
        return queryset.select_for_update()

    @classmethod
    def validate_period(cls, ledger: Ledger, period: Period, entry_date) -> Period:
        """Level 3a guard: enforce open period & date containment before journal creation."""
        return validate_entry_period(ledger, period, entry_date)

    @classmethod
    def derive_period(cls, ledger: Ledger, entry_date) -> Period:
        return derive_period_for_date(ledger, entry_date)

    @classmethod
    def guard_postable(
        cls,
        entry_impact: Decimal | str | int,
        *,
        allow_zero: bool = False,
        reason_if_zero: str | None = None,
    ) -> dict:
        return require_postable(
            entry_impact,
            allow_zero=allow_zero,
            reason_if_zero=reason_if_zero,
        )

    @classmethod
    def resolve_account(
        cls,
        ledger: Ledger,
        *,
        purpose: str,
        code: str | None = None,
        codes: tuple[str, ...] | None = None,
        kinds: tuple[str, ...] | None = None,
        exclude_ids: tuple[int, ...] = (),
        required: bool = True,
        allow_kind_fallback: bool = True,
    ):
        return resolve_active_account(
            ledger,
            purpose=purpose,
            code=code,
            codes=codes,
            kinds=kinds,
            exclude_ids=exclude_ids,
            required=required,
            allow_kind_fallback=allow_kind_fallback,
        )

    @classmethod
    def post_journal(
        cls,
        ledger: Ledger,
        period: Period,
        entry_date,
        user,
        description: str,
        kind: str,
        lines: list[tuple],
        **extra,
    ) -> Entry:
        """Level 3 GL Posting Pipeline: delegates strictly to posted_entry (L3a -> L3c -> L3b/L3d)."""
        normalized_lines = []
        for item in lines:
            if len(item) == 2:
                acc, amt = item
                normalized_lines.append((acc, amt, None, None))
            else:
                normalized_lines.append(item)
        username = user if isinstance(user, str) else (getattr(user, "username", "") or "system")
        return posted_entry(
            ledger,
            period,
            entry_date,
            username,
            description,
            kind,
            normalized_lines,
            **extra,
        )

    @classmethod
    def audit_event(cls, user, action: str, target: str) -> None:
        audit(user, action, target)
