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
- `POST /api/v1/auth/register`
- `POST /api/v1/auth/verify-email`
- `POST /api/v1/auth/resend-verification`
- `POST /api/v1/auth/login`
- `POST /api/v1/auth/forgot-password`
- `POST /api/v1/auth/reset-password`
- `POST /api/v1/auth/logout`
- `GET /api/v1/auth/me`
- `GET /api/v1/organizations`
- `POST /api/v1/organizations`
- `GET /api/v1/organizations/{id}/members`
- `POST /api/v1/organizations/{id}/invitations`
- `POST /api/v1/invitations/accept`
- `GET /api/v1/organizations/{id}/audit-logs`

## Important security status
## Current security foundation

The Automation API currently provides:

- User registration and email verification
- Login and logout
- Password recovery
- Server-managed hashed sessions
- Session-bound CSRF protection
- Persistent authentication rate limits
- Organization memberships and role helpers
- Tenant-scoped conversation access
- Organization invitation and membership APIs
- Audit-event recording

The API remains a development service. Production mode is intentionally
blocked while subscription management, tenant-aware integration
credentials, AI execution controls, deployment security and the
production-readiness review are completed.

Never expose the backend service token in browser code or give an LLM
direct database access.