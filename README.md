# Internal CRM: backend

The backend API for the internal CRM, built in Django. The screens live in a separate frontend
app, which calls this API. Everyone signs in with their Microsoft 365 work account (Microsoft
Entra ID); there are no local passwords.

This is **Phase 0 (Foundation)** of the roadmap: sign-in, roles, teams, record-level permissions,
an audit log of every change, and central document storage. Later phases (catalog, CRM core and
tasks, visits/reports/email, inventory) are added as new Django apps in this same project, on the
same database: one application split into modules, not microservices.

## What's included

| App | What it does |
|---|---|
| `accounts` | Users (keyed on the Entra object ID), Entra app roles mirrored as groups, teams and team leads, sign-in for the API and for the Django admin |
| `core` | Shared building blocks: `OwnedModel` (record-level permissions), `OwnedRecordViewSet`, `role_required`, health check |
| `audit` | Append-only audit log: every create/update/delete of tracked models with old → new values, plus sign-ins, refused sign-ins, role changes and downloads |
| `files` | Documents in central storage (server disk or Azure Blob Storage), attached to records, downloaded only through the API after a permission check |

- API docs (OpenAPI / Swagger UI) at `/api/docs/`, schema at `/api/schema/`
- Django admin at `/admin/` for IT: deactivate people, manage teams, read the audit log
- 69 automated tests; Microsoft is faked, so they run offline
- Docker image and a compose setup with PostgreSQL (`Dockerfile`, `compose.yaml`)

## How sign-in works

```
Frontend (MSAL.js)  ── signs the person in with Microsoft, gets an access token for the CRM API
        │  Authorization: Bearer <access token>
        ▼
This API  ── checks the token on every call: Microsoft's signature, our tenant, this API as
             audience, not expired, the access_as_user scope. Creates the user on their first call
             and refreshes name, email and roles from every token.
```

- **Roles** are Entra *app roles*: `Admin`, `Sales`, `Warehouse`, `Viewer`. IT assigns them to
  Entra groups. They arrive inside each token, so a role removed in Entra stops working when the
  frontend's token expires (about an hour).
- **Admin** can do everything and opens the Django admin. **Viewer** is read-only.
- **Teams** are managed in the CRM by Admins (`/api/v1/teams/` or the Django admin).
- The API is stateless: no cookies or sessions, so no CSRF to deal with in the frontend.

## 1. Register the app in Entra (with your Microsoft 365 admin)

One app registration, "Internal CRM", serves the API, holds the roles and signs people in to the
Django admin.

1. Microsoft Entra admin center > Applications > App registrations > **New registration**
   - Name: `Internal CRM`
   - Supported account types: **Accounts in this organizational directory only**
2. **Overview**: copy the *Application (client) ID* and *Directory (tenant) ID*.
3. **Expose an API**
   - Application ID URI: accept the default `api://<client id>`
   - Add a scope: name `access_as_user`, *Admins and users* can consent, enabled
4. **Manifest**: set `"requestedAccessTokenVersion": 2` (in the `api` section; older manifests
   call it `accessTokenAcceptedVersion`). The API only accepts v2 tokens.
5. **App roles** > Create app role, four times. Allowed member types: Users/Groups. Values must
   match exactly: `Admin`, `Sales`, `Warehouse`, `Viewer`.
6. **Authentication**
   - Add platform **Single-page application** with the frontend's address, e.g.
     `http://localhost:5173` (and the production one later)
   - Add platform **Web** for the Django admin: `http://localhost:8000/auth/callback/`, and
     add `http://localhost:8000/auth/signed-out/` as well (production equivalents later)
7. **Certificates & secrets** > New client secret (only needed for the Django admin's sign-in).
   Copy the value now (it's shown once) and note its expiry date.
8. **API permissions**: keep Microsoft Graph `User.Read`; **Grant admin consent**.
9. Enterprise applications > Internal CRM:
   - **Properties**: *Assignment required?* **Yes**
   - **Users and groups**: assign Entra groups (or people) to each role

The frontend can use this same registration (its client ID is `ENTRA_CLIENT_ID`), or its own
registration with `api://<client id>/access_as_user` added under *API permissions*. In that case,
put the frontend's client ID in `ENTRA_ALLOWED_CLIENT_APPS` to refuse tokens requested by any other app.

## 2. Run locally

Needs Python 3.12 or newer.

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # fill in the values from step 1
set -a && source .env && set +a                       # load the variables (or use direnv)
python manage.py migrate                              # creates tables and the four role groups
python manage.py runserver
```

- http://localhost:8000/api/docs/: API documentation (open without sign-in while `DJANGO_DEBUG=true`)
- http://localhost:8000/admin/: Django admin (Microsoft sign-in, Admin role only)
- http://localhost:8000/api/health/: health check

## 2b. Or run it with Docker

Needs Docker Desktop (Windows/macOS) or Docker Engine with Compose. This starts PostgreSQL,
applies the migrations, then starts the API with gunicorn, as in production:

```bash
cp .env.example .env              # fill in the values from step 1
docker compose up --build         # http://localhost:8000/api/docs/
```

- Data lives in Docker volumes (`db-data` for PostgreSQL, `media` for uploaded documents), so it
  survives `docker compose down`. `docker compose down -v` deletes it.
- `DATABASE_URL` in `.env` is ignored here: compose points the API at its own PostgreSQL.
- Keep `DJANGO_DEBUG=true` locally. With `false`, every plain-HTTP request is redirected to HTTPS.
- Run the tests on PostgreSQL: `docker compose run --rm api python manage.py test --settings=crm.test_settings`
- A Django command: `docker compose run --rm api python manage.py <command>`
- If `pip` fails during the build with `CERTIFICATE_VERIFY_FAILED`, your network inspects HTTPS.
  Ask IT for the company's CA certificate and build with
  `docker build -t crm-api --secret id=ca_bundle,src=company-ca.pem .`

**In production**, run the same image (`docker build -t crm-api .`):

1. `docker run --env-file prod.env crm-api python manage.py migrate --noinput`. This is a separate
   release step, before starting the new version; it's never run automatically at startup.
2. Then start the API container(s) with the same environment, which must include `DATABASE_URL`
   (PostgreSQL): without it the container reports itself unhealthy. They listen on port 8000 and
   need HTTPS in front (a load balancer or reverse proxy) with `DJANGO_BEHIND_PROXY=true`.

The image runs as an unprivileged user, has a built-in health check (`/api/health/`), and serves
the admin's static files itself. Mount a volume on `/app/media`, or use `FILE_STORAGE=azure`
(build with `--build-arg WITH_AZURE_STORAGE=true`). Tune with `GUNICORN_WORKERS` (default 3) and
`GUNICORN_TIMEOUT` (default 120 s).

## 3. Run the tests

```bash
python manage.py test --settings=crm.test_settings
```

No `.env` or tenant needed: the tests sign their own tokens. GitHub Actions runs them on
PostgreSQL for every push and pull request (`.github/workflows/tests.yml`), together with
`manage.py check`, a missing-migrations check and API schema validation.

## Calling the API from the frontend

```js
// MSAL.js (e.g. @azure/msal-browser or @azure/msal-react)
const scopes = [`api://${CLIENT_ID}/access_as_user`];
const { accessToken } = await msal.acquireTokenSilent({ scopes, account });
const me = await fetch(`${API}/api/v1/me/`, { headers: { Authorization: `Bearer ${accessToken}` } });
```

Call `/api/v1/me/` first: it returns the person's roles, teams, `is_admin` and `can_write`,
which decide what the frontend shows. Errors: `401` means get a new token, `403` means the person
isn't allowed, `503` means Microsoft's keys couldn't be fetched (try again).

| Endpoint | Who | What |
|---|---|---|
| `GET /api/v1/me/` | everyone | Profile, roles, teams, permissions |
| `GET /api/v1/users/` | everyone | People, for pickers (`?search=`, `?team=`, `?role=`) |
| `PATCH /api/v1/users/{id}/` | Admin | `{"is_active": false}` blocks someone's next call |
| `/api/v1/teams/` | read: everyone; write: Admin | Teams; members under `/teams/{id}/members/` |
| `/api/v1/documents/` | per record rules | Upload (multipart), list (`?record_type=&record_id=`), edit, delete |
| `GET /api/v1/documents/{id}/download/` | per record rules | The file, always as a download |
| `GET /api/v1/audit-log/` | Admin; or anyone for one record they can see | Who changed what (`?record_type=&record_id=` for a record's history) |

## Record-level permissions

Business records inherit from `core.models.OwnedModel`, which gives them an `owner` and an optional `team`:

- **Admins** see and change everything.
- Everyone else **sees** the records they own and the records of their teams.
- **Changing or deleting** a record takes its owner, the lead of its team, or an Admin.
- Only an Admin or the team lead can **give a record to someone else**, and only to a team member.
- You can only **share** a record with a team you belong to.
- **Viewer**-only users never change anything.
- Documents are also visible to everyone who can see the record they're attached to.

## Adding a module (later phases)

```bash
python manage.py startapp catalog
```

```python
# catalog/models.py
from core.models import OwnedModel

class Product(OwnedModel):
    sku = models.CharField(max_length=50, unique=True)
    ...

# catalog/apps.py, in ready():
from audit.tracking import track
from files import registry
track(Product)                     # every change goes to the audit log
registry.register(Product)         # documents can be attached to products

# catalog/api.py
from core.permissions import role_required
from core.serializers import OwnedRecordSerializer
from core.views import OwnedRecordViewSet

class ProductSerializer(OwnedRecordSerializer):
    class Meta:
        model = Product
        fields = ["id", "sku", ..., *OwnedRecordSerializer.OWNED_FIELDS]

class ProductViewSet(OwnedRecordViewSet):
    queryset = Product.objects.all()
    serializer_class = ProductSerializer
    permission_classes = OwnedRecordViewSet.permission_classes + [role_required("Sales", "Warehouse")]
```

Then add the app to `INSTALLED_APPS`, register the viewset in `crm/api_urls.py`, and run
`makemigrations`. Records that everyone shares (like a product catalog) can use plain models with
role checks instead of `OwnedModel`.

## Adding a role

Add it in Entra (App roles) and in `CRM_ROLES` in `crm/settings.py` (and in
`CRM_READ_ONLY_ROLES` if it's read-only). Its Django group is created at the first sign-in.

## How offboarding works

- When IT disables someone in Entra or removes them from the CRM groups, they can't get a new
  token. Their current token stops working within about an hour.
- To cut access immediately, untick *Active* on the user in the Django admin, or
  `PATCH /api/v1/users/{id}/ {"is_active": false}`. Their next API call is refused.
- People are never deleted, so their records and audit history keep pointing at them.

## Before going to production

- PostgreSQL (`DATABASE_URL`) instead of SQLite
- HTTPS everywhere; `DJANGO_DEBUG=false`, a long random `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`,
  and `CORS_ALLOWED_ORIGINS` set to the frontend's real address
- Behind a load balancer or reverse proxy: `DJANGO_BEHIND_PROXY=true`, the right
  `DJANGO_TRUSTED_PROXY_COUNT`, and `DJANGO_CSRF_TRUSTED_ORIGINS` for the admin. Only do this
  if the proxy overwrites `X-Forwarded-Proto` and `X-Forwarded-For`.
- Files: `FILE_STORAGE=azure` (install `django-storages[azure]`), or back up `MEDIA_ROOT`.
  Never let the web server serve `MEDIA_ROOT` directly.
- Store `ENTRA_CLIENT_SECRET` in a secrets vault, and put a calendar reminder before it expires
- Use the Docker image (section 2b), or without Docker: `python manage.py collectstatic`, then
  `gunicorn crm.wsgi --config docker/gunicorn.conf.py`
- Run `python manage.py check --deploy`; turn on HSTS (`DJANGO_HSTS_SECONDS`) once HTTPS is final
- Backups of the database (and the audit log in it) from day one
