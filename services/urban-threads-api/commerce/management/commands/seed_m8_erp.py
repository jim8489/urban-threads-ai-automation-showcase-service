"""Seed synthetic supplier and PO rows for the local M8 invoice-review demo."""

from decimal import Decimal

from django.core.management.base import BaseCommand

from commerce.models import Order, PurchaseOrder, Shipment, Supplier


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
