"""Test helpers: sign real RS256 access tokens with a local key, so no Entra tenant is needed."""
import time
import uuid
from functools import lru_cache
from types import SimpleNamespace
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.test import APITestCase

FRONTEND_APP_ID = "33333333-3333-3333-3333-333333333333"


@lru_cache(maxsize=2)
def signing_key(name="tenant"):
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeJwksClient:
    """Stands in for Microsoft's key endpoint: knows only the test tenant's key."""

    def get_signing_key_from_jwt(self, raw):
        return SimpleNamespace(key=signing_key().public_key())


def make_token(oid=None, roles=("Sales",), name="Ana Pérez", email="Ana.Perez@company.com", key=None, **overrides):
    now = int(time.time())
    claims = {
        "aud": settings.ENTRA_CLIENT_ID,
        "iss": f"https://login.microsoftonline.com/{settings.ENTRA_TENANT_ID}/v2.0",
        "tid": settings.ENTRA_TENANT_ID,
        "oid": str(oid or uuid.uuid4()),
        "iat": now,
        "nbf": now,
        "exp": now + 3600,
        "scp": "access_as_user",
        "azp": FRONTEND_APP_ID,
        "ver": "2.0",
        "roles": list(roles),
        "name": name,
        "preferred_username": email,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}  # pass claim=None to leave one out
    return jwt.encode(claims, key or signing_key(), algorithm="RS256")


class ApiTestCase(APITestCase):
    """APITestCase with Microsoft's keys faked. Use person() to get users and their tokens."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch("accounts.tokens.jwks_client", return_value=FakeJwksClient())
        patcher.start()
        self.addCleanup(patcher.stop)
        cache.clear()

    def person(self, roles=("Sales",), name="Ana Pérez", email=None, **claims):
        """Sign someone in through the API (as the frontend would) and return (user, token)."""
        oid = claims.pop("oid", None) or uuid.uuid4()
        email = email or f"{name.split()[0].lower()}.{oid.hex[:6]}@company.com"
        token = make_token(oid=oid, roles=roles, name=name, email=email, **claims)
        response = self.client.get("/api/v1/me/", HTTP_AUTHORIZATION=f"Bearer {token}")
        assert response.status_code == 200, response.content
        return get_user_model().objects.get(entra_oid=oid), token

    def use(self, token):
        """Send this token with every following request."""
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
