"""Merchant workspace: variants, immutable stock ledger and PO line items."""

import uuid

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


def seed_opening_stock_movements(apps, schema_editor):
    """Record existing non-zero stock as an opening balance, without guessing."""
    Inventory = apps.get_model("commerce", "Inventory")
    StockMovement = apps.get_model("commerce", "StockMovement")
    database = schema_editor.connection.alias
    movements = [
        StockMovement(
            product_id=row.product_id,
            movement_type="opening",
            quantity_delta=row.quantity_on_hand,
            reference="merchant-workspace-opening-balance",
            note="Opening balance captured when the merchant stock ledger was introduced.",
            created_by_id=None,
        )
        for row in Inventory.objects.using(database).filter(quantity_on_hand__gt=0).iterator()
    ]
    if movements:
        StockMovement.objects.using(database).bulk_create(movements, batch_size=500)


class Migration(migrations.Migration):
    dependencies = [
        ("commerce", "0006_align_m8_model_options"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ProductVariant",
            fields=[
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True),
                ),
                (
                    "id",
                    models.UUIDField(
                        primary_key=True,
                        default=uuid.uuid4,
                        serialize=False,
                        editable=False,
                    ),
                ),
                ("sku", models.CharField(max_length=64, unique=True)),
                ("option_name", models.CharField(max_length=40)),
                ("option_value", models.CharField(max_length=80)),
                (
                    "price_delta",
                    models.DecimalField(
                        max_digits=10,
                        decimal_places=2,
                        default="0.00",
                    ),
                ),
                ("quantity_on_hand", models.PositiveIntegerField(default=0)),
                ("quantity_reserved", models.PositiveIntegerField(default=0)),
                (
                    "product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="variants",
                        to="commerce.product",
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="productvariant",
            constraint=models.CheckConstraint(
                condition=models.Q(quantity_reserved__lte=models.F("quantity_on_hand")),
                name="variant_reserved_lte_on_hand",
            ),
        ),
        migrations.AddIndex(
            model_name="productvariant",
            index=models.Index(
                fields=["product", "option_name", "option_value"],
                name="commerce_variant_opt_idx",
            ),
        ),
        migrations.CreateModel(
            name="StockMovement",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True,
                        default=uuid.uuid4,
                        serialize=False,
                        editable=False,
                    ),
                ),
                (
                    "movement_type",
                    models.CharField(
                        max_length=24,
                        choices=[
                            ("opening", "Opening balance"),
                            ("adjustment", "Manual adjustment"),
                            ("purchase_receipt", "Purchase receipt"),
                            ("sale", "Sale"),
                            ("return", "Return"),
                        ],
                    ),
                ),
                ("quantity_delta", models.IntegerField()),
                ("reference", models.CharField(max_length=100, blank=True)),
                ("note", models.CharField(max_length=300)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        to=settings.AUTH_USER_MODEL,
                        on_delete=django.db.models.deletion.SET_NULL,
                        null=True,
                        blank=True,
                    ),
                ),
                (
                    "product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="stock_movements",
                        to="commerce.product",
                    ),
                ),
                (
                    "variant",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        to="commerce.productvariant",
                        null=True,
                        blank=True,
                        related_name="stock_movements",
                    ),
                ),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.AddConstraint(
            model_name="stockmovement",
            constraint=models.CheckConstraint(
                condition=~models.Q(quantity_delta=0),
                name="stock_movement_nonzero_delta",
            ),
        ),
        migrations.RunPython(seed_opening_stock_movements, migrations.RunPython.noop),
        migrations.AddIndex(
            model_name="stockmovement",
            index=models.Index(
                fields=["product", "created_at"],
                name="commerce_stock_prod_time_idx",
            ),
        ),
        migrations.CreateModel(
            name="PurchaseOrderLine",
            fields=[
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True),
                ),
                (
                    "updated_at",
                    models.DateTimeField(auto_now=True),
                ),
                (
                    "id",
                    models.UUIDField(
                        primary_key=True,
                        default=uuid.uuid4,
                        serialize=False,
                        editable=False,
                    ),
                ),
                ("quantity_ordered", models.PositiveIntegerField()),
                ("quantity_received", models.PositiveIntegerField(default=0)),
                ("unit_cost", models.DecimalField(max_digits=12, decimal_places=2)),
                (
                    "product",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="purchase_order_lines",
                        to="commerce.product",
                    ),
                ),
                (
                    "purchase_order",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="lines",
                        to="commerce.purchaseorder",
                    ),
                ),
            ],
        ),
        migrations.AddConstraint(
            model_name="purchaseorderline",
            constraint=models.CheckConstraint(
                condition=models.Q(quantity_ordered__gt=0),
                name="po_line_qty_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="purchaseorderline",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    quantity_received__lte=models.F("quantity_ordered")
                ),
                name="po_line_received_lte_ordered",
            ),
        ),
        migrations.AlterUniqueTogether(
            name="purchaseorderline",
            unique_together={("purchase_order", "product")},
        ),
    ]
