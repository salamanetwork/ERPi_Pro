from django.db import migrations, models


def infer_ifrs18_category_for_account(code: str, name: str, kind: str) -> str:
    if kind not in ("revenue", "income", "expense"):
        return ""
    c = (code or "").strip()
    n = (name or "").strip().lower()
    if c.startswith(("89", "9")) or "tax" in n:
        return "income_tax"
    if c.startswith("75") or any(k in n for k in ("interest", "finance", "borrowing", "lease interest")):
        return "financing"
    if c.startswith("71") or any(k in n for k in ("investment", "dividend", "associate", "fair value")):
        return "investing"
    return "operating"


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

    for acc in Account.objects.all().iterator():
        cat = infer_ifrs18_category_for_account(acc.code, acc.name, acc.kind)
        if acc.ifrs18_category != cat:
            Account.objects.filter(pk=acc.pk).update(ifrs18_category=cat)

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
            AccountPurposeMapping.objects.get_or_create(
                ledger=ledger,
                purpose=purpose,
                defaults={"account": acc, "notes": "Seeded by v2.36.1 migration 0052"},
            )


def backwards(apps, schema_editor):
    AccountPurposeMapping = apps.get_model("accounting", "AccountPurposeMapping")
    AccountPurposeMapping.objects.filter(
        purpose__in=[s[0] for s in IFRS3_ACCOUNT_SPECS],
        notes__in=["Seeded by v2.36.1 migration 0052", "Corrected by v2.36.1 migration 0053"],
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0051_v2360_reclass_opening_to_opening_balance"),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="ifrs18_category",
            field=models.CharField(
                blank=True,
                choices=[
                    ("operating", "Operating"),
                    ("investing", "Investing"),
                    ("financing", "Financing"),
                    ("income_tax", "Income Tax"),
                ],
                default="",
                max_length=16,
            ),
        ),
        migrations.RunPython(forwards, backwards),
    ]
