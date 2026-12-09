import re

import pytest
from django.core import mail
from django.test import override_settings
from rest_framework.test import APIClient

from commerce.models import Category, Customer, Inventory, Order, Product


@pytest.fixture
def storefront_catalog(db):
    category = Category.objects.create(name="Tops", slug="tops")
    product = Product.objects.create(
        category=category,
        sku="M6-TEE-001",
        slug="m6-classic-tee",
        name="M6 Classic Tee",
        description="Synthetic demo cotton tee.",
        price="650.00",
        currency="BDT",
        status=Product.Status.ACTIVE,
    )
    inventory = Inventory.objects.create(
        product=product,
        quantity_on_hand=10,
        quantity_reserved=2,
        reorder_level=3,
    )
    return product, inventory


@pytest.mark.django_db
def test_storefront_catalog_returns_only_active_products(storefront_catalog):
    product, _inventory = storefront_catalog
    response = APIClient().get("/api/v1/store/products/")
    assert response.status_code == 200
    assert response.data["count"] == 1
    assert response.data["results"][0]["slug"] == product.slug
    assert response.data["results"][0]["available_quantity"] == 8


@pytest.mark.django_db
def test_storefront_product_detail_uses_slug(storefront_catalog):
    product, _inventory = storefront_catalog
    response = APIClient().get(f"/api/v1/store/products/{product.slug}/")
    assert response.status_code == 200
    assert response.data["id"] == str(product.id)


@pytest.mark.django_db
def test_demo_checkout_calculates_price_and_reserves_stock(storefront_catalog):
    product, inventory = storefront_catalog
    response = APIClient().post(
        "/api/v1/store/orders/demo/",
        {
            "email": "buyer@example.test",
            "first_name": "Demo",
            "last_name": "Buyer",
            "shipping_city": "Rangpur",
            "items": [{"product_id": str(product.id), "quantity": 2}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="m6-checkout-test-0001",
    )
    assert response.status_code == 201
    assert response.data["subtotal"] == "1300.00"
    assert response.data["shipping_fee"] == "80.00"
    assert response.data["total"] == "1380.00"
    assert response.data["payment_status"] == "demo_pending"
    inventory.refresh_from_db()
    assert inventory.quantity_reserved == 4
    assert Order.objects.filter(order_number=response.data["order_number"]).exists()


@pytest.mark.django_db
def test_demo_checkout_is_idempotent(storefront_catalog):
    product, inventory = storefront_catalog
    client = APIClient()
    payload = {
        "email": "buyer@example.test",
        "first_name": "Demo",
        "shipping_city": "Dhaka",
        "items": [{"product_id": str(product.id), "quantity": 1}],
    }
    first = client.post(
        "/api/v1/store/orders/demo/",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="m6-idempotency-0001",
    )
    second = client.post(
        "/api/v1/store/orders/demo/",
        payload,
        format="json",
        HTTP_IDEMPOTENCY_KEY="m6-idempotency-0001",
    )
    assert first.status_code == 201
    assert second.status_code == 200
    assert first.data["order_number"] == second.data["order_number"]
    inventory.refresh_from_db()
    assert inventory.quantity_reserved == 3
    assert Order.objects.count() == 1


@pytest.mark.django_db
def test_demo_checkout_rejects_insufficient_stock(storefront_catalog):
    product, _inventory = storefront_catalog
    response = APIClient().post(
        "/api/v1/store/orders/demo/",
        {
            "email": "buyer@example.test",
            "first_name": "Demo",
            "shipping_city": "Dhaka",
            "items": [{"product_id": str(product.id), "quantity": 20}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="m6-stock-test-0001",
    )
    assert response.status_code == 400
    assert Order.objects.count() == 0


@pytest.mark.django_db
def test_order_verification_is_one_time_and_returns_minimal_order(storefront_catalog):
    product, _inventory = storefront_catalog
    customer = Customer.objects.create(email="buyer@example.test", first_name="Demo")
    order = Order.objects.create(
        order_number="UT-M6-VERIFY-1",
        customer=customer,
        currency="BDT",
        subtotal="650.00",
        shipping_fee="80.00",
        total="730.00",
        status="shipped",
        tracking_reference="DEMO-TRACK-1",
        payment_status="demo_pending",
    )
    from commerce.models import OrderItem

    OrderItem.objects.create(order=order, product=product, quantity=1, unit_price="650.00")

    with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
        client = APIClient()
        requested = client.post(
            "/api/v1/store/orders/verification/request/",
            {"order_number": order.order_number, "email": customer.email},
            format="json",
        )
        assert requested.status_code == 202
        assert len(mail.outbox) == 1
        code_match = re.search(r"\b(\d{6})\b", mail.outbox[0].body)
        assert code_match is not None
        code = code_match.group(1)

        verified = client.post(
            "/api/v1/store/orders/verification/confirm/",
            {"order_number": order.order_number, "email": customer.email, "code": code},
            format="json",
        )
        assert verified.status_code == 200
        assert verified.data["order_number"] == order.order_number
        assert verified.data["tracking_reference"] == "DEMO-TRACK-1"

        replay = client.post(
            "/api/v1/store/orders/verification/confirm/",
            {"order_number": order.order_number, "email": customer.email, "code": code},
            format="json",
        )
        assert replay.status_code == 400


@pytest.mark.django_db
def test_order_verification_request_does_not_disclose_unknown_order():
    response = APIClient().post(
        "/api/v1/store/orders/verification/request/",
        {"order_number": "UT-DOES-NOT-EXIST", "email": "unknown@example.test"},
        format="json",
    )
    assert response.status_code == 202
    assert "If the order details match" in response.data["message"]


@pytest.mark.django_db
def test_demo_checkout_rejects_reusing_an_idempotency_key_for_different_payload(storefront_catalog):
    product, _inventory = storefront_catalog
    client = APIClient()
    headers = {"HTTP_IDEMPOTENCY_KEY": "m6-idempotency-mismatch-001"}
    first = client.post(
        "/api/v1/store/orders/demo/",
        {
            "email": "buyer@example.test",
            "first_name": "Demo",
            "shipping_city": "Dhaka",
            "items": [{"product_id": str(product.id), "quantity": 1}],
        },
        format="json",
        **headers,
    )
    second = client.post(
        "/api/v1/store/orders/demo/",
        {
            "email": "another@example.test",
            "first_name": "Other",
            "shipping_city": "Rangpur",
            "items": [{"product_id": str(product.id), "quantity": 2}],
        },
        format="json",
        **headers,
    )
    assert first.status_code == 201
    assert second.status_code == 409
    assert Order.objects.count() == 1


@pytest.mark.django_db
def test_demo_checkout_does_not_overwrite_existing_customer_profile(storefront_catalog):
    product, _inventory = storefront_catalog
    customer = Customer.objects.create(
        email="buyer@example.test",
        first_name="Original",
        last_name="Customer",
    )
    response = APIClient().post(
        "/api/v1/store/orders/demo/",
        {
            "email": customer.email,
            "first_name": "Impersonated",
            "last_name": "Name",
            "shipping_city": "Rangpur",
            "items": [{"product_id": str(product.id), "quantity": 1}],
        },
        format="json",
        HTTP_IDEMPOTENCY_KEY="m6-existing-customer-0001",
    )
    assert response.status_code == 201
    customer.refresh_from_db()
    assert customer.first_name == "Original"
    assert customer.last_name == "Customer"
