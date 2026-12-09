"""Public storefront APIs for the Urban Threads synthetic commerce simulator."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import re
import secrets
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle, ScopedRateThrottle
from rest_framework.views import APIView

from commerce.models import (
    Customer,
    Inventory,
    Order,
    OrderItem,
    OrderVerificationChallenge,
    Product,
)
from commerce.outbox import enqueue_business_event

logger = logging.getLogger(__name__)


class StorefrontProductSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    category_slug = serializers.CharField(source="category.slug", read_only=True)
    available_quantity = serializers.SerializerMethodField()
    in_stock = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            "id",
            "slug",
            "sku",
            "name",
            "description",
            "price",
            "currency",
            "image_url",
            "attributes",
            "category_name",
            "category_slug",
            "available_quantity",
            "in_stock",
        ]

    def get_available_quantity(self, obj: Product) -> int:
        try:
            return obj.inventory.available_quantity
        except Inventory.DoesNotExist:
            return 0

    def get_in_stock(self, obj: Product) -> bool:
        return self.get_available_quantity(obj) > 0


class CheckoutLineSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()
    quantity = serializers.IntegerField(min_value=1, max_value=20)


class DemoCheckoutSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    first_name = serializers.CharField(min_length=1, max_length=80)
    last_name = serializers.CharField(max_length=80, required=False, allow_blank=True)
    shipping_city = serializers.CharField(min_length=2, max_length=100)
    items = CheckoutLineSerializer(many=True, allow_empty=False)

    def validate_items(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(value) > 30:
            raise serializers.ValidationError("A demo order can contain at most 30 lines.")
        return value

    def validate_email(self, value: str) -> str:
        return value.strip().casefold()

    def validate_first_name(self, value: str) -> str:
        return " ".join(value.split())

    def validate_last_name(self, value: str) -> str:
        return " ".join(value.split())

    def validate_shipping_city(self, value: str) -> str:
        return " ".join(value.split())


class OrderVerificationRequestSerializer(serializers.Serializer):
    order_number = serializers.CharField(min_length=5, max_length=32)
    email = serializers.EmailField(max_length=254)

    def validate_order_number(self, value: str) -> str:
        return value.strip().upper()

    def validate_email(self, value: str) -> str:
        return value.strip().casefold()


class OrderVerificationConfirmSerializer(OrderVerificationRequestSerializer):
    code = serializers.RegexField(regex=r"^\d{6}$", write_only=True)


class StorefrontOrderItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)

    class Meta:
        model = OrderItem
        fields = ["product_name", "quantity", "unit_price"]


class StorefrontOrderReadSerializer(serializers.ModelSerializer):
    items = StorefrontOrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = [
            "order_number",
            "status",
            "payment_status",
            "currency",
            "subtotal",
            "shipping_fee",
            "total",
            "shipping_city",
            "tracking_reference",
            "items",
            "created_at",
        ]


def _idempotency_key(request) -> str | None:
    value = request.headers.get("Idempotency-Key", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._:-]{8,128}", value):
        return None
    return value


def _make_email_hash(email: str) -> str:
    key = settings.SECRET_KEY.encode("utf-8")
    return hmac.new(key, email.strip().casefold().encode("utf-8"), hashlib.sha256).hexdigest()


def _make_code_hash(order_id: str, code: str) -> str:
    key = settings.SECRET_KEY.encode("utf-8")
    message = f"urban-threads-order-verification:v1:{order_id}:{code}".encode()
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def _safe_order_payload(order: Order) -> dict[str, Any]:
    return StorefrontOrderReadSerializer(order).data


class StorefrontProductListAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, request):
        queryset = (
            Product.objects.filter(status=Product.Status.ACTIVE)
            .select_related("category")
            .select_related("inventory")
        )
        search = request.query_params.get("search", "").strip()
        category = request.query_params.get("category", "").strip()
        if search:
            queryset = queryset.filter(
                Q(name__icontains=search)
                | Q(description__icontains=search)
                | Q(sku__icontains=search)
                | Q(category__name__icontains=search)
            )
        if category:
            queryset = queryset.filter(category__slug=category)
        paginator = PageNumberPagination()
        paginator.page_size = 24
        page = paginator.paginate_queryset(queryset.order_by("name"), request, view=self)
        payload = StorefrontProductSerializer(page, many=True).data
        return paginator.get_paginated_response(payload)


class StorefrontProductDetailAPIView(APIView):
    permission_classes = [AllowAny]
    authentication_classes: list = []

    def get(self, _request, slug: str):
        product = (
            Product.objects.filter(
                slug=slug,
                status=Product.Status.ACTIVE,
            )
            .select_related("category", "inventory")
            .first()
        )
        if product is None:
            return Response({"detail": "Product not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response(StorefrontProductSerializer(product).data)


class DemoCheckoutAPIView(APIView):
    """Create an idempotent demo order and reserve inventory atomically."""

    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [AnonRateThrottle, ScopedRateThrottle]
    throttle_scope = "store_checkout"

    def post(self, request):
        key = _idempotency_key(request)
        if key is None:
            return Response(
                {"detail": "A valid Idempotency-Key header is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = DemoCheckoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        request_hash = self._payload_hash(data)
        existing = Order.objects.filter(idempotency_key=key).first()
        if existing is not None:
            if not hmac.compare_digest(existing.idempotency_payload_hash or "", request_hash):
                return Response(
                    {
                        "detail": (
                            "This checkout idempotency key was already used "
                            "for a different request."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            existing = Order.objects.prefetch_related("items__product").get(pk=existing.pk)
            return Response(_safe_order_payload(existing), status=status.HTTP_200_OK)

        try:
            order = self._create_order(data, key, request_hash)
        except IntegrityError:
            # A concurrent retry can win the unique idempotency-key constraint.
            existing = Order.objects.filter(idempotency_key=key).first()
            if existing is None:
                raise
            if not hmac.compare_digest(existing.idempotency_payload_hash or "", request_hash):
                return Response(
                    {
                        "detail": (
                            "This checkout idempotency key was already used "
                            "for a different request."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            order = existing
            response_status = status.HTTP_200_OK
        else:
            response_status = status.HTTP_201_CREATED

        order = Order.objects.prefetch_related("items__product").get(pk=order.pk)
        return Response(_safe_order_payload(order), status=response_status)

    @staticmethod
    def _payload_hash(data: dict[str, Any]) -> str:
        canonical = {
            "email": data["email"].strip().casefold(),
            "first_name": data["first_name"],
            "last_name": data.get("last_name", ""),
            "shipping_city": data["shipping_city"],
            "items": sorted(
                [
                    {"product_id": str(item["product_id"]), "quantity": int(item["quantity"])}
                    for item in data["items"]
                ],
                key=lambda item: item["product_id"],
            ),
        }
        return hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    @staticmethod
    @transaction.atomic
    def _create_order(data: dict[str, Any], idempotency_key: str, request_hash: str) -> Order:
        # Aggregate duplicate product lines before locking stock and calculating totals.
        requested: dict[str, int] = {}
        for item in data["items"]:
            product_id = str(item["product_id"])
            requested[product_id] = requested.get(product_id, 0) + int(item["quantity"])
        if any(quantity > 20 for quantity in requested.values()):
            raise serializers.ValidationError({"items": "A product quantity cannot exceed 20."})

        inventory_rows = list(
            Inventory.objects.select_for_update()
            .select_related("product", "product__category")
            .filter(product_id__in=requested, product__status=Product.Status.ACTIVE)
            .order_by("product_id")
        )
        inventory_by_product = {str(row.product_id): row for row in inventory_rows}
        if len(inventory_by_product) != len(requested):
            raise serializers.ValidationError({"items": "One or more products are unavailable."})

        subtotal = Decimal("0.00")
        currency: str | None = None
        line_data: list[tuple[Product, int, Decimal]] = []
        for product_id, quantity in requested.items():
            inventory = inventory_by_product[product_id]
            product = inventory.product
            if inventory.available_quantity < quantity:
                raise serializers.ValidationError(
                    {"items": f"Insufficient stock for {product.name}."}
                )
            if currency is None:
                currency = product.currency
            elif currency != product.currency:
                raise serializers.ValidationError(
                    {"items": "Products with different currencies cannot be checked out together."}
                )
            unit_price = product.price
            subtotal += unit_price * quantity
            line_data.append((product, quantity, unit_price))

        # Do not let an unauthenticated checkout overwrite the profile of an
        # existing customer merely by supplying their email address. New demo
        # customers receive the checkout-provided display name; existing records
        # retain their authoritative profile fields.
        customer, _created = Customer.objects.get_or_create(
            email=data["email"],
            defaults={"first_name": data["first_name"], "last_name": data.get("last_name", "")},
        )

        shipping_fee = Decimal("80.00") if subtotal < Decimal("2500.00") else Decimal("0.00")
        order = Order.objects.create(
            order_number=f"UT-{timezone.now():%y%m%d}-{secrets.token_hex(3).upper()}",
            idempotency_key=idempotency_key,
            idempotency_payload_hash=request_hash,
            customer=customer,
            status=Order.Status.PENDING,
            payment_status="demo_pending",
            currency=currency or "BDT",
            subtotal=subtotal,
            shipping_fee=shipping_fee,
            total=subtotal + shipping_fee,
            shipping_city=data["shipping_city"],
        )
        OrderItem.objects.bulk_create(
            [
                OrderItem(order=order, product=product, quantity=quantity, unit_price=unit_price)
                for product, quantity, unit_price in line_data
            ]
        )
        for product, quantity, _unit_price in line_data:
            inventory = inventory_by_product[str(product.pk)]
            inventory.quantity_reserved += quantity
            inventory.save(update_fields=["quantity_reserved", "updated_at"])
            available = inventory.available_quantity
            if available <= inventory.reorder_level:
                enqueue_business_event(
                    event_type="inventory.low_stock",
                    aggregate_type="product",
                    aggregate_id=str(product.pk),
                    idempotency_key=f"inventory.low-stock:{order.id}:{product.pk}",
                    payload={
                        "product_name": product.name,
                        "available_quantity": available,
                        "reorder_level": inventory.reorder_level,
                    },
                )
        enqueue_business_event(
            event_type="order.created",
            aggregate_type="order",
            aggregate_id=str(order.id),
            idempotency_key=f"order.created:{order.id}",
            payload={
                "order_number": order.order_number,
                "total": str(order.total),
                "currency": order.currency,
            },
        )
        return order


class OrderVerificationRequestAPIView(APIView):
    """Issue a one-time email code without revealing whether an order exists."""

    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [AnonRateThrottle, ScopedRateThrottle]
    throttle_scope = "order_verify_request"

    def post(self, request):
        serializer = OrderVerificationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order_number = serializer.validated_data["order_number"]
        email = serializer.validated_data["email"]
        order = Order.objects.select_related("customer").filter(order_number=order_number).first()
        if order is not None and hmac.compare_digest(order.customer.email.casefold(), email):
            now = timezone.now()
            email_hash = _make_email_hash(email)
            code: str | None = None
            with transaction.atomic():
                # Serialize requests for this order so concurrent requests cannot
                # bypass the per-order/email cooldown and issue competing codes.
                order = (
                    Order.objects.select_for_update().select_related("customer").get(pk=order.pk)
                )
                if not hmac.compare_digest(order.customer.email.casefold(), email):
                    return Response(
                        {
                            "message": (
                                "If the order details match, a verification code "
                                "has been sent to the checkout email."
                            )
                        },
                        status=status.HTTP_202_ACCEPTED,
                    )
                # A short per-order/email cooldown prevents repeat requests from
                # flooding an inbox even when requests originate from new IPs.
                recently_sent = OrderVerificationChallenge.objects.filter(
                    order=order,
                    email_hash=email_hash,
                    created_at__gte=now - timedelta(seconds=60),
                ).exists()
                if not recently_sent:
                    OrderVerificationChallenge.objects.filter(
                        order=order,
                        email_hash=email_hash,
                        consumed_at__isnull=True,
                    ).update(consumed_at=now)
                    code = f"{secrets.randbelow(1_000_000):06d}"
                    OrderVerificationChallenge.objects.create(
                        order=order,
                        email_hash=email_hash,
                        code_hash=_make_code_hash(str(order.pk), code),
                        expires_at=now + timedelta(minutes=10),
                    )
            if code is not None:
                try:
                    send_mail(
                        subject=f"Urban Threads demo order verification: {order.order_number}",
                        message=(
                            f"Your Urban Threads demo verification code is {code}. "
                            "It expires in 10 minutes. If you did not request it, "
                            "ignore this email."
                        ),
                        from_email=settings.DEFAULT_FROM_EMAIL,
                        recipient_list=[email],
                        fail_silently=True,
                    )
                except Exception:  # pragma: no cover - backend-specific transport failures
                    logger.warning("Order verification email delivery failed.")
        return Response(
            {
                "message": (
                    "If the order details match, a verification code "
                    "has been sent to the checkout email."
                )
            },
            status=status.HTTP_202_ACCEPTED,
        )


class OrderVerificationConfirmAPIView(APIView):
    """Consume a short-lived, single-use email code and return a minimal order view."""

    permission_classes = [AllowAny]
    authentication_classes: list = []
    throttle_classes = [AnonRateThrottle, ScopedRateThrottle]
    throttle_scope = "order_verify_confirm"

    def post(self, request):
        serializer = OrderVerificationConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order_number = serializer.validated_data["order_number"]
        email = serializer.validated_data["email"]
        code = serializer.validated_data["code"]
        email_hash = _make_email_hash(email)
        now = timezone.now()

        with transaction.atomic():
            order = (
                Order.objects.select_for_update()
                .select_related("customer")
                .filter(
                    order_number=order_number,
                )
                .first()
            )
            challenge = None
            if order is not None and hmac.compare_digest(order.customer.email.casefold(), email):
                challenge = (
                    OrderVerificationChallenge.objects.select_for_update()
                    .filter(
                        order=order,
                        email_hash=email_hash,
                        consumed_at__isnull=True,
                        expires_at__gt=now,
                        attempt_count__lt=5,
                    )
                    .order_by("-created_at")
                    .first()
                )

            valid = bool(
                order is not None
                and challenge is not None
                and hmac.compare_digest(challenge.code_hash, _make_code_hash(str(order.pk), code))
            )
            if not valid:
                if challenge is not None:
                    challenge.attempt_count += 1
                    if challenge.attempt_count >= 5:
                        challenge.consumed_at = now
                    challenge.save(update_fields=["attempt_count", "consumed_at"])
                return Response(
                    {"detail": "The order details or verification code are invalid or expired."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            challenge.consumed_at = now
            challenge.save(update_fields=["consumed_at"])
            order = Order.objects.prefetch_related("items__product").get(pk=order.pk)

        return Response(_safe_order_payload(order), status=status.HTTP_200_OK)
