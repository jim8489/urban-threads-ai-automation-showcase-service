from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from commerce.api.views import CategoryViewSet, CustomerViewSet, OrderViewSet, ProductViewSet, SupportTicketViewSet
from commerce.api.storefront import (
    DemoCheckoutAPIView,
    OrderVerificationConfirmAPIView,
    OrderVerificationRequestAPIView,
    StorefrontProductDetailAPIView,
    StorefrontProductListAPIView,
)

router = DefaultRouter()
router.register("categories", CategoryViewSet, basename="category")
router.register("products", ProductViewSet, basename="product")
router.register("customers", CustomerViewSet, basename="customer")
router.register("orders", OrderViewSet, basename="order")
router.register("tickets", SupportTicketViewSet, basename="ticket")

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
    path("api/v1/store/products/", StorefrontProductListAPIView.as_view(), name="storefront-products"),
    path("api/v1/store/products/<slug:slug>/", StorefrontProductDetailAPIView.as_view(), name="storefront-product-detail"),
    path("api/v1/store/orders/demo/", DemoCheckoutAPIView.as_view(), name="storefront-demo-checkout"),
    path("api/v1/store/orders/verification/request/", OrderVerificationRequestAPIView.as_view(), name="storefront-order-verification-request"),
    path("api/v1/store/orders/verification/confirm/", OrderVerificationConfirmAPIView.as_view(), name="storefront-order-verification-confirm"),
    path("api/v1/", include(router.urls)),
    path("health/", include("commerce.health_urls")),
]
