from decimal import Decimal
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("backbone", "0001_initial"),
        ("accounting", "0032_amortizationrun_amortizationschedule_and_more"),
    ]

    operations = [
        migrations.CreateModel(
            name="TaxReturnFiling",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("date_from", models.DateField()),
                ("date_to", models.DateField()),
                ("tax_authority", models.CharField(blank=True, default="FTA", max_length=80)),
                ("filing_reference", models.CharField(blank=True, default="", max_length=100)),
                ("status", models.CharField(choices=[("draft", "Draft"), ("filed", "Filed")], default="draft", max_length=16)),
                ("output_vat", models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=26)),
                ("input_vat", models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=26)),
                ("reverse_charge_vat", models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=26)),
                ("net_vat_payable", models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=26)),
                ("summary_snapshot", models.JSONField(default=dict)),
                ("notes", models.TextField(blank=True, default="")),
                ("created_by", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("filed_by", models.CharField(blank=True, max_length=150)),
                ("filed_at", models.DateTimeField(blank=True, null=True)),
                ("ledger", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="tax_return_filings", to="accounting.ledger")),
                ("period", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="tax_return_filings", to="accounting.period")),
                ("site", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="backbone.site")),
            ],
            options={
                "ordering": ["-date_to", "-id"],
            },
        ),
        migrations.CreateModel(
            name="IntercompanyEliminationRule",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=48)),
                ("name", models.CharField(max_length=160)),
                ("elimination_kind", models.CharField(choices=[("balance_sheet", "Balance Sheet"), ("income_statement", "Income Statement")], default="balance_sheet", max_length=24)),
                ("active", models.BooleanField(default=True)),
                ("notes", models.CharField(blank=True, default="", max_length=300)),
                ("created_by", models.CharField(blank=True, max_length=150)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("ledger", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="intercompany_rules", to="accounting.ledger")),
                ("reciprocal_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="accounting.account")),
                ("source_account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="accounting.account")),
            ],
            options={
                "ordering": ["code", "id"],
            },
        ),
        migrations.AddIndex(
            model_name="taxreturnfiling",
            index=models.Index(fields=["ledger", "date_from", "date_to", "status"], name="fin_tax_filing_range_idx"),
        ),
        migrations.AddConstraint(
            model_name="intercompanyeliminationrule",
            constraint=models.UniqueConstraint(fields=("ledger", "code"), name="fin_ic_rule_code_uniq"),
        ),
    ]
