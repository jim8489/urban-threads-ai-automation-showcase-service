from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from commerce.api.m8 import (
    BusinessAnalyticsAPIView,
    CRMLeadActivityAPIView,
    CRMLeadListCreateAPIView,
    InvoiceDraftApproveAPIView,
    InvoiceDraftCreateAPIView,
    InvoiceDraftRejectAPIView,
    PurchaseOrderListAPIView,
    SupplierListAPIView,
)
from commerce.api.merchant import (
    MerchantCollectionAPIView,
    MerchantCsrfAPIView,
    MerchantDashboardAPIView,
    MerchantDetailAPIView,
    MerchantLoginAPIView,
    MerchantLogoutAPIView,
    MerchantMeAPIView,
    MerchantPurchaseOrderReceiveAPIView,
    MerchantShipmentEventAPIView,
    MerchantStockAdjustmentAPIView,
    MerchantStockMovementListAPIView,
)
from commerce.api.shipping import ShipmentListAPIView, ShipmentTrackingEventsAPIView
from commerce.api.storefront import (
    DemoCheckoutAPIView,
    OrderVerificationConfirmAPIView,
    OrderVerificationRequestAPIView,
    StorefrontProductDetailAPIView,
    StorefrontProductListAPIView,
)
from commerce.api.views import (
    CategoryViewSet,
    CustomerViewSet,
    OrderViewSet,
    ProductViewSet,
    SupportTicketViewSet,
)

router = DefaultRouter()
router.register("categories", CategoryViewSet, basename="category")
router.register("products", ProductViewSet, basename="product")
router.register("customers", CustomerViewSet, basename="customer")
router.register("orders", OrderViewSet, basename="order")
router.register("tickets", SupportTicketViewSet, basename="ticket")

urlpatterns = [
    path("api/v1/merchant/auth/csrf/", MerchantCsrfAPIView.as_view(), name="merchant-csrf"),
    path("api/v1/merchant/auth/login/", MerchantLoginAPIView.as_view(), name="merchant-login"),
    path("api/v1/merchant/auth/logout/", MerchantLogoutAPIView.as_view(), name="merchant-logout"),
    path("api/v1/merchant/auth/me/", MerchantMeAPIView.as_view(), name="merchant-me"),
    path(
        "api/v1/merchant/dashboard/",
        MerchantDashboardAPIView.as_view(),
        name="merchant-dashboard",
    ),
    path(
        "api/v1/merchant/<slug:resource>/",
        MerchantCollectionAPIView.as_view(),
        name="merchant-collection",
    ),
    path(
        "api/v1/merchant/<slug:resource>/<uuid:object_id>/",
        MerchantDetailAPIView.as_view(),
        name="merchant-detail",
    ),
    path(
        "api/v1/merchant/products/<uuid:product_id>/stock/",
        MerchantStockAdjustmentAPIView.as_view(),
        name="merchant-stock-adjustment",
    ),
    path(
        "api/v1/merchant/products/<uuid:product_id>/stock-movements/",
        MerchantStockMovementListAPIView.as_view(),
        name="merchant-stock-movements",
    ),
    path(
        "api/v1/merchant/purchase-orders/<uuid:purchase_order_id>/receive/",
        MerchantPurchaseOrderReceiveAPIView.as_view(),
        name="merchant-po-receive",
    ),
    path(
        "api/v1/merchant/shipments/<uuid:shipment_id>/events/",
        MerchantShipmentEventAPIView.as_view(),
        name="merchant-shipment-event",
    ),
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path(
        "api/v1/store/products/", StorefrontProductListAPIView.as_view(), name="storefront-products"
    ),
    path(
        "api/v1/store/products/<slug:slug>/",
        StorefrontProductDetailAPIView.as_view(),
        name="storefront-product-detail",
    ),
    path(
        "api/v1/store/orders/demo/", DemoCheckoutAPIView.as_view(), name="storefront-demo-checkout"
    ),
    path(
        "api/v1/store/orders/verification/request/",
        OrderVerificationRequestAPIView.as_view(),
        name="storefront-order-verification-request",
    ),
    path(
        "api/v1/store/orders/verification/confirm/",
        OrderVerificationConfirmAPIView.as_view(),
        name="storefront-order-verification-confirm",
    ),
    path("api/v1/crm/leads/", CRMLeadListCreateAPIView.as_view(), name="crm-leads"),
    path(
        "api/v1/crm/leads/<uuid:lead_id>/activities/",
        CRMLeadActivityAPIView.as_view(),
        name="crm-lead-activities",
    ),
    path("api/v1/erp/suppliers/", SupplierListAPIView.as_view(), name="erp-suppliers"),
    path(
        "api/v1/erp/purchase-orders/",
        PurchaseOrderListAPIView.as_view(),
        name="erp-purchase-orders",
    ),
    path(
        "api/v1/erp/invoice-drafts/", InvoiceDraftCreateAPIView.as_view(), name="erp-invoice-drafts"
    ),
    path(
        "api/v1/erp/invoice-drafts/<uuid:draft_id>/approve/",
        InvoiceDraftApproveAPIView.as_view(),
        name="erp-invoice-draft-approve",
    ),
    path(
        "api/v1/erp/invoice-drafts/<uuid:draft_id>/reject/",
        InvoiceDraftRejectAPIView.as_view(),
        name="erp-invoice-draft-reject",
    ),
    path(
        "api/v1/analytics/summary/", BusinessAnalyticsAPIView.as_view(), name="business-analytics"
    ),
    path("api/v1/", include(router.urls)),
    path("api/v1/shipping/shipments/", ShipmentListAPIView.as_view(), name="shipping-shipments"),
    path(
        "api/v1/shipping/shipments/<uuid:shipment_id>/events/",
        ShipmentTrackingEventsAPIView.as_view(),
        name="shipping-shipment-events",
    ),
    path("health/", include("commerce.health_urls")),
]
