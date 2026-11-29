from django.db import migrations


def seed_fx_accounts(apps, schema_editor):
    Account = apps.get_model("accounting", "Account")
    Ledger = apps.get_model("accounting", "Ledger")
    for ledger in Ledger.objects.all():
        Account.objects.get_or_create(
            ledger=ledger,
            code="FX-GAIN",
            defaults={
                "name": "Realized FX Gain",
                "kind": "revenue",
                "detail": True,
                "active": True,
            },
        )
        Account.objects.get_or_create(
            ledger=ledger,
            code="FX-LOSS",
            defaults={
                "name": "Realized FX Loss",
                "kind": "expense",
                "detail": True,
                "active": True,
            },
        )


def reverse_seed(apps, schema_editor):
    Account = apps.get_model("accounting", "Account")
    Account.objects.filter(code__in=["FX-GAIN", "FX-LOSS"]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("accounting", "0015_multi_currency_ap"),
    ]

    operations = [
        migrations.RunPython(seed_fx_accounts, reverse_seed),
    ]
