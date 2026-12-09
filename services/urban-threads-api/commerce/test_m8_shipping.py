"""M8 shipping API authentication, idempotency and signed workflow-outbox tests."""

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from commerce.models import BusinessOutboxEvent, Customer, Order, Shipment


@pytest.mark.django_db
@override_settings(AUTOMATION_SERVICE_TOKEN="shipping-test-secret")
def test_shipping_endpoints_require_service_token():
    response = APIClient().get("/api/v1/shipping/shipments/")
    assert response.status_code == 403


@pytest.mark.django_db
@override_settings(AUTOMATION_SERVICE_TOKEN="shipping-test-secret")
def test_delayed_tracking_event_is_idempotent_and_creates_workflow_outbox():
    customer = Customer.objects.create(email="shipping@example.test", first_name="Shipping")
    order = Order.objects.create(order_number="UT-TEST-SHIP-001", customer=customer)
    shipment = Shipment.objects.create(
        order=order,
        carrier="Demo Carrier",
        tracking_reference="TRACK-SHIP-001",
        status="in_transit",
    )
    client = APIClient()
    headers = {"HTTP_X_SERVICE_TOKEN": "shipping-test-secret"}
    payload = {
        "provider_event_id": "carrier-event-0001",
        "status": "delayed",
        "description": "Weather disruption",
        "location": "Dhaka",
    }
    first = client.post(
        f"/api/v1/shipping/shipments/{shipment.id}/events/", payload, format="json", **headers
    )
    second = client.post(
        f"/api/v1/shipping/shipments/{shipment.id}/events/", payload, format="json", **headers
    )
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.data["duplicate"] is True
    assert BusinessOutboxEvent.objects.filter(event_type="shipment.delayed").count() == 1
