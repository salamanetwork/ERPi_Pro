from django.db import migrations


def create_share_capital_account(apps, schema_editor):
    Ledger = apps.get_model("accounting", "Ledger")
    Account = apps.get_model("accounting", "Account")
    for ledger in Ledger.objects.all():
        parent_3000 = Account.objects.filter(ledger=ledger, code="3000").first()
        Account.objects.get_or_create(
            ledger=ledger,
            code="3900",
            defaults={
                "name": "Share Capital",
                "kind": "equity",
                "parent": parent_3000,
                "detail": True,
                "control": False,
                "active": True,
            },
        )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0049_v2353_opening_balance_source"),
    ]

    operations = [
        migrations.RunPython(create_share_capital_account, noop_reverse),
    ]
