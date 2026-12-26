.PHONY: up down logs migrate seed lint format-check typecheck test-backend test-frontend build docs-check check backup backup-check

# ---- Checks: the same commands CI runs, runnable before pushing --------------------------------
# These run on the host (Python 3.12 with backend/requirements*.txt, Node 20 with frontend deps).
# `make check` is the quick gate; the test suites are separate because they are slow.
lint:
	cd backend && ruff check .
	cd frontend && npm run lint

# Only Python files changed against origin/main, as in CI.
format-check:
	cd backend && files=$$(git diff --name-only --diff-filter=d origin/main -- 'backend/*.py' ':!backend/alembic/versions' | sed 's#^backend/##'); \
	  if [ -n "$$files" ]; then ruff format --check $$files; else echo "no Python files changed"; fi

typecheck:
	cd backend && mypy app
	cd frontend && npx tsc -b --noEmit

test-backend:
	cd backend && python -m pytest tests -q --log-level=CRITICAL --cov=app --cov-report=term:skip-covered --cov-fail-under=93 \
	  --deselect tests/test_csv_import.py::test_bulk_import_2000_rows_under_2_5_seconds

test-frontend:
	cd frontend && npm run test:coverage

build:
	cd frontend && npm run build && npm run check:bundle

# Mirrored documentation under backend/app/docs_content must match docs/.
docs-check:
	cd backend && python -m scripts.sync_docs --check

check: lint format-check typecheck docs-check

# ---- Backups (production host; see docs/deployment/BACKUP_AND_RESTORE.md) ---------------------------------
backup:
	scripts/backup_all.sh

backup-check:
	scripts/backup_check.sh

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f

# Migrations run automatically on api container startup (see
# backend/Dockerfile); this target is for re-running them manually,
# e.g. after pulling new migrations without rebuilding.
migrate:
	docker compose exec api alembic upgrade head

# Bootstrap the first platform administrator (ADR-008). Not exposed over
# HTTP by design; usage: make seed EMAIL=owner@qtesthub.local PASSWORD=ChangeMe123!
seed:
	docker compose exec api python -m scripts.seed_platform_admin --email $(EMAIL) --password $(PASSWORD)
