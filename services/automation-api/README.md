# Automation API

FastAPI service for AI orchestration, conversations, tenant-facing platform data and future agent/workflow modules.

## Local setup

From this directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Set the root project's `.env` values shown in the root patch instructions. Never commit `.env`.

```bash
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Docs: `http://127.0.0.1:8000/docs`

## Endpoints

- `GET /health/live` — process liveness, independent of PostgreSQL
- `GET /health/ready` — database readiness
- `POST /api/v1/organizations`
- `GET /api/v1/integrations/urban-threads/products` — reads the public catalog through the Django API
- `GET /api/v1/organizations`
- `POST /api/v1/conversations`
- `POST /api/v1/conversations/{id}/messages`
- `GET /api/v1/conversations/{id}/messages`

## Important security status

This is a local development foundation, not an internet-ready deployment. The Automation API deliberately refuses `APP_ENV=production` until platform authentication, RBAC, and tenant-scoped authorization are implemented. User authentication, RBAC, tenant-scoped authorization, rate limiting, audit trails, idempotency, abuse controls and secret rotation are deliberate next milestones. Do not expose this API publicly or put privileged service credentials in browser code. Tenant ownership checks must be added before production. The Urban Threads catalog adapter is deliberately limited to public product information; private customer/order data is not proxied until identity verification is implemented.
