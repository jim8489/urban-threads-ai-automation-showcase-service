"""M8 APIs for CRM, document intelligence, deterministic workflows, agents and analytics."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from sqlalchemy import func, select

from app.api.dependencies import (
    AuthenticatedIdentity,
    CsrfProtectedIdentity,
    CurrentIdentity,
    DatabaseSession,
)
from app.core.config import settings
from app.modules.ai_models import AIConversation
from app.modules.audit_service import record_audit_event
from app.modules.connector_runtime import resolve_connector
from app.modules.connectors.base import ConnectorError
from app.modules.document_service import (
    InvoiceFields,
    document_hash,
    extract_pdf_text,
    validate_invoice_fields,
)
from app.modules.identity_models import OrganizationMembership
from app.modules.integration_models import (
    InboundWebhookEvent,
    IntegrationConnection,
    WebhookDelivery,
)
from app.modules.m8_models import (
    AgentRun,
    AgentToolCall,
    CRMLead,
    DocumentRecord,
    WorkflowAction,
    WorkflowRun,
    WorkflowStepExecution,
)
from app.modules.agent_checkpoint_models import AgentCheckpoint
from app.modules.m8_schemas import (
    AgentOrderInvestigationCreate,
    AgentRunRead,
    AnalyticsSummaryRead,
    DocumentRead,
    LeadCreate,
    LeadRead,
    WorkflowDefinitionRead,
    WorkflowRunCreate,
    WorkflowRunRead,
)
from app.modules.membership_service import (
    can_administer,
    can_read,
    can_write,
    get_active_membership,
)
from app.modules.workflow_service import (
    WorkflowInputError,
    create_workflow_run,
    ensure_workflow_catalog,
)

router = APIRouter(prefix="/api/v1", tags=["m8 capabilities"])
MAX_DOCUMENT_BYTES = 10 * 1024 * 1024


def _origin(request: Request) -> None:
    origin = request.headers.get("Origin")
    if origin and origin.rstrip("/") not in settings.cors_origins:
        raise HTTPException(status_code=403, detail="Request origin is not allowed")


async def _member(
    session: DatabaseSession,
    identity: AuthenticatedIdentity,
    org_id: UUID,
    *,
    write: bool = False,
    admin: bool = False,
) -> OrganizationMembership:
    member = await get_active_membership(session, identity.user.id, org_id)
    if member is None or not can_read(member.role):
        raise HTTPException(status_code=404, detail="Organization not found")
    if admin and not can_administer(member.role):
        raise HTTPException(
            status_code=403, detail="Organization administrator privileges are required"
        )
    if write and not can_write(member.role):
        raise HTTPException(
            status_code=403, detail="Your organization role cannot perform this action"
        )
    return member


async def _business_connector(
    session: DatabaseSession, org_id: UUID
) -> tuple[IntegrationConnection, Any]:
    connection = await session.scalar(
        select(IntegrationConnection)
        .where(
            IntegrationConnection.organization_id == org_id,
            IntegrationConnection.provider == "urban_threads",
            IntegrationConnection.status == "connected",
        )
        .order_by(IntegrationConnection.updated_at.desc())
    )
    if connection is None:
        raise HTTPException(
            status_code=409,
            detail=(
                "A connected Urban Threads integration is required for CRM or ERP synchronization"
            ),
        )
    try:
        return await resolve_connector(
            session, organization_id=org_id, integration_id=connection.id
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503, detail="The Urban Threads connector is not ready"
        ) from exc


def _lead_read(row: CRMLead) -> LeadRead:
    return LeadRead(
        id=row.id,
        email=row.email,
        full_name=row.full_name,
        phone=row.phone,
        company=row.company,
        source=row.source,
        consent_at=row.consent_at,
        sync_status=row.sync_status,
        external_lead_id=row.external_lead_id,
        sync_attempts=row.sync_attempts,
        last_sync_error=row.last_sync_error,
        created_at=row.created_at,
    )


def _document_read(row: DocumentRecord) -> DocumentRead:
    return DocumentRead(
        id=row.id,
        filename=row.filename,
        content_type=row.content_type,
        sha256=row.sha256,
        extracted_fields=row.extracted_fields,
        validation_issues=row.validation_issues,
        status=row.status,
        error_code=row.error_code,
        erp_invoice_draft_id=row.erp_invoice_draft_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("/organizations/{organization_id}/leads", response_model=list[LeadRead])
async def list_leads(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[LeadRead]:
    await _member(session, identity, organization_id)
    rows = await session.scalars(
        select(CRMLead)
        .where(CRMLead.organization_id == organization_id)
        .order_by(CRMLead.created_at.desc())
        .limit(limit)
    )
    return [_lead_read(row) for row in rows.all()]


@router.post("/organizations/{organization_id}/leads", response_model=LeadRead, status_code=201)
async def create_lead(
    organization_id: UUID,
    payload: LeadCreate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> LeadRead:
    _origin(request)
    await _member(session, identity, organization_id, write=True)
    if not payload.consent_to_contact:
        raise HTTPException(
            status_code=422,
            detail="Explicit consent to be contacted is required before a lead can be created",
        )
    email = str(payload.email).strip().casefold()
    existing = await session.scalar(
        select(CRMLead).where(
            CRMLead.organization_id == organization_id, CRMLead.normalized_email == email
        )
    )
    if existing is not None:
        return _lead_read(existing)
    row = CRMLead(
        organization_id=organization_id,
        created_by_user_id=identity.user.id,
        email=email,
        normalized_email=email,
        full_name=payload.full_name,
        phone=payload.phone,
        company=payload.company,
        source=payload.source,
        consent_at=datetime.now(UTC),
        sync_status="pending",
        next_sync_at=datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    try:
        _connection, connector = await _business_connector(session, organization_id)
        try:
            result = await connector.create_lead(
                {
                    "email": email,
                    "full_name": payload.full_name,
                    "phone": payload.phone or "",
                    "company": payload.company or "",
                    "source": payload.source,
                    "consent_at": row.consent_at.isoformat(),
                    "external_reference": str(row.id),
                }
            )
            row.external_lead_id = str(result.get("id", "")) or None
            if row.external_lead_id:
                await connector.create_lead_activity(
                    row.external_lead_id,
                    {
                        "activity_type": "lead_captured",
                        "description": (
                            "Lead captured through the Urban Threads automation console; "
                            "contact consent recorded."
                        ),
                        "external_reference": f"platform-lead:{row.id}:created",
                    },
                )
            row.sync_status = "synced" if row.external_lead_id else "pending"
            row.last_sync_error = None if row.external_lead_id else "crm_response_missing_id"
        finally:
            await connector.aclose()
    except (HTTPException, ConnectorError):
        row.sync_attempts += 1
        row.sync_status = "failed" if row.sync_attempts >= 10 else "pending"
        row.last_sync_error = "crm_sync_unavailable"
        row.next_sync_at = (
            None if row.sync_status == "failed" else datetime.now(UTC) + timedelta(seconds=30)
        )
    record_audit_event(
        session,
        action="crm.lead.captured",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="crm_lead",
        resource_id=str(row.id),
        details={"consent_recorded": True, "sync_status": row.sync_status},
    )
    await session.commit()
    await session.refresh(row)
    return _lead_read(row)


@router.post("/organizations/{organization_id}/leads/{lead_id}/sync", response_model=LeadRead)
async def retry_lead_sync(
    organization_id: UUID,
    lead_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> LeadRead:
    _origin(request)
    await _member(session, identity, organization_id, write=True)
    row = await session.scalar(
        select(CRMLead)
        .where(CRMLead.organization_id == organization_id, CRMLead.id == lead_id)
        .with_for_update()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Lead not found")
    if row.sync_status == "synced":
        return _lead_read(row)
    try:
        _connection, connector = await _business_connector(session, organization_id)
        try:
            result = await connector.create_lead(
                {
                    "email": row.email,
                    "full_name": row.full_name,
                    "phone": row.phone or "",
                    "company": row.company or "",
                    "source": row.source,
                    "consent_at": row.consent_at.isoformat(),
                    "external_reference": str(row.id),
                }
            )
            row.external_lead_id = str(result.get("id", "")) or None
            if row.external_lead_id:
                await connector.create_lead_activity(
                    row.external_lead_id,
                    {
                        "activity_type": "lead_captured",
                        "description": (
                            "Lead captured through the Urban Threads automation console; "
                            "contact consent recorded."
                        ),
                        "external_reference": f"platform-lead:{row.id}:created",
                    },
                )
            row.sync_status = "synced" if row.external_lead_id else "pending"
            row.last_sync_error = None if row.external_lead_id else "crm_response_missing_id"
            row.sync_attempts += 1
        finally:
            await connector.aclose()
    except (HTTPException, ConnectorError):
        row.sync_attempts += 1
        row.sync_status = "failed" if row.sync_attempts >= 10 else "pending"
        row.last_sync_error = "crm_sync_unavailable"
        row.next_sync_at = (
            None if row.sync_status == "failed" else datetime.now(UTC) + timedelta(seconds=30)
        )
        record_audit_event(
            session,
            action="crm.lead.sync_retry_failed",
            actor_user_id=identity.user.id,
            organization_id=organization_id,
            resource_type="crm_lead",
            resource_id=str(row.id),
            details={"sync_status": row.sync_status, "attempts": row.sync_attempts},
        )
        await session.commit()
        await session.refresh(row)
        return _lead_read(row)
    record_audit_event(
        session,
        action="crm.lead.sync_retried",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="crm_lead",
        resource_id=str(row.id),
        details={"sync_status": row.sync_status},
    )
    await session.commit()
    await session.refresh(row)
    return _lead_read(row)


@router.get("/organizations/{organization_id}/documents", response_model=list[DocumentRead])
async def list_documents(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[DocumentRead]:
    await _member(session, identity, organization_id)
    rows = await session.scalars(
        select(DocumentRecord)
        .where(DocumentRecord.organization_id == organization_id)
        .order_by(DocumentRecord.created_at.desc())
        .limit(limit)
    )
    return [_document_read(row) for row in rows.all()]


@router.post(
    "/organizations/{organization_id}/documents/invoices",
    response_model=DocumentRead,
    status_code=201,
)
async def upload_invoice_document(
    organization_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
    file: UploadFile = File(...),  # noqa: B008
) -> DocumentRead:
    _origin(request)
    await _member(session, identity, organization_id, write=True)
    filename = (file.filename or "invoice.pdf").replace("\\", "/").split("/")[-1]
    filename = re.sub(r"[^A-Za-z0-9._ -]", "_", filename).strip(" .")[:180] or "invoice.pdf"
    if not filename.lower().endswith(".pdf") or file.content_type not in {
        "application/pdf",
        "application/octet-stream",
    }:
        raise HTTPException(status_code=415, detail="Only PDF invoice files are accepted")
    raw = await file.read(MAX_DOCUMENT_BYTES + 1)
    if len(raw) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Invoice PDF exceeds the 10 MB upload limit")
    if not raw.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=415, detail="The uploaded file does not have a valid PDF signature"
        )
    digest = document_hash(raw)
    existing = await session.scalar(
        select(DocumentRecord).where(
            DocumentRecord.organization_id == organization_id, DocumentRecord.sha256 == digest
        )
    )
    if existing is not None:
        return _document_read(existing)
    row = DocumentRecord(
        organization_id=organization_id,
        uploaded_by_user_id=identity.user.id,
        filename=filename,
        content_type="application/pdf",
        sha256=digest,
        original_bytes=raw,
        status="received",
    )
    session.add(row)
    await session.flush()
    issues: list[str] = []
    try:
        extracted, page_count, used_ocr = extract_pdf_text(raw)
        if len(extracted.strip()) < 30:
            row.extracted_text = extracted
            row.status = "needs_review"
            row.error_code = "scanned_pdf_requires_local_ocr_or_manual_review"
            issues.append(
                "No usable text was extracted. Install the optional local OCR "
                "dependencies/Tesseract or review manually."
            )
        else:
            row.extracted_text = extracted
            fields = InvoiceFields.from_text(extracted)
            row.extracted_fields = fields.model_dump(mode="json")
            row.extracted_fields["page_count"] = page_count
            row.extracted_fields["ocr_used"] = used_ocr
            supplier = None
            purchase_order = None
            _connection, connector = await _business_connector(session, organization_id)
            try:
                suppliers = await connector.find_suppliers(fields.supplier_name)
                supplier = next(
                    (
                        item
                        for item in suppliers
                        if str(item.get("name", "")).strip().casefold()
                        == fields.supplier_name.strip().casefold()
                    ),
                    None,
                )
                purchase_orders = await connector.find_purchase_orders(fields.purchase_order_number)
                purchase_order = next(
                    (
                        item
                        for item in purchase_orders
                        if str(item.get("po_number", "")).strip().casefold()
                        == fields.purchase_order_number.casefold()
                    ),
                    None,
                )
            finally:
                await connector.aclose()
            issues.extend(
                validate_invoice_fields(
                    fields,
                    supplier=supplier,
                    purchase_order=purchase_order,
                )
            )

            # Never create an ERP draft without verified supplier and PO records.
            if not issues:
                if supplier is None or purchase_order is None:
                    issues.append(
                        "A verified supplier and matching purchase order are "
                        "required before creating an ERP invoice draft."
                    )
                elif not supplier.get("id") or not purchase_order.get("id"):
                    issues.append(
                        "The matched supplier or purchase order has no ERP "
                        "identifier. Manual review is required."
                    )

            if issues:
                row.validation_issues = issues
                row.status = "needs_review"
            else:
                # Explicitly narrow optional records after validation.
                assert supplier is not None
                assert purchase_order is not None

                supplier_id = supplier["id"]
                purchase_order_id = purchase_order["id"]

                _connection, connector = await _business_connector(
                    session,
                    organization_id,
                )
                try:
                    draft = await connector.create_invoice_draft(
                        {
                            "invoice_number": fields.invoice_number,
                            "supplier_id": str(supplier_id),
                            "purchase_order_id": str(purchase_order_id),
                            "currency": fields.currency,
                            "subtotal": str(fields.subtotal),
                            "tax": str(fields.tax),
                            "total": str(fields.total),
                            "invoice_date": fields.invoice_date or "",
                            "source_document_sha256": digest,
                            "line_items": [
                                item.model_dump(mode="json") for item in fields.line_items
                            ],
                        }
                    )
                finally:
                    await connector.aclose()

                row.erp_invoice_draft_id = str(draft.get("id", "")) or None
                row.status = "draft_created" if row.erp_invoice_draft_id else "needs_review"

                if not row.erp_invoice_draft_id:
                    row.validation_issues = [
                        "ERP did not return an invoice-draft identifier; no approval is available."
                    ]
    except (ValueError, RuntimeError, ConnectorError, HTTPException) as exc:
        row.status = "needs_review"
        row.error_code = (
            str(exc)[:80]
            if isinstance(exc, ValueError)
            else "document_extraction_or_erp_validation_error"
        )
        row.validation_issues = issues or [
            "Extraction or ERP validation could not be completed; manual review is required."
        ]
    # Every accepted PDF creates a durable review workflow, even when extraction
    # or ERP matching requires a human. The workflow records an internal task only.
    invoice_definition = None
    try:
        definitions = await ensure_workflow_catalog(session)
        invoice_definition = next(
            (item for item in definitions if item.slug == "supplier-invoice-review"), None
        )
        if invoice_definition is not None:
            await create_workflow_run(
                session,
                organization_id=organization_id,
                definition=invoice_definition,
                actor_user_id=identity.user.id,
                idempotency_key=f"invoice-document:{row.id}",
                event_payload={"event_type": "invoice.received", "document_id": str(row.id)},
            )
    except WorkflowInputError:
        # The document and its review state remain authoritative even if a
        # workflow definition was misconfigured; surface this in audit metadata.
        row.error_code = "invoice_review_workflow_unavailable"
    record_audit_event(
        session,
        action="document.invoice.uploaded",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="document",
        resource_id=str(row.id),
        details={
            "sha256": digest,
            "status": row.status,
            "issues_count": len(row.validation_issues),
            "review_workflow_created": invoice_definition is not None,
        },
    )
    await session.commit()
    await session.refresh(row)
    return _document_read(row)


@router.get("/organizations/{organization_id}/documents/{document_id}/download")
async def download_document(
    organization_id: UUID, document_id: UUID, identity: CurrentIdentity, session: DatabaseSession
) -> Response:
    await _member(session, identity, organization_id)
    row = await session.scalar(
        select(DocumentRecord).where(
            DocumentRecord.organization_id == organization_id, DocumentRecord.id == document_id
        )
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found")
    from io import BytesIO

    from fastapi.responses import StreamingResponse

    return StreamingResponse(
        BytesIO(row.original_bytes),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{row.filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/organizations/{organization_id}/documents/{document_id}/approve", response_model=DocumentRead
)
async def approve_invoice_document(
    organization_id: UUID,
    document_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> DocumentRead:
    _origin(request)
    await _member(session, identity, organization_id, admin=True)
    row = await session.scalar(
        select(DocumentRecord)
        .where(DocumentRecord.organization_id == organization_id, DocumentRecord.id == document_id)
        .with_for_update()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if row.status != "draft_created" or not row.erp_invoice_draft_id:
        raise HTTPException(
            status_code=409, detail="Only a validated ERP invoice draft can be approved"
        )
    review_note = "Approved by an authorized organization administrator after human review"
    _connection, connector = await _business_connector(session, organization_id)
    try:
        approved = await connector.approve_invoice_draft(
            row.erp_invoice_draft_id, actor_user_id=str(identity.user.id), review_note=review_note
        )
    except ConnectorError as exc:
        raise HTTPException(
            status_code=502,
            detail="The ERP approval request failed; document remains available for retry",
        ) from exc
    finally:
        await connector.aclose()
    row.status = "approved"
    row.extracted_fields = {
        **row.extracted_fields,
        "erp_approval_status": approved.get("status", "approved"),
    }
    record_audit_event(
        session,
        action="document.invoice_draft.approved",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="document",
        resource_id=str(row.id),
        details={"erp_invoice_draft_id": row.erp_invoice_draft_id},
    )
    await session.commit()
    await session.refresh(row)
    return _document_read(row)


@router.post(
    "/organizations/{organization_id}/documents/{document_id}/reject", response_model=DocumentRead
)
async def reject_invoice_document(
    organization_id: UUID,
    document_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> DocumentRead:
    _origin(request)
    await _member(session, identity, organization_id, admin=True)
    row = await session.scalar(
        select(DocumentRecord)
        .where(DocumentRecord.organization_id == organization_id, DocumentRecord.id == document_id)
        .with_for_update()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Document not found")
    if row.status != "draft_created" or not row.erp_invoice_draft_id:
        raise HTTPException(
            status_code=409, detail="Only a validated ERP invoice draft can be rejected"
        )
    _connection, connector = await _business_connector(session, organization_id)
    try:
        rejected = await connector.reject_invoice_draft(
            row.erp_invoice_draft_id,
            review_note="Rejected by an authorized organization administrator after human review",
        )
    except ConnectorError as exc:
        raise HTTPException(
            status_code=502,
            detail="The ERP rejection request failed; document remains available for retry",
        ) from exc
    finally:
        await connector.aclose()
    row.status = "rejected"
    row.extracted_fields = {
        **row.extracted_fields,
        "erp_approval_status": rejected.get("status", "rejected"),
    }
    record_audit_event(
        session,
        action="document.invoice_draft.rejected",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="document",
        resource_id=str(row.id),
        details={"erp_invoice_draft_id": row.erp_invoice_draft_id},
    )
    await session.commit()
    await session.refresh(row)
    return _document_read(row)


@router.get(
    "/organizations/{organization_id}/workflows", response_model=list[WorkflowDefinitionRead]
)
async def list_workflows(
    organization_id: UUID, identity: CurrentIdentity, session: DatabaseSession
) -> list[WorkflowDefinitionRead]:
    await _member(session, identity, organization_id)
    rows = await ensure_workflow_catalog(session)
    await session.commit()
    return [WorkflowDefinitionRead.model_validate(row, from_attributes=True) for row in rows]


@router.post(
    "/organizations/{organization_id}/workflows/{slug}/runs",
    response_model=WorkflowRunRead,
    status_code=202,
)
async def trigger_workflow(
    organization_id: UUID,
    slug: str,
    payload: WorkflowRunCreate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> WorkflowRunRead:
    _origin(request)
    await _member(session, identity, organization_id, write=True)
    definitions = await ensure_workflow_catalog(session)
    definition = next((row for row in definitions if row.slug == slug and row.is_active), None)
    if definition is None:
        raise HTTPException(status_code=404, detail="Workflow definition not found")
    expected_event = definition.trigger_event
    if payload.event_payload.get("event_type") not in {None, expected_event}:
        raise HTTPException(
            status_code=422, detail="Event type does not match the workflow trigger contract"
        )
    try:
        row, duplicate = await create_workflow_run(
            session,
            organization_id=organization_id,
            definition=definition,
            actor_user_id=identity.user.id,
            idempotency_key=payload.idempotency_key,
            event_payload=payload.event_payload,
        )
    except WorkflowInputError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409 if str(exc) == "idempotency_conflict" else 422, detail=str(exc)
        ) from exc
    record_audit_event(
        session,
        action="workflow.run.queued",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="workflow_run",
        resource_id=str(row.id),
        details={"workflow": slug, "duplicate": duplicate},
    )
    await session.commit()
    await session.refresh(row)
    return WorkflowRunRead.model_validate(row, from_attributes=True)


@router.get("/organizations/{organization_id}/workflow-runs", response_model=list[WorkflowRunRead])
async def list_workflow_runs(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[WorkflowRunRead]:
    await _member(session, identity, organization_id)
    rows = await session.scalars(
        select(WorkflowRun)
        .where(WorkflowRun.organization_id == organization_id)
        .order_by(WorkflowRun.created_at.desc())
        .limit(limit)
    )
    return [WorkflowRunRead.model_validate(row, from_attributes=True) for row in rows.all()]


@router.get("/organizations/{organization_id}/workflow-runs/{run_id}/steps")
async def get_workflow_run_steps(
    organization_id: UUID, run_id: UUID, identity: CurrentIdentity, session: DatabaseSession
) -> list[dict[str, Any]]:
    await _member(session, identity, organization_id)
    run = await session.scalar(
        select(WorkflowRun).where(
            WorkflowRun.organization_id == organization_id, WorkflowRun.id == run_id
        )
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    rows = await session.scalars(
        select(WorkflowStepExecution)
        .where(
            WorkflowStepExecution.organization_id == organization_id,
            WorkflowStepExecution.run_id == run_id,
        )
        .order_by(WorkflowStepExecution.started_at)
    )
    return [
        {
            "id": row.id,
            "step_key": row.step_key,
            "attempt": row.attempt,
            "status": row.status,
            "input_json": row.input_json,
            "output_json": row.output_json,
            "error_code": row.error_code,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
        }
        for row in rows.all()
    ]


@router.post(
    "/organizations/{organization_id}/workflow-runs/{run_id}/retry",
    response_model=WorkflowRunRead,
    status_code=202,
)
async def retry_workflow_run(
    organization_id: UUID,
    run_id: UUID,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> WorkflowRunRead:
    _origin(request)
    await _member(session, identity, organization_id, admin=True)
    row = await session.scalar(
        select(WorkflowRun)
        .where(WorkflowRun.organization_id == organization_id, WorkflowRun.id == run_id)
        .with_for_update()
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    if row.status not in {"retry_wait", "dead_letter"}:
        raise HTTPException(
            status_code=409, detail="Only failed or dead-letter workflow runs can be retried"
        )
    row.status = "queued"
    row.retry_generation = row.attempt_count
    row.finished_at = None
    row.result_json = None
    row.last_error_code = None
    row.next_attempt_at = datetime.now(UTC)
    row.locked_until = None
    record_audit_event(
        session,
        action="workflow.run.retry_requested",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="workflow_run",
        resource_id=str(row.id),
    )
    await session.commit()
    await session.refresh(row)
    return WorkflowRunRead.model_validate(row, from_attributes=True)


@router.get("/organizations/{organization_id}/workflow-actions")
async def list_workflow_actions(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[dict[str, Any]]:
    await _member(session, identity, organization_id)
    rows = await session.scalars(
        select(WorkflowAction)
        .where(WorkflowAction.organization_id == organization_id)
        .order_by(WorkflowAction.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": row.id,
            "workflow_run_id": row.workflow_run_id,
            "action_type": row.action_type,
            "title": row.title,
            "payload_json": row.payload_json,
            "delivery_state": row.delivery_state,
            "delivery_attempt_count": row.delivery_attempt_count,
            "delivered_at": row.delivered_at,
            "delivery_result": row.delivery_result_json,
            "created_at": row.created_at,
        }
        for row in rows.all()
    ]


@router.post(
    "/organizations/{organization_id}/agents/order-investigations",
    response_model=AgentRunRead,
    status_code=201,
)
async def run_order_investigation(
    organization_id: UUID,
    payload: AgentOrderInvestigationCreate,
    request: Request,
    identity: CsrfProtectedIdentity,
    session: DatabaseSession,
) -> AgentRunRead:
    _origin(request)
    await _member(session, identity, organization_id, write=True)
    if settings.ai_global_kill_switch:
        raise HTTPException(
            status_code=503, detail="Agent execution is disabled by the platform safety kill switch"
        )
    budget = {
        "max_steps": 2,
        "max_tool_calls": 1,
        "timeout_seconds": 15,
        "max_result_chars": 600,
        "write_tools_enabled": False,
    }
    run = AgentRun(
        organization_id=organization_id,
        initiated_by_user_id=identity.user.id,
        agent_type="order_investigation",
        status="running",
        input_json={"order_number": payload.order_number},
        budget_json=budget,
        step_count=0,
    )
    session.add(run)
    await session.flush()
    _connection, connector = await _business_connector(session, organization_id)
    started = time.monotonic()
    try:
        from app.modules.m8_agent_graph import build_order_investigation_graph

        async def persist_checkpoint(node_name: str, safe_state: dict[str, Any]) -> None:
            previous = await session.scalar(
                select(func.coalesce(func.max(AgentCheckpoint.node_index), 0)).where(
                    AgentCheckpoint.organization_id == organization_id,
                    AgentCheckpoint.agent_run_id == run.id,
                )
            )
            session.add(AgentCheckpoint(
                organization_id=organization_id, agent_run_id=run.id,
                node_index=int(previous or 0) + 1, node_name=node_name,
                status="completed", state_json=safe_state,
                completed_at=datetime.now(UTC),
            ))
            await session.flush()

        graph = build_order_investigation_graph(connector, checkpoint_callback=persist_checkpoint)
        state = await asyncio.wait_for(
            graph.ainvoke({"order_number": payload.order_number}, config={"recursion_limit": 3}),
            timeout=15.0,
        )
        tool = state.get("tool_call", {})
        run.step_count = 2
        run.status = "failed" if state.get("error_code") else "succeeded"
        run.error_code = state.get("error_code")
        run.result_json = {
            "summary": str(state.get("summary", ""))[:600],
            "order": state.get("order"),
            "tool_count": 1,
            "read_only": True,
            "write_tools_enabled": False,
            "graph_nodes": ["read_order", "summarize_facts"],
        }
        from app.modules.agent_evaluation import evaluate_order_investigation
        run.result_json["evaluation"] = evaluate_order_investigation(run.result_json)
        session.add(
            AgentToolCall(
                organization_id=organization_id,
                agent_run_id=run.id,
                step_number=1,
                tool_name=str(tool.get("tool_name", "find_order_by_exact_order_number")),
                input_json=dict(tool.get("input", {"order_number": payload.order_number})),
                output_json=tool.get("output"),
                status=str(tool.get("status", "failed")),
                error_code=run.error_code,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        )
        run.finished_at = datetime.now(UTC)
    except Exception:
        run.status = "failed"
        run.error_code = "bounded_agent_execution_failed"
        run.finished_at = datetime.now(UTC)
        session.add(
            AgentToolCall(
                organization_id=organization_id,
                agent_run_id=run.id,
                step_number=1,
                tool_name="find_order_by_exact_order_number",
                input_json={"order_number": payload.order_number},
                output_json=None,
                status="failed",
                error_code=run.error_code,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        )
    finally:
        await connector.aclose()
    record_audit_event(
        session,
        action="agent.order_investigation.completed",
        actor_user_id=identity.user.id,
        organization_id=organization_id,
        resource_type="agent_run",
        resource_id=str(run.id),
        details={"status": run.status, "tool_count": 1, "read_only": True},
    )
    await session.commit()
    await session.refresh(run)
    return AgentRunRead.model_validate(run, from_attributes=True)


@router.get("/organizations/{organization_id}/agent-runs/{run_id}/checkpoints")
async def list_agent_checkpoints(
    organization_id: UUID, run_id: UUID, identity: CurrentIdentity, session: DatabaseSession
) -> list[dict[str, Any]]:
    await _member(session, identity, organization_id)
    run = await session.scalar(select(AgentRun).where(
        AgentRun.organization_id == organization_id, AgentRun.id == run_id
    ))
    if run is None:
        raise HTTPException(status_code=404, detail="Agent run not found")
    rows = await session.scalars(select(AgentCheckpoint).where(
        AgentCheckpoint.organization_id == organization_id,
        AgentCheckpoint.agent_run_id == run_id,
    ).order_by(AgentCheckpoint.node_index))
    return [{"id": row.id, "node_index": row.node_index, "node_name": row.node_name,
        "status": row.status, "state_json": row.state_json, "error_code": row.error_code,
        "started_at": row.started_at, "completed_at": row.completed_at} for row in rows.all()]


@router.get("/organizations/{organization_id}/agent-runs", response_model=list[AgentRunRead])
async def list_agent_runs(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[AgentRunRead]:
    await _member(session, identity, organization_id)
    rows = await session.scalars(
        select(AgentRun)
        .where(AgentRun.organization_id == organization_id)
        .order_by(AgentRun.started_at.desc())
        .limit(limit)
    )
    return [AgentRunRead.model_validate(row, from_attributes=True) for row in rows.all()]


@router.get("/organizations/{organization_id}/agent-runs/{run_id}/tools")
async def list_agent_tool_calls(
    organization_id: UUID, run_id: UUID, identity: CurrentIdentity, session: DatabaseSession
) -> list[dict[str, Any]]:
    await _member(session, identity, organization_id)
    run = await session.scalar(
        select(AgentRun).where(AgentRun.organization_id == organization_id, AgentRun.id == run_id)
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Agent run not found")
    rows = await session.scalars(
        select(AgentToolCall)
        .where(
            AgentToolCall.organization_id == organization_id, AgentToolCall.agent_run_id == run_id
        )
        .order_by(AgentToolCall.step_number)
    )
    return [
        {
            "id": row.id,
            "step_number": row.step_number,
            "tool_name": row.tool_name,
            "input_json": row.input_json,
            "output_json": row.output_json,
            "status": row.status,
            "error_code": row.error_code,
            "duration_ms": row.duration_ms,
        }
        for row in rows.all()
    ]


@router.get(
    "/organizations/{organization_id}/analytics/summary", response_model=AnalyticsSummaryRead
)
async def get_analytics_summary(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    days: int = Query(default=30, ge=1, le=365),
) -> AnalyticsSummaryRead:
    await _member(session, identity, organization_id)
    end = datetime.now(UTC)
    start = end - timedelta(days=days)

    async def count(model: Any, *conditions: Any) -> int:
        return int(
            await session.scalar(
                select(func.count(model.id)).where(
                    model.organization_id == organization_id, *conditions
                )
            )
            or 0
        )

    automation = {
        "conversations": await count(AIConversation, AIConversation.created_at >= start),
        "leads": await count(CRMLead, CRMLead.created_at >= start),
        "documents": await count(DocumentRecord, DocumentRecord.created_at >= start),
        "workflow_runs": await count(WorkflowRun, WorkflowRun.created_at >= start),
        "agent_runs": await count(AgentRun, AgentRun.started_at >= start),
        "failed_workflows": await count(
            WorkflowRun, WorkflowRun.status == "dead_letter", WorkflowRun.created_at >= start
        ),
    }
    integrations = {
        "configured": await count(IntegrationConnection),
        "connected": await count(
            IntegrationConnection, IntegrationConnection.status == "connected"
        ),
        "dead_letter_webhook_deliveries": await count(
            WebhookDelivery, WebhookDelivery.status == "dead_letter"
        ),
        "failed_inbound_events": await count(
            InboundWebhookEvent, InboundWebhookEvent.status == "failed"
        ),
    }
    business: dict[str, Any] | None = None
    provenance = [
        "Automation API PostgreSQL: tenant-scoped conversations, leads, documents, "
        "workflows, agents, integrations and webhook records"
    ]
    connection = await session.scalar(
        select(IntegrationConnection)
        .where(
            IntegrationConnection.organization_id == organization_id,
            IntegrationConnection.provider == "urban_threads",
            IntegrationConnection.status == "connected",
        )
        .order_by(IntegrationConnection.updated_at.desc())
    )
    if connection is not None:
        try:
            _connection, connector = await resolve_connector(
                session, organization_id=organization_id, integration_id=connection.id
            )
            try:
                business = await connector.business_analytics(start.isoformat(), end.isoformat())
            finally:
                await connector.aclose()
            provenance.append(
                "Urban Threads Business API PostgreSQL aggregates: commerce, CRM and ERP simulator"
            )
        except Exception:
            business = None
            provenance.append(
                "Urban Threads Business API was unavailable; business metrics "
                "are omitted rather than estimated"
            )
    return AnalyticsSummaryRead(
        organization_id=organization_id,
        period_start=start,
        period_end=end,
        generated_at=end,
        automation=automation,
        business=business,
        integration=integrations,
        provenance=provenance,
    )


@router.get("/organizations/{organization_id}/operations/integration-health")
async def get_integration_health(
    organization_id: UUID, identity: CurrentIdentity, session: DatabaseSession
) -> dict[str, Any]:
    await _member(session, identity, organization_id)
    connections = await session.scalars(
        select(IntegrationConnection)
        .where(IntegrationConnection.organization_id == organization_id)
        .order_by(IntegrationConnection.name)
    )
    deliveries = await session.scalars(
        select(WebhookDelivery)
        .where(WebhookDelivery.organization_id == organization_id)
        .order_by(WebhookDelivery.created_at.desc())
        .limit(50)
    )
    events = await session.scalars(
        select(InboundWebhookEvent)
        .where(InboundWebhookEvent.organization_id == organization_id)
        .order_by(InboundWebhookEvent.received_at.desc())
        .limit(50)
    )
    return {
        "integrations": [
            {
                "id": row.id,
                "name": row.name,
                "provider": row.provider,
                "status": row.status,
                "last_checked_at": row.last_checked_at,
                "last_connected_at": row.last_connected_at,
                "last_error_code": row.last_error_code,
                "version": row.version,
            }
            for row in connections.all()
        ],
        "outbound_deliveries": [
            {
                "id": row.id,
                "event_type": row.event_type,
                "status": row.status,
                "attempt_count": row.attempt_count,
                "last_status_code": row.last_status_code,
                "last_error_code": row.last_error_code,
                "created_at": row.created_at,
            }
            for row in deliveries.all()
        ],
        "inbound_events": [
            {
                "id": row.id,
                "event_type": row.event_type,
                "status": row.status,
                "attempt_count": row.attempt_count,
                "last_error_code": row.last_error_code,
                "received_at": row.received_at,
            }
            for row in events.all()
        ],
        "generated_at": datetime.now(UTC),
    }


@router.get("/organizations/{organization_id}/shipping/shipments")
async def get_shipping_shipments(
    organization_id: UUID,
    identity: CurrentIdentity,
    session: DatabaseSession,
    search: str = Query(default="", max_length=100),
) -> dict[str, Any]:
    await _member(session, identity, organization_id)
    _connection, connector = await _business_connector(session, organization_id)
    try:
        rows = await connector.list_shipments(search)
        return {"status": "connected", "shipments": rows, "generated_at": datetime.now(UTC)}
    except ConnectorError as exc:
        raise HTTPException(
            status_code=502, detail="The shipping simulator could not return shipment records"
        ) from exc
    finally:
        await connector.aclose()
