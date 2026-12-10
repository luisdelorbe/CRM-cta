"""Documents, and through them the record-level permission rules in core (OwnedModel)."""
import hashlib

from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings

from accounts.models import Team, TeamMembership
from accounts.testing import ApiTestCase
from audit.models import AuditLog
from files.models import Document


def upload(name="quote.pdf", content=b"%PDF-1.7 hello"):
    return SimpleUploadedFile(name, content, content_type="application/x-whatever")


class DocumentTestCase(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.admin, self.admin_token = self.person(roles=["Admin"], name="Ada Admin")
        self.ana, self.ana_token = self.person(roles=["Sales"], name="Ana Sales")
        self.bob, self.bob_token = self.person(roles=["Sales"], name="Bob Sales")
        self.lea, self.lea_token = self.person(roles=["Sales"], name="Lea Lead")
        self.vic, self.vic_token = self.person(roles=["Viewer"], name="Vic Viewer")
        self.outsider, self.outsider_token = self.person(roles=["Sales"], name="Oscar Other")
        self.team = Team.objects.create(name="Sales La Paz")
        for user, lead in ((self.ana, False), (self.bob, False), (self.lea, True), (self.vic, False)):
            TeamMembership.objects.create(team=self.team, user=user, is_lead=lead)

    def post(self, token, **data):
        self.use(token)
        data.setdefault("file", upload())
        return self.client.post("/api/v1/documents/", data, format="multipart")

    def visible_ids(self, token, **params):
        self.use(token)
        return {d["id"] for d in self.client.get("/api/v1/documents/", params).json()["results"]}


class UploadAndDownloadTests(DocumentTestCase):
    def test_upload_and_download(self):
        content = b"%PDF-1.7 quote for ACME"
        response = self.post(self.ana_token, file=upload("Cotización ACME.pdf", content), description="Q4 quote")
        self.assertEqual(response.status_code, 201, response.content)
        data = response.json()
        self.assertEqual(data["name"], "Cotización ACME.pdf")
        self.assertEqual(data["mime_type"], "application/pdf")  # from the name, not the client's header
        self.assertEqual(data["size"], len(content))
        self.assertEqual(data["sha256"], hashlib.sha256(content).hexdigest())
        self.assertEqual(data["owner"], self.ana.pk)
        self.assertIsNone(data["team"])
        self.assertNotIn("file", data)

        document = Document.objects.get()
        self.assertNotIn("ACME", document.file.name)  # stored under a random name
        self.assertEqual(document.created_by, self.ana)

        response = self.client.get(data["download_url"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), content)
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertTrue(AuditLog.objects.filter(action="download", actor=self.ana, object_id=str(document.pk)).exists())

    def test_folders_in_the_name_are_dropped(self):
        response = self.post(self.ana_token, file=upload("..\\..\\windows\\notes.txt"))
        self.assertEqual(response.json()["name"], "notes.txt")

    def test_blocked_file_types(self):
        for name in ("setup.exe", "page.HTML", "script.ps1", "drawing.svg"):
            with self.subTest(name):
                self.assertEqual(self.post(self.ana_token, file=upload(name)).status_code, 400)

    @override_settings(FILES_MAX_UPLOAD_BYTES=10)
    def test_size_limit(self):
        self.assertEqual(self.post(self.ana_token, file=upload(content=b"x" * 11)).status_code, 400)

    def test_viewers_cant_upload(self):
        self.assertEqual(self.post(self.vic_token).status_code, 403)

    def test_delete_removes_the_stored_file_after_commit(self):
        document_id = self.post(self.ana_token).json()["id"]
        stored = Document.objects.get(pk=document_id).file.name
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.delete(f"/api/v1/documents/{document_id}/").status_code, 204)
        self.assertFalse(default_storage.exists(stored))
        self.assertTrue(AuditLog.objects.filter(action="delete", object_id=str(document_id)).exists())


class VisibilityTests(DocumentTestCase):
    def test_private_document_is_only_for_its_owner_and_admins(self):
        doc = self.post(self.ana_token).json()["id"]
        self.assertEqual(self.visible_ids(self.ana_token), {doc})
        self.assertEqual(self.visible_ids(self.bob_token), set())
        self.assertEqual(self.visible_ids(self.admin_token), {doc})
        self.use(self.bob_token)
        self.assertEqual(self.client.get(f"/api/v1/documents/{doc}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/documents/{doc}/download/").status_code, 404)

    def test_team_document_is_visible_to_the_team(self):
        doc = self.post(self.ana_token, team=self.team.pk).json()["id"]
        for token in (self.bob_token, self.lea_token, self.vic_token, self.admin_token):
            self.assertEqual(self.visible_ids(token), {doc})
        self.assertEqual(self.visible_ids(self.outsider_token), set())

    def test_document_attached_to_a_record_follows_the_record(self):
        # Ana keeps it private (no team), but attaches it to the team: team members see it.
        doc = self.post(self.ana_token, record_type="accounts.team", record_id=self.team.pk).json()["id"]
        self.assertEqual(self.visible_ids(self.bob_token, record_type="accounts.team", record_id=self.team.pk), {doc})
        self.assertEqual(self.visible_ids(self.outsider_token), set())

    def test_you_can_only_attach_to_records_you_can_see(self):
        response = self.post(self.outsider_token, record_type="accounts.team", record_id=self.team.pk)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.post(self.ana_token, record_type="accounts.user", record_id=self.ana.pk).status_code, 400)
        self.assertEqual(self.post(self.ana_token, record_type="accounts.team").status_code, 400)


class ChangeRulesTests(DocumentTestCase):
    def setUp(self):
        super().setUp()
        self.doc = self.post(self.ana_token, team=self.team.pk).json()["id"]
        self.url = f"/api/v1/documents/{self.doc}/"

    def patch(self, token, **data):
        self.use(token)
        return self.client.patch(self.url, data)

    def test_owner_lead_and_admin_can_change_others_cant(self):
        self.assertEqual(self.patch(self.ana_token, description="owner").status_code, 200)
        self.assertEqual(self.patch(self.lea_token, description="lead").status_code, 200)
        self.assertEqual(self.patch(self.admin_token, description="admin").status_code, 200)
        self.assertEqual(self.patch(self.bob_token, description="member").status_code, 403)
        self.assertEqual(self.patch(self.vic_token, description="viewer").status_code, 403)
        self.assertEqual(self.patch(self.outsider_token, description="outsider").status_code, 404)
        self.use(self.bob_token)
        self.assertEqual(self.client.delete(self.url).status_code, 403)

    def test_changes_are_audited_with_old_and_new_values(self):
        self.patch(self.lea_token, description="Signed copy")
        entry = AuditLog.objects.filter(action="update", object_id=str(self.doc)).first()
        self.assertEqual(entry.actor, self.lea)
        self.assertEqual(entry.changes, {"description": ["", "Signed copy"], "updated_at": entry.changes["updated_at"]})

    def test_sharing_only_with_your_own_teams(self):
        other_team = Team.objects.create(name="Warehouse")
        self.assertEqual(self.patch(self.ana_token, team=other_team.pk).status_code, 400)
        self.assertEqual(self.patch(self.admin_token, team=other_team.pk).status_code, 200)

    def test_giving_a_record_to_someone_else(self):
        self.assertEqual(self.patch(self.ana_token, owner=self.bob.pk).status_code, 403)  # owners can't
        self.assertEqual(self.patch(self.lea_token, owner=self.outsider.pk).status_code, 400)  # not in the team
        self.assertEqual(self.patch(self.lea_token, owner=self.bob.pk).status_code, 200)
        self.assertEqual(Document.objects.get(pk=self.doc).owner, self.bob)

    def test_file_and_attachment_cant_change_after_upload(self):
        response = self.patch(self.ana_token, record_type="accounts.team", record_id=self.team.pk)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(Document.objects.get(pk=self.doc).record_type)
