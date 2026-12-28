"""Production Gunicorn configuration for Render hosting."""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"

# Threaded sync workers handle I/O (DB, tile proxy, AI polling) with low RAM overhead.
worker_class = "gthread"
workers = max(1, int(os.environ.get("WEB_CONCURRENCY", "2")))
threads = max(1, int(os.environ.get("GUNICORN_THREADS", "4")))

# Keep preload_app=False so SQLAlchemy pools and file locks are never forked across workers.
preload_app = False

# Timeouts & slow-client protection
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
keepalive = 5

# Periodic worker recycling to guard against slow memory growth
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", "1000"))
max_requests_jitter = 100

# Bound HTTP request line/header sizes to resist request-smuggling / header-flood DoS
limit_request_line = 4094
limit_request_fields = 100
limit_request_field_size = 8190

# Log to stdout/stderr for Render log ingestion (do not log cookies/tokens)
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
access_log_format = '%(h)s "%(r)s" %(s)s %(b)s %(M)sms'
capture_output = True

# Use shared-memory temp dir when present (Linux containers) to avoid disk heartbeat stalls
if os.path.isdir("/dev/shm"):
    worker_tmp_dir = "/dev/shm"
