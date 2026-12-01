from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0017_unrealized_fx_revaluation"),
    ]

    operations = [
        migrations.AlterField(
            model_name="fxrevaluationline",
            name="source_kind",
            field=models.CharField(
                choices=[
                    ("ar_invoice", "AR Invoice"),
                    ("ap_invoice", "AP Invoice"),
                    ("bank_account", "Bank Account"),
                    ("payroll_liability", "Payroll Liability"),
                    ("expense_claim", "Expense Claim"),
                ],
                max_length=20,
            ),
        ),
    ]
