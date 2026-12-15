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
    "sales_revenue": (("revenue", "sales", "إيراد", "مبيعات"), ("fx", "gain", "deferred", "مؤجل", "investment property", "fair value", "government grant", "grant income")),
    "vat_output": (("vat output", "output vat", "ضريبة المخرجات", "ضريبة القيمة المضافة"), ("input", "المدخلات", "recoverable")),
    "prepaid_expenses": (("prepaid", "مصروفات مدفوعة مقدما", "مدفوعة مقدماً"), ("supplier", "مورد")),
    "deferred_revenue": (("deferred revenue", "unearned revenue", "إيرادات مؤجلة", "ايرادات مؤجلة"), ()),
    "grni_accrual": (("grni", "goods received not invoiced", "بضائع مستلمة غير مفوترة"), ("receivable", "payable")),
    "supplier_prepayments": (("supplier prepayment", "vendor advance", "ap-prepay", "دفعات مقدمة للموردين"), ("customer",)),
    "ifrs16_lease_liability": (("lease liability", "التزامات الإيجار"), ("rou", "right-of-use")),
    "ifrs16_rou_asset": (("right-of-use", "rou", "حق الاستخدام"), ("liability", "التزامات")),
    "ias20_deferred_grant": (("deferred government grant", "deferred grant", "منح حكومية مؤجلة"), ("receivable",)),
    "ias40_investment_property": (("investment property", "عقارات استثمارية"), ("gain", "loss", "expense", "depreciation on cost-model")),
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




def _extract_doc_tax_tx(doc) -> Decimal:
    """Extract transaction-currency VAT output amount from a sales.Document."""
    snap = doc.snapshot or {}
    for key in ("vat_amount", "tax_amount", "tax_total", "vat_total"):
        if key in snap and snap[key] is not None:
            try:
                return _q2(Decimal(str(snap[key])))
            except Exception:
                pass
    tax_sum = ZERO
    for line in doc.lines or []:
        if not isinstance(line, dict):
            continue
        if line.get("tax_amount") is not None:
            tax_sum += Decimal(str(line["tax_amount"]))
        elif line.get("vat_amount") is not None:
            tax_sum += Decimal(str(line["vat_amount"]))
        elif line.get("tax_rate") is not None:
            rate_val = Decimal(str(line["tax_rate"]))
            if rate_val > ZERO:
                if line.get("amount") is not None:
                    line_amt = Decimal(str(line["amount"]))
                else:
                    qty = Decimal(str(line.get("quantity") or line.get("qty") or "0"))
                    price = Decimal(str(line.get("price") or "0"))
                    line_amt = qty * price
                tax_sum += line_amt * rate_val
    return _q2(tax_sum)


def reconcile_sales_revenue(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #9: Sales & POS Revenue Subledger vs Revenue GL."""
    registry = apps_registry or django_apps
    Posting = registry.get_model("accounting", "Posting")
    Rule = registry.get_model("accounting", "Rule")
    PosSale = registry.get_model("pos", "PosSale")
    PosTerminal = registry.get_model("pos", "PosTerminal")

    extra_rev_accounts: list[Account] = []
    for r in Rule.objects.filter(ledger=ledger, revenue__isnull=False).select_related("revenue"):
        extra_rev_accounts.append(r.revenue)
    term_qs = PosTerminal.objects.filter(revenue_account__ledger=ledger).select_related("revenue_account")
    if site_id is not None:
        term_qs = term_qs.filter(site_id=site_id)
    for t in term_qs:
        if t.revenue_account_id:
            extra_rev_accounts.append(t.revenue_account)

    non_sales_codes = (
        "FX-GAIN",
        "FX-REALIZED",
        "FX-UNREALIZED",
        "GRANT-INCOME",
        "INV-PROP-FV-GAIN",
        "INV-PROP-FV-LOSS",
        "EQUITY-PICKUP-GAIN",
        "DIVIDEND-INCOME",
    )
    non_sales_tokens = ("fair value", "government grant", "grant income", "dividend", "equity pickup", "foreign exchange", "fx ")
    for acc in Account.objects.filter(ledger=ledger, active=True, kind__in=("revenue", "income")).exclude(
        code__in=non_sales_codes
    ):
        acc_name_l = (acc.name or "").lower()
        if any(tok in acc_name_l for tok in non_sales_tokens):
            continue
        extra_rev_accounts.append(acc)

    accounts = _resolve_control_accounts(
        ledger,
        purpose="sales_revenue",
        fallback_codes=("SALES-REV", "4000", "4100", "4200", "4300", "4400"),
        kinds=("revenue", "income"),
        extra_accounts=extra_rev_accounts,
    )

    posted_sales_qs = Posting.objects.filter(
        ledger=ledger,
        sale__isnull=False,
        state="posted",
        entry__posted_at__isnull=False,
    ).select_related("sale__document", "sale__document__source")
    if as_of is not None:
        posted_sales_qs = posted_sales_qs.filter(entry__date__lte=as_of)
    if site_id is not None:
        posted_sales_qs = posted_sales_qs.filter(sale__document__site_id=site_id)

    sales_sub_rev = ZERO
    sales_docs_count = 0
    for p in posted_sales_qs.iterator(chunk_size=250):
        doc = p.sale.document
        rate = doc.exchange_rate or Decimal("1.00000000")
        is_fx = doc.currency != ledger.currency
        base_amt = _q2((doc.amount or ZERO) * rate) if is_fx else _q2(doc.amount or ZERO)

        if doc.kind == "delivery":
            sales_sub_rev += base_amt
            sales_docs_count += 1
        elif doc.kind == "invoice":
            snap = doc.snapshot or {}
            covered_fc = Decimal(str(snap.get("ifric22_covered_fc") or "0"))
            if is_fx and covered_fc > ZERO and doc.source_id:
                inv_base_total = Decimal(str(snap.get("ifric22_base_total") or base_amt))
                uncovered_fc = (doc.amount or ZERO) - covered_fc
                covered_base = inv_base_total - _q2(uncovered_fc * rate)
                src_rate = doc.source.exchange_rate or Decimal("1.00000000")
                covered_src_base = _q2(covered_fc * src_rate)
                sales_sub_rev += _q2(covered_base - covered_src_base)
            sales_docs_count += 1
        elif doc.kind == "credit":
            inv = doc.source
            if is_fx and inv is not None and (inv.amount or ZERO) > ZERO:
                inv_snap = inv.snapshot or {}
                inv_rate = inv.exchange_rate or rate
                inv_base_total = Decimal(str(inv_snap.get("ifric22_base_total") or _q2(inv.amount * inv_rate)))
                rev_base = (inv_base_total * (doc.amount or ZERO) / inv.amount).quantize(Q2, rounding=ROUND_HALF_UP)
            else:
                rev_base = base_amt
            sales_sub_rev -= rev_base
            sales_docs_count += 1
        elif doc.kind == "return":
            credited = bool((doc.snapshot or {}).get("credited"))
            if not credited:
                sales_sub_rev -= base_amt
                sales_docs_count += 1

    pos_qs = PosSale.objects.filter(
        gl_entry__ledger=ledger,
        gl_entry__posted_at__isnull=False,
    ).select_related("gl_entry", "reversal_entry")
    if as_of is not None:
        pos_qs = pos_qs.filter(gl_entry__date__lte=as_of)
    if site_id is not None:
        pos_qs = pos_qs.filter(terminal__site_id=site_id)

    pos_sub_rev = ZERO
    pos_sales_count = 0
    for ps in pos_qs.iterator(chunk_size=250):
        net_rev = _q2((ps.subtotal or ZERO) - (ps.discount or ZERO))
        pos_sub_rev += net_rev
        pos_sales_count += 1
        if ps.reversal_entry_id and getattr(ps.reversal_entry, "posted_at", None) is not None:
            if as_of is None or ps.reversal_entry.date <= as_of:
                pos_sub_rev -= net_rev

    sub_rev_base = ZERO
    sub_rev_postings_count = 0
    try:
        SubscriptionGLMapping = registry.get_model("subscriptions", "SubscriptionGLMapping")
        SubscriptionGLPosting = registry.get_model("subscriptions", "SubscriptionGLPosting")
    except LookupError:
        SubscriptionGLMapping = None
        SubscriptionGLPosting = None

    if SubscriptionGLMapping is not None and SubscriptionGLPosting is not None:
        sub_map_qs = SubscriptionGLMapping.objects.filter(
            revenue__ledger=ledger
        ).select_related("revenue", "setup")
        if site_id is not None:
            sub_map_qs = sub_map_qs.filter(site_id=site_id)
        sub_rev_account_ids: set[int] = set()
        for sm in sub_map_qs:
            if sm.revenue_id:
                sub_rev_account_ids.add(sm.revenue_id)
                extra_rev_accounts.append(sm.revenue)
            if sm.setup_id:
                sub_rev_account_ids.add(sm.setup_id)
                extra_rev_accounts.append(sm.setup)
        if sub_rev_account_ids:
            accounts = _resolve_control_accounts(
                ledger,
                purpose="sales_revenue",
                fallback_codes=("SALES-REV", "4000", "4100", "4200", "4300", "4400"),
                kinds=("revenue", "income"),
                extra_accounts=extra_rev_accounts,
            )
            sub_post_qs = SubscriptionGLPosting.objects.filter(
                entry__ledger=ledger,
                entry__posted_at__isnull=False,
            ).select_related("entry", "cycle__contract")
            if as_of is not None:
                sub_post_qs = sub_post_qs.filter(entry__date__lte=as_of)
            if site_id is not None:
                sub_post_qs = sub_post_qs.filter(cycle__contract__site_id=site_id)
            rev_lines_qs = Line.objects.filter(
                entry_id__in=sub_post_qs.values_list("entry_id", flat=True),
                account_id__in=sub_rev_account_ids,
            )
            if site_id is not None:
                rev_lines_qs = rev_lines_qs.filter(site_id=site_id)
            sub_rev_agg = rev_lines_qs.aggregate(total=Sum("amount"))["total"] or ZERO
            sub_rev_base = _q2(-sub_rev_agg)
            sub_rev_postings_count = sub_post_qs.count()

    sub_bal = _q2(sales_sub_rev + pos_sub_rev + sub_rev_base)
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="credit")
    return _build_result(
        domain="sales_revenue",
        label="Sales, POS & Subscriptions Revenue Subledger vs Revenue GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "sales_subledger_revenue_base": str(_q2(sales_sub_rev)),
            "pos_subledger_revenue_base": str(_q2(pos_sub_rev)),
            "subscriptions_subledger_revenue_base": str(_q2(sub_rev_base)),
            "sales_documents_checked": sales_docs_count,
            "pos_sales_checked": pos_sales_count,
            "subscription_postings_checked": sub_rev_postings_count,
        },
    )


def reconcile_sales_vat(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #10: Sales & POS Output VAT Subledger vs VAT Output GL."""
    registry = apps_registry or django_apps
    Posting = registry.get_model("accounting", "Posting")
    PosSale = registry.get_model("pos", "PosSale")
    PosTerminal = registry.get_model("pos", "PosTerminal")

    extra_vat_accounts: list[Account] = []
    term_qs = PosTerminal.objects.filter(tax_account__ledger=ledger).select_related("tax_account")
    if site_id is not None:
        term_qs = term_qs.filter(site_id=site_id)
    for t in term_qs:
        if t.tax_account_id:
            extra_vat_accounts.append(t.tax_account)

    accounts = _resolve_control_accounts(
        ledger,
        purpose="vat_output",
        fallback_codes=("VAT-OUTPUT", "2300"),
        kinds=("liability",),
        extra_accounts=extra_vat_accounts,
    )

    posted_sales_qs = Posting.objects.filter(
        ledger=ledger,
        sale__isnull=False,
        state="posted",
        entry__posted_at__isnull=False,
    ).select_related("sale__document", "sale__document__source")
    if as_of is not None:
        posted_sales_qs = posted_sales_qs.filter(entry__date__lte=as_of)
    if site_id is not None:
        posted_sales_qs = posted_sales_qs.filter(sale__document__site_id=site_id)

    sales_sub_vat = ZERO
    taxed_docs_count = 0
    for p in posted_sales_qs.iterator(chunk_size=250):
        doc = p.sale.document
        tax_tx = _extract_doc_tax_tx(doc)
        if tax_tx == ZERO:
            continue
        rate = doc.exchange_rate or Decimal("1.00000000")
        is_fx = doc.currency != ledger.currency
        tax_base = _q2(tax_tx * rate) if is_fx else tax_tx

        if doc.kind == "invoice":
            sales_sub_vat += tax_base
            taxed_docs_count += 1
        elif doc.kind == "credit":
            inv = doc.source
            if is_fx and inv is not None:
                inv_rate = inv.exchange_rate or rate
                tax_base = _q2(tax_tx * inv_rate)
            sales_sub_vat -= tax_base
            taxed_docs_count += 1
        elif doc.kind == "return":
            credited = bool((doc.snapshot or {}).get("credited"))
            if not credited:
                sales_sub_vat -= tax_base
                taxed_docs_count += 1

    pos_qs = PosSale.objects.filter(
        gl_entry__ledger=ledger,
        gl_entry__posted_at__isnull=False,
    ).select_related("gl_entry", "reversal_entry")
    if as_of is not None:
        pos_qs = pos_qs.filter(gl_entry__date__lte=as_of)
    if site_id is not None:
        pos_qs = pos_qs.filter(terminal__site_id=site_id)

    pos_sub_vat = ZERO
    pos_taxed_count = 0
    for ps in pos_qs.iterator(chunk_size=250):
        tax_amt = _q2(ps.tax or ZERO)
        if tax_amt != ZERO:
            pos_sub_vat += tax_amt
            pos_taxed_count += 1
            if ps.reversal_entry_id and getattr(ps.reversal_entry, "posted_at", None) is not None:
                if as_of is None or ps.reversal_entry.date <= as_of:
                    pos_sub_vat -= tax_amt

    sub_vat_base = ZERO
    sub_vat_postings_count = 0
    try:
        SubscriptionGLMapping = registry.get_model("subscriptions", "SubscriptionGLMapping")
        SubscriptionGLPosting = registry.get_model("subscriptions", "SubscriptionGLPosting")
    except LookupError:
        SubscriptionGLMapping = None
        SubscriptionGLPosting = None

    if SubscriptionGLMapping is not None and SubscriptionGLPosting is not None:
        sub_map_qs = SubscriptionGLMapping.objects.filter(
            vat__ledger=ledger
        ).select_related("vat")
        if site_id is not None:
            sub_map_qs = sub_map_qs.filter(site_id=site_id)
        sub_vat_account_ids: set[int] = set()
        for sm in sub_map_qs:
            if sm.vat_id:
                sub_vat_account_ids.add(sm.vat_id)
                extra_vat_accounts.append(sm.vat)
        if sub_vat_account_ids:
            accounts = _resolve_control_accounts(
                ledger,
                purpose="vat_output",
                fallback_codes=("VAT-OUTPUT", "2300"),
                kinds=("liability",),
                extra_accounts=extra_vat_accounts,
            )
            sub_post_qs = SubscriptionGLPosting.objects.filter(
                entry__ledger=ledger,
                entry__posted_at__isnull=False,
            ).select_related("entry", "cycle__contract")
            if as_of is not None:
                sub_post_qs = sub_post_qs.filter(entry__date__lte=as_of)
            if site_id is not None:
                sub_post_qs = sub_post_qs.filter(cycle__contract__site_id=site_id)
            vat_lines_qs = Line.objects.filter(
                entry_id__in=sub_post_qs.values_list("entry_id", flat=True),
                account_id__in=sub_vat_account_ids,
            )
            if site_id is not None:
                vat_lines_qs = vat_lines_qs.filter(site_id=site_id)
            sub_vat_agg = vat_lines_qs.aggregate(total=Sum("amount"))["total"] or ZERO
            sub_vat_base = _q2(-sub_vat_agg)
            sub_vat_postings_count = sub_post_qs.count()

    sub_bal = _q2(sales_sub_vat + pos_sub_vat + sub_vat_base)
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="credit")
    return _build_result(
        domain="sales_vat_output",
        label="Sales, POS & Subscriptions Output VAT Subledger vs VAT Output GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "sales_subledger_vat_base": str(_q2(sales_sub_vat)),
            "pos_subledger_vat_base": str(_q2(pos_sub_vat)),
            "subscriptions_subledger_vat_base": str(_q2(sub_vat_base)),
            "taxed_sales_docs_count": taxed_docs_count,
            "taxed_pos_sales_count": pos_taxed_count,
            "subscription_postings_checked": sub_vat_postings_count,
        },
    )


def _reconcile_amortization_domain(
    ledger: Ledger,
    *,
    schedule_type: str,
    domain: str,
    label: str,
    purpose: str,
    fallback_codes: tuple[str, ...],
    account_kind: str,
    normal_side: str,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    registry = apps_registry or django_apps
    AmortizationSchedule = registry.get_model("accounting", "AmortizationSchedule")
    AmortizationRunLine = registry.get_model("accounting", "AmortizationRunLine")

    sched_qs = AmortizationSchedule.objects.filter(
        ledger=ledger,
        schedule_type=schedule_type,
    ).select_related("deferral_account")
    if site_id is not None:
        sched_qs = sched_qs.filter(site_id=site_id)

    schedules = list(sched_qs.order_by("code", "id"))
    extra_accounts = [s.deferral_account for s in schedules if s.deferral_account_id]

    accounts = _resolve_control_accounts(
        ledger,
        purpose=purpose,
        fallback_codes=fallback_codes,
        kinds=(account_kind,),
        extra_accounts=extra_accounts,
    )

    amortized_by_sched: dict[int, Decimal] = {}
    if as_of is not None and schedules:
        run_lines = (
            AmortizationRunLine.objects.filter(
                schedule_id__in=[s.id for s in schedules],
                run__status="posted",
                period__end__lte=as_of,
            )
            .values("schedule_id")
            .annotate(total_amort=Coalesce(Sum("amount"), ZERO))
        )
        for row in run_lines:
            amortized_by_sched[row["schedule_id"]] = _q2(row["total_amort"])

    sub_bal = ZERO
    active_count = 0
    for s in schedules:
        if as_of is not None and s.start_date > as_of:
            continue
        if s.status == "cancelled":
            if as_of is None or (s.cancelled_on is not None and s.cancelled_on <= as_of):
                continue
        amortized = amortized_by_sched.get(s.id, ZERO) if as_of is not None else _q2(s.amortized_amount)
        rem = _q2(_q2(s.total_amount) - amortized)
        if rem > ZERO:
            sub_bal += rem
            active_count += 1

    sub_bal = _q2(sub_bal)
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side=normal_side)
    return _build_result(
        domain=domain,
        label=label,
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "schedules_total": len(schedules),
            "unamortized_schedules_count": active_count,
        },
    )


def reconcile_prepaid_expenses(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #11: Prepaid Expenses Amortization Schedule vs Prepaid Asset GL."""
    return _reconcile_amortization_domain(
        ledger,
        schedule_type="prepaid_expense",
        domain="prepaid_expenses",
        label="Prepaid Expenses Schedule vs Prepaid Asset GL",
        purpose="prepaid_expenses",
        fallback_codes=("PREPAID-EXP", "1400"),
        account_kind="asset",
        normal_side="debit",
        as_of=as_of,
        site_id=site_id,
        tolerance=tolerance,
        apps_registry=apps_registry,
    )


def reconcile_deferred_revenue(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #12: Deferred Revenue Schedule vs Unearned Revenue Liability GL."""
    return _reconcile_amortization_domain(
        ledger,
        schedule_type="deferred_revenue",
        domain="deferred_revenue",
        label="Deferred Revenue Schedule vs Unearned Revenue Liability GL",
        purpose="deferred_revenue",
        fallback_codes=("DEFERRED-REV", "2400"),
        account_kind="liability",
        normal_side="credit",
        as_of=as_of,
        site_id=site_id,
        tolerance=tolerance,
        apps_registry=apps_registry,
    )


def reconcile_grni_accruals(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #13: GRNI Accruals Subledger vs GRNI Liability GL."""
    registry = apps_registry or django_apps
    Accrual = registry.get_model("accounting", "Accrual")
    InvoiceMatch = registry.get_model("accounting", "InvoiceMatch")
    Movement = registry.get_model("inventory", "Movement")

    acc_qs = Accrual.objects.filter(ledger=ledger).select_related("account", "entry", "receipt_movement")
    if site_id is not None:
        acc_qs = acc_qs.filter(receipt_movement__site_id=site_id)

    accruals = list(acc_qs.order_by("id"))
    extra_accounts = [a.account for a in accruals if a.account_id]

    accounts = _resolve_control_accounts(
        ledger,
        purpose="grni_accrual",
        fallback_codes=("GRNI", "2100"),
        kinds=("liability",),
        extra_accounts=extra_accounts,
    )

    sub_bal = ZERO
    open_count = 0

    if as_of is None:
        for a in accruals:
            if a.entry_id and getattr(a.entry, "posted_at", None) is None:
                continue
            rem = _q2(a.remaining)
            if rem != ZERO:
                sub_bal += rem
                open_count += 1
    else:
        eligible = [
            a for a in accruals
            if a.entry_id and getattr(a.entry, "posted_at", None) is not None and a.entry.date <= as_of
        ]
        acc_ids = [a.id for a in eligible]
        mov_ids = [a.receipt_movement_id for a in eligible if a.receipt_movement_id]

        post_asof_matches: dict[int, Decimal] = {}
        post_asof_reversals: dict[int, Decimal] = {}
        if acc_ids:
            for m in InvoiceMatch.objects.filter(accrual_id__in=acc_ids).select_related(
                "invoice__entry", "invoice__reversal_entry"
            ):
                inv = m.invoice
                if not inv.entry_id or inv.entry.posted_at is None:
                    continue
                inv_date = inv.entry.date
                rev_date = inv.reversal_entry.date if (inv.reversal_entry_id and inv.reversal_entry.posted_at) else None
                if inv_date > as_of and (rev_date is None or rev_date > as_of):
                    post_asof_matches[m.accrual_id] = post_asof_matches.get(m.accrual_id, ZERO) + _q2(m.amount)
                elif inv_date <= as_of and rev_date is not None and rev_date > as_of:
                    post_asof_reversals[m.accrual_id] = post_asof_reversals.get(m.accrual_id, ZERO) + _q2(m.amount)

        post_asof_returns: dict[int, Decimal] = {}
        if mov_ids:
            for ret_mov in Movement.objects.filter(
                original_id__in=mov_ids,
                kind="return",
                posting__state="posted",
                posting__entry__posted_at__isnull=False,
                posting__entry__date__gt=as_of,
            ):
                facts = ret_mov.facts or {}
                orig_val = Decimal(str(facts.get("original_receipt_value") or abs(ret_mov.value or ZERO)))
                billed_ret = sum((Decimal(str(p.get("amount") or "0")) for p in facts.get("ap_return_parts", [])), ZERO)
                unbilled_ret = _q2(orig_val - billed_ret)
                if unbilled_ret > ZERO:
                    post_asof_returns[ret_mov.original_id] = post_asof_returns.get(ret_mov.original_id, ZERO) + unbilled_ret

        for a in eligible:
            rem_asof = (
                _q2(a.remaining)
                + post_asof_matches.get(a.id, ZERO)
                - post_asof_reversals.get(a.id, ZERO)
                + post_asof_returns.get(a.receipt_movement_id, ZERO)
            )
            rem_asof = _q2(rem_asof)
            if rem_asof != ZERO:
                sub_bal += rem_asof
                open_count += 1

    sub_bal = _q2(sub_bal)
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="credit")
    return _build_result(
        domain="grni_accruals",
        label="GRNI Accruals Subledger vs GRNI Liability GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "accruals_total": len(accruals),
            "open_grni_count": open_count,
        },
    )


def reconcile_supplier_prepayments(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #14: Supplier Prepayments Subledger vs Supplier Prepayment Asset GL."""
    registry = apps_registry or django_apps
    SupplierPrepayment = registry.get_model("accounting", "SupplierPrepayment")
    SupplierPrepaymentApplication = registry.get_model("accounting", "SupplierPrepaymentApplication")
    SupplierPrepaymentRefund = registry.get_model("accounting", "SupplierPrepaymentRefund")

    accounts = _resolve_control_accounts(
        ledger,
        purpose="supplier_prepayments",
        fallback_codes=("AP-PREPAY", "1350"),
        kinds=("asset",),
    )

    prep_qs = SupplierPrepayment.objects.filter(
        entry__ledger=ledger,
        entry__posted_at__isnull=False,
    ).select_related("entry", "reversed_entry")
    if as_of is not None:
        prep_qs = prep_qs.filter(entry__date__lte=as_of)
    if site_id is not None:
        prep_qs = prep_qs.filter(site_id=site_id)

    prepayments = []
    for sp in prep_qs.order_by("id"):
        if sp.reversed_entry_id and getattr(sp.reversed_entry, "posted_at", None) is not None:
            if as_of is None or sp.reversed_entry.date <= as_of:
                continue
        prepayments.append(sp)

    prep_ids = [sp.id for sp in prepayments]
    applied_map: dict[int, Decimal] = {}
    refunded_map: dict[int, Decimal] = {}

    if prep_ids:
        app_qs = SupplierPrepaymentApplication.objects.filter(
            prepayment_id__in=prep_ids,
            entry__posted_at__isnull=False,
        ).select_related("entry")
        if as_of is not None:
            app_qs = app_qs.filter(entry__date__lte=as_of)
        for app_obj in app_qs:
            carry = _q2(app_obj.prepayment_carrying_amount) if _q2(app_obj.prepayment_carrying_amount) != ZERO else _q2(app_obj.amount)
            applied_map[app_obj.prepayment_id] = applied_map.get(app_obj.prepayment_id, ZERO) + carry

        ref_qs = SupplierPrepaymentRefund.objects.filter(
            prepayment_id__in=prep_ids,
            entry__posted_at__isnull=False,
        ).select_related("entry")
        if as_of is not None:
            ref_qs = ref_qs.filter(entry__date__lte=as_of)
        for ref_obj in ref_qs:
            carry = _q2(ref_obj.prepayment_carrying_amount) if _q2(ref_obj.prepayment_carrying_amount) != ZERO else _q2(ref_obj.amount)
            refunded_map[ref_obj.prepayment_id] = refunded_map.get(ref_obj.prepayment_id, ZERO) + carry

    sub_bal = ZERO
    open_count = 0
    for sp in prepayments:
        rem = _q2(_q2(sp.amount) - applied_map.get(sp.id, ZERO) - refunded_map.get(sp.id, ZERO))
        if rem > ZERO:
            sub_bal += rem
            open_count += 1

    sub_bal = _q2(sub_bal)
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="debit")
    return _build_result(
        domain="supplier_prepayments",
        label="Supplier Prepayments Subledger vs Supplier Prepayment Asset GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={
            "prepayments_total": len(prepayments),
            "open_prepayments_count": open_count,
        },
    )


def _compute_lease_subledger_balances(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    apps_registry=None,
) -> tuple[Decimal, Decimal, int]:
    registry = apps_registry or django_apps
    LeaseContract = registry.get_model("accounting", "LeaseContract")
    LeaseScheduleLine = registry.get_model("accounting", "LeaseScheduleLine")

    contract_qs = LeaseContract.objects.filter(
        ledger=ledger,
        recognition_entry__isnull=False,
        recognition_entry__posted_at__isnull=False,
    ).select_related("recognition_entry")
    if as_of is not None:
        contract_qs = contract_qs.filter(recognition_entry__date__lte=as_of)
    if site_id is not None:
        contract_qs = contract_qs.filter(site_id=site_id)

    contracts = list(contract_qs.order_by("code", "id"))
    if not contracts:
        return ZERO, ZERO, 0

    lines_qs = LeaseScheduleLine.objects.filter(
        contract_id__in=[c.id for c in contracts],
        posted_entry__isnull=False,
        posted_entry__posted_at__isnull=False,
    ).select_related("posted_entry")
    if as_of is not None:
        lines_qs = lines_qs.filter(posted_entry__date__lte=as_of)

    latest_line_by_contract: dict[int, Any] = {}
    for ln in lines_qs.order_by("contract_id", "installment_no"):
        latest_line_by_contract[ln.contract_id] = ln

    total_liab = ZERO
    total_rou = ZERO
    active_count = 0
    for c in contracts:
        if c.status == "terminated" and as_of is None:
            continue
        last_ln = latest_line_by_contract.get(c.id)
        if last_ln is not None:
            liab = _q2(last_ln.closing_liability)
            rou = _q2(last_ln.closing_rou_carrying)
        else:
            liab = _q2(c.initial_lease_liability)
            rou = _q2(c.initial_rou_asset)
        total_liab += liab
        total_rou += rou
        if liab > ZERO or rou > ZERO:
            active_count += 1

    return _q2(total_liab), _q2(total_rou), active_count


def reconcile_ifrs16_lease_liability(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #15: IFRS 16 Lease Schedule Liability vs Lease Liability GL."""
    accounts = _resolve_control_accounts(
        ledger,
        purpose="ifrs16_lease_liability",
        fallback_codes=("LEASE-LIABILITY",),
        kinds=("liability",),
    )
    sub_liab, _, active_count = _compute_lease_subledger_balances(
        ledger, as_of=as_of, site_id=site_id, apps_registry=apps_registry
    )
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="credit")
    return _build_result(
        domain="ifrs16_lease_liability",
        label="IFRS 16 Lease Schedule Liability vs Lease Liability GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_liab,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={"active_lease_contracts": active_count},
    )


def reconcile_ifrs16_rou_asset(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #16: IFRS 16 ROU Asset Net Carrying Value vs ROU Asset & Accum. Amortization GL."""
    rou_acc = Account.objects.filter(ledger=ledger, code="ROU-ASSET", active=True).first()
    accum_acc = Account.objects.filter(ledger=ledger, code="ROU-ACCUM-AMORT", active=True).first()
    extra = [a for a in (rou_acc, accum_acc) if a is not None]
    accounts = _resolve_control_accounts(
        ledger,
        purpose="ifrs16_rou_asset",
        fallback_codes=("ROU-ASSET", "ROU-ACCUM-AMORT"),
        kinds=("asset",),
        extra_accounts=extra,
    )
    _, sub_rou, active_count = _compute_lease_subledger_balances(
        ledger, as_of=as_of, site_id=site_id, apps_registry=apps_registry
    )
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="debit")
    return _build_result(
        domain="ifrs16_rou_asset",
        label="IFRS 16 ROU Asset Net Carrying Value vs ROU GL",
        accounts=accounts,
        as_of=as_of,
        site_id=site_id,
        subledger_bal=sub_rou,
        gl_bal=gl_bal,
        tolerance=tolerance,
        details={"active_lease_contracts": active_count},
    )


def reconcile_ias20_deferred_grants(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #17: IAS 20 Deferred Government Grants vs Deferred Grant Liability GL."""
    registry = apps_registry or django_apps
    GovernmentGrant = registry.get_model("accounting", "GovernmentGrant")
    GovernmentGrantAmortizationRun = registry.get_model("accounting", "GovernmentGrantAmortizationRun")

    grants_qs = GovernmentGrant.objects.filter(ledger=ledger)
    if site_id is not None:
        grants_qs = grants_qs.filter(site_id=site_id)
    if as_of is not None:
        grants_qs = grants_qs.filter(grant_date__lte=as_of)

    grants = list(grants_qs.order_by("id"))

    accounts = _resolve_control_accounts(
        ledger,
        purpose="ias20_deferred_grant",
        fallback_codes=("DEFERRED-GRANT-INCOME",),
        kinds=("liability",),
    )

    sub_bal = ZERO
    active_count = 0

    if as_of is None:
        for g in grants:
            if getattr(g, "status", "") == "cancelled":
                continue
            rem = _q2(Decimal(g.grant_amount_base or ZERO) - Decimal(g.recognized_to_date_base or ZERO))
            if rem > ZERO:
                sub_bal += rem
                active_count += 1
    else:
        recognized_by_grant: dict[int, Decimal] = {}
        runs_qs = GovernmentGrantAmortizationRun.objects.filter(
            ledger=ledger,
            status="posted",
            as_of_date__lte=as_of,
        ).order_by("as_of_date", "id")
        for run in runs_qs:
            if run.entry_id and getattr(run.entry, "posted_at", None) is None:
                continue
            for row in (run.grant_breakdown or []):
                gid = row.get("grant_id")
                if gid is not None:
                    recognized_by_grant[int(gid)] = _q2(
                        recognized_by_grant.get(int(gid), ZERO) + Decimal(str(row.get("period_recognition_base", "0.00")))
                    )
        for g in grants:
            if getattr(g, "status", "") == "cancelled":
                continue
            rec_asof = recognized_by_grant.get(g.id, ZERO)
            rem = _q2(Decimal(g.grant_amount_base or ZERO) - rec_asof)
            if rem > ZERO:
                sub_bal += rem
                active_count += 1

    sub_bal = _q2(sub_bal)
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="credit")

    return _build_result(
        domain="ias20_deferred_grants",
        label="IAS 20 Deferred Government Grants vs Deferred Grant Liability GL",
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        accounts=accounts,
        tolerance=tolerance,
        as_of=as_of,
        site_id=site_id,
        details={
            "grants_checked": len(grants),
            "unamortized_grants_count": active_count,
        },
    )


def reconcile_ias40_investment_property(
    ledger: Ledger,
    *,
    as_of: date | None = None,
    site_id: int | None = None,
    tolerance: Decimal = DEFAULT_TOLERANCE,
    apps_registry=None,
) -> InvariantResult:
    """Invariant #18: IAS 40 Investment Property Carrying Amount vs Investment Property GL."""
    registry = apps_registry or django_apps
    InvestmentProperty = registry.get_model("accounting", "InvestmentProperty")
    InvestmentPropertyValuationRun = registry.get_model("accounting", "InvestmentPropertyValuationRun")

    props_qs = InvestmentProperty.objects.filter(ledger=ledger)
    if site_id is not None:
        props_qs = props_qs.filter(site_id=site_id)
    if as_of is not None:
        props_qs = props_qs.filter(acquisition_date__lte=as_of)

    props = list(props_qs.order_by("id"))

    accounts = _resolve_control_accounts(
        ledger,
        purpose="ias40_investment_property",
        fallback_codes=("INVESTMENT-PROPERTY", "INV-PROP-ACCUM-DEPR"),
        kinds=("asset",),
    )

    sub_bal = ZERO
    active_count = 0

    if as_of is None:
        for p in props:
            if getattr(p, "status", "") in ("disposed", "cancelled"):
                continue
            carrying = _q2(p.carrying_amount_base or ZERO)
            sub_bal += carrying
            active_count += 1
    else:
        carrying_by_prop: dict[int, Decimal] = {}
        runs_qs = InvestmentPropertyValuationRun.objects.filter(
            ledger=ledger,
            status="posted",
            as_of_date__lte=as_of,
        ).order_by("as_of_date", "id")
        for run in runs_qs:
            if run.entry_id and getattr(run.entry, "posted_at", None) is None:
                continue
            for row in (run.property_breakdown or []):
                pid = row.get("property_id")
                if pid is not None and "carrying_after_base" in row:
                    carrying_by_prop[int(pid)] = _q2(Decimal(str(row["carrying_after_base"])))
        for p in props:
            if getattr(p, "status", "") in ("disposed", "cancelled"):
                continue
            carrying = carrying_by_prop.get(p.id, _q2(p.initial_cost_base or ZERO))
            sub_bal += carrying
            active_count += 1

    sub_bal = _q2(sub_bal)
    gl_bal = _gl_posted_balance(ledger, accounts, as_of=as_of, site_id=site_id, normal_side="debit")

    return _build_result(
        domain="ias40_investment_property",
        label="IAS 40 Investment Property Carrying Value vs Investment Property GL",
        subledger_bal=sub_bal,
        gl_bal=gl_bal,
        accounts=accounts,
        tolerance=tolerance,
        as_of=as_of,
        site_id=site_id,
        details={
            "properties_checked": len(props),
            "active_properties_count": active_count,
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
    "sales_revenue": reconcile_sales_revenue,
    "sales_vat_output": reconcile_sales_vat,
    "prepaid_expenses": reconcile_prepaid_expenses,
    "deferred_revenue": reconcile_deferred_revenue,
    "grni_accruals": reconcile_grni_accruals,
    "supplier_prepayments": reconcile_supplier_prepayments,
    "ifrs16_lease_liability": reconcile_ifrs16_lease_liability,
    "ifrs16_rou_asset": reconcile_ifrs16_rou_asset,
    "ias20_deferred_grants": reconcile_ias20_deferred_grants,
    "ias40_investment_property": reconcile_ias40_investment_property,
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
