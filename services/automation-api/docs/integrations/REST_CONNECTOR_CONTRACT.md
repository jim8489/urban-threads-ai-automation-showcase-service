# Generic REST connector contract

The automation platform uses provider adapters to normalize different business
systems. The `custom_rest` provider accepts any language/framework that exposes
the following HTTPS JSON contract. Provider-specific adapters can translate
other APIs later without changing AI agents, billing or tenant isolation.

## Required endpoints

- `GET /health/ready` returns `{"status":"ready"}` when the API can serve requests.
- `GET /api/v1/products/?search=<query>` returns a paginated object with
  `count`, `next`, `previous`, and `results`. Product result fields follow the
  `UrbanThreadsProduct` schema in `app/modules/integration_schemas.py`.
- `GET /api/v1/customers/?search=<query>` returns paginated `results` with
  `id`, `email`, `first_name`, and `last_name`.
- `GET /api/v1/orders/{order_id}/` returns `id`, `order_number`, `status`,
  `currency`, `total`, `customer` (with `id` and `email`), and `items`.
- `POST /api/v1/tickets/` accepts `customer`, `subject`, and `description`,
  then returns `id` and `status`.

## Authentication

Configure one of `auth_mode=none`, `auth_mode=bearer`, or
`auth_mode=api_key_header`, or `auth_mode=oauth2_client_credentials`. For
OAuth client credentials, set `config.client_id`, `config.token_url`, and
optionally `config.scope`, then supply `credentials.client_secret`. The token
endpoint host must also be operator-approved. Access tokens are fetched at
request time and cached only in the short-lived connector instance. Secrets are
entered through the encrypted `credentials` request field; never put them in
`config`.

## Operational requirements

Use TLS, stable identifiers, bounded pagination, JSON errors, and reasonable
rate limits. The connector disables redirects, uses bounded timeouts, and
retries only safe GET requests. Non-idempotent POST requests are not retried.
The platform operator must approve each remote hostname in the exact
`INTEGRATION_ALLOWED_HOSTS` allowlist before a tenant can connect it.

New integrations start in `pending` state. They cannot execute catalog or
business operations until an owner/admin runs the connection test and receives
a successful readiness response. Credential rotation or endpoint/configuration
changes return a connection to `pending`; repeat the connection test before use.

Connector operations also require an active/trialing subscription and remain
subject to the organization's shared integration allowance. Integration
connections, inbound webhook endpoints and outbound webhook subscriptions each
consume one integration slot while enabled.


## Authentication notes

The connector supports no authentication, bearer tokens, a named API-key header,
and OAuth 2.0 client_credentials. It does not implement browser-based OAuth
Authorization Code/PKCE or refresh-token consent flows. Those require dedicated
provider adapters and are not implied by the generic adapter.


Connector responses are streamed and capped at 2 MiB. OAuth token responses are
capped at 64 KiB. Redirects are rejected, environment proxy variables are not
trusted, and only GET operations are retried automatically.

## M5 order-search extension

The connector contract also supports `GET /api/v1/orders/?search=<term>` for a
paginated order list. Each result includes `id`, `order_number`, `status`, `currency`,
`total`, a `customer` object with `id` and `email`, optional `tracking_reference`,
and `items`. The Automation API still performs an exact order-number and checkout
email match before disclosing order details to a visitor.
