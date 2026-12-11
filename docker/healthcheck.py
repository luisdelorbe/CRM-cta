"""Docker health check: GET /api/health/ inside the container.

Sends the first DJANGO_ALLOWED_HOSTS entry as the Host header, so the check passes even when
"localhost" isn't an allowed host in production.
"""
import os
import sys
import urllib.request

hosts = [h.strip() for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost").split(",") if h.strip()]
host = next((h for h in hosts if h != "*"), "localhost").lstrip(".")
port = os.environ.get("PORT", "8000")

request = urllib.request.Request(f"http://127.0.0.1:{port}/api/health/", headers={"Host": host})
try:
    with urllib.request.urlopen(request, timeout=4) as response:
        sys.exit(0 if response.status == 200 else 1)
except Exception as exc:  # noqa: BLE001
    print(f"health check failed: {exc}", file=sys.stderr)
    sys.exit(1)
