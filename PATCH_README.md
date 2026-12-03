# Urban Threads backend foundation patch

This overlay adds two separate backend services while preserving the existing frontend apps, root `.env`, and database containers.

## Added

- `services/automation-api`: FastAPI, async SQLAlchemy, PostgreSQL, Alembic, health probes, organizations, conversations, messages and a server-to-server public-catalog adapter.
- `services/urban-threads-api`: Django 5.2 + DRF, PostgreSQL, Django Admin, commerce models, public catalog APIs, service-token-protected customer/order endpoints, ticket creation, and an idempotent synthetic demo-data command.
- `infrastructure/docker/docker-compose.backends.yml`: optional Compose overlay that adds both API containers to the existing root database services.
- Service READMEs, Dockerfiles, initial migrations, tests, OpenAPI/Swagger documentation, an idempotent demo-data command, and a safe `.env` secret setup script.

## Before starting

1. Back up your Git working tree or commit your current frontend/database work.
2. Extract this archive at the project root, allowing the `services/` folders to merge.
3. From the repository root, run `python3 scripts/add_backend_secrets.py`. It adds `AUTOMATION_SERVICE_TOKEN` and `DJANGO_SECRET_KEY` to the existing `.env`, preserves other settings and existing non-placeholder secrets, restricts file permissions, and does not print secret values. Do not replace your `.env`. Keep existing database variables and DSNs. `AUTOMATION_SERVICE_TOKEN` is the backend-to-backend credential for the Django private API.
4. Confirm your root `.env` has the existing variables:
   `AUTOMATION_POSTGRES_DB`, `AUTOMATION_POSTGRES_USER`, `AUTOMATION_POSTGRES_PASSWORD`, `URBAN_POSTGRES_DB`, `URBAN_POSTGRES_USER`, `URBAN_POSTGRES_PASSWORD`.
5. Keep `.env` out of Git.

## Start using Docker Compose

From the repository root:
```bash
docker compose -f docker-compose.yml -f infrastructure/docker/docker-compose.backends.yml config --quiet
docker compose -f docker-compose.yml -f infrastructure/docker/docker-compose.backends.yml up -d --build
docker compose -f docker-compose.yml -f infrastructure/docker/docker-compose.backends.yml ps
```

Populate synthetic Urban Threads data:
```bash
docker compose -f docker-compose.yml -f infrastructure/docker/docker-compose.backends.yml exec urban-threads-api python manage.py seed_demo
```

Health checks:
```bash
curl http://127.0.0.1:8000/health/live
curl http://127.0.0.1:8000/health/ready
curl http://127.0.0.1:8001/health/live
curl http://127.0.0.1:8001/health/ready
```

FastAPI docs: `http://127.0.0.1:8000/docs`
Django Admin: `http://127.0.0.1:8001/admin/`

## Local development instead of backend containers

Install each backend separately in its own `.venv`. Set root `.env` with:
- `AUTOMATION_DATABASE_URL=postgresql+asyncpg://...@127.0.0.1:5541/automation_platform`
- `URBAN_DATABASE_URL=postgresql://...@127.0.0.1:5542/urban_threads`
- `AUTOMATION_SERVICE_TOKEN=...`
- `DJANGO_SECRET_KEY=...`

Run Alembic for FastAPI and `python manage.py migrate` for Django before starting each server. The compose overlay and local host-run setup are alternatives; do not run both APIs on the same ports simultaneously.

## Current scope and deliberate next work

This patch creates sound service foundations and initial domain functionality. The Automation API intentionally refuses production mode until platform authentication, RBAC, and tenant-scoped authorization exist; the Django service also refuses production mode with `DEBUG=true`. It does not claim to finish all nine AI agency service modules. Next milestones should implement:
1. Identity/authentication, roles, tenant-aware authorization and audited admin actions.
2. Django business workflows: safe order/ticket creation, inventory adjustments, idempotency and approval gates.
3. FastAPI integration client for the Urban Threads API, webhook verification and retry/outbox patterns.
4. AI model adapter, retrieval, tool allowlists, human handoff and workflow orchestration.
5. Seed/demo fixtures, contract tests, end-to-end tests and CI.
Never enable LLM-driven direct database access. Sensitive actions must require verified identity and explicit human approval.
