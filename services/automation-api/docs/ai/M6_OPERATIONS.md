# M6 — Urban Threads Storefront and Customer Widget

M6 delivers the first complete customer-facing support path against the synthetic
Urban Threads commerce simulator. It adds a real storefront, idempotent demo
checkout, email one-time-code order verification, an isolated cross-origin iframe
widget, visitor session handling, SSE chat responses and safe synchronous fallback.

## Service boundaries

- `apps/urban-threads` calls only the Django Urban Threads Business API for
  product catalogue, checkout and order tracking.
- `apps/chat-widget` is a separate React/Vite bundle. The installation loader
  creates a sandboxed, cross-origin iframe and supplies only the public widget
  identifier, widget origin and Automation API base URL.
- The widget calls only the FastAPI Automation API. It never receives the
  Django service token, model API key, integration credentials or database URLs.
- FastAPI resolves the widget installation and short-lived visitor token, checks
  both the iframe `Origin` and `X-Widget-Host-Origin`, and executes M5's typed,
  tenant-scoped AI service. Business facts continue to come from the approved
  integration connector.

## Local configuration

Add these public browser variables to the local environment used by the
Urban Threads Next.js app:

```dotenv
NEXT_PUBLIC_URBAN_THREADS_API_BASE_URL=http://localhost:8001
NEXT_PUBLIC_AUTOMATION_API_BASE_URL=http://localhost:8000
NEXT_PUBLIC_CHAT_WIDGET_ORIGIN=http://localhost:5173
NEXT_PUBLIC_URBAN_THREADS_WIDGET_PUBLIC_KEY=
```

The public widget key is an installation identifier, not an authentication
credential. Provision it using the authenticated AI widget-key management API
for the Urban Threads organization. Configure both the host storefront origin
and the iframe origin in the installation allowlist, for example:

- `http://localhost:3001` — parent storefront origin
- `http://localhost:5173` — widget iframe origin

For the tenant's Urban Threads connector when FastAPI and Django run in Docker, use `http://urban-threads-api:8001` as the integration base URL and ensure the root `.env` contains `INTEGRATION_ALLOWED_HOSTS=localhost,127.0.0.1,urban-threads-api`. This exact host is operator-allowlisted; development HTTP is not permitted for arbitrary destinations, and production still requires HTTPS.

Do not put `AUTOMATION_SERVICE_TOKEN`, `DJANGO_SECRET_KEY`, database URLs,
integration encryption keys or provider API keys in any `NEXT_PUBLIC_*` variable.

The Django Business API uses its console email backend by default in development.
A verification code is printed by the local Django server to simulate delivery;
real mail delivery is not required for this demonstration. A code expires after
10 minutes, is single-use and is limited to five attempts. The request endpoint
returns the same accepted response when an order/email pair does not match.

## Run the applications

From the project root, use the existing Compose files. This rebuilds only the
two API images and recreates only the two API containers; it does not remove,
recreate or reset either PostgreSQL container or volume:

```bash
docker compose \
  -f docker-compose.yml \
  -f infrastructure/docker/docker-compose.backends.yml \
  build automation-api urban-threads-api

docker compose \
  -f docker-compose.yml \
  -f infrastructure/docker/docker-compose.backends.yml \
  up -d --no-deps --force-recreate automation-api urban-threads-api
```

If the database containers are stopped, start them without deleting volumes:

```bash
docker compose \
  -f docker-compose.yml \
  -f infrastructure/docker/docker-compose.backends.yml \
  up -d automation-db urban-threads-db
```

Apply the Django migration and seed synthetic records:

```bash
cd services/urban-threads-api
python manage.py migrate
python manage.py seed_demo
cd ../..
```

Create `apps/urban-threads/.env.local` from the public template only if the file does not already exist. If it exists, merge the public `NEXT_PUBLIC_*` values manually; never overwrite existing local configuration.

Start the storefront:

```bash
cd apps/urban-threads
if [ ! -f .env.local ]; then cp .env.example .env.local; fi
npm ci
npm run dev -- --hostname 127.0.0.1 --port 3001
```

Start the widget development origin in another terminal:

```bash
cd apps/chat-widget
npm ci
npm run dev -- --host 127.0.0.1 --port 5173
```

The widget is intentionally not usable as a standalone page. Open the storefront
at `http://localhost:3001` and use the launcher injected by the storefront.

## API additions

Django public storefront endpoints:

- `GET /api/v1/store/products/`
- `GET /api/v1/store/products/{slug}/`
- `POST /api/v1/store/orders/demo/` — requires an `Idempotency-Key` header
- `POST /api/v1/store/orders/verification/request/`
- `POST /api/v1/store/orders/verification/confirm/`

Automation API widget endpoints:

- `POST /api/v1/widget/{public_key}/sessions`
- `POST /api/v1/widget/sessions/{conversation_id}/messages` — synchronous fallback
- `POST /api/v1/widget/sessions/{conversation_id}/messages/stream` — SSE primary path
- `GET /api/v1/widget/sessions/{conversation_id}/messages`

The visitor token is returned only when a session is created. The widget stores
it in tab-scoped `sessionStorage` and sends it only in `X-Widget-Session`.

## Streaming and disconnect semantics

The SSE response emits `start`, `delta`, `replace`, `done` and `error` events.
The assistant response is persisted once after orchestration completes. A browser
disconnect stops delivery of additional deltas but does not cancel the worker's
persistence task. Clients should use the same `client_message_id` when retrying
an uncertain request so M5 idempotency can return the existing message rather
than create a duplicate. The synchronous route remains available as a fallback
for older deployments or browsers without streaming support.

## Demo transaction integrity

Checkout accepts product IDs and quantities only. The Django API recalculates
prices, locks inventory rows and reserves available stock in one transaction.
It records `payment_status=demo_pending`; no real payment provider is called.
An identical idempotency key returns the previously created order. Stock and
price snapshots on order items remain authoritative even if catalogue prices
change later.

Private order status is not returned from an order number and email alone. The
Django API sends a one-time verification code to the checkout email (console
email backend in local development). After successful code verification, FastAPI
receives a minimal order response through the backend-only connector. The public
assistant reply excludes internal customer identifiers and contact details.

## Operational checks

- Run Django tests and `python manage.py makemigrations --check --dry-run`.
- Run FastAPI tests, Mypy and compileall; apply Alembic migrations and run
  `alembic check`.
- Build the Next.js storefront and Vite widget.
- Confirm the widget key allowlist includes both storefront and iframe origins.
- Verify the browser network panel shows no service token or private provider key.
- Verify a product question returns live API price and available stock.
- Verify wrong/expired/replayed order codes never disclose order data.
- Verify a disconnected SSE client does not create duplicate customer or
  assistant messages when it retries with the same client message ID.
- Verify a handoff stops AI responses and retains the conversation for staff.

This is a synthetic local demonstration, not a production payment, shipping or
customer-service deployment.


## Visitor session lifetime

Widget visitor bearer tokens expire after 24 hours by default. The lifetime is
operator-configurable through `AI_WIDGET_SESSION_TTL_SECONDS` (300 seconds to
7 days). Only a hash is persisted. Sessions created before this M6 expiry
column was deployed have no expiry and are invalidated; visitors can create a
new session from the widget.
