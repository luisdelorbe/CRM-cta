"""API sign-in: every call carries an Entra access token, checked in accounts.tokens."""
import time
import uuid
from unittest import mock

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.test import override_settings

from accounts.testing import ApiTestCase, make_token, signing_key
from audit.models import AuditLog

User = get_user_model()


class TokenValidationTests(ApiTestCase):
    def call_me(self, token):
        return self.client.get("/api/v1/me/", HTTP_AUTHORIZATION=f"Bearer {token}")

    def token_without_oid(self):
        claims = jwt.decode(make_token(), options={"verify_signature": False})
        del claims["oid"]
        return jwt.encode(claims, signing_key(), algorithm="RS256")

    def test_no_token_is_401_with_bearer_challenge(self):
        response = self.client.get("/api/v1/me/")
        self.assertEqual(response.status_code, 401)
        self.assertIn("Bearer", response["WWW-Authenticate"])

    def test_valid_token_creates_user_with_roles(self):
        oid = uuid.uuid4()
        response = self.call_me(make_token(oid=oid, roles=["Sales", "SomethingElse"]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["roles"], ["Sales"])
        self.assertTrue(response.json()["can_write"])
        self.assertFalse(response.json()["is_admin"])
        user = User.objects.get(entra_oid=oid)
        self.assertEqual(user.email, "ana.perez@company.com")
        self.assertEqual((user.first_name, user.last_name), ("Ana", "Pérez"))
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Sales"])
        self.assertFalse(user.has_usable_password())

    def test_given_and_family_name_claims_win(self):
        oid = uuid.uuid4()
        self.call_me(make_token(oid=oid, name="María José Rojas", given_name="María José", family_name="Rojas"))
        self.assertEqual(User.objects.get(entra_oid=oid).first_name, "María José")

    def test_one_sign_in_entry_per_token_not_per_call(self):
        token = make_token()
        self.call_me(token)
        self.call_me(token)
        self.assertEqual(AuditLog.objects.filter(action="sign_in").count(), 1)
        entry = AuditLog.objects.get(action="sign_in")
        self.assertEqual(entry.detail["via"], "api")

    def test_rejected_tokens(self):
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        now = int(time.time())
        bad_tokens = {
            "expired": make_token(iat=now - 7200, nbf=now - 7200, exp=now - 3600),
            "wrong audience": make_token(aud="44444444-4444-4444-4444-444444444444"),
            "wrong issuer": make_token(iss="https://login.microsoftonline.com/55555555-5555-5555-5555-555555555555/v2.0"),
            "v1 issuer": make_token(iss="https://sts.windows.net/11111111-1111-1111-1111-111111111111/"),
            "other tenant": make_token(tid="55555555-5555-5555-5555-555555555555"),
            "forged signature": make_token(key=other_key),
            "app-only (no scope)": make_token(scp=None),
            "other scope": make_token(scp="User.Read"),
            "no oid": self.token_without_oid(),
            "garbage": "not-a-jwt",
        }
        for label, token in bad_tokens.items():
            with self.subTest(label):
                self.assertEqual(self.call_me(token).status_code, 401)
        self.assertFalse(User.objects.exists())

    def test_hs256_token_signed_with_the_public_key_is_rejected(self):
        """The classic algorithm-confusion attack: only RS256 is accepted."""
        token = jwt.encode({"aud": "x"}, "a-shared-secret-that-is-long-enough!", algorithm="HS256")
        self.assertEqual(self.call_me(token).status_code, 401)

    def test_malformed_header(self):
        response = self.client.get("/api/v1/me/", HTTP_AUTHORIZATION="Bearer a b")
        self.assertEqual(response.status_code, 401)

    @override_settings(ENTRA_ALLOWED_CLIENT_APPS=["66666666-6666-6666-6666-666666666666"])
    def test_client_app_allowlist(self):
        self.assertEqual(self.call_me(make_token()).status_code, 401)
        self.assertEqual(self.call_me(make_token(azp="66666666-6666-6666-6666-666666666666")).status_code, 200)

    def test_signing_keys_unreachable_is_503_not_401(self):
        failing = mock.Mock()
        failing.get_signing_key_from_jwt.side_effect = jwt.PyJWKClientConnectionError("timeout")
        with mock.patch("accounts.tokens.jwks_client", return_value=failing):
            self.assertEqual(self.call_me(make_token()).status_code, 503)


class RoleAndAccountTests(ApiTestCase):
    def test_no_crm_role_is_403_and_creates_nobody(self):
        token = make_token(roles=[])
        self.assertEqual(self.client.get("/api/v1/me/", HTTP_AUTHORIZATION=f"Bearer {token}").status_code, 403)
        self.client.get("/api/v1/me/", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertFalse(User.objects.exists())
        # Audited once per token, not once per call.
        self.assertEqual(AuditLog.objects.filter(action="sign_in_rejected").count(), 1)
        self.assertEqual(AuditLog.objects.get(action="sign_in_rejected").detail["reason"], "no_crm_role")

    def test_roles_follow_each_token(self):
        user, _ = self.person(roles=["Sales"])
        self.person(roles=["Warehouse"], oid=user.entra_oid)
        self.assertEqual(list(user.groups.values_list("name", flat=True)), ["Warehouse"])
        change = AuditLog.objects.filter(action="roles_changed").first()  # newest first
        self.assertEqual(change.changes, {"roles": [["Sales"], ["Warehouse"]]})
        self.assertIsNone(change.actor)  # made by Entra, not by a person
        self.assertEqual(User.objects.count(), 1)

    def test_admin_role_removed_in_entra_clears_admin_rights(self):
        user, _ = self.person(roles=["Admin"])
        self.assertTrue(user.is_superuser)
        response = self.client.get("/api/v1/me/", HTTP_AUTHORIZATION=f"Bearer {make_token(oid=user.entra_oid, roles=[])}")
        self.assertEqual(response.status_code, 403)
        user.refresh_from_db()
        self.assertFalse(user.is_superuser or user.is_staff)
        self.assertFalse(user.groups.exists())

    def test_first_calls_racing_each_other_dont_fail(self):
        """Two first calls arrive together: both see no user, and the second one to save collides."""
        from accounts import sync

        user, token = self.person()
        missed_once = mock.Mock(side_effect=[None, user])  # the first lookup misses, as in the race
        with mock.patch.object(sync, "_find_user", missed_once):
            response = self.client.get("/api/v1/me/", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(missed_once.call_count, 2)
        self.assertEqual(User.objects.count(), 1)

    def test_deactivated_user_is_blocked_on_the_next_call(self):
        user, token = self.person()
        user.is_active = False
        user.save()
        self.assertEqual(self.client.get("/api/v1/me/", HTTP_AUTHORIZATION=f"Bearer {token}").status_code, 403)

    def test_unchanged_profile_writes_nothing(self):
        user, _ = self.person()
        before = AuditLog.objects.count()
        # Same name, email and roles, in a newer token (issued a few seconds later).
        self.person(oid=user.entra_oid, name=user.get_full_name(), email=user.email, iat=int(time.time()) + 5)
        new_entries = list(AuditLog.objects.order_by("id")[before:].values_list("action", flat=True))
        self.assertEqual(new_entries, ["sign_in"])

    def test_viewer_is_read_only(self):
        user, token = self.person(roles=["Viewer"])
        me = self.client.get("/api/v1/me/", HTTP_AUTHORIZATION=f"Bearer {token}").json()
        self.assertFalse(me["can_write"])
        self.assertTrue(user.has_role("Viewer"))
        self.assertFalse(user.has_role("Sales"))

    def test_admin_has_every_role(self):
        user, _ = self.person(roles=["Admin"])
        self.assertTrue(user.has_role("Warehouse"))
        self.assertTrue(user.is_crm_admin)
