"""Service-token-protected shipment simulator and idempotent tracking events."""

from __future__ import annotations

from uuid import UUID

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from commerce.api.permissions import HasServiceToken
from commerce.models import Order, Shipment, ShipmentTrackingEvent
from commerce.outbox import enqueue_business_event

SHIPMENT_STATUSES = {"label_created", "in_transit", "delayed", "delivered", "exception"}


class ShipmentCreateSerializer(serializers.Serializer):
    order_number = serializers.CharField(min_length=5, max_length=32)
    carrier = serializers.CharField(min_length=2, max_length=80)
    tracking_reference = serializers.CharField(min_length=3, max_length=100)
    expected_delivery_at = serializers.DateTimeField(required=False, allow_null=True)

    def validate_order_number(self, value: str) -> str:
        return value.strip().upper()

    def validate_carrier(self, value: str) -> str:
        return " ".join(value.split())

    def validate_tracking_reference(self, value: str) -> str:
        normalized = value.strip()
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in normalized):
            raise serializers.ValidationError("Tracking reference contains invalid characters")
        return normalized


class TrackingEventCreateSerializer(serializers.Serializer):
    provider_event_id = serializers.CharField(min_length=1, max_length=160)
    status = serializers.ChoiceField(choices=sorted(SHIPMENT_STATUSES))
    description = serializers.CharField(required=False, allow_blank=True, max_length=500)
    location = serializers.CharField(required=False, allow_blank=True, max_length=160)
    occurred_at = serializers.DateTimeField(required=False)

    def validate_provider_event_id(self, value: str) -> str:
        normalized = value.strip()
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in normalized):
            raise serializers.ValidationError("Provider event ID contains invalid characters")
        return normalized


class ShipmentListAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    def get(self, request):
        search = request.query_params.get("search", "").strip()[:100]
        rows = Shipment.objects.select_related("order").order_by("-created_at")
        if search:
            rows = rows.filter(
                tracking_reference__icontains=search
            ) | Shipment.objects.select_related("order").filter(
                order__order_number__icontains=search
            )
        return Response(
            {
                "results": [
                    {
                        "id": str(row.id),
                        "order_number": row.order.order_number,
                        "carrier": row.carrier,
                        "tracking_reference": row.tracking_reference,
                        "status": row.status,
                        "expected_delivery_at": row.expected_delivery_at,
                        "delivered_at": row.delivered_at,
                        "created_at": row.created_at,
                    }
                    for row in rows[:100]
                ]
            }
        )

    def post(self, request):
        serializer = ShipmentCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        order = Order.objects.filter(order_number=data["order_number"]).first()
        if order is None:
            return Response({"detail": "Order not found"}, status=404)
        existing = Shipment.objects.filter(tracking_reference=data["tracking_reference"]).first()
        if existing is not None:
            if existing.order_id != order.id:
                return Response(
                    {"detail": "Tracking reference is already assigned to another order"},
                    status=409,
                )
            return Response(
                {
                    "id": str(existing.id),
                    "status": existing.status,
                    "tracking_reference": existing.tracking_reference,
                },
                status=200,
            )
        try:
            row = Shipment.objects.create(
                order=order,
                carrier=data["carrier"],
                tracking_reference=data["tracking_reference"],
                expected_delivery_at=data.get("expected_delivery_at"),
                status="label_created",
            )
        except IntegrityError:
            existing = Shipment.objects.filter(
                tracking_reference=data["tracking_reference"]
            ).first()
            if existing is None or existing.order_id != order.id:
                return Response({"detail": "Tracking reference conflict"}, status=409)
            row = existing
        return Response(
            {"id": str(row.id), "status": row.status, "tracking_reference": row.tracking_reference},
            status=201,
        )


class ShipmentTrackingEventsAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    def get(self, request, shipment_id: UUID):
        shipment = Shipment.objects.filter(pk=shipment_id).first()
        if shipment is None:
            return Response({"detail": "Shipment not found"}, status=404)
        rows = shipment.tracking_events.order_by("-occurred_at", "-created_at")[:100]
        return Response(
            {
                "results": [
                    {
                        "id": str(row.id),
                        "provider_event_id": row.provider_event_id,
                        "status": row.status,
                        "description": row.description,
                        "location": row.location,
                        "occurred_at": row.occurred_at,
                    }
                    for row in rows
                ]
            }
        )

    @transaction.atomic
    def post(self, request, shipment_id: UUID):
        shipment = Shipment.objects.select_for_update().filter(pk=shipment_id).first()
        if shipment is None:
            return Response({"detail": "Shipment not found"}, status=404)
        serializer = TrackingEventCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        existing = ShipmentTrackingEvent.objects.filter(
            provider_event_id=data["provider_event_id"]
        ).first()
        if existing is not None:
            if (
                existing.shipment_id != shipment.id
                or existing.status != data["status"]
                or existing.description != data.get("description", "")
                or existing.location != data.get("location", "")
            ):
                return Response(
                    {"detail": "Provider event ID is already bound to different event content"},
                    status=409,
                )
            return Response(
                {"id": str(existing.id), "duplicate": True, "status": shipment.status}, status=200
            )
        occurred_at = data.get("occurred_at") or timezone.now()
        try:
            # Isolate a concurrent unique-key collision inside a savepoint so
            # the outer shipment/event transaction remains usable.
            with transaction.atomic():
                event = ShipmentTrackingEvent.objects.create(
                    shipment=shipment,
                    provider_event_id=data["provider_event_id"],
                    status=data["status"],
                    description=data.get("description", ""),
                    location=data.get("location", ""),
                    occurred_at=occurred_at,
                )
        except IntegrityError:
            existing = ShipmentTrackingEvent.objects.filter(
                provider_event_id=data["provider_event_id"]
            ).first()
            if (
                existing is None
                or existing.shipment_id != shipment.id
                or existing.status != data["status"]
                or existing.description != data.get("description", "")
                or existing.location != data.get("location", "")
            ):
                return Response({"detail": "Provider event ID conflict"}, status=409)
            return Response(
                {"id": str(existing.id), "duplicate": True, "status": shipment.status}, status=200
            )
        shipment.status = data["status"]
        if data["status"] == "delivered":
            shipment.delivered_at = occurred_at
        shipment.save(update_fields=["status", "delivered_at", "updated_at"])
        if data["status"] == "delayed":
            expected = shipment.expected_delivery_at
            delay_days = max(1, (timezone.now().date() - expected.date()).days) if expected else 1
            enqueue_business_event(
                event_type="shipment.delayed",
                aggregate_type="shipment",
                aggregate_id=str(shipment.id),
                idempotency_key=f"shipment.delayed:{shipment.id}:{event.provider_event_id}",
                payload={"order_number": shipment.order.order_number, "delay_days": delay_days},
            )
        return Response(
            {"id": str(event.id), "duplicate": False, "status": shipment.status}, status=201
        )
