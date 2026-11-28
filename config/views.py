"""Core API endpoints and JSON error fallbacks."""

from django.db import DatabaseError, connection
from django.http import JsonResponse
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health_check(request):
    """Unauthenticated readiness endpoint returning database health as JSON."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return Response(
            {"status": "error", "database": "unavailable"},
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return Response({"status": "ok", "database": "ok"}, status=status.HTTP_200_OK)


def json_404(request, exception=None):
    """Return contract-compliant 404 JSON when no URL matches."""
    return JsonResponse(
        {"detail": "Not found.", "code": "not_found", "field_errors": {}},
        status=404,
    )


def json_500(request):
    """Return contract-compliant 500 JSON on unhandled server errors."""
    return JsonResponse(
        {"detail": "Internal server error.", "code": "server_error", "field_errors": {}},
        status=500,
    )
