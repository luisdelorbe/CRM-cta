# syntax=docker/dockerfile:1
# Internal CRM backend: Django API served by gunicorn.
#   docker build -t crm-api .
#   docker build -t crm-api --build-arg WITH_AZURE_STORAGE=true .   # for FILE_STORAGE=azure
# On a network that inspects HTTPS (pip fails with CERTIFICATE_VERIFY_FAILED), pass the company's
# CA certificate. It's only used while installing packages and isn't stored in the image:
#   docker build -t crm-api --secret id=ca_bundle,src=company-ca.pem .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Run as an unprivileged user, never as root.
RUN groupadd --system app && useradd --system --gid app --home-dir /app --no-create-home app

# Dependencies first, so code changes don't reinstall them.
ARG WITH_AZURE_STORAGE=false
COPY requirements.txt .
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -s /run/secrets/ca_bundle ]; then export PIP_CERT=/run/secrets/ca_bundle; fi \
 && pip install -r requirements.txt \
 && if [ "$WITH_AZURE_STORAGE" = "true" ]; then pip install "django-storages[azure]~=1.14"; fi

COPY . .

# Admin static files are collected into the image and served by WhiteNoise.
# The settings need these variables to load; the values are placeholders used only for this step.
RUN DJANGO_SECRET_KEY=collectstatic-only \
    ENTRA_TENANT_ID=00000000-0000-0000-0000-000000000000 \
    ENTRA_CLIENT_ID=00000000-0000-0000-0000-000000000000 \
    python manage.py collectstatic --noinput --verbosity 0 \
 && mkdir -p /app/media \
 && chown app:app /app/media

USER app
EXPOSE 8000
# Uploaded documents when FILE_STORAGE=local: mount a volume here, or they're lost with the container.
VOLUME ["/app/media"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD ["python", "docker/healthcheck.py"]

# Database migrations are a separate step: `docker run <image> python manage.py migrate`
# (compose.yaml runs it as the "migrate" service before the API starts).
CMD ["gunicorn", "crm.wsgi", "--config", "docker/gunicorn.conf.py"]
