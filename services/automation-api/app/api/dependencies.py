
from typing import cast

from fastapi import Request

from app.modules.urban_threads_client import UrbanThreadsClient


def get_urban_threads_client(request: Request) -> UrbanThreadsClient:
    """Return the application-scoped Urban Threads HTTP client."""

    client = request.app.state.urban_threads_client

    return cast(UrbanThreadsClient, client)
