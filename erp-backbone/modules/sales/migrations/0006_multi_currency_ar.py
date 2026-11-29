from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sales", "0005_customer_deleted_at_customer_is_deleted"),
    ]

    operations = [
        migrations.AddField(
            model_name="document",
            name="currency",
            field=models.CharField(default="AED", max_length=3),
        ),
        migrations.AddField(
            model_name="document",
            name="exchange_rate",
            field=models.DecimalField(decimal_places=8, default=Decimal("1"), max_digits=18),
        ),
    ]
