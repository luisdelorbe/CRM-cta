import logging
from datetime import datetime, timezone as dt_timezone

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header

from audit.models import AuditLog

from . import sync, tokens

logger = logging.getLogger(__name__)


class SignInUnavailable(exceptions.APIException):
    status_code = 503
    default_detail = "Sign-in can't be checked right now. Please try again in a minute."
    default_code = "sign_in_unavailable"


class EntraTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <Entra access token>` on every API call.

    The user is created on their first call and their name, email and roles are refreshed from
    every token, so a role removed in Entra stops working when the frontend's token expires
    (about an hour), and unticking *Active* in the admin stops the next call.
    """

    def authenticate(self, request):
        header = get_authorization_header(request).split()
        if not header or header[0].lower() != b"bearer":
            return None
        if len(header) != 2:
            raise exceptions.AuthenticationFailed("Malformed Authorization header.")
        try:
            raw = header[1].decode("ascii")
        except UnicodeError:
            raise exceptions.AuthenticationFailed("Malformed access token.")

        try:
            claims = tokens.validate_access_token(raw)
        except tokens.KeysUnavailable as exc:
            logger.error("Can't fetch Entra signing keys: %s", exc)
            raise SignInUnavailable()
        except tokens.InvalidToken as exc:
            logger.info("Rejected access token: %s", exc)
            raise exceptions.AuthenticationFailed("Invalid or expired access token.")

        try:
            user = sync.user_from_claims(claims, via="api", request=request._request)
        except DjangoPermissionDenied as exc:
            raise exceptions.PermissionDenied(str(exc))

        self._record_sign_in(request, user, claims)
        return user, claims

    def authenticate_header(self, request):
        return 'Bearer realm="crm"'

    @staticmethod
    def _record_sign_in(request, user, claims):
        """One sign_in entry per token (roughly hourly per person), not one per API call."""
        issued_at = datetime.fromtimestamp(claims["iat"], tz=dt_timezone.utc)
        if user.last_login is None or user.last_login < issued_at:
            user.last_login = timezone.now()
            user.save(update_fields=["last_login"])
            AuditLog.record(
                AuditLog.Action.SIGN_IN, actor=user, request=request._request,
                via="api", client_app=claims.get("azp", ""),
            )
