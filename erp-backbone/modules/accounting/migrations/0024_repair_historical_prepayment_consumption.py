from django.db import migrations


def repair_ap_historical_consumption(apps, schema_editor):
    from accounting.prepayment_audit import audit_and_repair_prepayments
    audit_and_repair_prepayments(repair=True, apps_registry=apps)


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0023_supplierprepaymentallocation_consumed_transaction_amount_and_more"),
        ("sales", "0008_customerprepaymentallocation_consumed_transaction_amount_and_more"),
    ]

    operations = [
        migrations.RunPython(repair_ap_historical_consumption, migrations.RunPython.noop),
    ]
