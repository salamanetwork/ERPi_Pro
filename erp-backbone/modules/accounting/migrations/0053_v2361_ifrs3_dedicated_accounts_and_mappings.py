from django.db import migrations


IFRS3_ACCOUNT_SPECS = [
    ("business_combination_net_assets", "1860", "Business Combination Net Assets Holding", "asset", "1000"),
    ("business_combination_goodwill", "1800", "Goodwill", "asset", "1000"),
    ("business_combination_bargain_gain", "BC-BARGAIN-GAIN", "Bargain Purchase Gain (IFRS 3)", "revenue", "4000"),
    ("business_combination_consideration", "BC-CONSIDERATION", "Business Combination Consideration Payable", "liability", "2000"),
    ("business_combination_nci", "NCI-EQUITY", "Non-Controlling Interest (NCI)", "equity", "3000"),
]


def forwards(apps, schema_editor):
    Account = apps.get_model("accounting", "Account")
    Ledger = apps.get_model("accounting", "Ledger")
    AccountPurposeMapping = apps.get_model("accounting", "AccountPurposeMapping")

    for ledger in Ledger.objects.all():
        for purpose, code, name, kind, parent_code in IFRS3_ACCOUNT_SPECS:
            parent = Account.objects.filter(ledger=ledger, code=parent_code, detail=False).first()
            acc, _ = Account.objects.get_or_create(
                ledger=ledger,
                code=code,
                defaults={
                    "name": name,
                    "kind": kind,
                    "parent": parent,
                    "detail": True,
                    "control": False,
                    "active": True,
                },
            )
            mapping = AccountPurposeMapping.objects.filter(ledger=ledger, purpose=purpose).select_related("account").first()
            if mapping is None:
                AccountPurposeMapping.objects.create(
                    ledger=ledger,
                    purpose=purpose,
                    account=acc,
                    notes="Corrected by v2.36.1 migration 0053",
                )
            elif (
                mapping.notes == "Seeded by v2.36.1 migration 0052"
                or mapping.account.control
                or mapping.account.code in ("1100", "2100", "3100")
            ):
                mapping.account = acc
                mapping.notes = "Corrected by v2.36.1 migration 0053"
                mapping.save(update_fields=["account", "notes"])


def backwards(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0052_v2361_task_a_ifrs18_category_and_mappings"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
