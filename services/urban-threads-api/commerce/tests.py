import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from commerce.models import Category, Customer, Inventory, Product


@pytest.mark.django_db
def test_public_catalog_only_returns_active_products_and_safe_inventory():
    category = Category.objects.create(name="Tops", slug="tops")
    product = Product.objects.create(
        category=category,
        sku="UT-001",
        slug="classic-tee",
        name="Classic Tee",
        price="650.00",
        status="active",
    )
    Inventory.objects.create(
        product=product, quantity_on_hand=10, quantity_reserved=2, reorder_level=4
    )
    Product.objects.create(
        category=category,
        sku="UT-002",
        slug="draft-tee",
        name="Draft Tee",
        price="500.00",
        status="draft",
    )

    response = APIClient().get("/api/v1/products/")

    assert response.status_code == 200
    assert response.data["count"] == 1
    public_product = response.data["results"][0]
    assert public_product["sku"] == "UT-001"
    assert public_product["inventory"] == {"available_quantity": 8, "in_stock": True}


@pytest.mark.django_db
@override_settings(AUTOMATION_SERVICE_TOKEN="test-secret")
def test_customer_endpoint_requires_service_token():
    client = APIClient()
    assert client.get("/api/v1/customers/").status_code == 403
    response = client.get("/api/v1/customers/", HTTP_X_SERVICE_TOKEN="test-secret")
    assert response.status_code == 200


@pytest.mark.django_db
@override_settings(AUTOMATION_SERVICE_TOKEN="test-secret")
def test_trusted_service_can_create_support_ticket():
    customer = Customer.objects.create(email="demo@example.test", first_name="Demo")
    response = APIClient().post(
        "/api/v1/tickets/",
        {
            "customer": str(customer.id),
            "subject": "Delivery question",
            "description": "Please check delivery status.",
        },
        format="json",
        HTTP_X_SERVICE_TOKEN="test-secret",
    )
    assert response.status_code == 201
    assert response.data["status"] == "open"
    assert response.data["source"] == "web_chat"
