"""M8 synthetic shipping and tracking records."""

import uuid
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [("commerce", "0004_m8_business_outbox")]
    operations = [
        migrations.CreateModel(
            name="Shipment",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True, default=uuid.uuid4, serialize=False, editable=False
                    ),
                ),
                ("carrier", models.CharField(max_length=80)),
                ("tracking_reference", models.CharField(max_length=100, unique=True)),
                (
                    "status",
                    models.CharField(
                        max_length=20,
                        default="label_created",
                        choices=[
                            ("label_created", "Label created"),
                            ("in_transit", "In transit"),
                            ("delayed", "Delayed"),
                            ("delivered", "Delivered"),
                            ("exception", "Exception"),
                        ],
                    ),
                ),
                ("expected_delivery_at", models.DateTimeField(null=True, blank=True)),
                ("delivered_at", models.DateTimeField(null=True, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "order",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="shipments",
                        to="commerce.order",
                    ),
                ),
            ],
            options={"ordering": ["-created_at"]},
        ),
        migrations.CreateModel(
            name="ShipmentTrackingEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True, default=uuid.uuid4, serialize=False, editable=False
                    ),
                ),
                ("provider_event_id", models.CharField(max_length=160, unique=True)),
                (
                    "status",
                    models.CharField(
                        max_length=20,
                        choices=[
                            ("label_created", "Label created"),
                            ("in_transit", "In transit"),
                            ("delayed", "Delayed"),
                            ("delivered", "Delivered"),
                            ("exception", "Exception"),
                        ],
                    ),
                ),
                ("description", models.CharField(max_length=500, blank=True)),
                ("location", models.CharField(max_length=160, blank=True)),
                ("occurred_at", models.DateTimeField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "shipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="tracking_events",
                        to="commerce.shipment",
                    ),
                ),
            ],
            options={"ordering": ["-occurred_at", "-created_at"]},
        ),
        migrations.AddIndex(
            model_name="shipment",
            index=models.Index(
                fields=["status", "expected_delivery_at"], name="commerce_ship_status_due_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="shipmenttrackingevent",
            index=models.Index(
                fields=["shipment", "occurred_at"], name="commerce_track_event_time_idx"
            ),
        ),
    ]
