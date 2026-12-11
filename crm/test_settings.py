"""Settings for the automated tests: run with `python manage.py test --settings=crm.test_settings`.

No real Entra tenant, network or secrets are needed: tests sign their own access tokens.
"""
import os
import tempfile

# Fixed values, whatever a developer's .env says, so the tests behave the same everywhere.
os.environ.update({
    "DJANGO_DEBUG": "false",
    "DJANGO_SECRET_KEY": "tests-only-not-secret",
    "DJANGO_BEHIND_PROXY": "false",
    "DJANGO_TRUSTED_PROXY_COUNT": "0",
    "ENTRA_TENANT_ID": "11111111-1111-1111-1111-111111111111",
    "ENTRA_CLIENT_ID": "22222222-2222-2222-2222-222222222222",
    "ENTRA_CLIENT_SECRET": "tests-only",
    "ENTRA_API_SCOPE": "access_as_user",
    "ENTRA_ALLOWED_CLIENT_APPS": "",
    "FILE_STORAGE": "local",
    "FILES_MAX_UPLOAD_MB": "25",
})
# The database is the one exception: in Docker (compose.yaml) the tests run on PostgreSQL.
os.environ.setdefault("DATABASE_URL", "sqlite://:memory:")
if not os.environ["DATABASE_URL"]:
    os.environ["DATABASE_URL"] = "sqlite://:memory:"

from .settings import *  # noqa: E402,F401,F403

MEDIA_ROOT = tempfile.mkdtemp(prefix="crm-test-media-")
SECURE_SSL_REDIRECT = False
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
LOGGING = {"version": 1, "disable_existing_loggers": False, "root": {"level": "CRITICAL"}}
# Static files aren't collected for tests.
MIDDLEWARE = [m for m in MIDDLEWARE if m != "whitenoise.middleware.WhiteNoiseMiddleware"]  # noqa: F405
