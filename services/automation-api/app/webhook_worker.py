"""Worker for the durable webhook inbox and outbox.

Run one batch with --once, or run continuously under a process supervisor.
"""
import argparse
import asyncio

from app.db.session import SessionLocal
from app.modules.webhook_service import deliver_due_webhooks, process_inbound_inbox


async def run_once(limit: int) -> dict[str, object]:
    async with SessionLocal() as session:
        inbox = await process_inbound_inbox(session, limit=limit)
    deliveries = await deliver_due_webhooks(SessionLocal, limit=limit)
    return {"inbound_processed": inbox, "outbound": deliveries}


async def run_forever(limit: int, interval_seconds: float) -> None:
    while True:
        print(await run_once(limit))
        await asyncio.sleep(interval_seconds)


def main() -> None:
    parser = argparse.ArgumentParser(description="Process the platform webhook inbox and outbox.")
    parser.add_argument("--once", action="store_true", help="Process one batch and exit.")
    parser.add_argument("--limit", type=int, default=50)
    parser.add_argument("--interval-seconds", type=float, default=5.0)
    args = parser.parse_args()
    if not 1 <= args.limit <= 500:
        parser.error("--limit must be between 1 and 500")
    if not 0.5 <= args.interval_seconds <= 300:
        parser.error("--interval-seconds must be between 0.5 and 300")
    if args.once:
        print(asyncio.run(run_once(args.limit)))
    else:
        try:
            asyncio.run(run_forever(args.limit, args.interval_seconds))
        except KeyboardInterrupt:
            print("Webhook worker stopped.")


if __name__ == "__main__":
    main()
