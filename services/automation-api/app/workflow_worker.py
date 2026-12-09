"""Run queued deterministic workflow jobs from the Automation API database.

Development command: python -m app.workflow_worker
For deployment, run a separately scaled worker process; never run arbitrary code from DB rows.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select

from app.db.session import SessionLocal
from app.modules.m8_models import WorkflowRun
from app.modules.workflow_service import process_workflow_run

logger = logging.getLogger("urban_threads.workflow_worker")


async def process_one() -> bool:
    async with SessionLocal() as session:
        row = await session.scalar(
            select(WorkflowRun)
            .where(
                WorkflowRun.status.in_(["queued", "retry_wait"]),
                WorkflowRun.next_attempt_at <= datetime.now(UTC),
                or_(
                    WorkflowRun.locked_until.is_(None), WorkflowRun.locked_until < datetime.now(UTC)
                ),
            )
            .order_by(WorkflowRun.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
        if row is None:
            return False
        row.locked_until = datetime.now(UTC) + timedelta(seconds=90)
        await session.commit()
        try:
            await process_workflow_run(session, row)
            row.locked_until = None
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("Workflow run %s failed safely", row.id)
            async with SessionLocal() as retry_session:
                current = await retry_session.get(WorkflowRun, row.id)
                if current is not None and current.status in {"queued", "retry_wait", "running"}:
                    current.attempt_count += 1
                    cycle_attempts = current.attempt_count - current.retry_generation
                    current.status = "dead_letter" if cycle_attempts >= 3 else "retry_wait"
                    current.last_error_code = "workflow_step_failed"
                    current.next_attempt_at = datetime.now(UTC) + timedelta(
                        seconds=min(300, 15 * current.attempt_count)
                    )
                    current.locked_until = None
                    if current.status == "dead_letter":
                        current.finished_at = datetime.now(UTC)
                    await retry_session.commit()
        return True


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    while True:
        did_work = await process_one()
        if not did_work:
            await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(main())
