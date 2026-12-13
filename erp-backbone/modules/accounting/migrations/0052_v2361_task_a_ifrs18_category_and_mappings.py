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


def forwards(apps, schema_editor):
    Account = apps.get_model("accounting", "Account")
    Ledger = apps.get_model("accounting", "Ledger")
    AccountPurposeMapping = apps.get_model("accounting", "AccountPurposeMapping")

    for acc in Account.objects.all().iterator():
        cat = infer_ifrs18_category_for_account(acc.code, acc.name, acc.kind)
        if acc.ifrs18_category != cat:
            Account.objects.filter(pk=acc.pk).update(ifrs18_category=cat)

    # Idempotent seed for IFRS 3 AccountPurposeMapping entries per ledger where candidate accounts exist
    seed_specs = [
        ("business_combination_net_assets", ("asset",), ("1810", "1800", "1500")),
        ("business_combination_goodwill", ("asset",), ("1820", "1850", "1810")),
        ("business_combination_bargain_gain", ("income", "revenue"), ("7190", "4900", "4990")),
        ("business_combination_consideration", ("liability", "asset"), ("2810", "2100", "1010")),
        ("business_combination_nci", ("equity",), ("3200", "3100", "3900")),
    ]
    for ledger in Ledger.objects.all():
        qs = Account.objects.filter(ledger=ledger, active=True, detail=True)
        for purpose, kinds, preferred_codes in seed_specs:
            acc = None
            for code in preferred_codes:
                acc = qs.filter(code=code, kind__in=kinds).first()
                if acc is not None:
                    break
            if acc is None:
                acc = qs.filter(kind__in=kinds).order_by("code", "id").first()
            if acc is not None:
                AccountPurposeMapping.objects.get_or_create(
                    ledger=ledger,
                    purpose=purpose,
                    defaults={"account": acc, "notes": "Seeded by v2.36.1 migration 0052"},
                )


def backwards(apps, schema_editor):
    AccountPurposeMapping = apps.get_model("accounting", "AccountPurposeMapping")
    AccountPurposeMapping.objects.filter(
        purpose__in=[
            "business_combination_net_assets",
            "business_combination_goodwill",
            "business_combination_bargain_gain",
            "business_combination_consideration",
            "business_combination_nci",
        ],
        notes="Seeded by v2.36.1 migration 0052",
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
