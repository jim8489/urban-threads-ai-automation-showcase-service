"""M8 deterministic workflow, document parser and tenant record tests."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.modules.document_service import InvoiceFields, validate_invoice_fields
from app.modules.m8_models import CRMLead, WorkflowRun, WorkflowStepExecution
from app.modules.models import Organization
from app.modules.workflow_service import (
    create_workflow_run,
    ensure_workflow_catalog,
    process_workflow_run,
)



def test_invoice_extraction_and_arithmetic_validation() -> None:
    text = (
        "Supplier: Demo Garments Ltd\n"
        "Invoice No: INV-2048\n"
        "PO Number: PO-1007\n"
        "Currency: BDT\n"
        "Invoice Date: 2026-12-01\n"
        "Subtotal: 1000.00\n"
        "VAT: 150.00\n"
        "Grand Total: 1150.00\n"
        "ITEM: SKU-001 | Cotton T-Shirt | 10 | 100.00 | 1000.00"
    )
    fields = InvoiceFields.from_text(text)

    assert fields.invoice_number == "INV-2048"
    assert fields.total == Decimal("1150.00")
    assert len(fields.line_items) == 1
    assert fields.line_items[0].sku == "SKU-001"

    purchase_order = {
        "supplier_name": "Demo Garments Ltd",
        "currency": "BDT",
        "total_amount": "1200.00",
        "line_items": [
            {
                "sku": "SKU-001",
                "quantity_received": 10,
                "unit_cost": "100.00",
            }
        ],
    }

    assert (
        validate_invoice_fields(
            fields,
            supplier={"name": "Demo Garments Ltd"},
            purchase_order=purchase_order,
        )
        == []
    )

    # Header-only invoices must require manual review.
    header_only = InvoiceFields.from_text(
        text.split("ITEM:")[0].strip()
    )
    issues = validate_invoice_fields(
        header_only,
        supplier={"name": "Demo Garments Ltd"},
        purchase_order=purchase_order,
    )
    assert any("manual review is required" in issue for issue in issues)

    assert validate_invoice_fields(fields, supplier=None, purchase_order=None)



@pytest.mark.asyncio
async def test_workflow_run_is_idempotent_and_persisted(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        org = Organization(name="M8 workflow", slug=f"m8-wf-{uuid4().hex[:8]}")
        session.add(org)
        await session.flush()
        definitions = await ensure_workflow_catalog(session)
        definition = next(row for row in definitions if row.slug == "new-order-follow-up")
        payload = {
            "event_type": "order.created",
            "order_number": "UT-261208-ABC123",
            "total": "650.00",
            "currency": "BDT",
        }
        run, duplicate = await create_workflow_run(
            session,
            organization_id=org.id,
            definition=definition,
            actor_user_id=None,
            idempotency_key="new-order-unique-001",
            event_payload=payload,
        )
        assert duplicate is False
        same, duplicate = await create_workflow_run(
            session,
            organization_id=org.id,
            definition=definition,
            actor_user_id=None,
            idempotency_key="new-order-unique-001",
            event_payload=payload,
        )
        assert same.id == run.id and duplicate is True
        await process_workflow_run(session, run)
        await session.commit()
        refreshed = await session.get(WorkflowRun, run.id)
        assert refreshed is not None and refreshed.status == "succeeded"
        steps = await session.scalars(
            select(WorkflowStepExecution).where(WorkflowStepExecution.run_id == run.id)
        )
        assert len(steps.all()) == 3


@pytest.mark.asyncio
async def test_workflow_rejects_invalid_business_event(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        org = Organization(name="M8 bad event", slug=f"m8-bad-{uuid4().hex[:8]}")
        session.add(org)
        await session.flush()
        definition = next(
            row for row in await ensure_workflow_catalog(session) if row.slug == "low-stock-alert"
        )
        run, _ = await create_workflow_run(
            session,
            organization_id=org.id,
            definition=definition,
            actor_user_id=None,
            idempotency_key="low-stock-invalid-001",
            event_payload={"product_name": "Tee", "available_quantity": 500, "reorder_level": 5},
        )
        await process_workflow_run(session, run)
        assert run.status == "dead_letter"
        failed_steps = await session.scalars(
            select(WorkflowStepExecution).where(
                WorkflowStepExecution.run_id == run.id, WorkflowStepExecution.status == "failed"
            )
        )
        assert len(failed_steps.all()) == 1


@pytest.mark.asyncio
async def test_lead_model_stores_consent_and_sync_state(
    test_session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with test_session_factory() as session:
        org = Organization(name="M8 CRM", slug=f"m8-crm-{uuid4().hex[:8]}")
        session.add(org)
        await session.flush()
        from app.modules.identity_models import User

        user = User(
            email=f"m8-{uuid4().hex[:8]}@example.test",
            display_name="M8 User",
            password_hash="unused",
            is_active=True,
            email_verified_at=datetime.now(UTC),
        )
        session.add(user)
        await session.flush()
        lead = CRMLead(
            organization_id=org.id,
            created_by_user_id=user.id,
            email="consented@example.test",
            normalized_email="consented@example.test",
            full_name="Consented Lead",
            source="console",
            consent_at=datetime.now(UTC),
            sync_status="pending",
        )
        session.add(lead)
        await session.commit()
        stored = await session.scalar(
            select(CRMLead).where(
                CRMLead.organization_id == org.id, CRMLead.normalized_email == lead.normalized_email
            )
        )
        assert (
            stored is not None and stored.consent_at is not None and stored.sync_status == "pending"
        )
