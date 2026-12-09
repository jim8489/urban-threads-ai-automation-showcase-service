from rest_framework import filters, mixins, viewsets
from rest_framework.permissions import AllowAny

from commerce.api.permissions import HasServiceToken
from commerce.api.serializers import (
    CategorySerializer,
    CustomerSummarySerializer,
    OrderSerializer,
    ProductSerializer,
    SupportTicketSerializer,
)
from commerce.models import Category, Customer, Order, Product, SupportTicket


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = [AllowAny]


class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Product.objects.filter(status=Product.Status.ACTIVE).select_related(
        "category", "inventory"
    )
    serializer_class = ProductSerializer
    permission_classes = [AllowAny]
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "description", "sku", "category__name"]
    ordering_fields = ["name", "price", "created_at"]
    ordering = ["name"]


class CustomerViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Customer.objects.all()
    serializer_class = CustomerSummarySerializer
    permission_classes = [HasServiceToken]
    search_fields = ["email", "first_name", "last_name"]
    filter_backends = [filters.SearchFilter]


class OrderViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Order.objects.select_related("customer").prefetch_related("items__product")
    serializer_class = OrderSerializer
    permission_classes = [HasServiceToken]
    search_fields = ["order_number", "customer__email"]
    filter_backends = [filters.SearchFilter]


class SupportTicketViewSet(mixins.CreateModelMixin, viewsets.GenericViewSet):
    queryset = SupportTicket.objects.select_related("customer")
    serializer_class = SupportTicketSerializer
    permission_classes = [HasServiceToken]
