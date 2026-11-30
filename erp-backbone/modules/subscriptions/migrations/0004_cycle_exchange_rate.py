from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("subscriptions", "0003_subscriptionglmapping_subscriptionglposting_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="cycle",
            name="exchange_rate",
            field=models.DecimalField(decimal_places=6, default=Decimal("1.000000"), max_digits=18),
        ),
    ]
