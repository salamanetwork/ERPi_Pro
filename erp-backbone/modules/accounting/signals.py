from contextlib import contextmanager
from threading import local

from django.db.models.signals import pre_save
from django.dispatch import receiver

from backbone.http import Problem
from .models import Entry, Line

_thread_state = local()


@contextmanager
def allow_control_posting(source: str):
    prev = getattr(_thread_state, "allow_control_posting", None)
    _thread_state.allow_control_posting = source or "explicit_override"
    try:
        yield
    finally:
        _thread_state.allow_control_posting = prev


def is_control_posting_allowed() -> bool:
    return bool(getattr(_thread_state, "allow_control_posting", None))


@receiver(pre_save, sender=Entry)
def validate_entry_pre_save(sender, instance, **kwargs):
    kind = (instance.kind or "").strip().lower()
    if not kind:
        raise Problem("finance_entry_kind_required", 400)
    if kind == "opening_balance" and not (instance.opening_balance_source or "").strip():
        raise Problem(
            "finance_opening_balance_source_required",
            409,
            field="opening_balance_source",
        )


@receiver(pre_save, sender=Line)
def validate_line_pre_save(sender, instance, **kwargs):
    if is_control_posting_allowed():
        return
    if not instance.account_id or not instance.entry_id:
        return
    account = instance.account
    entry = instance.entry
    if getattr(entry, "allow_control_accounts", False):
        return
    entry_kind = (getattr(entry, "kind", "") or "").strip().lower()
    if account.is_effective_control and entry_kind in ("", "manual"):
        raise Problem(
            "finance_control_account_manual_posting_forbidden",
            409,
        )
