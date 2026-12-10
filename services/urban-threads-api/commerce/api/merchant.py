"""Session-authenticated merchant workspace API.

Public storefront and server-to-server M8 routes remain separate. Every browser
mutation uses Django SessionAuthentication, which enforces CSRF for sessions.
Only active staff users can access this API; AUTOMATION_SERVICE_TOKEN is never
accepted here and is never returned to the browser.
"""

from __future__ import annotations

import json
import re
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any

from django.contrib.auth import authenticate, get_user_model, login, logout
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import F, Q
from django.http import HttpRequest
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, IsAdminUser
from rest_framework.response import Response
from rest_framework.views import APIView

from commerce.models import (
    Category,
    Customer,
    Inventory,
    InvoiceDraft,
    Lead,
    LeadActivity,
    Order,
    Product,
    ProductVariant,
    PurchaseOrder,
    PurchaseOrderLine,
    Shipment,
    ShipmentTrackingEvent,
    StockMovement,
    Supplier,
)
from commerce.outbox import enqueue_business_event


class MerchantAPIView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAdminUser]


def _decimal(value: Any, field: str, *, maximum: Decimal = Decimal("9999999999.99")) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be a valid decimal") from exc
    if not result.is_finite() or result < 0 or result > maximum:
        raise ValueError(f"{field} is outside the allowed range")
    return result.quantize(Decimal("0.01"))


def _required_text(data: dict[str, Any], key: str, maximum: int, *, minimum: int = 1) -> str:
    value = " ".join(str(data.get(key, "")).split())
    if not minimum <= len(value) <= maximum:
        raise ValueError(f"{key} must contain {minimum} to {maximum} characters")
    return value


def _product_data(row: Product) -> dict[str, Any]:
    stock = getattr(row, "inventory", None)
    variants = row.variants.all().order_by("sku")
    return {
        "id": str(row.id),
        "category_id": str(row.category_id),
        "category_name": row.category.name,
        "sku": row.sku,
        "slug": row.slug,
        "name": row.name,
        "description": row.description,
        "price": str(row.price),
        "currency": row.currency,
        "status": row.status,
        "image_url": row.image_url,
        "attributes": row.attributes,
        "inventory": None
        if stock is None
        else {
            "quantity_on_hand": stock.quantity_on_hand,
            "quantity_reserved": stock.quantity_reserved,
            "available_quantity": stock.available_quantity,
            "reorder_level": stock.reorder_level,
        },
        "variants": [
            {
                "id": str(v.id),
                "sku": v.sku,
                "option_name": v.option_name,
                "option_value": v.option_value,
                "price_delta": str(v.price_delta),
                "quantity_on_hand": v.quantity_on_hand,
                "quantity_reserved": v.quantity_reserved,
                "available_quantity": max(0, v.quantity_on_hand - v.quantity_reserved),
            }
            for v in variants
        ],
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _order_data(row: Order) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "order_number": row.order_number,
        "status": row.status,
        "payment_status": row.payment_status,
        "currency": row.currency,
        "subtotal": str(row.subtotal),
        "shipping_fee": str(row.shipping_fee),
        "total": str(row.total),
        "shipping_city": row.shipping_city,
        "tracking_reference": row.tracking_reference,
        "customer": {
            "id": str(row.customer_id),
            "email": row.customer.email,
            "first_name": row.customer.first_name,
            "last_name": row.customer.last_name,
        },
        "items": [
            {
                "product_id": str(i.product_id),
                "sku": i.product.sku,
                "product_name": i.product.name,
                "quantity": i.quantity,
                "unit_price": str(i.unit_price),
                "line_total": str(i.line_total),
            }
            for i in row.items.select_related("product").all()
        ],
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _po_data(row: PurchaseOrder) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "po_number": row.po_number,
        "supplier_id": str(row.supplier_id),
        "supplier_name": row.supplier.name,
        "currency": row.currency,
        "total_amount": str(row.total_amount),
        "status": row.status,
        "lines": [
            {
                "id": str(line.id),
                "product_id": str(line.product_id),
                "sku": line.product.sku,
                "product_name": line.product.name,
                "quantity_ordered": line.quantity_ordered,
                "quantity_received": line.quantity_received,
                "unit_cost": str(line.unit_cost),
                "line_total": str(line.line_total),
            }
            for line in row.lines.select_related("product").all()
        ],
        "created_at": row.created_at,
    }


@method_decorator(ensure_csrf_cookie, name="dispatch")
class MerchantCsrfAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request: HttpRequest) -> Response:
        return Response({"csrf_token": get_token(request)})


@method_decorator(csrf_protect, name="dispatch")
class MerchantLoginAPIView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request: HttpRequest) -> Response:
        email = str(request.data.get("email", "")).strip().casefold()
        password = str(request.data.get("password", ""))
        if not email or not password or len(email) > 254 or len(password) > 1024:
            return Response({"detail": "Enter a valid email and password."}, status=400)
        account = (
            get_user_model()
            .objects.filter(email__iexact=email, is_active=True, is_staff=True)
            .first()
        )
        user = (
            authenticate(request, username=account.get_username(), password=password)
            if account
            else None
        )
        if user is None or not user.is_active or not user.is_staff:
            return Response({"detail": "Merchant access could not be verified."}, status=401)
        login(request, user)
        return Response({"authenticated": True, "email": user.email, "is_staff": user.is_staff})


class MerchantLogoutAPIView(MerchantAPIView):
    def post(self, request: HttpRequest) -> Response:
        logout(request)
        return Response(status=204)


class MerchantMeAPIView(MerchantAPIView):
    def get(self, request: HttpRequest) -> Response:
        return Response(
            {
                "authenticated": True,
                "email": request.user.email,
                "name": request.user.get_full_name() or request.user.email,
                "is_superuser": request.user.is_superuser,
            }
        )


class MerchantDashboardAPIView(MerchantAPIView):
    def get(self, request: HttpRequest) -> Response:
        low_stock = (
            Inventory.objects.annotate(available=F("quantity_on_hand") - F("quantity_reserved"))
            .filter(available__lte=F("reorder_level"))
            .count()
        )
        return Response(
            {
                "products": Product.objects.count(),
                "active_products": Product.objects.filter(status="active").count(),
                "orders": Order.objects.count(),
                "open_orders": Order.objects.exclude(status__in=["delivered", "cancelled"]).count(),
                "customers": Customer.objects.count(),
                "leads": Lead.objects.count(),
                "suppliers": Supplier.objects.count(),
                "purchase_orders": PurchaseOrder.objects.count(),
                "pending_invoices": InvoiceDraft.objects.filter(status="draft").count(),
                "shipments_in_transit": Shipment.objects.filter(
                    status__in=["label_created", "in_transit", "delayed"]
                ).count(),
                "low_stock_products": low_stock,
            }
        )


class MerchantCollectionAPIView(MerchantAPIView):
    """Resource list/create surface; each resource has an explicit serializer-like validator."""

    def get(self, request: HttpRequest, resource: str) -> Response:
        search = str(request.query_params.get("search", "")).strip()[:100]
        if resource == "categories":
            rows = Category.objects.order_by("name")
            return Response([{"id": str(x.id), "name": x.name, "slug": x.slug} for x in rows])
        if resource == "products":
            rows = (
                Product.objects.select_related("category", "inventory")
                .prefetch_related("variants")
                .order_by("name")
            )
            if search:
                rows = rows.filter(Q(name__icontains=search) | Q(sku__icontains=search))
            return Response([_product_data(x) for x in rows[:200]])
        if resource == "orders":
            rows = (
                Order.objects.select_related("customer")
                .prefetch_related("items__product")
                .order_by("-created_at")
            )
            if search:
                rows = rows.filter(
                    Q(order_number__icontains=search) | Q(customer__email__icontains=search)
                )
            return Response([_order_data(x) for x in rows[:200]])
        if resource == "customers":
            rows = Customer.objects.order_by("-created_at")
            if search:
                rows = rows.filter(
                    Q(email__icontains=search)
                    | Q(first_name__icontains=search)
                    | Q(last_name__icontains=search)
                )
            return Response(
                [
                    {
                        "id": str(x.id),
                        "email": x.email,
                        "first_name": x.first_name,
                        "last_name": x.last_name,
                        "phone": x.phone,
                        "orders_count": x.orders.count(),
                        "created_at": x.created_at,
                    }
                    for x in rows[:200]
                ]
            )
        if resource == "leads":
            rows = Lead.objects.order_by("-created_at")
            if search:
                rows = rows.filter(
                    Q(email__icontains=search)
                    | Q(full_name__icontains=search)
                    | Q(company__icontains=search)
                )
            return Response(
                [
                    {
                        "id": str(x.id),
                        "email": x.email,
                        "full_name": x.full_name,
                        "phone": x.phone,
                        "company": x.company,
                        "source": x.source,
                        "status": x.status,
                        "consent_at": x.consent_at,
                        "activities": [
                            {
                                "type": activity.activity_type,
                                "description": activity.description,
                                "created_at": activity.created_at,
                            }
                            for activity in x.activities.all()[:10]
                        ],
                        "created_at": x.created_at,
                    }
                    for x in rows[:200]
                ]
            )
        if resource == "suppliers":
            rows = Supplier.objects.order_by("name")
            if search:
                rows = rows.filter(Q(name__icontains=search) | Q(code__icontains=search))
            return Response(
                [
                    {
                        "id": str(x.id),
                        "code": x.code,
                        "name": x.name,
                        "email": x.email,
                        "currency": x.currency,
                        "purchase_orders_count": x.purchase_orders.count(),
                    }
                    for x in rows[:200]
                ]
            )
        if resource == "purchase-orders":
            rows = (
                PurchaseOrder.objects.select_related("supplier")
                .prefetch_related("lines__product")
                .order_by("-created_at")
            )
            if search:
                rows = rows.filter(
                    Q(po_number__icontains=search) | Q(supplier__name__icontains=search)
                )
            return Response([_po_data(x) for x in rows[:200]])
        if resource == "invoices":
            rows = InvoiceDraft.objects.select_related("supplier", "purchase_order").order_by(
                "-created_at"
            )
            if search:
                rows = rows.filter(
                    Q(invoice_number__icontains=search) | Q(supplier__name__icontains=search)
                )
            return Response(
                [
                    {
                        "id": str(x.id),
                        "invoice_number": x.invoice_number,
                        "supplier": x.supplier.name,
                        "purchase_order": x.purchase_order.po_number,
                        "currency": x.currency,
                        "subtotal": str(x.subtotal),
                        "tax": str(x.tax),
                        "total": str(x.total),
                        "line_items": x.line_items,
                        "status": x.status,
                        "approval_note": x.approval_note,
                        "created_at": x.created_at,
                    }
                    for x in rows[:200]
                ]
            )
        if resource == "shipments":
            rows = (
                Shipment.objects.select_related("order")
                .prefetch_related("tracking_events")
                .order_by("-created_at")
            )
            if search:
                rows = rows.filter(
                    Q(tracking_reference__icontains=search)
                    | Q(order__order_number__icontains=search)
                )
            return Response(
                [
                    {
                        "id": str(x.id),
                        "order_id": str(x.order_id),
                        "order_number": x.order.order_number,
                        "carrier": x.carrier,
                        "tracking_reference": x.tracking_reference,
                        "status": x.status,
                        "expected_delivery_at": x.expected_delivery_at,
                        "delivered_at": x.delivered_at,
                        "events": [
                            {
                                "status": event.status,
                                "description": event.description,
                                "location": event.location,
                                "occurred_at": event.occurred_at,
                            }
                            for event in x.tracking_events.all()[:20]
                        ],
                    }
                    for x in rows[:200]
                ]
            )
        return Response({"detail": "Unknown merchant resource."}, status=404)

    @transaction.atomic
    def post(self, request: HttpRequest, resource: str) -> Response:
        data = request.data
        try:
            if resource == "products":
                name = _required_text(data, "name", 180, minimum=2)
                sku = _required_text(data, "sku", 64).upper()
                slug = _required_text(data, "slug", 160).lower()
                category = Category.objects.get(pk=data.get("category_id"))
                price = _decimal(data.get("price"), "price")
                currency = _required_text(data, "currency", 3).upper()
                if not re.fullmatch(r"[A-Z]{3}", currency):
                    raise ValueError("currency must be a three-letter code")
                attributes = data.get("attributes", {})
                if not isinstance(attributes, dict) or len(json.dumps(attributes)) > 8000:
                    raise ValueError("attributes must be a small JSON object")
                product = Product.objects.create(
                    category=category,
                    sku=sku,
                    slug=slug,
                    name=name,
                    description=str(data.get("description", ""))[:10000],
                    price=price,
                    currency=currency,
                    status=data.get("status", "draft"),
                    image_url=str(data.get("image_url", ""))[:500],
                    attributes=attributes,
                )
                if product.status not in {"draft", "active", "archived"}:
                    raise ValueError("Unsupported product status")
                initial = int(data.get("initial_stock", 0))
                if not 0 <= initial <= 1_000_000:
                    raise ValueError("initial_stock is outside the allowed range")
                Inventory.objects.create(
                    product=product,
                    quantity_on_hand=initial,
                    reorder_level=max(0, min(1_000_000, int(data.get("reorder_level", 5)))),
                )
                if initial:
                    StockMovement.objects.create(
                        product=product,
                        movement_type="opening",
                        quantity_delta=initial,
                        reference="product-opening",
                        note="Initial merchant stock",
                        created_by=request.user,
                    )
                for item in data.get("variants", []):
                    if not isinstance(item, dict):
                        raise ValueError("Each variant must be an object")
                    qty = int(item.get("quantity_on_hand", 0))
                    if not 0 <= qty <= 1_000_000:
                        raise ValueError("Variant quantity is invalid")
                    variant = ProductVariant.objects.create(
                        product=product,
                        sku=_required_text(item, "sku", 64).upper(),
                        option_name=_required_text(item, "option_name", 40),
                        option_value=_required_text(item, "option_value", 80),
                        price_delta=_decimal(item.get("price_delta", "0"), "price_delta"),
                        quantity_on_hand=qty,
                    )
                    if qty:
                        StockMovement.objects.create(
                            product=product,
                            variant=variant,
                            movement_type="opening",
                            quantity_delta=qty,
                            reference="variant-opening",
                            note="Initial variant stock",
                            created_by=request.user,
                        )
                return Response(_product_data(product), status=201)

            if resource == "customers":
                email = _required_text(data, "email", 254).casefold()
                validate_email(email)
                customer, created = Customer.objects.get_or_create(
                    email=email,
                    defaults={
                        "first_name": _required_text(data, "first_name", 80),
                        "last_name": str(data.get("last_name", "")).strip()[:80],
                        "phone": str(data.get("phone", "")).strip()[:30],
                    },
                )
                if not created:
                    raise ValueError("A customer with that email already exists")
                return Response(
                    {
                        "id": str(customer.id),
                        "email": customer.email,
                        "first_name": customer.first_name,
                        "last_name": customer.last_name,
                        "phone": customer.phone,
                    },
                    status=201,
                )

            if resource == "leads":
                if data.get("consent_to_contact") is not True:
                    raise ValueError("Explicit contact consent is required before creating a lead")
                email = _required_text(data, "email", 254).casefold()
                validate_email(email)
                full_name = _required_text(data, "full_name", 160, minimum=2)
                customer = Customer.objects.filter(email=email).first()
                lead = Lead.objects.create(
                    email=email,
                    full_name=full_name,
                    phone=str(data.get("phone", "")).strip()[:40],
                    company=str(data.get("company", "")).strip()[:160],
                    source=str(data.get("source", "merchant_console")).strip()[:60],
                    status=Lead.Status.NEW,
                    consent_at=timezone.now(),
                    external_reference=f"merchant-lead:{uuid.uuid4()}",
                    customer=customer,
                )
                LeadActivity.objects.create(
                    lead=lead,
                    activity_type="lead_captured",
                    description=(
                        "Lead captured by an authenticated merchant user; consent recorded."
                    ),
                    external_reference=f"merchant-lead:{lead.id}:created",
                )
                return Response(
                    {
                        "id": str(lead.id),
                        "email": lead.email,
                        "full_name": lead.full_name,
                        "status": lead.status,
                        "consent_at": lead.consent_at,
                    },
                    status=201,
                )

            if resource == "suppliers":
                email = str(data.get("email", "")).strip()[:254]
                if email:
                    validate_email(email)
                supplier = Supplier.objects.create(
                    code=_required_text(data, "code", 40).upper(),
                    name=_required_text(data, "name", 160, minimum=2),
                    email=email,
                    currency=_required_text(data, "currency", 3).upper(),
                )
                return Response(
                    {
                        "id": str(supplier.id),
                        "code": supplier.code,
                        "name": supplier.name,
                        "email": supplier.email,
                        "currency": supplier.currency,
                    },
                    status=201,
                )

            if resource == "purchase-orders":
                supplier = Supplier.objects.get(pk=data.get("supplier_id"))
                currency = _required_text(data, "currency", 3).upper()
                if currency != supplier.currency:
                    raise ValueError("Purchase-order currency must match the supplier currency")
                lines = data.get("lines")
                if not isinstance(lines, list) or not 1 <= len(lines) <= 100:
                    raise ValueError("A purchase order needs 1 to 100 lines")
                normalized = []
                total = Decimal("0.00")
                for line in lines:
                    if not isinstance(line, dict):
                        raise ValueError("Each purchase-order line must be an object")
                    product = Product.objects.get(pk=line.get("product_id"))
                    if product.currency != currency:
                        raise ValueError(
                            "Purchase-order currency must match every product currency"
                        )
                    quantity = int(line.get("quantity_ordered", 0))
                    unit_cost = _decimal(line.get("unit_cost"), "unit_cost")
                    if not 1 <= quantity <= 1_000_000:
                        raise ValueError("Purchase quantity is invalid")
                    total += unit_cost * quantity
                    normalized.append((product, quantity, unit_cost))
                po = PurchaseOrder.objects.create(
                    po_number=_required_text(data, "po_number", 80).upper(),
                    supplier=supplier,
                    currency=currency,
                    total_amount=total,
                    status="open",
                )
                for product, quantity, unit_cost in normalized:
                    PurchaseOrderLine.objects.create(
                        purchase_order=po,
                        product=product,
                        quantity_ordered=quantity,
                        unit_cost=unit_cost,
                    )
                enqueue_business_event(
                    event_type="purchase_order.created",
                    aggregate_type="purchase_order",
                    aggregate_id=str(po.id),
                    idempotency_key=f"purchase-order:{po.id}:created",
                    payload={
                        "purchase_order_id": str(po.id),
                        "purchase_order_number": po.po_number,
                        "supplier": supplier.name,
                        "total": str(total),
                        "currency": currency,
                    },
                )
                return Response(_po_data(po), status=201)

            if resource == "shipments":
                order = Order.objects.get(pk=data.get("order_id"))
                carrier = _required_text(data, "carrier", 80)
                tracking = _required_text(data, "tracking_reference", 100)
                shipment = Shipment.objects.create(
                    order=order,
                    carrier=carrier,
                    tracking_reference=tracking,
                    status="label_created",
                    expected_delivery_at=data.get("expected_delivery_at") or None,
                )
                return Response(
                    {
                        "id": str(shipment.id),
                        "order_number": order.order_number,
                        "carrier": carrier,
                        "tracking_reference": tracking,
                        "status": shipment.status,
                    },
                    status=201,
                )

            return Response({"detail": "This resource does not support creation."}, status=405)
        except (
            ValueError,
            TypeError,
            ValidationError,
            Category.DoesNotExist,
            Supplier.DoesNotExist,
            Product.DoesNotExist,
            Customer.DoesNotExist,
            Order.DoesNotExist,
            IntegrityError,
        ) as exc:
            transaction.set_rollback(True)
            return Response(
                {"detail": str(exc)[:240] or "The submitted data is invalid."}, status=422
            )


class MerchantDetailAPIView(MerchantAPIView):
    @transaction.atomic
    def patch(self, request: HttpRequest, resource: str, object_id: uuid.UUID) -> Response:
        try:
            if resource == "products":
                row = Product.objects.select_for_update().get(pk=object_id)
                data = request.data
                for field, maximum in (("name", 180), ("description", 10000), ("image_url", 500)):
                    if field in data:
                        setattr(row, field, str(data[field])[:maximum])
                if "category_id" in data:
                    row.category = Category.objects.get(pk=data["category_id"])
                if "price" in data:
                    row.price = _decimal(data["price"], "price")
                if "status" in data:
                    if data["status"] not in {"draft", "active", "archived"}:
                        raise ValueError("Unsupported product status")
                    row.status = data["status"]
                if "attributes" in data:
                    if not isinstance(data["attributes"], dict):
                        raise ValueError("attributes must be an object")
                    row.attributes = data["attributes"]
                row.save()
                return Response(_product_data(row))

            if resource == "orders":
                row = Order.objects.select_for_update().get(pk=object_id)
                next_status = str(request.data.get("status", ""))
                transitions = {
                    "pending": {"confirmed", "cancelled"},
                    "confirmed": {"processing", "cancelled"},
                    "processing": {"shipped", "cancelled"},
                    "shipped": {"delivered"},
                    "delivered": set(),
                    "cancelled": set(),
                }
                if next_status not in transitions.get(row.status, set()):
                    raise ValueError(f"Invalid order transition from {row.status} to {next_status}")
                row.status = next_status
                row.save(update_fields=["status", "updated_at"])
                if next_status == "confirmed":
                    enqueue_business_event(
                        event_type="order.confirmed",
                        aggregate_type="order",
                        aggregate_id=str(row.id),
                        idempotency_key=f"order:{row.id}:confirmed",
                        payload={"order_number": row.order_number, "status": row.status},
                    )
                return Response(_order_data(row))

            if resource == "customers":
                row = Customer.objects.select_for_update().get(pk=object_id)
                for field, maximum in (("first_name", 80), ("last_name", 80), ("phone", 30)):
                    if field in request.data:
                        setattr(row, field, str(request.data[field]).strip()[:maximum])
                if "email" in request.data:
                    email = _required_text(request.data, "email", 254).casefold()
                    validate_email(email)
                    row.email = email
                row.save()
                return Response(
                    {
                        "id": str(row.id),
                        "email": row.email,
                        "first_name": row.first_name,
                        "last_name": row.last_name,
                        "phone": row.phone,
                    }
                )

            if resource == "suppliers":
                row = Supplier.objects.select_for_update().get(pk=object_id)
                for field, max_len in (("name", 160), ("email", 254)):
                    if field in request.data:
                        value = str(request.data[field]).strip()[:max_len]
                        if field == "email" and value:
                            validate_email(value)
                        setattr(row, field, value)
                if "currency" in request.data:
                    row.currency = _required_text(request.data, "currency", 3).upper()
                row.save()
                return Response(
                    {
                        "id": str(row.id),
                        "code": row.code,
                        "name": row.name,
                        "email": row.email,
                        "currency": row.currency,
                    }
                )

            if resource == "leads":
                row = Lead.objects.select_for_update().get(pk=object_id)
                next_status = str(request.data.get("status", row.status))
                allowed = {choice for choice, _label in Lead.Status.choices}
                if next_status not in allowed:
                    raise ValueError("Unsupported CRM lead status")
                row.status = next_status
                row.save(update_fields=["status", "updated_at"])
                note = str(request.data.get("note", "")).strip()[:2000]
                if note:
                    LeadActivity.objects.create(
                        lead=row,
                        activity_type="status_changed",
                        description=note,
                        external_reference=f"merchant-lead:{row.id}:{uuid.uuid4()}",
                    )
                return Response({"id": str(row.id), "email": row.email, "status": row.status})

            if resource == "invoices":
                row = InvoiceDraft.objects.select_for_update().get(pk=object_id)
                decision = request.data.get("decision")
                note = _required_text(request.data, "note", 500, minimum=3)
                if row.status != "draft":
                    raise ValueError("Only draft invoices can be reviewed")
                if decision not in {"approve", "reject"}:
                    raise ValueError("Decision must be approve or reject")
                row.status = "approved" if decision == "approve" else "rejected"
                row.approved_by_reference = str(request.user.pk) if decision == "approve" else ""
                row.approval_note = note
                row.approved_at = timezone.now() if decision == "approve" else None
                row.save(
                    update_fields=[
                        "status",
                        "approved_by_reference",
                        "approval_note",
                        "approved_at",
                        "updated_at",
                    ]
                )
                return Response(
                    {
                        "id": str(row.id),
                        "invoice_number": row.invoice_number,
                        "status": row.status,
                        "approval_note": row.approval_note,
                    }
                )

            return Response({"detail": "This resource does not support updates."}, status=405)
        except (
            ValueError,
            ValidationError,
            Product.DoesNotExist,
            Category.DoesNotExist,
            Customer.DoesNotExist,
            Order.DoesNotExist,
            Supplier.DoesNotExist,
            InvoiceDraft.DoesNotExist,
        ) as exc:
            transaction.set_rollback(True)
            return Response({"detail": str(exc)[:240]}, status=422)

    @transaction.atomic
    def delete(self, request: HttpRequest, resource: str, object_id: uuid.UUID) -> Response:
        """Use safe archival for products and protect referenced supplier records."""
        try:
            if resource == "products":
                row = Product.objects.select_for_update().get(pk=object_id)
                row.status = "archived"
                row.save(update_fields=["status", "updated_at"])
                return Response({"id": str(row.id), "status": row.status})

            if resource == "suppliers":
                row = Supplier.objects.select_for_update().get(pk=object_id)
                if row.purchase_orders.exists() or row.invoice_drafts.exists():
                    return Response(
                        {
                            "detail": (
                                "A supplier referenced by purchase orders or invoices "
                                "cannot be deleted."
                            )
                        },
                        status=409,
                    )
                row.delete()
                return Response(status=204)

            return Response({"detail": "This resource does not support deletion."}, status=405)
        except (Product.DoesNotExist, Supplier.DoesNotExist) as exc:
            return Response({"detail": str(exc)}, status=404)


class MerchantStockAdjustmentAPIView(MerchantAPIView):
    @transaction.atomic
    def post(self, request: HttpRequest, product_id: uuid.UUID) -> Response:
        try:
            product = Product.objects.select_for_update().get(pk=product_id)
            variant_id = request.data.get("variant_id")
            variant = None
            if variant_id:
                variant = ProductVariant.objects.select_for_update().get(
                    pk=variant_id, product=product
                )
                current, reserved = variant.quantity_on_hand, variant.quantity_reserved
            else:
                inventory = Inventory.objects.select_for_update().get(product=product)
                current, reserved = inventory.quantity_on_hand, inventory.quantity_reserved
            delta = int(request.data.get("quantity_delta"))
            if delta == 0 or abs(delta) > 1_000_000:
                raise ValueError("Stock change must be non-zero and within one million units")
            if current + delta < reserved:
                raise ValueError("Stock cannot be reduced below already-reserved quantity")
            note = _required_text(request.data, "note", 300, minimum=3)
            if variant:
                variant.quantity_on_hand += delta
                variant.save(update_fields=["quantity_on_hand", "updated_at"])
            else:
                inventory.quantity_on_hand += delta
                inventory.save(update_fields=["quantity_on_hand", "updated_at"])
            movement = StockMovement.objects.create(
                product=product,
                variant=variant,
                movement_type="adjustment",
                quantity_delta=delta,
                reference=str(request.data.get("reference", "manual-adjustment"))[:100],
                note=note,
                created_by=request.user,
            )
            if variant is None and current + delta - reserved <= inventory.reorder_level:
                enqueue_business_event(
                    event_type="inventory.low_stock",
                    aggregate_type="product",
                    aggregate_id=str(product.id),
                    idempotency_key=f"stock:{product.id}:movement:{movement.id}",
                    payload={
                        "product_name": product.name,
                        "available_quantity": current + delta - reserved,
                        "reorder_level": inventory.reorder_level,
                    },
                )
            return Response(
                {
                    "movement_id": str(movement.id),
                    "quantity_on_hand": current + delta,
                    "quantity_reserved": reserved,
                    "available_quantity": current + delta - reserved,
                }
            )
        except (
            ValueError,
            TypeError,
            Product.DoesNotExist,
            ProductVariant.DoesNotExist,
            Inventory.DoesNotExist,
        ) as exc:
            transaction.set_rollback(True)
            return Response({"detail": str(exc)}, status=422)


class MerchantStockMovementListAPIView(MerchantAPIView):
    def get(self, request: HttpRequest, product_id: uuid.UUID) -> Response:
        rows = (
            StockMovement.objects.filter(product_id=product_id)
            .select_related("variant", "created_by")
            .order_by("-created_at")[:200]
        )
        return Response(
            [
                {
                    "id": str(x.id),
                    "movement_type": x.movement_type,
                    "quantity_delta": x.quantity_delta,
                    "reference": x.reference,
                    "note": x.note,
                    "variant_sku": x.variant.sku if x.variant_id else None,
                    "actor": x.created_by.email if x.created_by_id else None,
                    "created_at": x.created_at,
                }
                for x in rows
            ]
        )


class MerchantPurchaseOrderReceiveAPIView(MerchantAPIView):
    @transaction.atomic
    def post(self, request: HttpRequest, purchase_order_id: uuid.UUID) -> Response:
        try:
            po = PurchaseOrder.objects.select_for_update().get(pk=purchase_order_id)
            if po.status not in {"open", "partially_received"}:
                raise ValueError("Purchase order is not open for receiving")
            receipts = request.data.get("lines")
            if not isinstance(receipts, list) or not receipts:
                raise ValueError("Provide at least one receipt line")
            normalized = []
            seen_line_ids = set()
            for item in receipts:
                line = PurchaseOrderLine.objects.select_for_update().get(
                    pk=item.get("line_id"), purchase_order=po
                )
                if line.id in seen_line_ids:
                    raise ValueError("A purchase-order line may only appear once per receipt")
                seen_line_ids.add(line.id)
                quantity = int(item.get("quantity", 0))
                if not 1 <= quantity <= line.quantity_ordered - line.quantity_received:
                    raise ValueError(
                        f"Receipt quantity exceeds the outstanding amount for {line.product.sku}"
                    )
                normalized.append((line, quantity))
            # All lines are validated before any inventory is changed.
            for line, quantity in normalized:
                line.quantity_received += quantity
                line.save(update_fields=["quantity_received", "updated_at"])
                inventory, _ = Inventory.objects.select_for_update().get_or_create(
                    product=line.product
                )
                inventory.quantity_on_hand += quantity
                inventory.save(update_fields=["quantity_on_hand", "updated_at"])
                StockMovement.objects.create(
                    product=line.product,
                    movement_type="purchase_receipt",
                    quantity_delta=quantity,
                    reference=po.po_number,
                    note=f"Goods receipt for {po.po_number}",
                    created_by=request.user,
                )
            all_received = not po.lines.filter(quantity_received__lt=F("quantity_ordered")).exists()
            po.status = "closed" if all_received else "partially_received"
            po.save(update_fields=["status", "updated_at"])
            return Response(_po_data(po))
        except (
            ValueError,
            TypeError,
            PurchaseOrder.DoesNotExist,
            PurchaseOrderLine.DoesNotExist,
        ) as exc:
            transaction.set_rollback(True)
            return Response({"detail": str(exc)}, status=422)


class MerchantShipmentEventAPIView(MerchantAPIView):
    @transaction.atomic
    def post(self, request: HttpRequest, shipment_id: uuid.UUID) -> Response:
        try:
            shipment = Shipment.objects.select_for_update().get(pk=shipment_id)
            next_status = _required_text(request.data, "status", 20)
            valid = {choice for choice, _label in Shipment.Status.choices}
            if next_status not in valid:
                raise ValueError("Unsupported shipment status")
            occurred = request.data.get("occurred_at") or timezone.now()
            reference = _required_text(request.data, "provider_event_id", 160)
            event = ShipmentTrackingEvent.objects.create(
                shipment=shipment,
                provider_event_id=reference,
                status=next_status,
                description=str(request.data.get("description", ""))[:500],
                location=str(request.data.get("location", ""))[:160],
                occurred_at=occurred,
            )
            shipment.status = next_status
            if next_status == "delivered":
                shipment.delivered_at = occurred
            shipment.save(update_fields=["status", "delivered_at", "updated_at"])
            if next_status == "delayed":
                try:
                    delay_days = int(request.data.get("delay_days"))
                except (TypeError, ValueError) as exc:
                    raise ValueError("delay_days is required and must be an integer") from exc
                if not 1 <= delay_days <= 365:
                    raise ValueError("delay_days must be between 1 and 365")
                enqueue_business_event(
                    event_type="shipment.delayed",
                    aggregate_type="shipment",
                    aggregate_id=str(shipment.id),
                    idempotency_key=f"shipment:{shipment.id}:delayed:{event.id}",
                    payload={"order_number": shipment.order.order_number, "delay_days": delay_days},
                )
            return Response(
                {
                    "id": str(event.id),
                    "shipment_id": str(shipment.id),
                    "status": shipment.status,
                },
                status=201,
            )
        except (ValueError, Shipment.DoesNotExist, IntegrityError) as exc:
            transaction.set_rollback(True)
            return Response({"detail": str(exc)[:240]}, status=422)
