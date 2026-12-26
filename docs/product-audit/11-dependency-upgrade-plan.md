# Dependency upgrade plan: FastAPI, Starlette, Pydantic

Written in Stage 2 Wave 5, item 5.3 (audit items S2 and BE13). This is a plan. No version was changed in 5.3.

## Why it cannot wait

`pip-audit -r backend/requirements.txt` (pip-audit 2.10.1, run 2026-12-26) reports **15 known vulnerabilities in 2 packages**:

| Package | Pinned | Advisories | Fixed in |
|---|---|---|---|
| starlette | 0.41.3 (pulled in by `fastapi==0.115.6`) | 14 (PYSEC-2026-161, 248, 249, 1941, 1942, 2280, 2281; several listed twice) | 0.47.2, 0.49.1, 1.0.1, 1.1.0, 1.3.0 and 1.3.1 |
| pillow | 13.0.0 (pulled in by `reportlab`) | CVE-2026-137940 | not shown in the pip-audit output; look it up when doing step 1 |

`fastapi==0.115.6` caps Starlette below 0.42, so Starlette cannot be fixed by itself. The pin has to move. The `security` job in CI runs `pip-audit` as a blocking step, so that job should be failing on this finding. I did not read the CI history to confirm.

Current latest releases (from `pip index`, same day): fastapi 0.168.5, starlette 1.11.2.

PyJWT (BE13): `PyJWT[crypto]==2.15.0` is in `requirements.txt` but `git grep "import jwt\|from jwt" -- app` finds no import in `app/`. It looks unused. Confirm with the test suite and remove it in the same pull request as the first step below, which removes one dependency and the `cryptography` extra it pulls in. (`cryptography` itself stays if anything else needs it.)

## Order of work

Each step is its own pull request, merged only when the gates below are green.

1. **Housekeeping, no behaviour change.** Remove PyJWT if unused. Raise `pillow` by constraining it directly (it arrives through `reportlab`, so add an explicit `pillow>=<fixed version>` line with a comment). Gate: full backend suite, PDF export tests.
2. **Pydantic.** 2.10.4 → latest 2.x. Same major version, so the risk is in validation messages and JSON schema output, which the API tests and the `api-specification` doc assert on. Gate: full backend suite, `sync_docs --check`.
3. **FastAPI and Starlette together.** Move `fastapi` to a release whose Starlette range includes a fixed version, and let it resolve Starlette. Do this in two hops if needed (for example 0.115 → 0.12x → current) so a failure points at a small change.
4. **Verify, then pin.** Once the set resolves and passes, freeze the resolved set with hashes (see "Locking").

## What is likely to break, and where to look

| Area | Why | Check |
|---|---|---|
| `BaseHTTPMiddleware` users | `log_requests`, security headers and the metrics middleware (`app/core/ops_metrics.py`) are written against it. Starlette has changed how background tasks, contextvars and streaming responses interact with it. | `tests/test_log_context.py`, `tests/test_metrics.py`, `tests/test_security_hardening.py` |
| ContextVars across the threadpool | Sync dependencies run in a copied context. The `actor_var` holder pattern depends on this. | `tests/test_log_context.py` |
| `slowapi==0.1.10` | It is old and wraps Starlette request handling. It may need a newer release or a replacement. | the rate-limit tests in `tests/test_security_hardening.py` and `tests/test_reliability.py` |
| `TestClient` and `httpx` | Starlette's test client tracks `httpx`; `httpx==0.28.1` is pinned. | the whole suite |
| Route and response behaviour | 404 and 405 handling, trailing-slash redirects, `Response` header casing. | `tests/route_permissions.txt` sweep; `tests/test_route_permissions.py` |
| Request body limits and multipart | `python-multipart==0.0.31` and upload handling. | attachment and CSV import tests |
| Pydantic v2 minor changes | stricter coercion, changed error text. | tests that assert on error `detail` strings |
| `fastapi` deprecations | `on_event` startup hooks, if any remain. | search `app/main.py` for `on_event` |

## Gates for every step

1. Backend: the full suite, not a subset. (The suite takes hours on the development machine; use CI for it.)
2. `ruff check .` and `mypy app` (both blocking since 5.3).
3. `python -m scripts.sync_docs --check`.
4. Container check: build the production image and start it with the hardened settings from `docker-compose.prod.yml` (read-only filesystem, no capabilities). The `/ready` and `/api/v1/ops/metrics` endpoints must answer, and `docker stop` must still exit 0 within the grace period.
5. At least one real browser session: sign in, create a project, upload an attachment, export a report as PDF and as XLSX. This has not been run against any build in Stage 2 and is the most valuable manual check.
6. `pip-audit -r backend/requirements.txt` reports nothing.

## Locking

`requirements.txt` pins direct dependencies only; transitive ones (starlette, pillow, anyio, and others) float to whatever resolves on the day. That is how Starlette stayed vulnerable unnoticed behind the FastAPI pin. After the upgrade:

- Generate a fully pinned lock with hashes (`pip-compile --generate-hashes` or `uv pip compile --generate-hashes`) and install from it in the `Dockerfile` with `--require-hashes`.
- Keep `requirements.txt` as the human-edited input, and regenerate the lock in the same pull request as any change to it.
- Pin the base images by digest (`python:3.12-slim`, `postgres:16`, `nginx`, `clamav`) and let a scheduled job open update pull requests. Today they are tags, which can change between two builds of the same commit.
- Add Dependabot or Renovate for pip, npm, docker and GitHub Actions, grouped weekly, so upgrades arrive in small steps rather than as one large catch-up like this one.

## Done in 5.5

The upgrade was applied (ADR-226).

| Package | Before | After |
|---|---|---|
| `fastapi` | 0.115.6 | 0.136.3 |
| `starlette` | 0.41.3 (implied) | 1.11.2, pinned |
| `pydantic` | 2.10.4 | 2.14.4 |
| `pydantic-settings` | 2.7.0 | 2.16.4 |
| `PyJWT[crypto]` | 2.15.0 | removed (nothing imports `jwt`) |

FastAPI stops at 0.136.3 on purpose. From 0.137, included routers stay lazy and `app.routes` no longer lists every route, which breaks the route-permission sweep, the malformed-id sweep and the metrics route label. Moving past it needs those adapted first. Starlette is pinned so a FastAPI range cannot hold it back again.

Gates run: full backend suite 2,385 tests (one deselected as before), `ruff check .`, `mypy app`, `pip-audit`. `pip-audit` now reports only Pillow CVE-2026-137940, which has no fixed version published. The lock file, base image digests and Dependabot from the section above are still not done.
