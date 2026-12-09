"""Service-token-protected CRM, ERP draft and aggregate APIs for the demo business."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from uuid import UUID

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from commerce.api.permissions import HasServiceToken
from commerce.models import (
    Customer,
    InvoiceDraft,
    Lead,
    LeadActivity,
    Order,
    PurchaseOrder,
    Shipment,
    ShipmentTrackingEvent,
    Supplier,
    SupportTicket,
)


class LeadWriteSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    full_name = serializers.CharField(min_length=2, max_length=160)
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True)
    company = serializers.CharField(max_length=160, required=False, allow_blank=True)
    source = serializers.CharField(min_length=2, max_length=60)
    consent_at = serializers.DateTimeField()
    external_reference = serializers.CharField(min_length=1, max_length=100)


class CRMLeadListCreateAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    def get(self, request):
        search = request.query_params.get("search", "").strip()[:100]
        rows = Lead.objects.order_by("-created_at")
        if search:
            rows = rows.filter(
                Q(email__icontains=search)
                | Q(full_name__icontains=search)
                | Q(company__icontains=search)
            )
        return Response(
            {
                "results": [
                    {
                        "id": str(row.id),
                        "email": row.email,
                        "full_name": row.full_name,
                        "company": row.company,
                        "status": row.status,
                        "source": row.source,
                        "consent_at": row.consent_at,
                        "created_at": row.created_at,
                    }
                    for row in rows[:100]
                ]
            }
        )

    def post(self, request):
        serializer = LeadWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        email = data["email"].strip().casefold()
        if data["consent_at"] > timezone.now():
            return Response({"detail": "Consent timestamp cannot be in the future"}, status=422)
        full_name = " ".join(data["full_name"].split())
        name_parts = full_name.split(" ", 1)
        customer, _ = Customer.objects.get_or_create(
            email=email,
            defaults={
                "first_name": name_parts[0],
                "last_name": name_parts[1] if len(name_parts) > 1 else "",
            },
        )
        existing_reference = Lead.objects.filter(
            external_reference=data["external_reference"]
        ).first()
        if existing_reference is not None and existing_reference.email != email:
            return Response(
                {"detail": "Idempotency reference is already bound to another contact"}, status=409
            )
        if existing_reference is not None:
            lead, created = existing_reference, False
        else:
            lead, created = Lead.objects.get_or_create(
                email=email,
                defaults={
                    "customer": customer,
                    "full_name": full_name,
                    "phone": data.get("phone", ""),
                    "company": data.get("company", ""),
                    "source": data["source"],
                    "consent_at": data["consent_at"],
                    "external_reference": data["external_reference"],
                },
            )
        if not created and not lead.consent_at:
            lead.consent_at = data["consent_at"]
            lead.save(update_fields=["consent_at", "updated_at"])
        return Response(
            {
                "id": str(lead.id),
                "email": lead.email,
                "full_name": lead.full_name,
                "status": lead.status,
                "created": created,
            },
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


class CRMLeadActivityAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    def post(self, request, lead_id: UUID):
        lead = Lead.objects.filter(pk=lead_id).first()
        if lead is None:
            return Response({"detail": "Lead not found"}, status=404)
        activity_type = str(request.data.get("activity_type", "note")).strip()[:40]
        if activity_type not in {
            "lead_captured",
            "call",
            "email",
            "meeting",
            "note",
            "status_changed",
        }:
            return Response({"detail": "Unsupported CRM activity type"}, status=422)
        description = str(request.data.get("description", "")).strip()
        external_reference = str(request.data.get("external_reference", "")).strip()[:100]
        if not description or len(description) > 2000 or not external_reference:
            return Response(
                {"detail": "A valid activity description and idempotency reference are required"},
                status=400,
            )
        activity, created = LeadActivity.objects.get_or_create(
            external_reference=external_reference,
            defaults={"lead": lead, "activity_type": activity_type, "description": description},
        )
        if activity.lead_id != lead.id:
            return Response(
                {"detail": "Activity idempotency reference is already bound to another lead"},
                status=409,
            )
        return Response(
            {"id": str(activity.id), "lead_id": str(lead.id), "created": created},
            status=201 if created else 200,
        )


class SupplierListAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    def get(self, request):
        search = request.query_params.get("search", "").strip()[:100]
        rows = Supplier.objects.all().order_by("name")
        if search:
            rows = rows.filter(Q(name__icontains=search) | Q(code__iexact=search))
        return Response(
            {
                "results": [
                    {
                        "id": str(row.id),
                        "code": row.code,
                        "name": row.name,
                        "email": row.email,
                        "currency": row.currency,
                    }
                    for row in rows[:50]
                ]
            }
        )


class PurchaseOrderListAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    def get(self, request):
        search = request.query_params.get("search", "").strip()[:100]
        rows = PurchaseOrder.objects.select_related("supplier").order_by("-created_at")
        if search:
            rows = rows.filter(Q(po_number__iexact=search) | Q(supplier__name__icontains=search))
        return Response(
            {
                "results": [
                    {
                        "id": str(row.id),
                        "po_number": row.po_number,
                        "supplier_id": str(row.supplier_id),
                        "supplier_name": row.supplier.name,
                        "currency": row.currency,
                        "total_amount": str(row.total_amount),
                        "status": row.status,
                        "line_items": [
                            {"id": str(line.id), "sku": line.product.sku,
                             "product_name": line.product.name,
                             "quantity_ordered": line.quantity_ordered,
                             "quantity_received": line.quantity_received,
                             "unit_cost": str(line.unit_cost)}
                            for line in row.lines.select_related("product").all()
                        ],
                    }
                    for row in rows[:50]
                ]
            }
        )


class InvoiceDraftCreateAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    def get(self, request):
        rows = InvoiceDraft.objects.select_related("supplier", "purchase_order").order_by(
            "-created_at"
        )[:100]
        return Response(
            {
                "results": [
                    {
                        "id": str(row.id),
                        "invoice_number": row.invoice_number,
                        "supplier_name": row.supplier.name,
                        "po_number": row.purchase_order.po_number,
                        "currency": row.currency,
                        "subtotal": str(row.subtotal),
                        "tax": str(row.tax),
                        "total": str(row.total),
                        "status": row.status,
                        "created_at": row.created_at,
                    }
                    for row in rows
                ]
            }
        )

    @transaction.atomic
    def post(self, request):
        try:
            supplier = Supplier.objects.get(pk=request.data.get("supplier_id"))
            purchase_order = PurchaseOrder.objects.select_for_update().get(
                pk=request.data.get("purchase_order_id")
            )
            subtotal = Decimal(str(request.data.get("subtotal")))
            tax = Decimal(str(request.data.get("tax")))
            total = Decimal(str(request.data.get("total")))
        except (
            Supplier.DoesNotExist,
            PurchaseOrder.DoesNotExist,
            InvalidOperation,
            TypeError,
            ValueError,
        ):
            return Response(
                {"detail": "Supplier, purchase order or invoice amount is invalid"}, status=422
            )
        if purchase_order.supplier_id != supplier.id:
            return Response(
                {"detail": "Purchase order does not belong to the selected supplier"}, status=422
            )
        if purchase_order.status not in {"open", "partially_received"}:
            return Response(
                {"detail": "Purchase order is not available for invoice matching"}, status=409
            )
        if purchase_order.currency != str(request.data.get("currency", "")).upper():
            return Response(
                {"detail": "Invoice currency does not match purchase order"}, status=422
            )
        if (
            min(subtotal, tax, total) < 0
            or abs(subtotal + tax - total) > Decimal("0.01")
            or total > purchase_order.total_amount
        ):
            return Response(
                {"detail": "Invoice arithmetic or purchase-order amount validation failed"},
                status=422,
            )
        invoice_number = str(request.data.get("invoice_number", "")).strip()[:80]
        source_hash = str(request.data.get("source_document_sha256", "")).strip()
        if len(invoice_number) < 2 or not re.fullmatch(r"[a-f0-9]{64}", source_hash):
            return Response(
                {"detail": "Invoice number and SHA-256 source-document hash are required"},
                status=422,
            )
        raw_lines = request.data.get("line_items")
        if not isinstance(raw_lines, list) or not 1 <= len(raw_lines) <= 100:
            return Response(
                {"detail": "Structured invoice line items are required for three-way matching"},
                status=422,
            )
        po_lines = {
            line.product.sku.casefold(): line
            for line in purchase_order.lines.select_related("product").all()
        }
        validated_lines = []
        line_sum = Decimal("0.00")
        for item in raw_lines:
            if not isinstance(item, dict):
                return Response({"detail": "Invoice line item format is invalid"}, status=422)
            sku = str(item.get("sku", "")).strip()
            po_line = po_lines.get(sku.casefold())
            try:
                quantity = int(item.get("quantity"))
                unit_price = Decimal(str(item.get("unit_price")))
                line_total = Decimal(str(item.get("line_total")))
            except (TypeError, ValueError, InvalidOperation):
                return Response(
                    {"detail": "Invoice line item quantity or amount is invalid"}, status=422
                )
            if (po_line is None or quantity < 1 or quantity > po_line.quantity_received
                    or unit_price != po_line.unit_cost or line_total != unit_price * quantity):
                return Response(
                    {
                        "detail": (
                            f"Invoice line {sku or '(unknown SKU)'} does not match "
                            "received PO quantities/cost"
                        )
                    },
                    status=422,
                )
            validated_lines.append(
                {
                    "sku": sku,
                    "description": str(item.get("description", ""))[:180],
                    "quantity": quantity,
                    "unit_price": str(unit_price),
                    "line_total": str(line_total),
                }
            )
            line_sum += line_total
        if abs(line_sum - subtotal) > Decimal("0.01"):
            return Response({"detail": "Invoice item totals do not equal the subtotal"}, status=422)
        same_source = InvoiceDraft.objects.filter(source_document_sha256=source_hash).first()
        if same_source is not None:
            if (
                same_source.supplier_id != supplier.id
                or same_source.invoice_number != invoice_number
            ):
                return Response(
                    {"detail": "This source document is already bound to a different invoice"},
                    status=409,
                )
            return Response(
                {
                    "id": str(same_source.id),
                    "invoice_number": same_source.invoice_number,
                    "status": same_source.status,
                    "total": str(same_source.total),
                    "created": False,
                },
                status=200,
            )
        row, created = InvoiceDraft.objects.get_or_create(
            supplier=supplier,
            invoice_number=invoice_number,
            defaults={
                "purchase_order": purchase_order,
                "currency": purchase_order.currency,
                "subtotal": subtotal,
                "tax": tax,
                "total": total,
                "invoice_date": str(request.data.get("invoice_date", ""))[:32],
                "source_document_sha256": source_hash,
                "line_items": validated_lines,
                "status": "draft",
            },
        )
        if not created and row.source_document_sha256 != source_hash:
            return Response(
                {"detail": "Invoice number already exists for a different source document"},
                status=409,
            )
        return Response(
            {
                "id": str(row.id),
                "invoice_number": row.invoice_number,
                "status": row.status,
                "total": str(row.total),
                "created": created,
            },
            status=201 if created else 200,
        )


class InvoiceDraftApproveAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    @transaction.atomic
    def post(self, request, draft_id: UUID):
        row = InvoiceDraft.objects.select_for_update().filter(pk=draft_id).first()
        if row is None:
            return Response({"detail": "Invoice draft not found"}, status=404)
        if row.status == "approved":
            return Response(
                {
                    "id": str(row.id),
                    "status": row.status,
                    "approved_at": row.approved_at,
                    "duplicate": True,
                }
            )
        if row.status != "draft":
            return Response({"detail": "Only draft invoices can be approved"}, status=409)
        actor = str(request.data.get("actor_user_id", "")).strip()
        note = str(request.data.get("review_note", "")).strip()[:500]
        if len(actor) < 16 or not note:
            return Response(
                {"detail": "Approver reference and review note are required"}, status=422
            )
        row.status = "approved"
        row.approved_by_reference = actor
        row.approval_note = note
        row.approved_at = timezone.now()
        row.save(
            update_fields=[
                "status",
                "approved_by_reference",
                "approval_note",
                "approved_at",
                "updated_at",
            ]
        )
        # This simulator records approval only.
        # It intentionally exposes no posting/payment endpoint.
        return Response(
            {
                "id": str(row.id),
                "status": row.status,
                "approved_at": row.approved_at,
                "posted": False,
            }
        )


class InvoiceDraftRejectAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    @transaction.atomic
    def post(self, request, draft_id: UUID):
        row = InvoiceDraft.objects.select_for_update().filter(pk=draft_id).first()
        if row is None:
            return Response({"detail": "Invoice draft not found"}, status=404)
        if row.status == "rejected":
            return Response({"id": str(row.id), "status": row.status, "duplicate": True})
        if row.status != "draft":
            return Response({"detail": "Only draft invoices can be rejected"}, status=409)
        note = str(request.data.get("review_note", "")).strip()[:500]
        if not note:
            return Response({"detail": "A review note is required"}, status=422)
        row.status = "rejected"
        row.approval_note = note
        row.save(update_fields=["status", "approval_note", "updated_at"])
        return Response({"id": str(row.id), "status": row.status, "posted": False})


class BusinessAnalyticsAPIView(APIView):
    permission_classes = [HasServiceToken]
    authentication_classes: list = []

    def get(self, request):
        start = parse_datetime(request.query_params.get("start", ""))
        end = parse_datetime(request.query_params.get("end", ""))
        if start is not None and end is not None and start >= end:
            return Response({"detail": "Analytics start must be earlier than end"}, status=422)
        order_rows = Order.objects.exclude(status="cancelled")
        lead_rows = Lead.objects.all()
        invoice_rows = InvoiceDraft.objects.all()
        customer_rows = Customer.objects.all()
        support_rows = SupportTicket.objects.all()
        purchase_order_rows = PurchaseOrder.objects.all()
        shipment_rows = Shipment.objects.all()
        tracking_event_rows = ShipmentTrackingEvent.objects.all()
        if start is not None:
            order_rows = order_rows.filter(created_at__gte=start)
            lead_rows = lead_rows.filter(created_at__gte=start)
            invoice_rows = invoice_rows.filter(created_at__gte=start)
            customer_rows = customer_rows.filter(created_at__gte=start)
            support_rows = support_rows.filter(created_at__gte=start)
            purchase_order_rows = purchase_order_rows.filter(created_at__gte=start)
            shipment_rows = shipment_rows.filter(created_at__gte=start)
            tracking_event_rows = tracking_event_rows.filter(created_at__gte=start)
        if end is not None:
            order_rows = order_rows.filter(created_at__lt=end)
            lead_rows = lead_rows.filter(created_at__lt=end)
            invoice_rows = invoice_rows.filter(created_at__lt=end)
            customer_rows = customer_rows.filter(created_at__lt=end)
            support_rows = support_rows.filter(created_at__lt=end)
            purchase_order_rows = purchase_order_rows.filter(created_at__lt=end)
            shipment_rows = shipment_rows.filter(created_at__lt=end)
            tracking_event_rows = tracking_event_rows.filter(created_at__lt=end)
        return Response(
            {
                "customers": customer_rows.count(),
                "orders": order_rows.count(),
                "support_tickets": support_rows.count(),
                "leads": lead_rows.count(),
                "purchase_orders": purchase_order_rows.count(),
                "invoice_drafts": invoice_rows.count(),
                "shipments": shipment_rows.count(),
                "delayed_shipments": shipment_rows.filter(status="delayed").count(),
                "tracking_events": tracking_event_rows.count(),
                "invoice_drafts_approved": invoice_rows.filter(status="approved").count(),
                "gross_order_value_total": str(
                    order_rows.aggregate(value=Sum("total"))["value"] or Decimal("0")
                ),
                "paid_order_revenue_total": str(
                    order_rows.filter(payment_status="paid").aggregate(value=Sum("total"))["value"]
                    or Decimal("0")
                ),
                "generated_at": timezone.now(),
                "window": {"start": start, "end": end},
            }
        )
