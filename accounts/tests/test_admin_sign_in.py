"""Microsoft sign-in for the Django admin. MSAL is replaced by a fake: no network needed."""
import uuid
from unittest import mock

import msal
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from accounts import entra
from audit.models import AuditLog

TENANT = "11111111-1111-1111-1111-111111111111"
User = get_user_model()


class FakeMsal:
    def __init__(self, claims=None, error=None):
        self.claims = claims
        self.error = error

    def initiate_auth_code_flow(self, scopes, redirect_uri):
        return {"auth_uri": "https://login.microsoftonline.com/fake/authorize", "state": "good-state"}

    def acquire_token_by_auth_code_flow(self, flow, auth_response):
        if auth_response.get("state") != flow["state"]:
            raise ValueError("state mismatch")
        if self.error:
            return {"error": self.error, "error_description": "nope"}
        return {"id_token_claims": self.claims}


def claims(roles=("Admin",), tid=TENANT, oid=None, name="Ana Pérez", email="Ana.Perez@company.com"):
    return {"tid": tid, "oid": str(oid or uuid.uuid4()), "name": name, "preferred_username": email, "roles": list(roles), "iat": 1}


class AdminSignInTests(TestCase):
    def setUp(self):
        cache.clear()

    def sign_in(self, fake, next_url="/admin/"):
        with mock.patch("accounts.entra.get_msal_app", return_value=fake):
            start = self.client.get("/auth/login/", {"next": next_url})
            response = self.client.get("/auth/callback/", {"code": "abc", "state": "good-state"})
        return start, response

    def test_admin_login_page_goes_to_microsoft(self):
        response = self.client.get("/admin/login/?next=/admin/")
        self.assertRedirects(response, "/auth/login/?next=/admin/", fetch_redirect_response=False)
        start, _ = self.sign_in(FakeMsal(claims()))
        self.assertEqual(start.url, "https://login.microsoftonline.com/fake/authorize")

    def test_admin_role_gets_the_admin_site(self):
        _, response = self.sign_in(FakeMsal(claims(roles=["Admin"])))
        self.assertRedirects(response, "/admin/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/admin/").status_code, 200)
        user = User.objects.get()
        self.assertTrue(user.is_staff and user.is_superuser)
        self.assertTrue(AuditLog.objects.filter(actor=user, action="sign_in", detail__via="admin").exists())

    def test_other_roles_are_turned_away_and_not_signed_in(self):
        _, response = self.sign_in(FakeMsal(claims(roles=["Sales"])))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        self.assertTrue(AuditLog.objects.filter(action="sign_in_rejected", detail__reason="not_admin").exists())

    def test_no_crm_role(self):
        _, response = self.sign_in(FakeMsal(claims(roles=[])))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.exists())
        self.assertTrue(AuditLog.objects.filter(action="sign_in_rejected", detail__reason="no_crm_role").exists())

    def test_disabled_user(self):
        oid = uuid.uuid4()
        self.sign_in(FakeMsal(claims(oid=oid)))
        self.client.logout()
        User.objects.filter(entra_oid=oid).update(is_active=False)
        _, response = self.sign_in(FakeMsal(claims(oid=oid)))
        self.assertEqual(response.status_code, 403)

    def test_other_tenant(self):
        _, response = self.sign_in(FakeMsal(claims(tid="22222222-2222-2222-2222-999999999999")))
        self.assertEqual(response.status_code, 403)
        self.assertFalse(User.objects.exists())
        self.assertTrue(AuditLog.objects.filter(action="sign_in_rejected", detail__reason="other_tenant").exists())

    def test_tampered_state_is_rejected(self):
        with mock.patch("accounts.entra.get_msal_app", return_value=FakeMsal(claims())):
            self.client.get("/auth/login/")
            response = self.client.get("/auth/callback/", {"code": "abc", "state": "forged"})
        self.assertEqual(response.status_code, 400)

    def test_lost_session_shows_an_error_instead_of_looping(self):
        response = self.client.get("/auth/callback/", {"code": "abc", "state": "good-state"})
        self.assertEqual(response.status_code, 400)

    def test_microsoft_error(self):
        _, response = self.sign_in(FakeMsal(error="access_denied"))
        self.assertEqual(response.status_code, 401)

    def test_open_redirect_is_blocked(self):
        _, response = self.sign_in(FakeMsal(claims()), next_url="//evil.example.com/")
        self.assertRedirects(response, "/admin/", fetch_redirect_response=False)

    def test_logout_is_post_only_and_ends_microsoft_session(self):
        self.sign_in(FakeMsal(claims()))
        self.assertEqual(self.client.get("/admin/logout/").status_code, 405)
        response = self.client.post("/admin/logout/")
        self.assertTrue(response.url.startswith(f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/logout"))
        self.assertEqual(self.client.get("/admin/").status_code, 302)
        self.assertTrue(AuditLog.objects.filter(action="sign_out").exists())

    @override_settings(ENTRA_CLIENT_SECRET="")
    def test_admin_sign_in_can_be_turned_off(self):
        self.assertEqual(self.client.get("/auth/login/").status_code, 503)


class MsalClientTests(TestCase):
    def tearDown(self):
        entra.get_msal_app.cache_clear()

    def test_client_keeps_no_tokens_and_asks_for_no_refresh_token(self):
        entra.get_msal_app.cache_clear()
        with mock.patch("accounts.entra.msal.ConfidentialClientApplication") as client_class:
            entra.get_msal_app()
        kwargs = client_class.call_args.kwargs
        self.assertIsInstance(kwargs["token_cache"], entra.NoTokenCache)
        self.assertEqual(kwargs["exclude_scopes"], ["offline_access"])

    def test_no_token_cache_stores_nothing(self):
        def sign_in_event():
            return {
                "client_id": "client",
                "scope": ["User.Read"],
                "token_endpoint": f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/token",
                "response": {"access_token": "at", "refresh_token": "rt", "expires_in": 3600, "token_type": "Bearer"},
                "data": {},
            }

        normal = msal.TokenCache()
        normal.add(sign_in_event())
        self.assertTrue(list(normal.search(msal.TokenCache.CredentialType.REFRESH_TOKEN)))  # MSAL's default keeps it

        empty = entra.NoTokenCache()
        empty.add(sign_in_event())
        for kind in (msal.TokenCache.CredentialType.ACCESS_TOKEN, msal.TokenCache.CredentialType.REFRESH_TOKEN):
            self.assertEqual(list(empty.search(kind)), [])


@override_settings(SECURE_SSL_REDIRECT=False)
class UserAdminTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create(username="admin", entra_oid=uuid.uuid4(), is_staff=True, is_superuser=True)
        self.other = User.objects.create(username="other", entra_oid=uuid.uuid4(), email="sam@company.com")
        self.client.force_login(self.admin)

    def test_only_active_can_be_changed(self):
        url = f"/admin/accounts/user/{self.other.pk}/change/"
        self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.post(url, {"email": "attacker@evil.example.com", "is_staff": "on", "is_superuser": "on"})
        self.assertEqual(response.status_code, 302)
        self.other.refresh_from_db()
        self.assertFalse(self.other.is_active)
        self.assertFalse(self.other.is_staff or self.other.is_superuser)
        self.assertEqual(self.other.email, "sam@company.com")
        # The admin's change is in the audit log, with who made it.
        entry = AuditLog.objects.filter(action="update", object_id=str(self.other.pk)).first()
        self.assertEqual(entry.actor, self.admin)
        self.assertEqual(entry.changes, {"is_active": [True, False]})

    def test_users_cannot_be_added_by_hand(self):
        self.assertEqual(self.client.get("/admin/accounts/user/add/").status_code, 403)
