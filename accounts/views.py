"""Microsoft sign-in for the Django admin (/admin/). Only users with the Entra Admin role get in.

The frontend doesn't use these views: it signs people in itself (MSAL.js) and sends access
tokens to the API.
"""
import logging
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import login, logout
from django.core.exceptions import BadRequest, PermissionDenied
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_GET, require_POST

from audit.models import AuditLog

from . import entra, sync

logger = logging.getLogger(__name__)

FLOW_KEY = "entra_auth_flow"
NEXT_KEY = "entra_next_url"


def _safe_next(request, url):
    """Only allow redirects back into this site (blocks //evil.com and similar)."""
    if url and url_has_allowed_host_and_scheme(url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return url
    return settings.LOGIN_REDIRECT_URL


def _failed(request, message, status):
    return render(request, "accounts/sign_in_failed.html", {"reason": message}, status=status)


@require_GET
def login_view(request):
    """Step 1: send the person to Microsoft's sign-in page."""
    if not settings.ENTRA_CLIENT_SECRET:
        return _failed(request, "Admin sign-in isn't configured on this server (ENTRA_CLIENT_SECRET is empty).", 503)
    # MSAL generates the state, nonce and PKCE values and keeps them in `flow`.
    flow = entra.get_msal_app().initiate_auth_code_flow(settings.ENTRA_SCOPES, redirect_uri=settings.ENTRA_REDIRECT_URI)
    request.session[FLOW_KEY] = flow
    request.session[NEXT_KEY] = _safe_next(request, request.GET.get("next"))
    return redirect(flow["auth_uri"])


@require_GET
def callback_view(request):
    """Step 2: Microsoft sends the person back here with a one-time code."""
    flow = request.session.pop(FLOW_KEY, None)
    if not flow:
        # Don't bounce back to Microsoft: if the session cookie isn't coming back
        # (blocked cookies, HTTP vs HTTPS), that would loop forever.
        return _failed(request, "Your sign-in session was lost. Check that cookies are allowed, then try again.", 400)

    try:
        # Checks state (CSRF), sends the PKCE verifier, validates the ID token.
        result = entra.get_msal_app().acquire_token_by_auth_code_flow(flow, request.GET.dict())
    except ValueError:
        raise BadRequest("Sign-in could not be verified. Please try again.")

    if "error" in result:
        logger.warning("Entra sign-in failed: %s %s", result.get("error"), result.get("error_description"))
        return _failed(request, f"Microsoft returned: {result.get('error')}", 401)

    claims = result["id_token_claims"]
    if str(claims.get("tid", "")).lower() != settings.ENTRA_TENANT_ID:
        logger.warning("Rejected sign-in from another tenant: %s", claims.get("tid"))
        AuditLog.record(AuditLog.Action.SIGN_IN_REJECTED, actor=None, reason="other_tenant", via="admin",
                        email=claims.get("preferred_username", ""))
        raise PermissionDenied("Only company accounts can sign in.")

    try:
        user = sync.user_from_claims(claims, via="admin", request=request)
    except PermissionDenied as exc:
        return render(request, "accounts/no_role.html", {"reason": str(exc)}, status=403)

    if not user.is_staff:
        AuditLog.record(AuditLog.Action.SIGN_IN_REJECTED, target=user, actor=user, reason="not_admin", via="admin")
        return render(request, "accounts/no_role.html",
                      {"reason": "The CRM admin site is only for people with the Admin role."}, status=403)

    next_url = request.session.pop(NEXT_KEY, settings.LOGIN_REDIRECT_URL)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")  # also rotates the session id
    AuditLog.record(AuditLog.Action.SIGN_IN, actor=user, via="admin", roles=sorted(user.crm_roles))
    return redirect(next_url)


@require_POST
def logout_view(request):
    """Ends the admin session and the Microsoft session. POST only, so links can't sign people out."""
    if request.user.is_authenticated:
        AuditLog.record(AuditLog.Action.SIGN_OUT, via="admin")
    logout(request)
    return redirect(
        f"{entra.authority_url()}/oauth2/v2.0/logout"
        f"?post_logout_redirect_uri={quote(settings.ENTRA_POST_LOGOUT_URI, safe='')}"
    )


def signed_out_view(request):
    return render(request, "accounts/signed_out.html")
