"""Checking the Entra access tokens the frontend sends with each API call."""
from functools import lru_cache

import jwt
from django.conf import settings


class InvalidToken(Exception):
    """The token can't be trusted: bad signature, expired, wrong tenant/audience/scope..."""


class KeysUnavailable(Exception):
    """Microsoft's signing keys couldn't be fetched, so no token can be checked right now."""


def issuer() -> str:
    return f"https://login.microsoftonline.com/{settings.ENTRA_TENANT_ID}/v2.0"


@lru_cache(maxsize=1)
def jwks_client() -> jwt.PyJWKClient:
    """Microsoft's public signing keys for our tenant, fetched once and cached (they rotate rarely)."""
    return jwt.PyJWKClient(
        f"https://login.microsoftonline.com/{settings.ENTRA_TENANT_ID}/discovery/v2.0/keys",
        cache_keys=True,
        lifespan=6 * 3600,
        timeout=10,
    )


def validate_access_token(raw: str) -> dict:
    """Return the claims of a valid access token for this API, or raise InvalidToken.

    Checks: RS256 signature by our tenant's keys, expiry (60 s clock leeway), audience (this API),
    issuer and tenant (our directory only, v2 tokens), the delegated scope (so app-only tokens are
    refused), and optionally which client app requested it.
    """
    try:
        signing_key = jwks_client().get_signing_key_from_jwt(raw)
    except jwt.PyJWKClientConnectionError as exc:
        raise KeysUnavailable(str(exc)) from exc
    except (jwt.PyJWKClientError, jwt.DecodeError) as exc:
        raise InvalidToken(f"unknown signing key: {exc}") from exc

    try:
        claims = jwt.decode(
            raw,
            signing_key.key,
            algorithms=["RS256"],
            audience=settings.ENTRA_CLIENT_ID,
            issuer=issuer(),
            leeway=60,
            options={"require": ["exp", "iat", "aud", "iss", "oid", "tid"]},
        )
    except jwt.InvalidTokenError as exc:
        raise InvalidToken(str(exc)) from exc

    if str(claims["tid"]).lower() != settings.ENTRA_TENANT_ID:
        raise InvalidToken("token is from another tenant")
    if settings.ENTRA_API_SCOPE not in str(claims.get("scp", "")).split():
        raise InvalidToken(f"token lacks the {settings.ENTRA_API_SCOPE!r} scope (app-only tokens are not accepted)")
    allowed_clients = settings.ENTRA_ALLOWED_CLIENT_APPS
    if allowed_clients and str(claims.get("azp", "")).lower() not in allowed_clients:
        raise InvalidToken(f"token was issued to a client app that isn't allowed: {claims.get('azp')}")
    return claims
