"""Seed synthetic supplier and PO rows for the local M8 invoice-review demo."""

from decimal import Decimal

from django.core.management.base import BaseCommand

from commerce.models import Order, Product, PurchaseOrder, PurchaseOrderLine, Shipment, Supplier


class Command(BaseCommand):
    help = "Create deterministic synthetic supplier and purchase-order records."

    def handle(self, *args, **options):
        supplier, _ = Supplier.objects.update_or_create(
            code="SUP-DEMO-001",
            defaults={
                "name": "Demo Garments Ltd",
                "email": "ap-demo@example.test",
                "currency": "BDT",
            },
        )
        po, created = PurchaseOrder.objects.get_or_create(
            po_number="PO-1007",
            defaults={
                "supplier": supplier,
                "currency": "BDT",
                "total_amount": Decimal("12000.00"),
                "status": "open",
            },
        )
        # Do not infer line details from an old header-only purchase order.
        # Add one deterministic explicit line only when a compatible demo product exists.
        if not po.lines.exists():
            product = Product.objects.filter(currency=po.currency).order_by("sku").first()
            if product is not None:
                PurchaseOrderLine.objects.get_or_create(
                    purchase_order=po,
                    product=product,
                    defaults={
                        "quantity_ordered": 10,
                        "quantity_received": 0,
                        "unit_cost": (po.total_amount / Decimal("10")).quantize(
                            Decimal("0.01")
                        ),
                    },
                )

        order = Order.objects.order_by("-created_at").first()
        if order is not None:
            Shipment.objects.get_or_create(
                order=order,
                defaults={
                    "carrier": "Demo Carrier",
                    "tracking_reference": f"TRACK-{order.order_number}",
                    "status": "in_transit",
                },
            )
        self.stdout.write(
            self.style.SUCCESS(f"M8 ERP/shipping demo seed ready: {supplier.code}, {po.po_number}")
        )
