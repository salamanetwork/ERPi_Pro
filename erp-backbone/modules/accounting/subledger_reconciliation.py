from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.apps import apps as django_apps
from django.db.models import DecimalField, ExpressionWrapper, F, Q, Sum, Value
from django.db.models.functions import Coalesce

from .models import Account, Ledger, Line
from .services import resolve_active_account

ZERO = Decimal("0.00")
Q2 = Decimal("0.01")
DEFAULT_TOLERANCE = Decimal("0.01")


def _q2(val: Decimal | None) -> Decimal:
    return (val or ZERO).quantize(Q2, rounding=ROUND_HALF_UP)


@dataclass
class InvariantResult:
    domain: str
    label: str
    control_accounts: list[str]
    as_of_date: str | None
    site_id: int | None
    subledger_balance_base: str
    gl_balance_base: str
    variance_base: str
    tolerance_base: str
    status: str  # PASS | FAIL
    details: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


PURPOSE_NAME_HINTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "ar_control": (("receivable", "الذمم المدينة", "العملاء"), ("payable", "inventory", "grni", "dividend")),
    "ap_control": (("payable", "الذمم الدائنة", "الموردين"), ("receivable", "grni", "goods received not invoiced", "eosb")),
    "inventory_asset": (("inventory", "stock", "المخزون"), ("receivable", "payable", "grni")),
    "fixed_assets_cost": (("fixed asset", "property, plant", "equipment", "ppe", "الأصول الثابتة"), ("accumulated", "depreciation", "مجمع")),
    "ppe_cost": (("fixed asset", "property, plant", "equipment", "ppe", "الأصول الثابتة"), ("accumulated", "depreciation", "مجمع")),
    "fixed_assets_accum_depr": (("accumulated depreciation", "مجمع الإهلاك", "مجمع الاستهلاك"), ()),
    "accumulated_depreciation": (("accumulated depreciation", "مجمع الإهلاك", "مجمع الاستهلاك"), ()),
    "accum_depreciation": (("accumulated depreciation", "مجمع الإهلاك", "مجمع الاستهلاك"), ()),
    "eosb_liability": (("end of service", "eosb", "gratuity", "نهاية الخدمة"), ("payable", "الذمم الدائنة", "receivable")),
    "bank_cash": (("cash", "bank", "نقد", "بنك", "مصرف"), ("receivable", "payable")),
    "cash_bank": (("cash", "bank", "نقد", "بنك", "مصرف"), ("receivable", "payable")),
    "associate_investment": (("associate", "شركات زميلة", "شركة زميلة"), ("dividend", "توزيعات")),
    "associate_dividend_receivable": (("dividend", "توزيعات"), ()),
}


def _resolve_control_accounts(
    ledger: Ledger,
    *,
    purpose: str,
    fallback_codes: tuple[str, ...],
    kinds: tuple[str, ...] | None = None,
    extra_accounts: list[Account] | None = None,
) -> list[Account]:
    accounts_by_id: dict[int, Account] = {}

    def _add(acc: Account | None):
        if acc is None or acc.ledger_id != ledger.id or not acc.active:
            return
        if kinds and acc.kind not in kinds:
            return
        accounts_by_id[acc.id] = acc

    for acc in extra_accounts or []:
        _add(acc)

    # 1. Explicit AccountPurposeMapping
    from accounting.models import AccountPurposeMapping
    for m_obj in AccountPurposeMapping.objects.filter(ledger=ledger, purpose=purpose).select_related("account"):
        _add(m_obj.account)

    if accounts_by_id:
        return sorted(accounts_by_id.values(), key=lambda a: (a.code, a.id))

    include_kw, exclude_kw = PURPOSE_NAME_HINTS.get(purpose, ((), ()))

    def _matches(acc: Account, require_include: bool = True) -> bool:
        name_l = (acc.name or "").lower()
        if any(bad in name_l for bad in exclude_kw):
            return False
        if require_include and include_kw:
            return any(good in name_l for good in include_kw)
        return True

    qs = Account.objects.filter(ledger=ledger, active=True)
    if kinds:
        qs = qs.filter(kind__in=kinds)
    has_control = hasattr(Account, "control")

    # 2a. control=True + name match
    if has_control and include_kw:
        for acc in qs.filter(control=True).order_by("code", "id"):
            if _matches(acc, require_include=True):
                _add(acc)

    # 2b. detail=True + name match
    if not accounts_by_id and include_kw:
        for acc in qs.filter(detail=True).order_by("code", "id"):
            if _matches(acc, require_include=True):
                _add(acc)

    # 3. Fallback codes (only when name does not belong to conflicting domain)
    if not accounts_by_id and fallback_codes:
        resolved = resolve_active_account(
            ledger,
            purpose=purpose,
            codes=fallback_codes,
            kinds=kinds,
            required=False,
            allow_kind_fallback=False,
        )
        if resolved is not None and _matches(resolved, require_include=False):
            _add(resolved)

        for acc in qs.filter(code__in=fallback_codes).order_by("code", "id"):
            if _matches(acc, require_include=False):
                _add(acc)

    return sorted(accounts_by_id.values(), key=lambda a: (a.code, a.id))



def _gl_posted_balance(
    ledger: Ledger,
    accounts: list[Account],
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    normal_side: str = "debit",  # "debit" => sum(amount), "credit" => -sum(amount)
) -> Decimal:
    if not accounts:
        return ZERO
    qs = Line.objects.filter(
        entry__ledger=ledger,
        entry__posted_at__isnull=False,
        account_id__in=[a.id for a in accounts],
    )
    if as_of is not None:
        qs = qs.filter(entry__date__lte=as_of)
    if site_id is not None:
        qs = qs.filter(site_id=site_id)
    raw = qs.aggregate(total=Coalesce(Sum("amount"), ZERO))["total"] or ZERO
    bal = raw if normal_side == "debit" else -raw
    return _q2(bal)


def _build_result(
    *,
    domain: str,
    label: str,
    accounts: list[Account],
    as_of: date | None,
    site_id: int | None,
    subledger_bal: Decimal,
    gl_bal: Decimal,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    details: dict[str, Any] | None = None,
) -> InvariantResult:
    sub_q = _q2(subledger_bal)
    gl_q = _q2(gl_bal)
    var_q = _q2(sub_q - gl_q)
    tol_q = _q2(abs(tolerance))
    passed = abs(var_q) <= tol_q
    return InvariantResult(
        domain=domain,
        label=label,
        control_accounts=[f"{a.code} ({a.name})" for a in accounts],
        as_of_date=as_of.isoformat() if as_of else None,
        site_id=site_id,
        subledger_balance_base=str(sub_q),
        gl_balance_base=str(gl_q),
        variance_base=str(var_q),
        tolerance_base=str(tol_q),
        status="PASS" if passed else "FAIL",
        details=details or {},
    )


def reconcile_ar(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    registry = apps_registry or django_apps
    Document = registry.get_model("sales", "Document")
    accounts = _resolve_control_accounts(
        ledger,
        purpose="ar_control",
        fallback_codes=("AR", "1200", "1100-AR"),
        kinds=("asset",),
    )

    inv_qs = Document.objects.filter(
        kind="invoice",
        status="posted",
    )
    if as_of is not None:
        inv_qs = inv_qs.filter(date__lte=as_of)
    if site_id is not None:
        inv_qs = inv_qs.filter(site_id=site_id)

    total_invoiced = ZERO
    total_settled = ZERO
    open_count = 0

    for doc in inv_qs.iterator(chunk_size=250):
        rate = doc.exchange_rate or Decimal("1.00000000")
        inv_base = _q2((doc.amount or ZERO) * rate)
        settled_qs = Document.objects.filter(
            source_id=doc.id,
            kind__in=("receipt", "credit_note", "prepay_apply"),
            status="posted",
        )
        if as_of is not None:
            settled_qs = settled_qs.filter(date__lte=as_of)
        settled_base = ZERO
        for ch in settled_qs:
            ch_rate = ch.exchange_rate or rate
            settled_base += _q2((ch.amount or ZERO) * ch_rate)
        open_bal = max(ZERO, _q2(inv_base - settled_base))
        total_invoiced += inv_base
        total_settled += settled_base
        if open_bal > ZERO:
            open_count += 1

    sub_bal = max(ZERO, _q2(total_invoiced - total_settled))
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="debit")
    return _build_result(
        domain="ar",
        label="Accounts Receivable Subledger vs AR Control",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "open_invoices_count": open_count,
            "total_invoiced_base": str(_q2(total_invoiced)),
            "total_settled_base": str(_q2(total_settled)),
        },
    )


def reconcile_ap(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    registry = apps_registry or django_apps
    SupplierInvoice = registry.get_model("accounting", "SupplierInvoice")
    SettlementAllocation = registry.get_model("accounting", "SettlementAllocation")
    SupplierPrepaymentApplication = registry.get_model("accounting", "SupplierPrepaymentApplication")

    accounts = _resolve_control_accounts(
        ledger,
        purpose="ap_control",
        fallback_codes=("AP", "2100", "2000-AP"),
        kinds=("liability",),
    )

    inv_qs = SupplierInvoice.objects.filter(
        entry__ledger=ledger,
        entry__posted_at__isnull=False,
        status__in=("posted", "partially_paid", "paid"),
    )
    if as_of is not None:
        inv_qs = inv_qs.filter(invoice_date__lte=as_of)
    if site_id is not None:
        inv_qs = inv_qs.filter(site_id=site_id)

    total_billed = ZERO
    total_allocated = ZERO
    open_count = 0

    for inv in inv_qs.iterator(chunk_size=250):
        inv_base = _q2(inv.total)
        alloc_qs = SettlementAllocation.objects.filter(
            invoice_id=inv.id,
            settlement__entry__posted_at__isnull=False,
        )
        if as_of is not None:
            alloc_qs = alloc_qs.filter(settlement__entry__date__lte=as_of)
        settled_sum = alloc_qs.aggregate(s=Coalesce(Sum("amount"), ZERO))["s"] or ZERO

        prep_qs = SupplierPrepaymentApplication.objects.filter(
            invoice_id=inv.id,
            entry__posted_at__isnull=False,
        )
        if as_of is not None:
            prep_qs = prep_qs.filter(entry__date__lte=as_of)
        prep_sum = prep_qs.aggregate(s=Coalesce(Sum("amount"), ZERO))["s"] or ZERO

        applied = _q2(settled_sum + prep_sum)
        open_bal = max(ZERO, _q2(inv_base - applied))
        total_billed += inv_base
        total_allocated += applied
        if open_bal > ZERO:
            open_count += 1

    sub_bal = max(ZERO, _q2(total_billed - total_allocated))
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="credit")
    return _build_result(
        domain="ap",
        label="Accounts Payable Subledger vs AP Control",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "open_invoices_count": open_count,
            "total_billed_base": str(_q2(total_billed)),
            "total_settled_and_applied_base": str(_q2(total_allocated)),
        },
    )


def reconcile_inventory(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    registry = apps_registry or django_apps
    InventoryCostLayer = registry.get_model("inventory", "InventoryCostLayer")

    accounts = _resolve_control_accounts(
        ledger,
        purpose="inventory_asset",
        fallback_codes=("INVENTORY", "1300", "1400-INV"),
        kinds=("asset",),
    )

    qs = InventoryCostLayer.objects.filter(qty_remaining__gt=ZERO)
    if as_of is not None:
        qs = qs.filter(receipt_date__lte=as_of)
    if site_id is not None:
        qs = qs.filter(site_id=site_id)

    layer_val_expr = ExpressionWrapper(
        F("qty_remaining") * F("unit_cost_base"),
        output_field=DecimalField(max_digits=20, decimal_places=6),
    )
    agg = qs.aggregate(total_val=Coalesce(Sum(layer_val_expr), ZERO))
    sub_bal = _q2(agg["total_val"] or ZERO)
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="debit")
    return _build_result(
        domain="inventory",
        label="Inventory Cost Layers vs Inventory Asset GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "open_layers_count": qs.count(),
        },
    )


def reconcile_fixed_assets(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    registry = apps_registry or django_apps
    Asset = registry.get_model("assets", "Asset")

    cost_accounts = _resolve_control_accounts(
        ledger,
        purpose="fixed_assets_cost",
        fallback_codes=("FIXED-ASSETS", "1500"),
        kinds=("asset",),
    )
    accum_accounts = _resolve_control_accounts(
        ledger,
        purpose="accumulated_depreciation",
        fallback_codes=("ACCUM-DEPR", "1590"),
        kinds=("asset",),
    )
    all_accounts = cost_accounts + [a for a in accum_accounts if a.id not in {c.id for c in cost_accounts}]

    qs = Asset.objects.all()
    if as_of is not None:
        qs = qs.filter(purchased_on__lte=as_of).filter(
            Q(disposal_date__isnull=True) | Q(disposal_date__gt=as_of)
        )
    else:
        qs = qs.filter(disposal_date__isnull=True)
    if site_id is not None:
        qs = qs.filter(site_id=site_id)

    agg = qs.aggregate(
        gross_cost=Coalesce(Sum("base_purchase_cost"), ZERO),
        accum_depr=Coalesce(Sum("accumulated_depreciation"), ZERO),
    )
    gross_cost = _q2(agg["gross_cost"] or ZERO)
    accum_depr = _q2(agg["accum_depr"] or ZERO)
    sub_nbv = _q2(gross_cost - accum_depr)

    gl_cost = _gl_posted_balance(ledger, cost_accounts, as_of=as_of, site_id=site_id, normal_side="debit")
    gl_accum = _gl_posted_balance(ledger, accum_accounts, as_of=as_of, site_id=site_id, normal_side="credit")
    gl_nbv = _q2(gl_cost - gl_accum)

    return _build_result(
        domain="fixed_assets",
        label="Fixed Assets Net Book Value vs PPE & Accum Depr GL",
        accounts=all_accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_nbv,
        gl_bal=gl_nbv,
        tolerance=tolerance,
        details={
            "active_assets_count": qs.count(),
            "subledger_gross_cost_base": str(gross_cost),
            "subledger_accum_depr_base": str(accum_depr),
            "gl_gross_cost_base": str(gl_cost),
            "gl_accum_depr_base": str(gl_accum),
        },
    )


def reconcile_eosb(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    registry = apps_registry or django_apps
    EOSBAccrualRun = registry.get_model("hr", "EOSBAccrualRun")
    EOSBAccrualLine = registry.get_model("hr", "EOSBAccrualLine")

    accounts = _resolve_control_accounts(
        ledger,
        purpose="eosb_liability",
        fallback_codes=("EOSB-LIABILITY", "2200", "EOSB-PROVISION"),
        kinds=("liability",),
    )

    run_qs = EOSBAccrualRun.objects.filter(status="posted")
    if as_of is not None:
        run_qs = run_qs.filter(period_month__lte=as_of.replace(day=1))
    if site_id is not None:
        run_qs = run_qs.filter(site_id=site_id)

    # Latest posted cumulative entitlement per employee
    latest_by_emp: dict[int, Decimal] = {}
    lines_qs = (
        EOSBAccrualLine.objects.filter(run__in=run_qs)
        .select_related("run")
        .order_by("employee_id", "run__period_month", "id")
    )
    for ln in lines_qs.iterator(chunk_size=250):
        latest_by_emp[ln.employee_id] = _q2(ln.cumulative_entitlement)

    sub_bal = _q2(sum(latest_by_emp.values(), ZERO))
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="credit")
    return _build_result(
        domain="eosb",
        label="IAS 19 EOSB Cumulative Entitlement vs EOSB Liability GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "employees_covered": len(latest_by_emp),
            "posted_runs_count": run_qs.count(),
        },
    )


def reconcile_bank_cash(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    registry = apps_registry or django_apps
    BankProfile = registry.get_model("bank_reconciliation", "BankProfile")
    BankStatementLine = registry.get_model("bank_reconciliation", "BankStatementLine")

    profile_qs = BankProfile.objects.filter(account__ledger=ledger).select_related("account")
    if site_id is not None and hasattr(BankProfile, "site_id"):
        profile_qs = profile_qs.filter(site_id=site_id)
    profile_accounts = [p.account for p in profile_qs if p.account_id]

    accounts = _resolve_control_accounts(
        ledger,
        purpose="cash_bank",
        fallback_codes=("BANK", "1100", "CASH"),
        kinds=("asset",),
        extra_accounts=profile_accounts,
    )

    stmt_lines = BankStatementLine.objects.filter(statement__profile__account__ledger=ledger)
    if as_of is not None:
        stmt_lines = stmt_lines.filter(date__lte=as_of)
    if site_id is not None and hasattr(BankProfile, "site_id"):
        stmt_lines = stmt_lines.filter(statement__profile__site_id=site_id)

    matched_sum = _q2(
        stmt_lines.filter(match__isnull=False).aggregate(s=Coalesce(Sum("base_amount"), ZERO))["s"] or ZERO
    )
    unmatched_qs = stmt_lines.filter(match__isnull=True)
    unmatched_sum = _q2(unmatched_qs.aggregate(s=Coalesce(Sum("base_amount"), ZERO))["s"] or ZERO)

    # Reconciled bank book balance = matched statement base total; GL cash = matched + unmatched timing items
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="debit")
    adjusted_subledger = _q2(matched_sum + unmatched_sum)

    return _build_result(
        domain="bank_cash",
        label="Bank Statement Cleared & Reconciled Items vs Cash/Bank GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=adjusted_subledger,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "matched_lines_base": str(matched_sum),
            "unmatched_reconciling_items_base": str(unmatched_sum),
            "unmatched_lines_count": unmatched_qs.count(),
        },
    )


def reconcile_associate_investments(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    registry = apps_registry or django_apps
    AssociateInvestment = registry.get_model("accounting", "AssociateInvestment")

    accounts = _resolve_control_accounts(
        ledger,
        purpose="associate_investment",
        fallback_codes=("INVESTMENT-ASSOCIATE", "1600"),
        kinds=("asset",),
    )

    qs = AssociateInvestment.objects.filter(ledger=ledger, status="active")
    if as_of is not None:
        qs = qs.filter(acquisition_date__lte=as_of)

    sub_bal = _q2(qs.aggregate(s=Coalesce(Sum("carrying_amount_base"), ZERO))["s"] or ZERO)
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="debit")
    return _build_result(
        domain="associate_investments",
        label="IAS 28 Associate Carrying Amounts vs Investment in Associates GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "active_associates_count": qs.count(),
        },
    )


def reconcile_dividend_receivable(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    registry = apps_registry or django_apps
    AssociateDividendDeclaration = registry.get_model("accounting", "AssociateDividendDeclaration")

    valid_statuses = (
        getattr(AssociateDividendDeclaration, "STATUS_OPEN", "open"),
        getattr(AssociateDividendDeclaration, "STATUS_SETTLED", "settled"),
        "declared",
        "partially_collected",
        "collected",
    )
    decl_qs = AssociateDividendDeclaration.objects.filter(
        ledger=ledger,
        status__in=valid_statuses,
    ).select_related("receivable_account")
    if as_of is not None:
        decl_qs = decl_qs.filter(declared_date__lte=as_of)

    explicit_accounts = [d.receivable_account for d in decl_qs if d.receivable_account_id]
    accounts = _resolve_control_accounts(
        ledger,
        purpose="associate_dividend_receivable",
        fallback_codes=("ASSOC-DIV-RECV", "DIVIDEND-RECEIVABLE", "1650"),
        kinds=("asset",),
        extra_accounts=explicit_accounts,
    )

    sub_bal = ZERO
    open_decl_count = 0
    for d in decl_qs:
        rem = max(ZERO, _q2((d.declared_amount_base or ZERO) - (d.collected_amount_base or ZERO)))
        sub_bal += rem
        if rem > ZERO:
            open_decl_count += 1

    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="debit")
    return _build_result(
        domain="dividend_receivable",
        label="IAS 28 Uncollected Dividend Declarations vs Dividend Receivable GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "open_declarations_count": open_decl_count,
            "total_declarations_checked": decl_qs.count(),
        },
    )


DOMAIN_RECONCILERS = {
    "ar": reconcile_ar,
    "ap": reconcile_ap,
    "inventory": reconcile_inventory,
    "fixed_assets": reconcile_fixed_assets,
    "eosb": reconcile_eosb,
    "bank_cash": reconcile_bank_cash,
    "associate_investments": reconcile_associate_investments,
    "dividend_receivable": reconcile_dividend_receivable,
}


def run_subledger_reconciliation(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    domain: str = "all",
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> dict[str, Any]:
    normalized = (domain or "all").strip().lower()
    if normalized != "all" and normalized not in DOMAIN_RECONCILERS:
        valid = ", ".join(["all", *DOMAIN_RECONCILERS.keys()])
        raise ValueError(f"Unsupported domain '{domain}'. Expected one of: {valid}.")

    keys = list(DOMAIN_RECONCILERS.keys()) if normalized == "all" else [normalized]
    results: list[InvariantResult] = []
    for k in keys:
        fn = DOMAIN_RECONCILERS[k]
        results.append(
            fn(
                ledger,
                as_of=as_of,
                site_id=site_id,
                tolerance=tolerance,
                apps_registry=apps_registry,
            )
        )

    failures = [r.to_dict() for r in results if r.status == "FAIL"]
    return {
        "status": "CLEAN" if not failures else "VARIANCES_FOUND",
        "ledger_id": ledger.id,
        "as_of_date": as_of.isoformat() if as_of else None,
        "site_id": site_id,
        "domain": normalized,
        "tolerance_base": str(_q2(abs(tolerance))),
        "total_checks": len(results),
        "passed_count": len(results) - len(failures),
        "failed_count": len(failures),
        "results": [r.to_dict() for r in results],
        "failures": failures,
    }
