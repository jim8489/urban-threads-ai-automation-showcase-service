"""Deterministic, versioned and durable workflow execution primitives."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.m8_models import (
    WorkflowAction,
    WorkflowDefinition,
    WorkflowRun,
    WorkflowStepExecution,
)

WORKFLOW_CATALOG: tuple[dict[str, Any], ...] = (
    {
        "slug": "new-order-follow-up",
        "name": "New order follow-up",
        "trigger_event": "order.created",
        "steps": ["validate_order_event", "create_internal_follow_up", "complete"],
    },
    {
        "slug": "low-stock-alert",
        "name": "Low stock alert",
        "trigger_event": "inventory.low_stock",
        "steps": ["validate_inventory_event", "create_internal_reorder_alert", "complete"],
    },
    {
        "slug": "delayed-shipment-escalation",
        "name": "Delayed shipment escalation",
        "trigger_event": "shipment.delayed",
        "steps": ["validate_shipment_event", "create_internal_escalation", "complete"],
    },
    {
        "slug": "supplier-invoice-review",
        "name": "Supplier invoice review",
        "trigger_event": "invoice.received",
        "steps": ["validate_invoice_reference", "create_internal_review_task", "complete"],
    },
    {
        "slug": "purchase-order-created",
        "name": "Purchase order created",
        "trigger_event": "purchase_order.created",
        "steps": [
            "validate_purchase_order_event",
            "create_internal_purchase_order_task",
            "complete",
        ],
    },
)


class WorkflowInputError(ValueError):
    """Event payload failed a workflow's deterministic input contract."""


async def ensure_workflow_catalog(session: AsyncSession) -> list[WorkflowDefinition]:
    rows: list[WorkflowDefinition] = []
    for item in WORKFLOW_CATALOG:
        row = await session.scalar(
            select(WorkflowDefinition).where(
                WorkflowDefinition.slug == item["slug"],
                WorkflowDefinition.version == 1,
            )
        )
        if row is None:
            row = WorkflowDefinition(
                slug=item["slug"],
                name=item["name"],
                version=1,
                trigger_event=item["trigger_event"],
                is_active=True,
                steps_json=[
                    {"key": key, "timeout_seconds": 10, "retryable": False} for key in item["steps"]
                ],
            )
            session.add(row)
        rows.append(row)
    await session.flush()
    return rows


def _required_string(payload: dict[str, Any], key: str, *, max_length: int = 120) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > max_length:
        raise WorkflowInputError(f"invalid_{key}")
    return value.strip()


def validate_workflow_payload(slug: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Reduce public or webhook input to a typed, bounded per-workflow contract."""
    contracts: dict[str, tuple[str, set[str], set[str]]] = {
        "new-order-follow-up": (
            "order.created",
            {"order_number", "total", "currency"},
            {"order_number", "total", "currency"},
        ),
        "low-stock-alert": (
            "inventory.low_stock",
            {"product_name", "available_quantity", "reorder_level"},
            {"product_name", "available_quantity"},
        ),
        "delayed-shipment-escalation": (
            "shipment.delayed",
            {"order_number", "delay_days"},
            {"order_number", "delay_days"},
        ),
        "supplier-invoice-review": ("invoice.received", {"document_id"}, {"document_id"}),
        "purchase-order-created": (
            "purchase_order.created",
            {"purchase_order_number", "supplier", "total", "currency"},
            {"purchase_order_number", "supplier", "total", "currency"},
        ),
    }
    contract = contracts.get(slug)
    if contract is None:
        raise WorkflowInputError("workflow_contract_not_allowlisted")
    expected_event, allowed, required = contract
    if not isinstance(payload, dict) or set(payload) - (allowed | {"event_type"}):
        raise WorkflowInputError("workflow_payload_contains_unexpected_fields")
    event_type = payload.get("event_type", expected_event)
    if event_type != expected_event:
        raise WorkflowInputError("workflow_event_type_mismatch")
    if not required.issubset(payload):
        raise WorkflowInputError("workflow_payload_missing_required_fields")
    clean: dict[str, Any] = {"event_type": expected_event}
    if "order_number" in allowed:
        order = _required_string(payload, "order_number", max_length=32)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,31}", order):
            raise WorkflowInputError("invalid_order_number")
        clean["order_number"] = order
    if "total" in allowed:
        try:
            amount = Decimal(str(payload["total"]))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise WorkflowInputError("invalid_total") from exc
        if not amount.is_finite() or amount < 0 or amount > Decimal("1000000000"):
            raise WorkflowInputError("invalid_total")
        clean["total"] = format(amount.quantize(Decimal("0.01")), "f")
    if "currency" in allowed:
        currency = _required_string(payload, "currency", max_length=3).upper()
        if not re.fullmatch(r"[A-Z]{3}", currency):
            raise WorkflowInputError("invalid_currency")
        clean["currency"] = currency
    if "product_name" in allowed:
        clean["product_name"] = _required_string(payload, "product_name", max_length=180)
    for key in ("available_quantity", "reorder_level"):
        if key in allowed and key in payload:
            value = payload[key]
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 1_000_000:
                raise WorkflowInputError(f"invalid_{key}")
            clean[key] = value
    if "delay_days" in allowed:
        value = payload["delay_days"]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 365:
            raise WorkflowInputError("invalid_delay_days")
        clean["delay_days"] = value
    if "document_id" in allowed:
        document_id = _required_string(payload, "document_id", max_length=36)
        try:
            UUID(document_id)
        except ValueError as exc:
            raise WorkflowInputError("invalid_document_id") from exc
        clean["document_id"] = document_id
    if "purchase_order_number" in allowed:
        po_number = _required_string(payload, "purchase_order_number", max_length=80)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/_-]{1,79}", po_number):
            raise WorkflowInputError("invalid_purchase_order_number")
        clean["purchase_order_number"] = po_number
        clean["supplier"] = _required_string(payload, "supplier", max_length=160)
    if len(json.dumps(clean, separators=(",", ":"), ensure_ascii=False)) > 8192:
        raise WorkflowInputError("workflow_payload_too_large")
    return clean


def _execute_step(
    step_key: str, payload: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    """Execute one explicit allowlisted step; never evaluates user code or URLs."""
    if step_key == "validate_order_event":
        number = _required_string(payload, "order_number", max_length=32)
        try:
            amount = Decimal(str(payload.get("total")))
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise WorkflowInputError("invalid_total") from exc
        if not amount.is_finite() or amount < 0 or amount > Decimal("1000000000"):
            raise WorkflowInputError("invalid_total")
        return {"order_number": number, "total": format(amount, "f"), "validated": True}, None
    if step_key == "validate_inventory_event":
        product = _required_string(payload, "product_name", max_length=180)
        quantity = payload.get("available_quantity")
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
            raise WorkflowInputError("invalid_available_quantity")
        threshold = payload.get("reorder_level", 5)
        if isinstance(threshold, bool) or not isinstance(threshold, int) or threshold < 0:
            raise WorkflowInputError("invalid_reorder_level")
        if quantity > threshold:
            raise WorkflowInputError("stock_is_not_below_reorder_level")
        return {
            "product_name": product,
            "available_quantity": quantity,
            "reorder_level": threshold,
            "validated": True,
        }, None
    if step_key == "validate_shipment_event":
        order = _required_string(payload, "order_number", max_length=32)
        delay = payload.get("delay_days")
        if isinstance(delay, bool) or not isinstance(delay, int) or delay < 1 or delay > 365:
            raise WorkflowInputError("invalid_delay_days")
        return {"order_number": order, "delay_days": delay, "validated": True}, None
    if step_key == "validate_invoice_reference":
        document = _required_string(payload, "document_id", max_length=36)
        return {"document_id": document, "validated": True}, None
    if step_key == "validate_purchase_order_event":
        po_number = _required_string(payload, "purchase_order_number", max_length=80)
        supplier = _required_string(payload, "supplier", max_length=160)
        amount = Decimal(str(payload.get("total")))
        if not amount.is_finite() or amount < 0 or amount > Decimal("1000000000"):
            raise WorkflowInputError("invalid_purchase_order_total")
        return {
            "purchase_order_number": po_number,
            "supplier": supplier,
            "total": format(amount, "f"),
            "validated": True,
        }, None
    if step_key in {
        "create_internal_follow_up",
        "create_internal_reorder_alert",
        "create_internal_escalation",
        "create_internal_review_task",
        "create_internal_purchase_order_task",
    }:
        titles = {
            "create_internal_follow_up": ("order_follow_up", "New order follow-up"),
            "create_internal_reorder_alert": (
                "low_stock_alert",
                "Low stock requires replenishment review",
            ),
            "create_internal_escalation": (
                "shipment_delay",
                "Delayed shipment requires operator review",
            ),
            "create_internal_review_task": ("invoice_review", "Supplier invoice requires review"),
            "create_internal_purchase_order_task": (
                "purchase_order_created", "Purchase order ready for receiving"
            ),
        }
        action_type, title = titles[step_key]
        safe_payload = {
            key: value
            for key, value in payload.items()
            if key
            in {
                "order_number",
                "product_name",
                "available_quantity",
                "reorder_level",
                "delay_days",
                "document_id",
                "total",
                "currency",
                "purchase_order_number",
                "supplier",
            }
        }
        return {
            "action_type": action_type,
            "title": title,
            "delivery_state": "pending_simulation",
        }, {"action_type": action_type, "title": title, "payload": safe_payload}
    if step_key == "complete":
        return {"completed": True}, None
    raise WorkflowInputError("workflow_step_not_allowlisted")


async def create_workflow_run(
    session: AsyncSession,
    *,
    organization_id: UUID,
    definition: WorkflowDefinition,
    actor_user_id: UUID | None,
    idempotency_key: str,
    event_payload: dict[str, Any],
) -> tuple[WorkflowRun, bool]:
    event_payload = validate_workflow_payload(definition.slug, event_payload)
    existing = await session.scalar(
        select(WorkflowRun).where(
            WorkflowRun.organization_id == organization_id,
            WorkflowRun.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        if existing.event_payload != event_payload or existing.definition_id != definition.id:
            raise WorkflowInputError("idempotency_conflict")
        return existing, True
    row = WorkflowRun(
        organization_id=organization_id,
        definition_id=definition.id,
        triggered_by_user_id=actor_user_id,
        idempotency_key=idempotency_key,
        event_payload=event_payload,
        status="queued",
        attempt_count=0,
        next_attempt_at=datetime.now(UTC),
    )
    session.add(row)
    await session.flush()
    return row, False


async def process_workflow_run(
    session: AsyncSession, run: WorkflowRun, *, max_attempts: int = 3
) -> WorkflowRun:
    if run.status not in {"queued", "retry_wait"}:
        return run
    now = datetime.now(UTC)
    if run.next_attempt_at and run.next_attempt_at > now:
        return run
    run.status = "running"
    run.attempt_count += 1
    run.started_at = run.started_at or now
    await session.flush()
    definition = await session.get(WorkflowDefinition, run.definition_id)
    if definition is None:
        run.status = "dead_letter"
        run.last_error_code = "workflow_definition_missing"
        run.finished_at = now
        await session.flush()
        return run
    try:
        for step in definition.steps_json:
            step_key = str(step.get("key", ""))
            started = datetime.now(UTC)
            output, action = _execute_step(step_key, run.event_payload)
            step_row = WorkflowStepExecution(
                organization_id=run.organization_id,
                run_id=run.id,
                step_key=step_key,
                attempt=run.attempt_count,
                status="succeeded",
                input_json={"event_keys": sorted(run.event_payload.keys())},
                output_json=output,
                started_at=started,
                finished_at=datetime.now(UTC),
            )
            session.add(step_row)
            if action is not None:
                existing_action = await session.scalar(
                    select(WorkflowAction.id).where(
                        WorkflowAction.workflow_run_id == run.id,
                        WorkflowAction.action_type == str(action["action_type"]),
                    )
                )
                if existing_action is None:
                    session.add(
                        WorkflowAction(
                            organization_id=run.organization_id,
                            workflow_run_id=run.id,
                            action_type=str(action["action_type"]),
                            title=str(action["title"]),
                            payload_json=dict(action["payload"]),
                            delivery_state="pending_simulation",
                        )
                    )
            await session.flush()
        run.status = "succeeded"
        run.result_json = {
            "steps_completed": len(definition.steps_json),
            "side_effects": "internal_records_only",
        }
        run.last_error_code = None
        run.finished_at = datetime.now(UTC)
    except WorkflowInputError as exc:
        run.last_error_code = str(exc)
        run.status = "dead_letter"
        run.finished_at = datetime.now(UTC)
        session.add(
            WorkflowStepExecution(
                organization_id=run.organization_id,
                run_id=run.id,
                step_key=step_key,
                attempt=run.attempt_count,
                status="failed",
                input_json={"event_keys": sorted(run.event_payload.keys())},
                output_json=None,
                error_code=str(exc),
                finished_at=datetime.now(UTC),
            )
        )
        # Deterministic input failures are terminal: retrying the same immutable
        # event cannot repair it. Persist the successful prefix and failed step.
        await session.flush()
        return run
    await session.flush()
    return run
