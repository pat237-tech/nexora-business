from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler, set_rollback

from .context import TenantContextError, TransactionRequiredError


class TenantSuspended(APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "tenant_suspended"
    default_detail = "L'accès de cette entreprise est suspendu : consultation et export uniquement."


class NoActiveTenant(APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "no_active_tenant"
    default_detail = "Aucune entreprise active pour cette session."


def nexora_exception_handler(exc, context):
    if isinstance(exc, (TenantContextError, PermissionError)):
        set_rollback()
        return Response({"error": "forbidden", "detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
    if isinstance(exc, TransactionRequiredError):
        set_rollback()
        return Response({"error": "server_error", "detail": "Erreur interne."}, status=500)
    response = exception_handler(exc, context)
    if response is not None and isinstance(response.data, dict) and "error" not in response.data:
        code = getattr(exc, "default_code", None) or getattr(getattr(exc, "detail", None), "code", None)
        codes = exc.get_codes() if hasattr(exc, "get_codes") else None
        if isinstance(codes, str):
            code = codes
        response.data = {"error": code or "error", **response.data}
    return response
