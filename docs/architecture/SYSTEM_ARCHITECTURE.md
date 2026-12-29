# System Architecture Diagram

**Diagram source**: [`diagrams/system-architecture.mmd`](diagrams/system-architecture.mmd)
**Purpose**: show every runtime component, how they communicate, and which integrations are optional vs. load-bearing.
**Scope**: container-level (Docker Compose services) and the clients/external systems that talk to them. Does not descend into individual classes — see the ERD and Sequence Diagrams documents for that level of detail.

## Diagram

```mermaid
flowchart TB
    subgraph Clients["Clients"]
        Browser["Tenant User Browser\n(React SPA)"]
        PlatAdminBrowser["Platform Admin Browser\n(/platform-admin, HTTP Basic)"]
        CISystem["External CI/CD System\n(service-token bearer auth)"]
    end

    subgraph Edge["Edge / Reverse Proxy (prod only)"]
        Nginx["nginx reverse proxy\ndeploy/nginx/reverse-proxy.conf\nTLS termination, CSP headers"]
    end

    subgraph Frontend["Frontend Container (web)"]
        SPA["React 18 + TypeScript + Vite\nfrontend/src\nTanStack Query, react-hook-form, zod"]
    end

    subgraph Backend["Backend Container (api)"]
        FastAPI["FastAPI app\nbackend/app/main.py\n33 routers under /api/v1"]
        AuthCore["app/core/auth.py\nSessionContext, require_permission()"]
        RateLimit["slowapi rate limiter\napp/core/rate_limit.py"]
        AIApi["app/api/ai.py + services/ai/\nqueue AI executions (202),\nGET /ai/executions/{id} for polling,\nagent registry sync from TOML"]
        KnowledgeApi["app/api/ai_knowledge.py\nservices/ai/knowledge.py, rules.py, conditions.py\n/ai/knowledge/* (upload, approve, full-text search)\n/ai/rules/* (versions, approve, evaluate)\nno model call (ADR-230)"]
        PDFCore["app/core/pdf_report.py\nreportlab"]
        Storage["app/core/storage.py\nLocalFilesystemStorage / S3CompatibleStorage"]
    end

    subgraph WorkerC["Worker Container (worker)"]
        Worker["app/worker.py\njob loop + sweep thread\n(retries, reaper, SLA,\nreports, advisory locks,\nAI execution expiry + retention)"]
        KnowledgeJob["knowledge_extract job (main job loop)\nservices/ai/extraction.py\npypdf per page, DOCX (defusedxml), TXT/MD\n-> chunks of about 1200 chars"]
        AILane["AI lane thread\n(job_type ai_execution, one at a time)\nRunContext: tools + call_model\nLocalProvider (local_provider.py)\nprompts.py + JSON schemas"]
    end

    subgraph AIModelC["AI Model Server Container (ollama)"]
        Ollama["Ollama model server (ollama container, local)\nollama/ollama, CPU only\none model loaded, one request at a time\nmodels in qtesthub_ollama volume"]
    end

    subgraph DataPlane["Data Plane"]
        Postgres[("PostgreSQL 16\nRow-Level Security per tenant_id\nHash-chained audit_logs")]
        AttachVol[("Attachments Volume\n/data/attachments\n(or S3-compatible bucket)\nalso knowledge document files")]
    end

    subgraph External["External Services (optional)"]
        SMTP["SMTP Server\n(MFA + notification email, real mode)"]
        S3["S3 / S3-compatible Object Store"]
        Sentry["Sentry\n(error monitoring, optional)"]
        Prometheus["Prometheus\n(metrics, optional, internal network)"]
    end

    Browser -- "HTTPS, cookies (qth_session)" --> Nginx
    PlatAdminBrowser -- "HTTPS, HTTP Basic" --> Nginx
    Nginx --> SPA
    Nginx -- "/api/v1/*" --> FastAPI
    SPA -- "fetch, same-origin /api/v1" --> FastAPI

    CISystem -- "POST /api/v1/ci/{tenant_id}/webhooks/test-results\nBearer service-token" --> FastAPI

    FastAPI --> AuthCore
    FastAPI --> RateLimit
    FastAPI --> AIApi
    FastAPI --> KnowledgeApi
    FastAPI --> PDFCore
    FastAPI --> Storage
    FastAPI <-- "SQLAlchemy 2.0 + psycopg\nset_tenant_context() GUC" --> Postgres
    KnowledgeApi -- "save / read / delete\ndocument files" --> Storage
    KnowledgeApi <-- "ai_knowledge_sources / chunks (tsvector),\ninsurance_rules / versions (RLS)" --> Postgres
    Storage --> AttachVol
    Storage -. "STORAGE_BACKEND=s3" .-> S3
    AILane -- "HTTP POST /api/chat\n(http://ollama:11434, internal network,\nschema-constrained JSON, no API key)" --> Ollama
    AIApi -. "GET /ai/status only\n(model availability check)" .-> Ollama
    FastAPI -. "MFA_DELIVERY_MODE=real\nNOTIFICATION_EMAIL_DELIVERY_MODE=real" .-> SMTP
    FastAPI -. "SENTRY_DSN set" .-> Sentry
    Prometheus -. "scrape GET /api/v1/ops/metrics\nBearer METRICS_TOKEN (not via nginx)" .-> FastAPI

    Worker <-- "background_jobs table\n(RLS-exempt, cross-tenant scan)" --> Postgres
    Worker --> Storage
    Worker --> AILane
    Worker --> KnowledgeJob
    KnowledgeJob -- "read document file" --> Storage
    KnowledgeJob -- "ai_knowledge_chunks,\nextraction_status (RLS)" --> Postgres
    AILane <-- "ai_executions, ai_execution_steps,\nai_usage_logs, tools search_knowledge /\nevaluate_rules (RLS, tenant context)" --> Postgres
    Worker -. "report_schedule_service\nreportlab PDF + SMTP" .-> SMTP

    classDef external fill:#eee,stroke:#999,stroke-dasharray: 3 3;
    class SMTP,S3,Sentry,Prometheus,CISystem external;
```

## Component descriptions

| Component | Source | Notes |
|---|---|---|
| React SPA | `frontend/src/` (Vite, TypeScript, TanStack Query, react-hook-form + zod, Tailwind-based UI primitives under `frontend/src/components/ui/`) | Built and served by the `web` container (`frontend/Dockerfile`); in prod sits behind nginx. |
| FastAPI app | `backend/app/main.py` | Registers 33 routers (see table below), 3 custom exception handlers, CORS + correlation-id + request-logging middleware, slowapi rate-limit middleware, optional Sentry init gated by `settings.sentry_enabled`. |
| `app/core/auth.py` | Session/MFA/RBAC resolution | `SessionContext` dataclass, `get_current_context`, `require_permission()`/`require_any_permission()` FastAPI dependencies, IP-allowlist enforcement (`_enforce_ip_allowlist`). |
| `app/core/ai/` | Local model provider (ADR-228, ADR-229) | `local_provider.py` (`LocalProvider`, the only provider in `registry.py`, key `"local"`) has one method, `complete_json(task, prompt, schema, max_tokens)`: it calls `POST {LOCAL_AI_BASE_URL}/api/chat` on the Ollama model server with `stream: false` and `format` set to the JSON Schema of a Pydantic contract from `prompts.py`, so the model can only answer in the requested shape, and the same contract validates the answer; timeouts, a missing model (HTTP 404) or malformed output raise `AIProviderError`. No API key. Model and URL come from `app/core/config.py` (`local_ai_model`, `local_ai_base_url`, overridable via `LOCAL_AI_MODEL` / `LOCAL_AI_BASE_URL`; `ai_request_timeout_seconds` 300). It is called only from the worker AI lane; `model_status()` (`GET /api/tags`) backs `GET /api/v1/ai/status`, the only API route that talks to Ollama. |
| `app/services/ai/` | AI platform (ADR-229) | Agent registry (`registry.py`, TOML definitions in `agents/` synced to the global `ai_agents` / `ai_agent_versions` tables), executions (`executions.py`: the five feature routes and `POST /ai/agents/{key}/run` insert an `ai_executions` row plus a `background_jobs` row of type `ai_execution` and answer 202; the browser polls `GET /ai/executions/{id}`), `RunContext` (`runtime.py`: `use_tool` and `call_model`, the only path to the model, one retry, one `ai_execution_steps` row per tool use or model attempt and one `ai_usage_logs` row per model call) and typed tools (`tools.py`: L0 reads and L1 drafts over existing services, run as the initiating user). |
| `app/api/ai_knowledge.py` + `app/services/ai/{knowledge,extraction,rules,conditions}.py` | AI knowledge base and insurance rules (ADR-230) | Routes under `/api/v1/ai/knowledge/*` and `/api/v1/ai/rules/*`, gated by `ai.knowledge.view/manage/approve` and `ai.rules.view/manage/approve`. An upload is checked (type, size, content signature, plan storage limit, malware scan), saved through `app/core/storage.py` and queued as a `knowledge_extract` job. Approval is maker-checker, and approving a new version supersedes the old one. Search is Postgres full-text over `ai_knowledge_chunks.tsv`, limited to approved, in-date documents the caller may see, with citations. Rule versions are frozen once submitted; evaluation uses the version in force on `as_of` and a pure three-valued evaluator (`conditions.py`, `Decimal`). No model call anywhere. The same search and evaluation are the L0 tools `search_knowledge` and `evaluate_rules`. The UI is the Knowledge and Rules tabs on `/ai`. |
| Ollama model server | `ollama` service (`ollama/ollama` image) in both compose files | Local AI model server, CPU only, one model loaded and one request at a time; internal URL `http://ollama:11434` (no published port in prod; dev binds `127.0.0.1:11434` only); models live in the `qtesthub_ollama` volume and are installed once with `ollama pull`. Prompts and tenant data never leave the organization's server. |
| `app/core/pdf_report.py` | reportlab-based PDF rendering | Chosen over `weasyprint` specifically because it is pure-Python with no system `pango`/`cairo`/`gdk-pixbuf` dependency chain, avoiding any Dockerfile change. |
| `app/core/storage.py` | Pluggable attachment storage | `LocalFilesystemStorage` (default) or `S3CompatibleStorage` (`STORAGE_BACKEND=s3`), same interface, swapped purely at the service layer (ADR-053). Also holds the uploaded knowledge documents (keys `{tenant_id}/knowledge/...`, ADR-230). |
| `app/worker.py` | Background job polling loop | Same container image as `api`, different entrypoint/command. Three threads in one process (ADR-213, ADR-229): the job loop (imports and exports, with retries for exports, and `knowledge_extract` text extraction, ADR-230) and a sweep thread (stale-job reaper 60s, SLA breaches 300s, scheduled reports 900s, allocation reminders and job retention hourly, audit checkpoints, AI executions: expire runs queued over 30 minutes and fail abandoned running ones, AI execution retention: purge after 90 days). Each sweep holds a Postgres advisory lock, so several `worker` replicas are safe. The third, the AI lane, claims only `ai_execution` jobs and runs one at a time, so exports and imports never wait behind a model call; the main job loop excludes them (`AI_WORKER_LANE_ENABLED=false` puts them back on the main loop). |
| PostgreSQL 16 | `db` service | Row-Level Security policies applied per tenant-scoped table (migration-defined); hash-chained, insert-only `audit_logs` with UPDATE/DELETE grants revoked for the application role (`qtesthub_app`) — only the owner role (used for migrations only) can alter schema. |
| Attachments volume | `qtesthub_attachments` Docker volume, mounted into both `api` and `worker` | Bytes never stored as DB blobs (ADR-012); metadata lives in the `attachments` table. |

## Routers registered (`backend/app/main.py`, all under `/api/v1`)

`platform`, `auth`, `users`, `projects`, `test_cases`, `csv_import`, `execution`, `defects`, `reporting`, `audit`, `attachments`, `comments`, `notifications`, `settings`, `requirements`, `ai`, `ai_knowledge`, `test_assets`, `test_modules`, `search`, `export`, `field_customization`, `templates`, `test_data`, `service_tokens`, `roles`, `ci`, `report_schedule`, `shared_steps`, `test_data_sets`, `test_suites`, `test_plans`.

## Deployment topology — dev vs. prod

- **Dev** (`docker-compose.yml`): `db` port 5432 exposed to host for direct inspection; `api`/`web` built with no reverse proxy, `web` served by Vite's own dev server on port 5173; no TLS. Named volumes: `qtesthub_pgdata`, `qtesthub_attachments`, `qtesthub_ollama` (local AI models).
- **Prod** (`docker-compose.prod.yml`): explicit Compose `name: qtesthub-prod` (added after a real Tier-0 incident where an unnamed prod teardown wiped the dev stack's volumes) — critical operational note: `docker compose -f docker-compose.prod.yml down -v` must never be run against a directory where the dev compose file could also resolve to the same project name. `db` has **no host port mapping** — reachable only from other containers on the compose network. `api` requires `CORS_ALLOW_ORIGINS`, `AI_CREDENTIAL_ENCRYPTION_KEY`, and database credentials with no insecure defaults (`${VAR:?...}` substitutions refuse to start the container if unset); `MFA_DELIVERY_MODE`/`NOTIFICATION_EMAIL_DELIVERY_MODE` default to `real` in prod (vs. `simulated` in dev). `app/core/config.py::validate_for_production()` additionally fails the application at import time (before serving a single request) if `ENVIRONMENT=production` and any of: MFA still simulated, `DATABASE_URL` still the dev default, or CORS still unset/wildcarded. The schema is migrated by a one-shot `migrate` service that `api` waits for (ADR-215), and every service has a memory and CPU limit.
- **Reverse proxy** (`deploy/nginx/reverse-proxy.conf`, prod only): TLS termination, Content-Security-Policy headers (added during the localStorage/XSS security-hardening pass), routes `/api/v1/*` to `api`, everything else to `web`.
- **Health checks**: `api` and `web` have HTTP-based health checks (`/api/v1/ready` does a real `SELECT 1` round-trip, distinct from the liveness-only `/api/v1/health` — SAAS-GAP-16 fix). `worker` has a `/proc`-scanning health check instead (it serves no HTTP endpoint at all — Docker's default inherited HTTP healthcheck from the shared image always failed for this container until this was fixed).

## Technical observations

- **Optional vs. load-bearing externals**: SMTP (only required when either MFA or notification delivery mode is `real`), S3 (only when `STORAGE_BACKEND=s3`), and Sentry (purely additive error monitoring) are all designed to degrade gracefully when unconfigured — each follows the same "empty config value means feature is off, not broken" convention (`smtp_host`, `sentry_dsn` all default to `""`). The AI features no longer use an external service: they run on the in-deployment Ollama model server and are switched on per tenant (`tenants.ai_enabled`); `AI_CREDENTIAL_ENCRYPTION_KEY` now only encrypts platform-admin MFA secrets.
- **No cache/broker layer exists in this stack** (no Redis, no Celery) — this is a deliberate, documented constraint (see `app/core/rate_limit.py`'s own comment) that shaped both the background-job design (DB-backed queue, not a message broker) and the rate limiter (in-process `slowapi`, which means rate limits are per-process and would need a Redis-backed limiter to hold correctly across a horizontally-scaled multi-process deployment — **Requires Clarification** if horizontal scaling of the `api` service is ever planned).
