import json
from decimal import Decimal
from django.core.management.base import BaseCommand, CommandError
from accounting.models import (
    AssociateEquityMethodRun,
    BiologicalAssetValuationRun,
    BusinessCombination,
    EmployeeBenefitValuationRun,
)

ZERO = Decimal("0.00")


def _associate_recognized_pnl(run: AssociateEquityMethodRun) -> Decimal:
    total = ZERO
    for item in run.associate_breakdown or []:
        rec_p = Decimal(str(item.get("recognized_profit_base") or "0.00"))
        rec_l = Decimal(str(item.get("recognized_loss_base") or "0.00"))
        total += rec_p + rec_l
    if not (run.associate_breakdown or []) and run.total_share_of_profit_base != ZERO:
        total = abs(Decimal(str(run.total_share_of_profit_base)))
    return total


def _biological_recognized_impact(run: BiologicalAssetValuationRun) -> Decimal:
    total = ZERO
    for item in run.asset_breakdown or []:
        total += abs(Decimal(str(item.get("fv_gain_loss_base") or "0.00")))
    if not (run.asset_breakdown or []) and run.total_fv_gain_loss_base != ZERO:
        total = abs(Decimal(str(run.total_fv_gain_loss_base)))
    return total


def find_orphan_posted_records():
    findings = []

    for bc in BusinessCombination.objects.filter(status=BusinessCombination.STATUS_POSTED, entry_id__isnull=True):
        impact = bc.identifiable_net_assets_fv_base + bc.goodwill_base
        if impact != ZERO:
            findings.append({
                "severity": "CRITICAL",
                "model": "BusinessCombination",
                "id": bc.id,
                "code": bc.code,
                "impact": str(impact),
                "audit_reason": bc.audit_reason,
            })
        elif not (bc.audit_reason or "").strip():
            findings.append({
                "severity": "WARNING",
                "model": "BusinessCombination",
                "id": bc.id,
                "code": bc.code,
                "impact": "0.00",
                "reason": "missing_audit_reason_for_zero_impact",
            })

    for run in EmployeeBenefitValuationRun.objects.filter(status=EmployeeBenefitValuationRun.STATUS_POSTED, entry_id__isnull=True):
        if run.total_service_and_interest_cost_base != ZERO:
            findings.append({
                "severity": "CRITICAL",
                "model": "EmployeeBenefitValuationRun",
                "id": run.id,
                "impact": str(run.total_service_and_interest_cost_base),
                "audit_reason": run.audit_reason,
            })
        elif not (run.audit_reason or "").strip():
            findings.append({
                "severity": "WARNING",
                "model": "EmployeeBenefitValuationRun",
                "id": run.id,
                "impact": "0.00",
                "reason": "missing_audit_reason_for_zero_impact",
            })

    for run in BiologicalAssetValuationRun.objects.filter(status=BiologicalAssetValuationRun.STATUS_POSTED, entry_id__isnull=True):
        rec_impact = _biological_recognized_impact(run)
        if rec_impact != ZERO:
            findings.append({
                "severity": "CRITICAL",
                "model": "BiologicalAssetValuationRun",
                "id": run.id,
                "impact": str(rec_impact),
                "audit_reason": run.audit_reason,
            })
        elif not (run.audit_reason or "").strip():
            findings.append({
                "severity": "WARNING",
                "model": "BiologicalAssetValuationRun",
                "id": run.id,
                "impact": "0.00",
                "reason": "missing_audit_reason_for_zero_impact",
            })

    for run in AssociateEquityMethodRun.objects.filter(status=AssociateEquityMethodRun.STATUS_POSTED):
        rec_pnl = _associate_recognized_pnl(run)
        if rec_pnl != ZERO and run.entry_id is None:
            findings.append({
                "severity": "CRITICAL",
                "model": "AssociateEquityMethodRun(profit_loss)",
                "id": run.id,
                "impact": str(rec_pnl),
                "audit_reason": run.audit_reason,
            })
        if run.total_dividends_received_base != ZERO and run.distribution_entry_id is None:
            findings.append({
                "severity": "CRITICAL",
                "model": "AssociateEquityMethodRun(distribution)",
                "id": run.id,
                "impact": str(run.total_dividends_received_base),
                "audit_reason": run.audit_reason,
            })
        if rec_pnl == ZERO and run.total_dividends_received_base == ZERO and run.entry_id is None and run.distribution_entry_id is None:
            if not (run.audit_reason or "").strip():
                findings.append({
                    "severity": "WARNING",
                    "model": "AssociateEquityMethodRun",
                    "id": run.id,
                    "impact": "0.00",
                    "reason": "missing_audit_reason_for_zero_impact",
                })

    return findings


class Command(BaseCommand):
    help = "Detect POSTED financial records lacking required General Ledger journal entries or zero-impact audit reasons."

    def add_arguments(self, parser):
        parser.add_argument(
            "--strict",
            action="store_true",
            help="Exit with CommandError on any WARNING (zero-impact without audit_reason) in addition to CRITICAL orphans.",
        )
        parser.add_argument(
            "--json",
            action="store_true",
            dest="as_json",
            help="Output findings as JSON.",
        )

    def handle(self, *args, **options):
        findings = find_orphan_posted_records()
        critical = [f for f in findings if f["severity"] == "CRITICAL"]
        warnings = [f for f in findings if f["severity"] == "WARNING"]

        if options["as_json"]:
            self.stdout.write(json.dumps({"critical": len(critical), "warnings": len(warnings), "findings": findings}))
        elif not findings:
            self.stdout.write(self.style.SUCCESS("OK: 0 orphan POSTED financial records found."))
        else:
            self.stdout.write(self.style.ERROR(f"FOUND {len(findings)} orphan/unaudited POSTED records ({len(critical)} CRITICAL, {len(warnings)} WARNING):"))
            for item in findings:
                self.stdout.write(f"  - [{item['severity']}] {item}")

        if critical:
            raise CommandError(f"CRITICAL: {len(critical)} POSTED records are missing required GL journal entries.")
        if warnings and options["strict"]:
            raise CommandError(f"STRICT: {len(warnings)} zero-impact POSTED records are missing audit_reason.")
