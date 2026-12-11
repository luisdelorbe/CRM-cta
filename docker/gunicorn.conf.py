"""gunicorn settings, from environment variables with sensible defaults."""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
# Rule of thumb: 2-4 workers per CPU core. Each worker handles one request at a time.
workers = int(os.environ.get("GUNICORN_WORKERS", "3"))
# Long enough for a 25 MB upload or download on a slow connection.
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
# Restart workers now and then, so a slow memory leak can never take the service down.
max_requests = 1000
max_requests_jitter = 100
# Logs to the container's output: `docker compose logs api`.
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
# Worker heartbeats in memory, not on the container's disk.
worker_tmp_dir = "/dev/shm"
