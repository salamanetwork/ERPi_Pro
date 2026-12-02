from decimal import Decimal
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0018_fx_revaluation_payroll_expenses"),
        ("bank_reconciliation", "0002_bankstatementline_base_amount_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="bankmatch",
            name="realized_fx_gain_loss",
            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=18),
        ),
        migrations.AddField(
            model_name="bankmatch",
            name="fx_posting_entry",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to="accounting.entry",
            ),
        ),
    ]
