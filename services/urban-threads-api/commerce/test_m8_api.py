"""M8 CRM/ERP simulator API authorization and idempotency tests."""

from decimal import Decimal

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from commerce.models import (
    Category,
    Customer,
    InvoiceDraft,
    Lead,
    Product,
    PurchaseOrder,
    PurchaseOrderLine,
    Supplier,
)


@pytest.mark.django_db
@override_settings(AUTOMATION_SERVICE_TOKEN="m8-test-service-token")
def test_crm_lead_upserts_contact_and_is_idempotent():
    client = APIClient()
    body = {
        "email": "buyer@example.test",
        "full_name": "Demo Buyer",
        "phone": "+8801000000000",
        "company": "Demo Co",
        "source": "console",
        "consent_at": "2026-12-08T00:00:00Z",
        "external_reference": "platform-lead-m8-test",
    }
    first = client.post(
        "/api/v1/crm/leads/", body, format="json", HTTP_X_SERVICE_TOKEN="m8-test-service-token"
    )
    second = client.post(
        "/api/v1/crm/leads/", body, format="json", HTTP_X_SERVICE_TOKEN="m8-test-service-token"
    )
    assert first.status_code == 201 and second.status_code == 200
    assert first.data["id"] == second.data["id"]
    assert (
        Lead.objects.count() == 1
        and Customer.objects.filter(email="buyer@example.test").count() == 1
    )


@pytest.mark.django_db
@override_settings(AUTOMATION_SERVICE_TOKEN="m8-test-service-token")
def test_invoice_draft_requires_service_token_and_human_approval():
    supplier = Supplier.objects.create(
        code="SUP-M8-TEST", name="Demo Invoice Supplier", currency="BDT"
    )
    po = PurchaseOrder.objects.create(
        po_number="PO-M8-TEST", supplier=supplier, currency="BDT", total_amount=Decimal("1200.00")
    )
    category = Category.objects.create(name="Invoice Test", slug="invoice-test")
    product = Product.objects.create(
        category=category,
        sku="SKU-M8-INV-001",
        slug="invoice-test-item",
        name="Invoice Test Item",
        price=Decimal("100.00"),
        currency="BDT",
        status=Product.Status.ACTIVE,
    )
    PurchaseOrderLine.objects.create(
        purchase_order=po,
        product=product,
        quantity_ordered=10,
        quantity_received=10,
        unit_cost=Decimal("100.00"),
    )
    body = {
        "invoice_number": "INV-M8-TEST",
        "supplier_id": str(supplier.id),
        "purchase_order_id": str(po.id),
        "currency": "BDT",
        "subtotal": "1000.00",
        "tax": "150.00",
        "total": "1150.00",
        "source_document_sha256": "a" * 64,
        "line_items": [
            {
                "sku": "SKU-M8-INV-001",
                "description": "Invoice test item",
                "quantity": 10,
                "unit_price": "100.00",
                "line_total": "1000.00",
            }
        ],
    }
    client = APIClient()
    assert client.post("/api/v1/erp/invoice-drafts/", body, format="json").status_code == 403
    created = client.post(
        "/api/v1/erp/invoice-drafts/",
        body,
        format="json",
        HTTP_X_SERVICE_TOKEN="m8-test-service-token",
    )
    assert created.status_code == 201 and created.data["status"] == "draft"
    draft = InvoiceDraft.objects.get(pk=created.data["id"])
    approved = client.post(
        f"/api/v1/erp/invoice-drafts/{draft.id}/approve/",
        {"actor_user_id": "00000000-0000-0000-0000-000000000001", "review_note": "Human reviewed"},
        format="json",
        HTTP_X_SERVICE_TOKEN="m8-test-service-token",
    )
    assert (
        approved.status_code == 200
        and approved.data["status"] == "approved"
        and approved.data["posted"] is False
    )
