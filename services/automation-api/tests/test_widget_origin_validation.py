import pytest
from starlette.requests import Request

from app.api.ai import validate_widget_request_origin
from app.modules.ai_service import AIOriginError


ALLOWED_ORIGINS = [
    "http://localhost:3001",
    "http://localhost:5173",
]


def make_request(
    iframe_origin: str | None,
    host_origin: str | None,
) -> Request:
    headers: list[tuple[bytes, bytes]] = []

    if iframe_origin:
        headers.append(
            (b"origin", iframe_origin.encode("ascii"))
        )

    if host_origin:
        headers.append(
            (
                b"x-widget-host-origin",
                host_origin.encode("ascii"),
            )
        )

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/widget/test/sessions",
            "headers": headers,
        }
    )


def test_accepts_approved_iframe_and_storefront_origins() -> None:
    request = make_request(
        "http://localhost:5173",
        "http://localhost:3001",
    )

    validate_widget_request_origin(
        request,
        ALLOWED_ORIGINS,
    )


def test_rejects_missing_host_origin() -> None:
    request = make_request(
        "http://localhost:5173",
        None,
    )

    with pytest.raises(AIOriginError):
        validate_widget_request_origin(
            request,
            ALLOWED_ORIGINS,
        )


def test_rejects_unapproved_storefront_origin() -> None:
    request = make_request(
        "http://localhost:5173",
        "http://evil.example.com",
    )

    with pytest.raises(AIOriginError):
        validate_widget_request_origin(
            request,
            ALLOWED_ORIGINS,
        )


def test_rejects_unapproved_iframe_origin() -> None:
    request = make_request(
        "http://evil.example.com",
        "http://localhost:3001",
    )

    with pytest.raises(AIOriginError):
        validate_widget_request_origin(
            request,
            ALLOWED_ORIGINS,
        )