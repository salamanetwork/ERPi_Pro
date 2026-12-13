from django.db import migrations


HISTORICAL_STOCK_OPENINGS = (
    (173, "opening / stock movement #96"),
    (174, "opening / stock movement #97"),
    (175, "opening / stock movement #98"),
    (176, "opening / stock movement #99"),
)
TARGET_SOURCE = "historical_stock_opening_2026_11_23"


def forwards(apps, schema_editor):
    Entry = apps.get_model("accounting", "Entry")
    for eid, expected_desc in HISTORICAL_STOCK_OPENINGS:
        Entry.objects.filter(
            pk=eid,
            kind="opening",
            description=expected_desc,
        ).update(
            kind="opening_balance",
            opening_balance_source=TARGET_SOURCE,
        )


def backwards(apps, schema_editor):
    Entry = apps.get_model("accounting", "Entry")
    for eid, expected_desc in HISTORICAL_STOCK_OPENINGS:
        Entry.objects.filter(
            pk=eid,
            kind="opening_balance",
            opening_balance_source=TARGET_SOURCE,
            description=expected_desc,
        ).update(
            kind="opening",
            opening_balance_source="",
        )


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0050_v2355_share_capital"),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
