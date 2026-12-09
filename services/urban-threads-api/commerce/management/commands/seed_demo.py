from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from commerce.models import Category, Customer, Inventory, Order, OrderItem, Product, SupportTicket


class Command(BaseCommand):
    help = "Create or refresh deterministic synthetic Urban Threads demo data."

    @transaction.atomic
    def handle(self, *args, **options):
        categories = {}
        for name, slug in [
            ("T-Shirts", "t-shirts"),
            ("Shirts", "shirts"),
            ("Outerwear", "outerwear"),
            ("Bottoms", "bottoms"),
            ("Accessories", "accessories"),
        ]:
            categories[slug], _ = Category.objects.get_or_create(
                slug=slug,
                defaults={"name": name, "description": f"Urban Threads {name.lower()} collection."},
            )

        products = [
            {
                "sku": "UT-TS-001",
                "slug": "classic-oversized-tee",
                "name": "Classic Oversized Tee",
                "category": categories["t-shirts"],
                "price": Decimal("650.00"),
                "stock": 42,
                "description": "A heavyweight everyday cotton tee with a relaxed fit.",
                "attributes": {"fit": "oversized", "material": "cotton", "color": "black"},
            },
            {
                "sku": "UT-TS-002",
                "slug": "essential-crew-tee",
                "name": "Essential Crew Tee",
                "category": categories["t-shirts"],
                "price": Decimal("520.00"),
                "stock": 35,
                "description": "A soft cotton crew-neck for everyday wear.",
                "attributes": {"fit": "regular", "material": "cotton", "color": "white"},
            },
            {
                "sku": "UT-SH-001",
                "slug": "everyday-oxford-shirt",
                "name": "Everyday Oxford Shirt",
                "category": categories["shirts"],
                "price": Decimal("1250.00"),
                "stock": 18,
                "description": "A versatile button-down shirt for work and weekends.",
                "attributes": {"fit": "regular", "material": "oxford cotton", "color": "blue"},
            },
            {
                "sku": "UT-SH-002",
                "slug": "linen-blend-shirt",
                "name": "Linen Blend Shirt",
                "category": categories["shirts"],
                "price": Decimal("1450.00"),
                "stock": 12,
                "description": "A breathable linen-blend shirt for warm days.",
                "attributes": {"fit": "relaxed", "material": "linen blend", "color": "sand"},
            },
            {
                "sku": "UT-OW-001",
                "slug": "weekend-zip-hoodie",
                "name": "Weekend Zip Hoodie",
                "category": categories["outerwear"],
                "price": Decimal("1850.00"),
                "stock": 9,
                "description": "A mid-weight zip hoodie with a brushed interior.",
                "attributes": {"fit": "relaxed", "material": "fleece", "color": "charcoal"},
            },
            {
                "sku": "UT-BT-001",
                "slug": "straight-leg-denim",
                "name": "Straight-Leg Denim",
                "category": categories["bottoms"],
                "price": Decimal("2200.00"),
                "stock": 15,
                "description": "Classic straight-leg denim with a comfortable mid rise.",
                "attributes": {"fit": "straight", "material": "denim", "color": "indigo"},
            },
            {
                "sku": "UT-AC-001",
                "slug": "everyday-canvas-tote",
                "name": "Everyday Canvas Tote",
                "category": categories["accessories"],
                "price": Decimal("450.00"),
                "stock": 27,
                "description": "A reusable canvas tote for daily essentials.",
                "attributes": {"material": "canvas", "color": "natural"},
            },
        ]
        product_by_sku = {}
        for item in products:
            data = dict(item)
            stock = data.pop("stock")
            product, _ = Product.objects.update_or_create(
                sku=data["sku"],
                defaults={**data, "status": Product.Status.ACTIVE, "currency": "BDT"},
            )
            Inventory.objects.update_or_create(
                product=product,
                defaults={"quantity_on_hand": stock, "quantity_reserved": 0, "reorder_level": 5},
            )
            product_by_sku[product.sku] = product

        customer_a, _ = Customer.objects.get_or_create(
            email="alex.rahman@example.test",
            defaults={"first_name": "Alex", "last_name": "Rahman", "phone": "+8801700000001"},
        )
        customer_b, _ = Customer.objects.get_or_create(
            email="sarah.khan@example.test",
            defaults={"first_name": "Sarah", "last_name": "Khan", "phone": "+8801700000002"},
        )

        order_a, _ = Order.objects.get_or_create(
            order_number="UT-2026-1001",
            defaults={
                "customer": customer_a,
                "status": Order.Status.SHIPPED,
                "currency": "BDT",
                "subtotal": Decimal("1300.00"),
                "shipping_fee": Decimal("100.00"),
                "total": Decimal("1400.00"),
                "shipping_city": "Dhaka",
                "tracking_reference": "DEMO-TRK-1001",
            },
        )
        order_b, _ = Order.objects.get_or_create(
            order_number="UT-2026-1002",
            defaults={
                "customer": customer_b,
                "status": Order.Status.PROCESSING,
                "currency": "BDT",
                "subtotal": Decimal("1850.00"),
                "shipping_fee": Decimal("120.00"),
                "total": Decimal("1970.00"),
                "shipping_city": "Rangpur",
                "tracking_reference": "",
            },
        )
        OrderItem.objects.get_or_create(
            order=order_a,
            product=product_by_sku["UT-TS-001"],
            defaults={"quantity": 2, "unit_price": Decimal("650.00")},
        )
        OrderItem.objects.get_or_create(
            order=order_b,
            product=product_by_sku["UT-OW-001"],
            defaults={"quantity": 1, "unit_price": Decimal("1850.00")},
        )
        SupportTicket.objects.get_or_create(
            customer=customer_a,
            subject="Demo: order delivery question",
            defaults={
                "description": "Synthetic sample ticket for testing support workflows.",
                "source": "web_chat",
            },
        )

        self.stdout.write(
            self.style.SUCCESS(
                "Demo data ready: 5 categories, 7 products, 2 customers, "
                "2 orders and 1 support ticket."
            )
        )
