from django.test import TestCase, override_settings

from accounts.testing import ApiTestCase


class HealthTests(TestCase):
    def test_health_needs_no_sign_in(self):
        response = self.client.get("/api/health/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    @override_settings(SECURE_SSL_REDIRECT=True)
    def test_health_isnt_redirected_to_https(self):
        self.assertEqual(self.client.get("/api/health/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/me/").status_code, 301)


class CorsTests(TestCase):
    @override_settings(CORS_ALLOWED_ORIGINS=["https://crm.example.com"])
    def test_frontend_origin_may_call_the_api(self):
        response = self.client.options(
            "/api/v1/me/",
            HTTP_ORIGIN="https://crm.example.com",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET",
            HTTP_ACCESS_CONTROL_REQUEST_HEADERS="authorization",
        )
        self.assertEqual(response["Access-Control-Allow-Origin"], "https://crm.example.com")
        self.assertIn("authorization", response["Access-Control-Allow-Headers"])

    @override_settings(CORS_ALLOWED_ORIGINS=["https://crm.example.com"])
    def test_other_origins_get_no_cors_headers(self):
        response = self.client.get("/api/health/", HTTP_ORIGIN="https://evil.example.com")
        self.assertNotIn("Access-Control-Allow-Origin", response)


class ApiDocsTests(ApiTestCase):
    def test_schema_needs_sign_in_in_production(self):
        self.assertEqual(self.client.get("/api/schema/").status_code, 401)
        _, token = self.person()
        self.use(token)
        response = self.client.get("/api/schema/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"/api/v1/documents/", response.content)
