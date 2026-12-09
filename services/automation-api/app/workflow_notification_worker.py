"""Simulated notification adapter for local workflow showcase events.

No email, SMS, or third-party notification is sent by this worker. The worker
records a clearly labelled simulated outcome so the UI can demonstrate the
workflow delivery lifecycle without claiming an external side effect.
"""
from __future__ import annotations

import argparse
import asyncio
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.session import SessionLocal
from app.modules.m8_models import WorkflowAction


async def process_batch(limit: int = 100) -> int:
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    processed = 0
    async with SessionLocal() as session:
        rows = await session.scalars(
            select(WorkflowAction)
            .where(WorkflowAction.delivery_state == "pending_simulation")
            .order_by(WorkflowAction.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        for row in rows.all():
            row.delivery_attempt_count += 1
            row.delivery_state = "simulated_delivered"
            row.delivered_at = datetime.now(UTC)
            row.delivery_result_json = {
                "mode": "simulation",
                "external_delivery": False,
                "message": "Recorded in the demo only; no external notification was sent.",
            }
            processed += 1
        await session.commit()
    return processed


async def run_forever(interval_seconds: float, limit: int) -> None:
    while True:
        count = await process_batch(limit)
        if count == 0:
            await asyncio.sleep(interval_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="Record simulated workflow notification outcomes.")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--interval-seconds", type=float, default=3.0)
    args = parser.parse_args()
    if not 0.5 <= args.interval_seconds <= 300:
        parser.error("--interval-seconds must be between 0.5 and 300")
    if args.once:
        print({"simulated_delivered": asyncio.run(process_batch(args.limit))})
    else:
        try:
            asyncio.run(run_forever(args.interval_seconds, args.limit))
        except KeyboardInterrupt:
            print("Notification simulation worker stopped.")


if __name__ == "__main__":
    main()
