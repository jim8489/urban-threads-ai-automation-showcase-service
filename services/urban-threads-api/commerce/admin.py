from django.contrib import admin

from commerce.models import (
    BusinessOutboxEvent,
    Category,
    Customer,
    Inventory,
    InvoiceDraft,
    Lead,
    Order,
    OrderItem,
    Product,
    ProductVariant,
    PurchaseOrder,
    PurchaseOrderLine,
    Shipment,
    ShipmentTrackingEvent,
    StockMovement,
    Supplier,
    SupportTicket,
)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "updated_at")
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}


class InventoryInline(admin.StackedInline):
    model = Inventory
    extra = 0
    can_delete = False
    readonly_fields = ("quantity_on_hand", "quantity_reserved", "reorder_level")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "sku", "category", "price", "currency", "status")
    list_filter = ("status", "category")
    search_fields = ("name", "sku")
    prepopulated_fields = {"slug": ("name",)}
    inlines = [InventoryInline]


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("order_number", "customer", "status", "total", "created_at")
    list_filter = ("status",)
    search_fields = ("order_number", "customer__email")
    inlines = [OrderItemInline]


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("email", "first_name", "last_name", "phone")
    search_fields = ("email", "first_name", "last_name")


@admin.register(Lead)
class LeadAdmin(admin.ModelAdmin):
    list_display = ("email", "full_name", "company", "status", "consent_at")
    list_filter = ("status", "source")
    search_fields = ("email", "full_name", "company")


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "currency")
    search_fields = ("code", "name")


@admin.register(PurchaseOrder)
class PurchaseOrderAdmin(admin.ModelAdmin):
    list_display = ("po_number", "supplier", "total_amount", "status")
    search_fields = ("po_number", "supplier__name")


@admin.register(InvoiceDraft)
class InvoiceDraftAdmin(admin.ModelAdmin):
    list_display = ("invoice_number", "supplier", "total", "status", "approved_at")
    list_filter = ("status",)
    search_fields = ("invoice_number", "supplier__name")
    readonly_fields = ("approved_by_reference", "approval_note", "approved_at")


@admin.register(Shipment)
class ShipmentAdmin(admin.ModelAdmin):
    list_display = ("tracking_reference", "order", "carrier", "status", "expected_delivery_at")
    list_filter = ("status", "carrier")
    search_fields = ("tracking_reference", "order__order_number")


@admin.register(ShipmentTrackingEvent)
class ShipmentTrackingEventAdmin(admin.ModelAdmin):
    list_display = ("provider_event_id", "shipment", "status", "location", "occurred_at")
    list_filter = ("status",)
    search_fields = ("provider_event_id", "shipment__tracking_reference")
    readonly_fields = (
        "id",
        "shipment",
        "provider_event_id",
        "status",
        "description",
        "location",
        "occurred_at",
        "created_at",
    )


@admin.register(BusinessOutboxEvent)
class BusinessOutboxEventAdmin(admin.ModelAdmin):
    list_display = (
        "event_type",
        "aggregate_type",
        "aggregate_id",
        "status",
        "attempt_count",
        "created_at",
    )
    list_filter = ("event_type", "status")
    search_fields = ("aggregate_id", "idempotency_key")
    readonly_fields = (
        "id",
        "event_type",
        "aggregate_type",
        "aggregate_id",
        "idempotency_key",
        "payload",
        "status",
        "attempt_count",
        "next_attempt_at",
        "locked_until",
        "delivered_at",
        "last_error_code",
        "created_at",
        "updated_at",
    )


@admin.register(ProductVariant)
class ProductVariantAdmin(admin.ModelAdmin):
    list_display = (
        "sku",
        "product",
        "option_name",
        "option_value",
        "quantity_on_hand",
        "quantity_reserved",
    )
    search_fields = ("sku", "product__name")
    readonly_fields = ("id", "quantity_on_hand", "quantity_reserved")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PurchaseOrderLine)
class PurchaseOrderLineAdmin(admin.ModelAdmin):
    list_display = (
        "purchase_order",
        "product",
        "quantity_ordered",
        "quantity_received",
        "unit_cost",
    )
    search_fields = ("purchase_order__po_number", "product__sku")
    readonly_fields = (
        "id",
        "purchase_order",
        "product",
        "quantity_ordered",
        "quantity_received",
        "unit_cost",
        "created_at",
        "updated_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_staff


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = (
        "product",
        "variant",
        "movement_type",
        "quantity_delta",
        "reference",
        "created_by",
        "created_at",
    )
    list_filter = ("movement_type",)
    search_fields = ("product__sku", "reference")
    readonly_fields = (
        "id",
        "product",
        "variant",
        "movement_type",
        "quantity_delta",
        "reference",
        "note",
        "created_by",
        "created_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_staff


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ("subject", "customer", "status", "source", "created_at")
    list_filter = ("status", "source")
    search_fields = ("subject", "customer__email")
