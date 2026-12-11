# Generated for v2.35.3 Day 2 Prevention Guard

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0048_v2351_control_account_prevention_guard"),
    ]

    operations = [
        migrations.AddField(
            model_name="entry",
            name="opening_balance_source",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
    ]
