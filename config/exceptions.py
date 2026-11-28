"""Custom DRF exception handling ensuring uniform error responses."""

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler as drf_exception_handler


class ConflictError(APIException):
    """HTTP 409 Conflict exception for domain state conflicts."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "Operation conflicts with current state."
    default_code = "conflict"


def _flatten_messages(value) -> list[str]:
    if isinstance(value, list):
        messages: list[str] = []
        for item in value:
            messages.extend(_flatten_messages(item))
        return messages
    if isinstance(value, dict):
        messages = []
        for sub_key, sub_val in value.items():
            for msg in _flatten_messages(sub_val):
                messages.append(f"{sub_key}: {msg}")
        return messages
    return [str(value)]


def _collect_codes(codes) -> list[str]:
    if isinstance(codes, str):
        return [codes]
    if isinstance(codes, list):
        found: list[str] = []
        for item in codes:
            found.extend(_collect_codes(item))
        return found
    if isinstance(codes, dict):
        found = []
        for val in codes.values():
            found.extend(_collect_codes(val))
        return found
    return []


def _resolve_error_code(exc: Exception, data) -> str:
    if isinstance(exc, Http404):
        return "not_found"
    if isinstance(exc, DjangoPermissionDenied):
        return "permission_denied"
    if isinstance(data, dict) and isinstance(data.get("code"), str) and data["code"]:
        return data["code"]

    if hasattr(exc, "get_codes"):
        leaf_codes = _collect_codes(exc.get_codes())
        unique_codes = set(leaf_codes)
        if len(unique_codes) == 1:
            only_code = next(iter(unique_codes))
            if isinstance(exc, ValidationError) and only_code == "invalid":
                return "validation_error"
            return only_code
        if isinstance(exc, ValidationError):
            return "validation_error"

    default_code = getattr(exc, "default_code", "error")
    return str(default_code) if default_code else "error"


def custom_exception_handler(exc, context):
    """Normalize every DRF error into {"detail", "code", "field_errors"}."""
    if isinstance(exc, DjangoValidationError):
        if hasattr(exc, "message_dict"):
            exc = ValidationError(exc.message_dict)
        else:
            exc = ValidationError(exc.messages)

    response = drf_exception_handler(exc, context)
    if response is None:
        return None

    code = _resolve_error_code(exc, response.data)
    field_errors: dict[str, list[str]] = {}
    detail = "Request failed."

    if isinstance(exc, ValidationError):
        if isinstance(response.data, dict):
            non_field_key = api_settings.NON_FIELD_ERRORS_KEY
            non_field_messages: list[str] = []
            for key, value in response.data.items():
                messages = _flatten_messages(value)
                if key == non_field_key:
                    non_field_messages.extend(messages)
                else:
                    field_errors[str(key)] = messages
            if non_field_messages:
                detail = non_field_messages[0]
            elif field_errors:
                detail = next(iter(field_errors.values()))[0]
            else:
                detail = "Validation failed."
        elif isinstance(response.data, list):
            messages = _flatten_messages(response.data)
            detail = messages[0] if messages else "Validation failed."
        else:
            detail = str(response.data)
    elif isinstance(response.data, dict):
        detail = str(response.data.get("detail", getattr(exc, "detail", "Request failed.")))
    elif isinstance(response.data, list):
        messages = _flatten_messages(response.data)
        detail = messages[0] if messages else "Request failed."
    else:
        detail = str(response.data)

    response.data = {
        "detail": detail,
        "code": code,
        "field_errors": field_errors,
    }
    return response
