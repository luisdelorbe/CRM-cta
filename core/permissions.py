"""API permission classes. Record visibility itself lives in core.models (OwnedQuerySet)."""
from rest_framework.permissions import SAFE_METHODS, BasePermission


def role_required(*roles):
    """A DRF permission class allowing users with at least one of the roles (Admin always passes).

    Usage:
        class DealViewSet(OwnedRecordViewSet):
            permission_classes = [IsAuthenticated, role_required("Sales")]
    """

    class RoleRequired(BasePermission):
        message = f"This needs one of these CRM roles: {', '.join(roles)}."

        def has_permission(self, request, view):
            return bool(request.user and request.user.is_authenticated and request.user.has_role(*roles))

    RoleRequired.__name__ = f"RoleRequired({', '.join(roles)})"
    return RoleRequired


class IsCrmAdmin(BasePermission):
    message = "Only CRM Admins can do this."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_crm_admin)


class AdminWriteOtherwiseRead(BasePermission):
    """Any signed-in user can read; only Admins can change."""

    message = IsCrmAdmin.message

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        return request.method in SAFE_METHODS or request.user.is_crm_admin


class RecordPermission(BasePermission):
    """Owner, team lead or Admin can change a record; read-only roles never can.

    Reading is decided by the queryset (visible_to), so an invisible record is a 404, not a 403.
    """

    message = "Only the record's owner, its team lead or an Admin can change it."

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        if not request.user.can_write:
            self.message = "Your CRM role is read-only."
            return False
        return True

    def has_object_permission(self, request, view, obj):
        return request.method in SAFE_METHODS or obj.can_be_changed_by(request.user)
