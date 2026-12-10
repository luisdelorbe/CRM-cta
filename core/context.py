"""The request being handled right now, so code far from the view (the audit log) can see it."""
import ipaddress
from contextvars import ContextVar

from django.conf import settings

_current_request = ContextVar("current_request", default=None)


def current_request():
    return _current_request.get()


def current_user():
    """The signed-in user of the current request, or None (management commands, anonymous calls)."""
    request = current_request()
    user = getattr(request, "user", None)  # DRF copies the API user onto the Django request
    return user if user is not None and user.is_authenticated else None


class RequestContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _current_request.set(request)
        try:
            return self.get_response(request)
        finally:
            _current_request.reset(token)


def _valid_ip(value):
    try:
        return str(ipaddress.ip_address(value.strip()))
    except (ValueError, AttributeError):
        return None


def client_ip(request):
    """The caller's IP address.

    Behind N trusted proxies, each appends the address it saw to X-Forwarded-For, so the client
    is the N-th entry from the right. Entries further left were written by the client and can't
    be trusted.
    """
    if request is None:
        return None
    remote = _valid_ip(request.META.get("REMOTE_ADDR"))
    proxies = settings.TRUSTED_PROXY_COUNT
    if proxies <= 0:
        return remote
    forwarded = [part for part in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",") if part.strip()]
    if len(forwarded) < proxies:
        return remote
    return _valid_ip(forwarded[-proxies]) or remote
