
import asyncio

from app.db.session import SessionLocal, engine
from app.modules.maintenance_service import cleanup_auth_artifacts


async def main() -> None:
    """Run the authentication-artifact cleanup job."""

    try:
        async with SessionLocal() as session:
            counts = await cleanup_auth_artifacts(
                session,
                retention_days=30,
            )

        print("Authentication maintenance completed.")

        for name, count in counts.items():
            print(f"{name}: {count}")

    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
