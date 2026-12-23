"""Shared role helpers and object-level permissions."""

from rest_framework.permissions import BasePermission


def is_admin_user(user) -> bool:
    """Return True when the user is an authenticated system owner."""
    return bool(
        user
        and getattr(user, "is_authenticated", False)
        and (
            getattr(user, "is_superuser", False)
            or getattr(user, "is_staff", False)
            or getattr(user, "role", None) == "ADMIN"
        )
    )


class IsAdminRole(BasePermission):
    """Allow access only to system owners."""

    message = "Administrator privileges are required for this action."

    def has_permission(self, request, view) -> bool:
        return is_admin_user(request.user)


class IsOwnerOrAdmin(BasePermission):
    """Allow owners to access their object; administrators can access all."""

    message = "You do not have permission to access this resource."

    owner_field = "owner"

    def has_object_permission(self, request, view, obj) -> bool:
        if is_admin_user(request.user):
            return True
        owner = getattr(obj, self.owner_field, None)
        return owner == request.user
