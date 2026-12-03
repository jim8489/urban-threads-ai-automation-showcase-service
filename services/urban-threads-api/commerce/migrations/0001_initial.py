import uuid
from decimal import Decimal
from django.db import migrations, models
import django.db.models.deletion
import django.core.validators


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name="Category", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("name", models.CharField(max_length=100, unique=True)), ("slug", models.SlugField(max_length=110, unique=True)),
            ("description", models.TextField(blank=True)),
        ], options={"ordering": ["name"], "verbose_name_plural": "categories"}),
        migrations.CreateModel(name="Customer", fields=[
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ("email", models.EmailField(max_length=254, unique=True)), ("first_name", models.CharField(max_length=80)),
            ("last_name", models.CharField(blank=True, max_length=80)), ("phone", models.CharField(blank=True, max_length=30)),
            ("external_reference", models.CharField(blank=True, db_index=True, max_length=100)),
        ]),
        migrations.CreateModel(name="Product", fields=[
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ("sku", models.CharField(max_length=64, unique=True)), ("slug", models.SlugField(max_length=160, unique=True)),
            ("name", models.CharField(max_length=180)), ("description", models.TextField(blank=True)),
            ("price", models.DecimalField(decimal_places=2, max_digits=10, validators=[django.core.validators.MinValueValidator(Decimal("0"))])),
            ("currency", models.CharField(default="BDT", max_length=3)), ("status", models.CharField(choices=[("draft", "Draft"), ("active", "Active"), ("archived", "Archived")], default="draft", max_length=12)),
            ("image_url", models.URLField(blank=True)), ("attributes", models.JSONField(blank=True, default=dict)),
            ("category", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="products", to="commerce.category")),
        ], options={"ordering": ["name"]}),
        migrations.CreateModel(name="Inventory", fields=[
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("quantity_on_hand", models.PositiveIntegerField(default=0)), ("quantity_reserved", models.PositiveIntegerField(default=0)),
            ("reorder_level", models.PositiveIntegerField(default=5)),
            ("product", models.OneToOneField(on_delete=django.db.models.deletion.CASCADE, related_name="inventory", to="commerce.product")),
        ]),
        migrations.CreateModel(name="Order", fields=[
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ("order_number", models.CharField(max_length=32, unique=True)),
            ("status", models.CharField(choices=[("pending", "Pending"), ("confirmed", "Confirmed"), ("processing", "Processing"), ("shipped", "Shipped"), ("delivered", "Delivered"), ("cancelled", "Cancelled")], default="pending", max_length=16)),
            ("currency", models.CharField(default="BDT", max_length=3)), ("subtotal", models.DecimalField(decimal_places=2, default=Decimal("0"), max_digits=12)),
            ("shipping_fee", models.DecimalField(decimal_places=2, default=Decimal("0"), max_digits=10)), ("total", models.DecimalField(decimal_places=2, default=Decimal("0"), max_digits=12)),
            ("shipping_city", models.CharField(blank=True, max_length=100)), ("tracking_reference", models.CharField(blank=True, max_length=100)),
            ("customer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="orders", to="commerce.customer")),
        ], options={"ordering": ["-created_at"]}),
        migrations.CreateModel(name="OrderItem", fields=[
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("quantity", models.PositiveIntegerField(validators=[django.core.validators.MinValueValidator(1)])),
            ("unit_price", models.DecimalField(decimal_places=2, max_digits=10, validators=[django.core.validators.MinValueValidator(Decimal("0"))])),
            ("order", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="items", to="commerce.order")),
            ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="order_items", to="commerce.product")),
        ]),
        migrations.CreateModel(name="SupportTicket", fields=[
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
            ("subject", models.CharField(max_length=180)), ("description", models.TextField()),
            ("status", models.CharField(choices=[("open", "Open"), ("in_progress", "In progress"), ("resolved", "Resolved")], default="open", max_length=16)),
            ("source", models.CharField(default="web_chat", max_length=30)),
            ("customer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="tickets", to="commerce.customer")),
        ]),
        migrations.AddIndex(model_name="product", index=models.Index(fields=["status", "category"], name="commerce_pr_status_3a2e27_idx")),
        migrations.AddConstraint(model_name="inventory", constraint=models.CheckConstraint(condition=models.Q(quantity_reserved__lte=models.F("quantity_on_hand")), name="inventory_reserved_lte_on_hand")),
    ]
