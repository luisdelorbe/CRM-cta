"""
Django settings for the internal CRM backend (an API; the frontend is a separate app).

All secrets and environment-specific values come from environment variables.
See .env.example for the full list.
"""
import os
import uuid
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent


def env(name, default=None, required=False):
    value = os.environ.get(name, default)
    if required and not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def env_bool(name, default=False):
    return str(env(name, str(default))).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name, default=""):
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


def env_guid(name):
    """A required GUID, normalised to lower case (Entra writes GUIDs in lower case in tokens)."""
    value = env(name, required=True)
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise RuntimeError(f"{name} must be a GUID (the ID from the Entra app registration), got {value!r}")


DEBUG = env_bool("DJANGO_DEBUG")
SECRET_KEY = env("DJANGO_SECRET_KEY", "dev-only-insecure-key" if DEBUG else None, required=True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "corsheaders",
    # CRM modules. Each phase adds its own app here.
    "core",
    "accounts",
    "audit",
    "files",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Makes the current request (user, IP) available to the audit log.
    "core.context.RequestContextMiddleware",
]

ROOT_URLCONF = "crm.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "crm.wsgi.application"

# SQLite unless DATABASE_URL is set, e.g. postgres://user:password@host:5432/crm
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}", conn_max_age=60, conn_health_checks=True
    )
}

# --- Users and sign-in ----------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "/admin/"
AUTH_PASSWORD_VALIDATORS = []  # no local passwords: everyone signs in with Microsoft

# Microsoft Entra ID. One app registration ("Internal CRM") exposes the API, holds the
# app roles and signs people in to the Django admin. See README, section 1.
ENTRA_TENANT_ID = env_guid("ENTRA_TENANT_ID")
ENTRA_CLIENT_ID = env_guid("ENTRA_CLIENT_ID")
# The delegated scope the frontend asks for: api://<client id>/access_as_user
ENTRA_API_SCOPE = env("ENTRA_API_SCOPE", "access_as_user")
# Optional: only accept tokens issued to these client apps (the frontend's client ID).
ENTRA_ALLOWED_CLIENT_APPS = [c.lower() for c in env_list("ENTRA_ALLOWED_CLIENT_APPS")]

# Only the Django admin's sign-in uses a client secret. Leave it empty to turn admin sign-in off.
ENTRA_CLIENT_SECRET = env("ENTRA_CLIENT_SECRET", "")
ENTRA_REDIRECT_URI = env("ENTRA_REDIRECT_URI", "http://localhost:8000/auth/callback/")
ENTRA_POST_LOGOUT_URI = env("ENTRA_POST_LOGOUT_URI", "http://localhost:8000/auth/signed-out/")
# MSAL adds openid and profile itself; listing them raises an error. offline_access is
# excluded in accounts/entra.py because the admin sign-in never uses a refresh token.
ENTRA_SCOPES = ["User.Read"]

# App roles defined in Entra (App registration > App roles). Each becomes a Django group.
CRM_ROLES = ["Admin", "Sales", "Warehouse", "Viewer"]
# Roles that can read but never create, change or delete records.
CRM_READ_ONLY_ROLES = ["Viewer"]

# --- API ------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["accounts.authentication.EntraTokenAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "core.pagination.Pagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "TEST_REQUEST_DEFAULT_FORMAT": "json",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Internal CRM API",
    "DESCRIPTION": "Backend for the internal CRM. Every call needs an Entra access token for "
    "the scope api://<client id>/access_as_user, sent as `Authorization: Bearer <token>`.",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    # Open in development; in production only signed-in callers can read the API docs.
    "SERVE_PERMISSIONS": ["rest_framework.permissions.AllowAny" if DEBUG else "rest_framework.permissions.IsAuthenticated"],
}

# The frontend runs on another origin. List it here (comma-separated).
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:3000")
CORS_URLS_REGEX = r"^/api/.*$"
CORS_EXPOSE_HEADERS = ["Content-Disposition"]

# --- Files ----------------------------------------------------------------------
# "local" keeps uploads on this server's disk (MEDIA_ROOT). "azure" uses Azure Blob Storage
# (pip install "django-storages[azure]"). Files are only ever served through the API,
# after a permission check: MEDIA_ROOT must never be exposed by the web server.
FILE_STORAGE = env("FILE_STORAGE", "local")
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))
if FILE_STORAGE == "azure":
    _default_storage = {
        "BACKEND": "storages.backends.azure_storage.AzureStorage",
        "OPTIONS": {
            "connection_string": env("AZURE_STORAGE_CONNECTION_STRING", required=True),
            "azure_container": env("AZURE_STORAGE_CONTAINER", "crm-files"),
            "overwrite_files": False,
        },
    }
elif FILE_STORAGE == "local":
    _default_storage = {"BACKEND": "django.core.files.storage.FileSystemStorage"}
else:
    raise RuntimeError(f"FILE_STORAGE must be 'local' or 'azure', got {FILE_STORAGE!r}")

STORAGES = {
    "default": _default_storage,
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
FILES_MAX_UPLOAD_BYTES = int(env("FILES_MAX_UPLOAD_MB", "25")) * 1024 * 1024
# Never accepted: files that run code when opened on Windows or in a browser.
FILES_BLOCKED_EXTENSIONS = {
    ".bat", ".cmd", ".com", ".cpl", ".dll", ".exe", ".hta", ".htm", ".html", ".jar", ".js",
    ".jse", ".lnk", ".msi", ".msp", ".ps1", ".scr", ".svg", ".vbe", ".vbs", ".wsf", ".xhtml",
}

# --- Proxies, sessions and cookies ----------------------------------------------
# Set DJANGO_BEHIND_PROXY=true only when a reverse proxy / load balancer in front of the app
# sets X-Forwarded-Proto and X-Forwarded-For and strips any values sent by clients.
BEHIND_PROXY = env_bool("DJANGO_BEHIND_PROXY")
if BEHIND_PROXY:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# How many proxies append to X-Forwarded-For; used to find the real client IP for the audit log.
TRUSTED_PROXY_COUNT = int(env("DJANGO_TRUSTED_PROXY_COUNT", "1" if BEHIND_PROXY else "0"))
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")  # e.g. https://crm-api.yourcompany.com

# Sessions are only used by the Django admin; the API is stateless (bearer tokens).
SESSION_ENGINE = "django.contrib.sessions.backends.db"
SESSION_COOKIE_AGE = 8 * 60 * 60                          # one working day
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"   # Lax (not Strict) so the redirect back from Microsoft keeps the session
SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]  # load balancer health checks often use plain HTTP
# Turn on once the site is HTTPS-only for good, e.g. 31536000 (one year). Read Django's HSTS docs first.
SECURE_HSTS_SECONDS = int(env("DJANGO_HSTS_SECONDS", "0"))

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("DJANGO_TIME_ZONE", "America/La_Paz")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {
        app: {"handlers": ["console"], "level": env("DJANGO_LOG_LEVEL", "INFO")}
        for app in ("core", "accounts", "audit", "files")
    },
}
