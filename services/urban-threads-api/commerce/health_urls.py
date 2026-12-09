from django.db import connection
from django.db.utils import OperationalError
from django.http import JsonResponse
from django.urls import path


def live(request):
    return JsonResponse({"status": "alive", "service": "urban-threads-business-api"})


def ready(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except OperationalError:
        return JsonResponse(
            {"status": "not_ready", "checks": {"database": "unavailable"}},
            status=503,
        )
    return JsonResponse({"status": "ready", "checks": {"database": "connected"}})


urlpatterns = [path("live", live), path("ready", ready)]
