from django.db import transaction
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from accounts.models import Team, TeamMembership
from accounts.testing import ApiTestCase
from audit.models import AuditLog
from core.context import client_ip


class ClientIpTests(SimpleTestCase):
    def request(self, remote="10.0.0.5", forwarded=None):
        extra = {"REMOTE_ADDR": remote}
        if forwarded is not None:
            extra["HTTP_X_FORWARDED_FOR"] = forwarded
        return RequestFactory().get("/", **extra)

    @override_settings(TRUSTED_PROXY_COUNT=0)
    def test_without_proxy_the_header_is_ignored(self):
        self.assertEqual(client_ip(self.request(forwarded="6.6.6.6")), "10.0.0.5")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_behind_one_proxy(self):
        # The client sent a fake "6.6.6.6"; the proxy appended the real address.
        self.assertEqual(client_ip(self.request(forwarded="6.6.6.6, 203.0.113.9")), "203.0.113.9")

    @override_settings(TRUSTED_PROXY_COUNT=2)
    def test_behind_two_proxies(self):
        self.assertEqual(client_ip(self.request(forwarded="6.6.6.6, 203.0.113.9, 10.0.0.2")), "203.0.113.9")
        self.assertEqual(client_ip(self.request(forwarded="203.0.113.9")), "10.0.0.5")  # header too short
        self.assertEqual(client_ip(self.request(forwarded="junk, 10.0.0.2")), "10.0.0.5")


class AuditLogModelTests(TestCase):
    def test_entries_cant_be_changed_or_deleted(self):
        entry = AuditLog.record(AuditLog.Action.SIGN_OUT, actor=None)
        entry.action = "create"
        with self.assertRaises(ValueError):
            entry.save()
        with self.assertRaises(ValueError):
            entry.delete()

    def test_changes_outside_a_request_are_recorded_as_system(self):
        team = Team.objects.create(name="Imports")
        entry = AuditLog.objects.get(action="create", content_type__model="team")
        self.assertIsNone(entry.actor)
        self.assertEqual(entry.object_repr, "Imports")
        self.assertEqual(entry.changes["name"], [None, "Imports"])
        self.assertEqual(entry.object_id, str(team.pk))

    def test_rolled_back_change_leaves_no_entry(self):
        with self.assertRaises(RuntimeError), transaction.atomic():
            Team.objects.create(name="Never")
            raise RuntimeError
        self.assertFalse(AuditLog.objects.filter(object_repr="Never").exists())


@override_settings(TRUSTED_PROXY_COUNT=1)
class AuditLogApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.admin, self.admin_token = self.person(roles=["Admin"], name="Ada Admin")
        self.ana, self.ana_token = self.person(roles=["Sales"], name="Ana Sales")
        self.bob, self.bob_token = self.person(roles=["Sales"], name="Bob Sales")

    def test_api_changes_record_who_and_from_where(self):
        self.use(self.admin_token)
        response = self.client.post("/api/v1/teams/", {"name": "Sales"}, HTTP_X_FORWARDED_FOR="203.0.113.9")
        team_id = response.json()["id"]
        self.client.patch(f"/api/v1/teams/{team_id}/", {"name": "Sales La Paz"})
        entries = self.client.get("/api/v1/audit-log/", {"record_type": "accounts.team", "record_id": team_id}).json()["results"]
        self.assertEqual([e["action"] for e in entries], ["update", "create"])
        self.assertEqual(entries[0]["actor"]["id"], self.admin.pk)
        self.assertEqual(entries[0]["changes"]["name"], ["Sales", "Sales La Paz"])
        self.assertEqual(entries[1]["ip_address"], "203.0.113.9")

    def test_only_admins_browse_the_whole_log(self):
        self.use(self.ana_token)
        self.assertEqual(self.client.get("/api/v1/audit-log/").status_code, 403)
        self.use(self.admin_token)
        response = self.client.get("/api/v1/audit-log/", {"action": "sign_in", "actor": self.ana.pk, "since": "2000-01-01"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([e["actor"]["id"] for e in response.json()["results"]], [self.ana.pk])
        self.assertEqual(self.client.get("/api/v1/audit-log/", {"since": "yesterday"}).status_code, 400)
        self.assertEqual(self.client.get("/api/v1/audit-log/", {"record_type": "nope.nothing"}).status_code, 400)

    def test_record_history_for_people_who_can_see_the_record(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        self.use(self.ana_token)
        doc = self.client.post("/api/v1/documents/", {"file": SimpleUploadedFile("a.txt", b"hi")}, format="multipart").json()["id"]
        history = self.client.get("/api/v1/audit-log/", {"record_type": "files.document", "record_id": doc})
        self.assertEqual(history.status_code, 200)
        self.assertEqual(history.json()["results"][0]["action"], "create")
        self.assertNotIn("ip_address", history.json()["results"][0])  # Admins only
        self.use(self.bob_token)
        self.assertEqual(self.client.get("/api/v1/audit-log/", {"record_type": "files.document", "record_id": doc}).status_code, 404)
        self.assertEqual(self.client.get("/api/v1/audit-log/", {"record_type": "files.document", "record_id": "x"}).status_code, 400)

    def test_team_membership_changes_are_traced(self):
        team = Team.objects.create(name="Warehouse")
        self.use(self.admin_token)
        self.client.post(f"/api/v1/teams/{team.pk}/members/", {"user_id": self.ana.pk})
        membership = TeamMembership.objects.get()
        entry = AuditLog.objects.get(action="create", content_type__model="teammembership")
        self.assertEqual((entry.actor, entry.object_id), (self.admin, str(membership.pk)))
