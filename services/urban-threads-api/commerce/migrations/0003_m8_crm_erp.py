# Generated for the M8 synthetic CRM/ERP capabilities.
import uuid
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("commerce", "0002_m6_demo_checkout")]
    operations = [
        migrations.CreateModel(
            name="Lead",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True, default=uuid.uuid4, serialize=False, editable=False
                    ),
                ),
                ("email", models.EmailField(max_length=254, unique=True)),
                ("full_name", models.CharField(max_length=160)),
                ("phone", models.CharField(max_length=40, blank=True)),
                ("company", models.CharField(max_length=160, blank=True)),
                ("source", models.CharField(max_length=60)),
                (
                    "status",
                    models.CharField(
                        max_length=20,
                        default="new",
                        choices=[
                            ("new", "New"),
                            ("qualified", "Qualified"),
                            ("contacted", "Contacted"),
                            ("converted", "Converted"),
                            ("disqualified", "Disqualified"),
                        ],
                    ),
                ),
                ("consent_at", models.DateTimeField(null=True, blank=True)),
                ("external_reference", models.CharField(max_length=100, unique=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "customer",
                    models.ForeignKey(
                        null=True,
                        blank=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="crm_leads",
                        to="commerce.customer",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="LeadActivity",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True, default=uuid.uuid4, serialize=False, editable=False
                    ),
                ),
                ("activity_type", models.CharField(max_length=40)),
                ("description", models.TextField()),
                (
                    "external_reference",
                    models.CharField(max_length=100, null=True, blank=True, unique=True),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "lead",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="activities",
                        to="commerce.lead",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="Supplier",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True, default=uuid.uuid4, serialize=False, editable=False
                    ),
                ),
                ("code", models.CharField(max_length=40, unique=True)),
                ("name", models.CharField(max_length=160, unique=True)),
                ("email", models.EmailField(max_length=254, blank=True)),
                ("currency", models.CharField(max_length=3, default="BDT")),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
        ),
        migrations.CreateModel(
            name="PurchaseOrder",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True, default=uuid.uuid4, serialize=False, editable=False
                    ),
                ),
                ("po_number", models.CharField(max_length=80, unique=True)),
                ("currency", models.CharField(max_length=3, default="BDT")),
                ("total_amount", models.DecimalField(max_digits=12, decimal_places=2)),
                (
                    "status",
                    models.CharField(
                        max_length=24,
                        default="open",
                        choices=[
                            ("open", "Open"),
                            ("partially_received", "Partially received"),
                            ("closed", "Closed"),
                            ("cancelled", "Cancelled"),
                        ],
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "supplier",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="purchase_orders",
                        to="commerce.supplier",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="InvoiceDraft",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True, default=uuid.uuid4, serialize=False, editable=False
                    ),
                ),
                ("invoice_number", models.CharField(max_length=80)),
                ("currency", models.CharField(max_length=3)),
                ("subtotal", models.DecimalField(max_digits=12, decimal_places=2)),
                ("tax", models.DecimalField(max_digits=12, decimal_places=2)),
                ("total", models.DecimalField(max_digits=12, decimal_places=2)),
                ("invoice_date", models.CharField(max_length=32, blank=True)),
                ("source_document_sha256", models.CharField(max_length=64, unique=True)),
                ("line_items", models.JSONField(default=list, blank=True)),
                (
                    "status",
                    models.CharField(
                        max_length=16,
                        default="draft",
                        choices=[
                            ("draft", "Draft"),
                            ("approved", "Approved"),
                            ("rejected", "Rejected"),
                        ],
                    ),
                ),
                ("approved_by_reference", models.CharField(max_length=80, blank=True)),
                ("approval_note", models.CharField(max_length=500, blank=True)),
                ("approved_at", models.DateTimeField(null=True, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "purchase_order",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="invoice_drafts",
                        to="commerce.purchaseorder",
                    ),
                ),
                (
                    "supplier",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="invoice_drafts",
                        to="commerce.supplier",
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="invoicedraft",
            constraint=models.UniqueConstraint(
                fields=("supplier", "invoice_number"), name="uq_invoice_draft_supplier_number"
            ),
        ),
    ]
