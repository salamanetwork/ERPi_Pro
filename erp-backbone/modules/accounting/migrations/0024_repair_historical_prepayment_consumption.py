import json
from django.db import migrations


def repair_ap_historical_consumption(apps, schema_editor):
    from accounting.prepayment_audit import audit_and_repair_prepayments
    report = audit_and_repair_prepayments(repair=True, apps_registry=apps)
    for side in ("ap", "ar"):
        manual = report[side]["manual_review"]
        if manual:
            print(f"[v2.20.4 WARNING] {side.upper()} prepayment allocations requiring manual finance review: {json.dumps(manual)}")


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0023_supplierprepaymentallocation_consumed_transaction_amount_and_more"),
        ("sales", "0008_customerprepaymentallocation_consumed_transaction_amount_and_more"),
    ]

    operations = [
        migrations.RunPython(repair_ap_historical_consumption, migrations.RunPython.noop),
    ]
