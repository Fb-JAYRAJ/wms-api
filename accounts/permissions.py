"""Role-based DRF permission classes."""

from rest_framework.permissions import BasePermission

from accounts.models import User


def _has_active_role(request, allowed_roles: tuple[str, ...]) -> bool:
    user = getattr(request, "user", None)
    return bool(
        user
        and user.is_authenticated
        and user.is_active
        and getattr(user, "role", None) in allowed_roles
    )


class IsAdminRole(BasePermission):
    """Allow access only to active users with the admin role."""

    message = "Admin role required."

    def has_permission(self, request, view) -> bool:
        return _has_active_role(request, (User.Role.ADMIN,))


class IsAuditorOrAdmin(BasePermission):
    """Allow access only to active users with the auditor or admin role."""

    message = "Auditor or admin role required."

    def has_permission(self, request, view) -> bool:
        return _has_active_role(request, (User.Role.AUDITOR, User.Role.ADMIN))


class IsTechnicianOrAdmin(BasePermission):
    """Allow access only to active users with the technician or admin role."""

    message = "Technician or admin role required."

    def has_permission(self, request, view) -> bool:
        return _has_active_role(request, (User.Role.TECHNICIAN, User.Role.ADMIN))
