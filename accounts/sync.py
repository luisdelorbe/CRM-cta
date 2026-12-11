"""Turning a verified Microsoft identity (token claims) into a CRM user.

Used by both ways of signing in: API calls with an access token, and the Django admin's
Microsoft sign-in. Roles live in Entra (assigned by IT, through groups); Django groups mirror them.
"""
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction

from audit.models import AuditLog

logger = logging.getLogger(__name__)


def crm_roles_from_claims(claims: dict) -> set[str]:
    """The Entra app roles in the token that this CRM knows about."""
    return set(claims.get("roles", [])) & set(settings.CRM_ROLES)


def _names(claims):
    first, last = claims.get("given_name"), claims.get("family_name")
    if not (first or last):
        first, _, last = claims.get("name", "").partition(" ")
    return (first or "")[:150], (last or "")[:150]


def _record_rejection_once(reason, claims, user, *, via, request=None):
    """Audit a refused sign-in, once per token: an API client retries the same token on every call."""
    key = f"sign-in-rejected:{claims.get('oid')}:{reason}:{claims.get('iat')}"
    if cache.add(key, True, timeout=3600):
        AuditLog.record(
            AuditLog.Action.SIGN_IN_REJECTED, target=user, actor=user, request=request,
            reason=reason, via=via, email=claims.get("preferred_username", ""),
        )
    logger.warning("Refused sign-in (%s) for %s via %s", reason, claims.get("preferred_username"), via)


@transaction.atomic
def _apply_roles(user, roles):
    old_roles = set(user.groups.filter(name__in=settings.CRM_ROLES).values_list("name", flat=True))
    if old_roles != roles:
        groups = [Group.objects.get_or_create(name=name)[0] for name in sorted(roles)]
        user.groups.set(groups)
        AuditLog.record(
            AuditLog.Action.ROLES_CHANGED, target=user, actor=None,
            changes={"roles": [sorted(old_roles), sorted(roles)]},
        )
    user.crm_roles = roles


def user_from_claims(claims: dict, *, via: str, request=None):
    """Create or refresh the user from verified token claims.

    Raises PermissionDenied if the person has no CRM role or their CRM account is disabled.
    Only writes to the database when something actually changed.
    """
    roles = crm_roles_from_claims(claims)
    user = _find_user(claims["oid"])

    # Refusals are handled outside the transaction below, so that raising doesn't roll back
    # the clean-up and the audit entry they write.
    if not roles:
        if user is not None:  # roles were taken away in Entra: don't leave stale ones behind
            with transaction.atomic():
                _apply_roles(user, set())
                if user.is_staff or user.is_superuser:
                    user.is_staff = user.is_superuser = False
                    user.save(update_fields=["is_staff", "is_superuser"])
        _record_rejection_once("no_crm_role", claims, user, via=via, request=request)
        raise PermissionDenied("No CRM role is assigned to your account. Ask IT to add you to a CRM group.")

    if user is not None and not user.is_active:
        _record_rejection_once("disabled", claims, user, via=via, request=request)
        raise PermissionDenied("This CRM account is disabled.")

    first, last = _names(claims)
    is_admin = "Admin" in roles
    values = {
        "first_name": first,
        "last_name": last,
        "email": (claims.get("email") or claims.get("preferred_username") or "").lower(),
        "is_staff": is_admin,  # the Entra Admin role is what opens the Django admin
        "is_superuser": is_admin,
    }
    try:
        return _save_user(user, claims, values, roles)
    except IntegrityError:
        # A parallel request for the same person got there first (a frontend often fires
        # several calls right after sign-in): use the user it created.
        user = _find_user(claims["oid"])
        if user is None:
            raise
        return _save_user(user, claims, values, roles)


def _find_user(oid):
    return get_user_model().objects.filter(entra_oid=oid).first()


def _save_user(user, claims, values, roles):
    with transaction.atomic():
        if user is None:
            user = get_user_model()(entra_oid=claims["oid"], username=str(claims["oid"]), **values)
            user.set_unusable_password()
            user.save()
        else:
            changed = [field for field, value in values.items() if getattr(user, field) != value]
            if changed:
                for field in changed:
                    setattr(user, field, values[field])
                user.save(update_fields=changed)
        _apply_roles(user, roles)
    return user
