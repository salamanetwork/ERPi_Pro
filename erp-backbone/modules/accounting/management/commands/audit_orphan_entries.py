from decimal import Decimal
from django.core.management.base import BaseCommand
from accounting.models import (
    AssociateEquityMethodRun,
    BiologicalAssetValuationRun,
    BusinessCombination,
    EmployeeBenefitValuationRun,
)

ZERO = Decimal("0.00")


def find_orphan_posted_records():
    orphans = []
    for bc in BusinessCombination.objects.filter(status=BusinessCombination.STATUS_POSTED, entry_id__isnull=True):
        impact = bc.identifiable_net_assets_fv_base + bc.goodwill_base
        if impact != ZERO and not (bc.audit_reason or "").strip():
            orphans.append({"model": "BusinessCombination", "id": bc.id, "code": bc.code, "impact": str(impact)})

    for run in EmployeeBenefitValuationRun.objects.filter(status=EmployeeBenefitValuationRun.STATUS_POSTED, entry_id__isnull=True):
        if run.total_service_and_interest_cost_base != ZERO and not (run.audit_reason or "").strip():
            orphans.append({"model": "EmployeeBenefitValuationRun", "id": run.id, "impact": str(run.total_service_and_interest_cost_base)})

    for run in BiologicalAssetValuationRun.objects.filter(status=BiologicalAssetValuationRun.STATUS_POSTED, entry_id__isnull=True):
        if run.total_fv_gain_loss_base != ZERO and not (run.audit_reason or "").strip():
            orphans.append({"model": "BiologicalAssetValuationRun", "id": run.id, "impact": str(run.total_fv_gain_loss_base)})

    for run in AssociateEquityMethodRun.objects.filter(status=AssociateEquityMethodRun.STATUS_POSTED):
        if run.total_share_of_profit_base != ZERO and run.entry_id is None:
            orphans.append({"model": "AssociateEquityMethodRun(profit)", "id": run.id, "impact": str(run.total_share_of_profit_base)})
        if run.total_dividends_received_base != ZERO and run.distribution_entry_id is None:
            orphans.append({"model": "AssociateEquityMethodRun(distribution)", "id": run.id, "impact": str(run.total_dividends_received_base)})

    return orphans


class Command(BaseCommand):
    help = "Detect POSTED financial records lacking required General Ledger journal entries."

    def handle(self, *args, **options):
        orphans = find_orphan_posted_records()
        if not orphans:
            self.stdout.write(self.style.SUCCESS("OK: 0 orphan POSTED financial records found."))
            return
        self.stdout.write(self.style.ERROR(f"FOUND {len(orphans)} orphan POSTED records:"))
        for item in orphans:
            self.stdout.write(f"  - {item}")
