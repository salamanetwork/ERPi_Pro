# Generated manually for v2.20.7

from decimal import Decimal, ROUND_HALF_UP
from django.db import migrations, models


def backfill_application_carrying_amount(apps, schema_editor):
    SupplierPrepaymentApplication = apps.get_model("accounting", "SupplierPrepaymentApplication")
    Line = apps.get_model("accounting", "Line")

    # Group applications by entry_id so multi-invoice applications apportion the exact AP-PREPAY credit line cleanly.
    by_entry = {}
    orphans = []
    qs = SupplierPrepaymentApplication.objects.select_related(
        "prepayment", "entry", "entry__ledger"
    ).order_by("pk")
    for app in qs.iterator(chunk_size=200):
        if app.entry_id:
            by_entry.setdefault(app.entry_id, []).append(app)
        else:
            orphans.append(app)

    def fallback_carrying(app):
        dep = app.prepayment
        ledger_cur = (
            app.entry.ledger.currency
            if getattr(app, "entry_id", None) and getattr(app.entry, "ledger_id", None)
            else "AED"
        )
        if dep.currency == ledger_cur:
            return app.amount
        return (app.transaction_amount * dep.exchange_rate).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    for app in orphans:
        app.prepayment_carrying_amount = fallback_carrying(app)
        app.save(update_fields=["prepayment_carrying_amount"])

    for entry_id, group in by_entry.items():
        prepay_line = (
            Line.objects.select_related("account")
            .filter(
                entry_id=entry_id,
                account__control=True,
                account__kind="asset",
                amount__lt=Decimal("0.00"),
            )
            .order_by("pk")
            .first()
        )
        if prepay_line is None:
            for app in group:
                app.prepayment_carrying_amount = fallback_carrying(app)
                app.save(update_fields=["prepayment_carrying_amount"])
            continue

        total_entry_carrying = abs(prepay_line.amount)
        if len(group) == 1:
            app = group[0]
            app.prepayment_carrying_amount = total_entry_carrying
            app.save(update_fields=["prepayment_carrying_amount"])
            continue

        raw_weights = [fallback_carrying(a) for a in group]
        weight_sum = sum(raw_weights, Decimal("0.00"))
        allocated = Decimal("0.00")
        for idx, app in enumerate(group):
            if idx == len(group) - 1:
                val = total_entry_carrying - allocated
            elif weight_sum > Decimal("0.00"):
                val = (total_entry_carrying * raw_weights[idx] / weight_sum).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            else:
                val = (total_entry_carrying / Decimal(len(group))).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
            allocated += val
            app.prepayment_carrying_amount = val
            app.save(update_fields=["prepayment_carrying_amount"])


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0025_supplierprepaymentrefund_carrying_amount"),
    ]

    operations = [
        migrations.AddField(
            model_name="supplierprepaymentapplication",
            name="prepayment_carrying_amount",
            field=models.DecimalField(decimal_places=2, default=0, max_digits=26),
        ),
        migrations.RunPython(backfill_application_carrying_amount, migrations.RunPython.noop),
    ]
