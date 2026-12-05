"""Resolve a tenant integration into its registered connector implementation."""
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.connectors import CustomRestConnector, IntegrationConnector, UrbanThreadsConnector
from app.modules.integration_service import (
    IntegrationNotFound,
    IntegrationNotReady,
    get_integration,
    get_integration_credentials,
    validate_base_url,
    validate_provider_config,
    prepare_integration_capacity,
)


_CONNECTORS: dict[str, type[Any]] = {
    "urban_threads": UrbanThreadsConnector,
    "custom_rest": CustomRestConnector,
}


def register_connector(provider: str, implementation: type[Any]) -> None:
    """Register a provider adapter during application startup or plugin setup."""
    normalized = provider.strip().lower()
    if not normalized or normalized in _CONNECTORS:
        raise ValueError("Provider name is empty or already registered.")
    _CONNECTORS[normalized] = implementation


async def resolve_connector(
    session: AsyncSession, *, organization_id: UUID, integration_id: UUID,
    transport: Any = None, allow_unverified: bool = False,
) -> tuple[Any, IntegrationConnector]:
    connection = await get_integration(
        session, organization_id=organization_id, integration_id=integration_id
    )
    validate_base_url(connection.base_url)
    validate_provider_config(connection.provider, connection.config_json)
    if connection.status == "disabled":
        raise IntegrationNotFound("Integration is disabled.")
    await prepare_integration_capacity(
        session, organization_id, additional=0, lock_organization=False
    )
    if connection.status != "connected" and not allow_unverified:
        raise IntegrationNotReady(
            "Run a successful connection test before using this integration."
        )
    implementation = _CONNECTORS.get(connection.provider)
    if implementation is None:
        raise IntegrationNotFound("Integration provider is not registered.")
    credentials = await get_integration_credentials(connection, organization_id=organization_id)
    connector = implementation(connection, credentials, transport=transport)
    return connection, connector
