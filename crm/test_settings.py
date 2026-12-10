"""Settings for the automated tests: run with `python manage.py test --settings=crm.test_settings`.

No real Entra tenant, network or secrets are needed: tests sign their own access tokens.
"""
import os
import tempfile

os.environ.setdefault("DJANGO_DEBUG", "false")
os.environ.setdefault("DJANGO_SECRET_KEY", "tests-only-not-secret")
os.environ.setdefault("ENTRA_TENANT_ID", "11111111-1111-1111-1111-111111111111")
os.environ.setdefault("ENTRA_CLIENT_ID", "22222222-2222-2222-2222-222222222222")
os.environ.setdefault("ENTRA_CLIENT_SECRET", "tests-only")
os.environ["FILE_STORAGE"] = "local"
os.environ.setdefault("DATABASE_URL", "sqlite://:memory:")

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
