from decimal import Decimal
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0020_supplierprepayment_po_and_reversal"),
    ]

    operations = [
        migrations.CreateModel(
            name="SupplierPrepaymentRefund",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reference", models.CharField(max_length=100)),
                ("reason", models.CharField(blank=True, max_length=1000)),
                ("exchange_rate", models.DecimalField(decimal_places=8, default=Decimal("1.00000000"), max_digits=18)),
                ("transaction_amount", models.DecimalField(decimal_places=2, max_digits=26)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=26)),
                ("bank_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="prepayment_refunds", to="accounting.account")),
                ("entry", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="supplier_prepayment_refund", to="accounting.entry")),
                ("prepayment", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="refunds", to="accounting.supplierprepayment")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("prepayment", "reference"), name="ap_supplier_prepayment_refund_reference"),
                ],
            },
        ),
    ]
