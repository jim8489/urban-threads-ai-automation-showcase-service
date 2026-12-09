from rest_framework import serializers

from commerce.models import Category, Customer, Inventory, Order, OrderItem, Product, SupportTicket


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "slug", "description"]


class InventorySerializer(serializers.ModelSerializer):
    """Expose sellable stock only; never leak reserved/reorder/internal counts."""

    available_quantity = serializers.IntegerField(read_only=True)
    in_stock = serializers.SerializerMethodField()

    class Meta:
        model = Inventory
        fields = ["available_quantity", "in_stock"]

    def get_in_stock(self, obj: Inventory) -> bool:
        return obj.available_quantity > 0


class ProductSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    inventory = InventorySerializer(read_only=True)

    class Meta:
        model = Product
        fields = [
            "id",
            "sku",
            "slug",
            "name",
            "description",
            "price",
            "currency",
            "status",
            "image_url",
            "attributes",
            "category",
            "inventory",
        ]


class CustomerSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "email", "first_name", "last_name"]


class OrderItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    line_total = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)

    class Meta:
        model = OrderItem
        fields = ["product", "product_name", "quantity", "unit_price", "line_total"]


class OrderSerializer(serializers.ModelSerializer):
    customer = CustomerSummarySerializer(read_only=True)
    items = OrderItemSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = [
            "id",
            "order_number",
            "customer",
            "status",
            "currency",
            "subtotal",
            "shipping_fee",
            "total",
            "shipping_city",
            "tracking_reference",
            "items",
            "created_at",
        ]


class SupportTicketSerializer(serializers.ModelSerializer):
    class Meta:
        model = SupportTicket
        fields = ["id", "customer", "subject", "description", "status", "source", "created_at"]
        read_only_fields = ["id", "status", "source", "created_at"]
