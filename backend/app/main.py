import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import text
from sqlalchemy.exc import DataError, DBAPIError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from app.api import (
    access_rules,
    ai,
    ai_copilot,
    ai_insurance,
    ai_knowledge,
    ai_quality,
    attachments,
    audit,
    auth,
    calendar,
    ci,
    comments,
    csv_import,
    dashboards,
    defects,
    delivery_reports,
    execution,
    export,
    field_customization,
    global_library,
    import_export,
    marketing,
    my_work,
    notifications,
    onboarding,
    planning,
    platform,
    platform_auth,
    project_dashboards,
    projects,
    report_builder,
    report_schedule,
    reporting,
    repository,
    repository_allocations,
    repository_analytics,
    repository_io,
    repository_suites,
    requirements,
    resource,
    roles,
    saved_views,
    search,
    service_tokens,
    shared_steps,
    tasks,
    teams,
    templates,
    test_assets,
    test_cases,
    test_data,
    test_data_sets,
    test_modules,
    test_plans,
    test_suites,
    user_guide,
    user_pins,
    users,
    workspace,
)
from app.api import (
    settings as settings_api,
)
from app.core import ops_metrics
from app.core.audit import record_audit_event
from app.core.auth import client_ip
from app.core.config import get_settings, validate_for_production
from app.core.db import SessionLocal, engine, set_tenant_context
from app.core.errors import ARCHIVED_SQLSTATE, AppError, ProjectArchivedError
from app.core.log_safety import redact_path
from app.core.logging import actor_var, configure_logging, logger, request_id_var
from app.core.pii import PII_HINT, count_foreign_pii, mask_pii
from app.core.rate_limit import limiter
from app.core.responses import envelope
from app.services.platform_audit_service import client_ip_var

settings = get_settings()
# Deployment-hardening pass: fail loudly at import time (before the app
# object or anything else is built) rather than let an insecure production
# deployment serve even a single request.
validate_for_production(settings)
configure_logging(settings.log_level, service_name="qtesthub-api")

# Tier 0 / ADR-052: optional error monitoring. A no-op when SENTRY_DSN is
# unset (dev/test), matching the fail-quiet-when-unconfigured convention
# used elsewhere (ai_credential_encryption_key, smtp_host) -- this one is
# "quiet" rather than "fail loud" because losing error reporting is not as
# dangerous as e.g. silently not sending an MFA code.
if settings.sentry_enabled:
    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.sentry_dsn, environment=settings.environment, traces_sample_rate=0.0
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    logger.info("Q-Vera API starting up (environment=%s)", settings.environment)
    ops_metrics.prune_dead_workers()
    # ADR-229: a malformed agent file or one naming a missing tool stops the start here,
    # not at someone's first AI run.
    from app.services.ai import executions as ai_executions

    ai_executions.validate_registry()
    yield


# The interactive API docs and the schema list every route and field: only in development.
_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9._-]{1,128}")
_dev = settings.environment == "development"
app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    lifespan=lifespan,
    docs_url="/docs" if _dev else None,
    redoc_url="/redoc" if _dev else None,
    openapi_url="/openapi.json" if _dev else None,
)
app.state.limiter = limiter
app.add_middleware(SlowAPIMiddleware)


async def mask_pii_in_response(request: Request, call_next):
    """Masks emails and mobile numbers in JSON responses (app.core.pii). Added before GZip so it
    sees the body uncompressed. Only requests that went through the session dependency have a
    viewer; the unauthenticated endpoints only ever return the caller's own data."""
    response = await call_next(request)
    viewer = getattr(request.state, "pii_viewer", None)
    if viewer is None or not response.headers.get("content-type", "").startswith(
        "application/json"
    ):
        return response
    body = b"".join([chunk async for chunk in response.body_iterator])
    headers = {k: v for k, v in response.headers.items() if k.lower() != "content-length"}
    if viewer.reveal:
        # The audit log is the record itself: auditing each read of it would add an event per page.
        if PII_HINT.search(body) and not request.url.path.startswith("/api/v1/audit-logs"):
            await run_in_threadpool(_audit_reveal, request, viewer, body)
        return Response(body, response.status_code, headers, response.media_type)
    try:
        masked = json.dumps(mask_pii(json.loads(body), viewer), separators=(",", ":")).encode()
    except ValueError:
        masked = body
    return Response(masked, response.status_code, headers, response.media_type)


def _audit_reveal(request: Request, viewer, body: bytes) -> None:
    """One audit event for a response that showed other people's contact details unmasked. Holds
    the route and a count, never the values. A failure here never fails the request."""
    try:
        shown = count_foreign_pii(json.loads(body), viewer)
        if not shown or viewer.tenant_id is None:
            return
        with SessionLocal() as db:
            set_tenant_context(db, str(viewer.tenant_id))
            record_audit_event(
                db,
                tenant_id=viewer.tenant_id,
                user_id=viewer.user_id,
                action="pii.revealed",
                entity_type="pii_reveal",
                entity_id=viewer.user_id,
                metadata={"method": request.method, "path": request.url.path, "values": shown},
            )
            db.commit()
    except Exception:  # noqa: BLE001 - auditing must not break the response
        logger.exception("could not audit a PII reveal")


app.add_middleware(BaseHTTPMiddleware, dispatch=mask_pii_in_response)
# ADR-113: compress JSON/CSV bodies of 1 KB and up (list pages are 15-30 KB of
# highly repetitive JSON). Added before CORS so CORS stays the outer layer.
app.add_middleware(GZipMiddleware, minimum_size=1024)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_allow_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Accept", "Authorization", "Idempotency-Key", "X-Request-ID"],
    # ADR-071: lets the SPA read the server-chosen filename of a file download
    # (fetch + blob) instead of falling back to a generic name.
    expose_headers=["Content-Disposition", "X-Result-Truncated"],
)


# Headers every API response carries. The API only returns JSON/files, so its CSP forbids
# everything; the SPA's own CSP is set where it is served (nginx, the Vite dev server).
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-site",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
}
_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    for name, value in _SECURITY_HEADERS.items():
        # the Swagger UI needs scripts and styles, so it keeps no CSP of its own
        if name == "Content-Security-Policy" and request.url.path.startswith(_DOC_PATHS):
            continue
        response.headers.setdefault(name, value)
    if settings.environment != "development":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
        )
    # API responses carry personal data and session-scoped content: never cached.
    if request.url.path.startswith("/api/") and not request.url.path.startswith(_DOC_PATHS):
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("Pragma", "no-cache")
    return response


@app.middleware("http")
async def correlation_id(request: Request, call_next):
    # Tier 0 / ADR-052: propagate/generate a per-request id so every log
    # line emitted while handling this request (across service code, not
    # just this middleware) can be correlated, and so a client/proxy that
    # already generated one upstream is honored rather than overwritten.
    incoming = request.headers.get("x-request-id")
    # Only well-formed ids are echoed: an unbounded or odd-charset client value
    # would otherwise be written verbatim into every log line and response.
    request_id = incoming if incoming and _REQUEST_ID_RE.fullmatch(incoming) else str(uuid.uuid4())
    token = request_id_var.set(request_id)
    try:
        response = await call_next(request)
    finally:
        request_id_var.reset(token)
    response.headers["x-request-id"] = request_id
    return response


@app.middleware("http")
async def platform_audit_client_ip(request: Request, call_next):
    # ADR-082: lets the platform audit trail record the caller's IP from
    # anywhere in the service layer without threading `request` through it.
    token = client_ip_var.set(client_ip(request))
    try:
        return await call_next(request)
    finally:
        client_ip_var.reset(token)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    # Filled in by the sign-in check (core.auth) so this line, and every line logged while the
    # request is handled, names the tenant and user it was for.
    actor: dict[str, str] = {}
    actor_token = actor_var.set(actor)
    try:
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000
        logger.info(
            "%s %s %s %.1fms",
            request.method,
            redact_path(request.url.path),
            response.status_code,
            duration_ms,
        )
    finally:
        actor_var.reset(actor_token)
    return response


@app.middleware("http")
async def record_metrics(request: Request, call_next):
    # Outermost, so it times the whole request. The metrics endpoint is not counted: a scrape
    # should not show up in the numbers it is reading.
    if request.url.path == ops_metrics.METRICS_PATH:
        return await call_next(request)
    start = time.perf_counter()
    status = 500  # what a request that raises past every handler ends as
    ops_metrics.IN_FLIGHT.inc()
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        ops_metrics.IN_FLIGHT.dec()
        route = ops_metrics.route_label(request)
        ops_metrics.REQUESTS.labels(request.method, route, str(status)).inc()
        ops_metrics.DURATION.labels(request.method, route).observe(time.perf_counter() - start)
        ops_metrics.observe_pool(engine)


@app.exception_handler(AppError)
def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    error: dict = {"code": exc.code, "message": exc.message}
    fields = getattr(exc, "fields", None)
    if fields:
        error["fields"] = fields
    return JSONResponse(status_code=exc.status_code, content={"data": None, "error": error})


# ADR-088: FastAPI's default 422 body is `{"detail": [...]}`, which is not this
# API's envelope (the frontend showed "Request failed"). Same status, enveloped.
@app.exception_handler(RequestValidationError)
def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
    message = first.get("msg", "Invalid request")
    # ADR-116: every offending field, not only the first (`error.fields`).
    fields: dict[str, str] = {}
    for item in exc.errors():
        key = ".".join(str(part) for part in item.get("loc", ()) if part != "body")
        fields.setdefault(key or "body", str(item.get("msg", "Invalid value")))
    return JSONResponse(
        status_code=422,
        content={
            "data": None,
            "error": {
                "code": "validation_error",
                "message": f"{where}: {message}" if where else message,
                "fields": fields,
            },
        },
    )


# ADR-088: a value the database refuses to adapt/cast (e.g. a malformed UUID that
# slipped past schema typing into a raw query) is a bad request, not a server
# fault. Never echoes the driver message.
@app.exception_handler(DBAPIError)
def handle_db_error(request: Request, exc: DBAPIError) -> JSONResponse:
    # ADR-140: the database's archived-project guard. Anything else stays unexpected.
    if getattr(exc.orig, "sqlstate", None) == ARCHIVED_SQLSTATE:
        return handle_app_error(request, ProjectArchivedError())
    return handle_unexpected_error(request, exc)


@app.exception_handler(DataError)
def handle_db_data_error(request: Request, exc: DataError) -> JSONResponse:
    logger.warning(
        "DataError on %s %s: %s", request.method, request.url.path, type(exc.orig).__name__
    )
    return JSONResponse(
        status_code=422,
        content={
            "data": None,
            "error": {"code": "invalid_value", "message": "A supplied value is malformed."},
        },
    )


@app.exception_handler(RateLimitExceeded)
def handle_rate_limit(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    logger.warning(
        "security_event=rate_limited path=%s client=%s", request.url.path, request.client
    )
    return JSONResponse(
        status_code=429,
        content={
            "data": None,
            "error": {
                "code": "rate_limited",
                "message": "Too many attempts. Please wait and try again.",
            },
        },
    )


# SAAS-GAP-15: a genuine unhandled bug previously fell through to Starlette's
# default error shape instead of this app's consistent envelope, which broke
# the frontend's uniform ApiError handling at exactly the moment something
# had already gone wrong. Logs the real exception server-side (never leaked
# to the client) and returns a generic, envelope-shaped 500.
@app.exception_handler(Exception)
def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={
            "data": None,
            "error": {"code": "internal_error", "message": "An unexpected error occurred."},
        },
    )


app.include_router(platform.router, prefix="/api/v1")
app.include_router(global_library.platform_router, prefix="/api/v1")
app.include_router(global_library.tenant_router, prefix="/api/v1")
app.include_router(repository_allocations.router, prefix="/api/v1")
app.include_router(repository_analytics.router, prefix="/api/v1")
app.include_router(repository_io.router, prefix="/api/v1")
app.include_router(repository_suites.router, prefix="/api/v1")
app.include_router(repository.router, prefix="/api/v1")
app.include_router(platform_auth.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(users.router, prefix="/api/v1")
app.include_router(projects.router, prefix="/api/v1")
app.include_router(teams.router, prefix="/api/v1")
app.include_router(planning.router, prefix="/api/v1")
app.include_router(delivery_reports.router, prefix="/api/v1")
app.include_router(resource.router, prefix="/api/v1")
app.include_router(import_export.router, prefix="/api/v1")
app.include_router(test_cases.router, prefix="/api/v1")
app.include_router(csv_import.router, prefix="/api/v1")
app.include_router(execution.router, prefix="/api/v1")
app.include_router(defects.router, prefix="/api/v1")
app.include_router(reporting.router, prefix="/api/v1")
app.include_router(audit.router, prefix="/api/v1")
app.include_router(user_guide.router, prefix="/api/v1")
app.include_router(attachments.router, prefix="/api/v1")
app.include_router(comments.router, prefix="/api/v1")
app.include_router(notifications.router, prefix="/api/v1")
app.include_router(workspace.router, prefix="/api/v1")
app.include_router(settings_api.router, prefix="/api/v1")
app.include_router(requirements.router, prefix="/api/v1")
app.include_router(tasks.router, prefix="/api/v1")
app.include_router(ai.router, prefix="/api/v1")
app.include_router(ai_knowledge.router, prefix="/api/v1")
app.include_router(ai_insurance.router, prefix="/api/v1")
app.include_router(ai_copilot.router, prefix="/api/v1")
app.include_router(ai_quality.router, prefix="/api/v1")
app.include_router(test_assets.router, prefix="/api/v1")
app.include_router(test_modules.router, prefix="/api/v1")
app.include_router(search.router, prefix="/api/v1")
app.include_router(export.router, prefix="/api/v1")
app.include_router(field_customization.router, prefix="/api/v1")
app.include_router(templates.router, prefix="/api/v1")
app.include_router(test_data.router, prefix="/api/v1")
app.include_router(service_tokens.router, prefix="/api/v1")
app.include_router(access_rules.router, prefix="/api/v1")
app.include_router(roles.router, prefix="/api/v1")
app.include_router(ci.router, prefix="/api/v1")
app.include_router(report_schedule.router, prefix="/api/v1")
app.include_router(saved_views.router, prefix="/api/v1")
app.include_router(user_pins.router, prefix="/api/v1")
app.include_router(report_builder.router, prefix="/api/v1")
app.include_router(dashboards.router, prefix="/api/v1")
app.include_router(project_dashboards.router, prefix="/api/v1")
app.include_router(shared_steps.router, prefix="/api/v1")
app.include_router(test_data_sets.router, prefix="/api/v1")
app.include_router(test_suites.router, prefix="/api/v1")
app.include_router(test_plans.router, prefix="/api/v1")
app.include_router(my_work.router, prefix="/api/v1")
app.include_router(onboarding.router, prefix="/api/v1")
app.include_router(calendar.router, prefix="/api/v1")
app.include_router(marketing.public_router, prefix="/api/v1")
app.include_router(marketing.admin_router, prefix="/api/v1")


@app.get(
    ops_metrics.METRICS_PATH,
    include_in_schema=False,
    dependencies=[Depends(ops_metrics.require_metrics_token)],
)
def metrics_endpoint() -> Response:
    """Prometheus scrape target. 404 unless METRICS_TOKEN is set, then bearer-token only; the
    reverse proxies do not forward this path (ADR-223)."""
    ops_metrics.observe_pool(engine)
    body, content_type = ops_metrics.render()
    return Response(content=body, media_type=content_type)


@app.get("/api/v1/health")
def health() -> dict:
    return envelope({"status": "ok"})


# SAAS-GAP-16: liveness-only /health reports "healthy" even if the database
# connection pool is broken, defeating the point of an orchestrator health
# check. This does a cheap round trip to confirm real readiness.
@app.get("/api/v1/ready")
def ready() -> dict:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Readiness check failed: database unreachable")
        return JSONResponse(  # type: ignore[return-value]
            status_code=503,
            content={
                "data": None,
                "error": {"code": "not_ready", "message": "Database is not reachable."},
            },
        )
    return envelope({"status": "ready"})
