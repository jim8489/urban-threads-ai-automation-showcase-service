# Urban Threads Business API

Django + Django REST Framework service simulating the commerce system of the Urban Threads demo client.

## Local setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
python manage.py migrate
python manage.py seed_demo
python manage.py createsuperuser
python manage.py runserver 127.0.0.1:8001
```

Admin: `http://127.0.0.1:8001/admin/`
Swagger UI: `http://127.0.0.1:8001/api/docs/`
OpenAPI schema: `http://127.0.0.1:8001/api/schema/`

## API

- `GET /health/live` and `/health/ready`
- `GET /api/v1/categories/`
- `GET /api/v1/products/` (active catalog only; search/order filters)
- `GET /api/v1/customers/` (requires `X-Service-Token`)
- `GET /api/v1/orders/` (requires `X-Service-Token`)
- `POST /api/v1/tickets/` (requires `X-Service-Token`)

The `seed_demo` management command creates deterministic synthetic categories, products, stock, customers, orders and a support ticket. It is safe to run more than once. Use Django Admin to inspect and manage them.

## Security notes

Public catalog endpoints expose only active product data. Customer and order endpoints require a backend-only shared service token; never expose this token in browser JavaScript. This is a local demo foundation, not complete customer authentication or production commerce. Before public deployment, add end-user identity verification, object-level authorization, audited write workflows, stricter throttling, secret rotation, webhook signing, and tests for cross-customer access.

<!-- M6 ADDENDUM: c17cf1d38d71 -->
## M6 public storefront endpoints

- `GET /api/v1/store/products/` — active synthetic product catalogue with search and category filters
- `GET /api/v1/store/products/{slug}/` — public product details and available stock
- `POST /api/v1/store/orders/demo/` — idempotent synthetic checkout; requires `Idempotency-Key`
- `POST /api/v1/store/orders/verification/request/` — request a one-time code to the checkout email
- `POST /api/v1/store/orders/verification/confirm/` — consume the six-digit code and return a minimal verified-order view

The public storefront does not receive the backend service token. Order details are not disclosed by order number and email alone. In development, the console email backend prints the verification code to the Django process output. Payments, stock reservations and shipping information are synthetic; no live payment or courier service is contacted.
