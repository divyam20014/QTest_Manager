FROM python:3.12-slim

WORKDIR /app

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Tier 0 / ADR-052: run the app as a non-root user. The container still
# starts as root (default) so the entrypoint can fix up ownership of
# /data/attachments -- a mounted volume whose on-disk ownership from a
# previous (pre-hardening) run may still be root -- before dropping
# privileges, rather than baking a chown in at build time that a
# runtime volume mount would shadow anyway.
# Stage 2, 5.2: privileges are dropped with `exec setpriv` (not `su`, which stays behind as a
# parent process) and the app is started with `exec`, so uvicorn is PID 1 and receives
# SIGTERM from `docker stop` directly and shuts down cleanly.
RUN addgroup --system app && adduser --system --ingroup app app \
    && mkdir -p /data/attachments

# ADR-113: WEB_CONCURRENCY = number of uvicorn worker processes (default 2). Each has
# its own SQLAlchemy pool (DB_POOL_SIZE + DB_MAX_OVERFLOW) and its own in-memory
# rate-limit/report-cache state; keep workers x (pool + overflow) well under
# Postgres max_connections.
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=5s --retries=10 --start-period=10s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/ready')" || exit 1

CMD ["sh", "-c", "chown -R app:app /data/attachments && if [ -n \"$PROMETHEUS_MULTIPROC_DIR\" ]; then rm -rf \"$PROMETHEUS_MULTIPROC_DIR\" && mkdir -p \"$PROMETHEUS_MULTIPROC_DIR\" && chown app:app \"$PROMETHEUS_MULTIPROC_DIR\"; fi && exec setpriv --reuid=app --regid=app --init-groups sh -c 'HOME=/home/app; alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-2} --timeout-keep-alive 30'"]
