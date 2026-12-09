# M8.1 durable business outbox; source event is committed with the business mutation.
import uuid
from django.db import migrations, models
from django.utils import timezone


class Migration(migrations.Migration):
    dependencies = [("commerce", "0003_m8_crm_erp")]
    operations = [
        migrations.CreateModel(
            name="BusinessOutboxEvent",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        primary_key=True, default=uuid.uuid4, serialize=False, editable=False
                    ),
                ),
                ("event_type", models.CharField(max_length=100)),
                ("aggregate_type", models.CharField(max_length=60)),
                ("aggregate_id", models.CharField(max_length=100)),
                ("idempotency_key", models.CharField(max_length=180, unique=True)),
                ("payload", models.JSONField(default=dict)),
                (
                    "status",
                    models.CharField(
                        max_length=16,
                        default="pending",
                        choices=[
                            ("pending", "Pending"),
                            ("processing", "Processing"),
                            ("delivered", "Delivered"),
                            ("dead_letter", "Dead letter"),
                        ],
                    ),
                ),
                ("attempt_count", models.PositiveSmallIntegerField(default=0)),
                ("next_attempt_at", models.DateTimeField(default=timezone.now)),
                ("locked_until", models.DateTimeField(null=True, blank=True)),
                ("delivered_at", models.DateTimeField(null=True, blank=True)),
                ("last_error_code", models.CharField(max_length=80, blank=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={"ordering": ["created_at"]},
        ),
        migrations.AddIndex(
            model_name="businessoutboxevent",
            index=models.Index(
                fields=["status", "next_attempt_at"], name="commerce_outbox_due_idx"
            ),
        ),
        migrations.AddIndex(
            model_name="businessoutboxevent",
            index=models.Index(
                fields=["aggregate_type", "aggregate_id"], name="commerce_outbox_aggregate_idx"
            ),
        ),
    ]
