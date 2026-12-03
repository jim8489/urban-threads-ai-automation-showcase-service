import secrets

from django.conf import settings
from rest_framework.permissions import BasePermission


class HasServiceToken(BasePermission):
    """Require a backend-only shared token for private service endpoints."""

    def has_permission(self, request, view) -> bool:
        expected = settings.AUTOMATION_SERVICE_TOKEN
        supplied = request.headers.get("X-Service-Token", "")
        return bool(expected and secrets.compare_digest(expected, supplied))
