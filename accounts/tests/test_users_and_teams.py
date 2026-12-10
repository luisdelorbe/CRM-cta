from accounts.models import Team, TeamMembership
from accounts.testing import ApiTestCase
from audit.models import AuditLog


class UserApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.admin, self.admin_token = self.person(roles=["Admin"], name="Ada Admin")
        self.sales, self.sales_token = self.person(roles=["Sales"], name="Sam Sales")

    def test_anyone_can_list_people_for_pickers(self):
        self.use(self.sales_token)
        response = self.client.get("/api/v1/users/", {"search": "ada"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([u["name"] for u in response.json()["results"]], ["Ada Admin"])
        self.assertEqual(response.json()["results"][0]["roles"], ["Admin"])

    def test_only_admins_deactivate(self):
        self.use(self.sales_token)
        self.assertEqual(self.client.patch(f"/api/v1/users/{self.admin.pk}/", {"is_active": False}).status_code, 403)
        self.use(self.admin_token)
        self.assertEqual(self.client.patch(f"/api/v1/users/{self.sales.pk}/", {"is_active": False}).status_code, 200)
        self.use(self.sales_token)
        self.assertEqual(self.client.get("/api/v1/me/").status_code, 403)  # blocked straight away
        self.use(self.admin_token)
        listed = [u["id"] for u in self.client.get("/api/v1/users/").json()["results"]]
        self.assertNotIn(self.sales.pk, listed)
        listed = [u["id"] for u in self.client.get("/api/v1/users/", {"include_inactive": "true"}).json()["results"]]
        self.assertIn(self.sales.pk, listed)

    def test_entra_fields_cant_be_changed(self):
        self.use(self.admin_token)
        response = self.client.patch(f"/api/v1/users/{self.sales.pk}/", {"email": "x@evil.example.com"})
        self.assertEqual(response.status_code, 400)

    def test_admins_cant_lock_themselves_out(self):
        self.use(self.admin_token)
        self.assertEqual(self.client.patch(f"/api/v1/users/{self.admin.pk}/", {"is_active": False}).status_code, 400)


class TeamApiTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.admin, self.admin_token = self.person(roles=["Admin"], name="Ada Admin")
        self.sales, self.sales_token = self.person(roles=["Sales"], name="Sam Sales")

    def test_only_admins_manage_teams(self):
        self.use(self.sales_token)
        self.assertEqual(self.client.post("/api/v1/teams/", {"name": "Sales La Paz"}).status_code, 403)
        self.use(self.admin_token)
        response = self.client.post("/api/v1/teams/", {"name": "Sales La Paz"})
        self.assertEqual(response.status_code, 201)
        self.use(self.sales_token)
        self.assertEqual(self.client.get("/api/v1/teams/").json()["results"][0]["name"], "Sales La Paz")

    def test_members(self):
        team = Team.objects.create(name="Sales La Paz")
        self.use(self.admin_token)
        url = f"/api/v1/teams/{team.pk}/members/"
        self.assertEqual(self.client.post(url, {"user_id": self.sales.pk}).status_code, 201)
        self.assertEqual(self.client.post(url, {"user_id": self.sales.pk}).status_code, 400)  # already in
        self.assertEqual(self.client.patch(f"{url}{self.sales.pk}/", {"is_lead": True}).json()["is_lead"], True)
        self.assertEqual(self.client.get(f"/api/v1/teams/{team.pk}/").json()["member_count"], 1)

        self.use(self.sales_token)
        members = self.client.get(url).json()
        self.assertEqual(members[0]["user"]["id"], self.sales.pk)
        self.assertEqual(self.client.get("/api/v1/me/").json()["teams"], [{"id": team.pk, "name": "Sales La Paz", "is_lead": True}])
        self.assertEqual(self.client.post(url, {"user_id": self.admin.pk}).status_code, 403)
        self.assertEqual(self.client.delete(f"{url}{self.sales.pk}/").status_code, 403)

        self.use(self.admin_token)
        self.assertEqual(self.client.delete(f"{url}{self.sales.pk}/").status_code, 204)
        self.assertFalse(TeamMembership.objects.exists())
        self.assertTrue(AuditLog.objects.filter(action="delete", content_type__model="teammembership", actor=self.admin).exists())

    def test_team_with_records_cant_be_deleted(self):
        from django.core.files.uploadedfile import SimpleUploadedFile

        team = Team.objects.create(name="Warehouse")
        TeamMembership.objects.create(team=team, user=self.admin)
        self.use(self.admin_token)
        upload = SimpleUploadedFile("stock.csv", b"sku,qty\n")
        self.assertEqual(self.client.post("/api/v1/documents/", {"file": upload, "team": team.pk}, format="multipart").status_code, 201)
        self.assertEqual(self.client.delete(f"/api/v1/teams/{team.pk}/").status_code, 409)
        self.assertTrue(Team.objects.filter(pk=team.pk).exists())
