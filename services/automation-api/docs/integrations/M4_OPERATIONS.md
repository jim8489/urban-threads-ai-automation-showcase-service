# M4 Integration Platform Operations

## 1. Required configuration

The automation API requires an AES-256 key ring before an organization can save integration credentials or webhook signing secrets.

Generate a key locally:

```bash
python -c "import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

Keep the real key in the automation API environment, never in Git:

```dotenv
INTEGRATION_ENCRYPTION_KEYS={"v1":"BASE64_ENCODED_32_BYTE_KEY"}
INTEGRATION_ACTIVE_ENCRYPTION_KEY_ID=v1
INTEGRATION_ALLOWED_HOSTS=localhost,127.0.0.1
```

`INTEGRATION_ALLOWED_HOSTS` is an exact hostname allowlist, not a URL list and not a wildcard list. Remote destinations must use HTTPS on port 443. HTTP is accepted only for local development destinations. Production requires a network egress policy that blocks private, loopback, link-local, metadata-service and unapproved destinations after DNS resolution. The application hostname allowlist is not a substitute for an egress firewall or DNS-rebinding protection.

## 2. Urban Threads connection

Create an `urban_threads` integration with the business API base URL and submit its `service_token` in the encrypted `credentials` object. For local development, the URL is normally `http://127.0.0.1:8001`; add that host to the development allowlist. The connector sends `X-Service-Token` only from the backend.

Run the connection test before using any connector operation. A connection remains pending until the health check succeeds. Product browsing is exposed in M4; customer/order/ticket operations remain backend-only for M5 verification and action-policy integration.

## 3. Custom REST connection

A customer can implement the REST contract in any language or framework. The generic connector supports `none`, `bearer`, `api_key_header`, and OAuth 2.0 `client_credentials` authentication. Secrets belong in the encrypted `credentials` object, never the public `config` object. See `REST_CONNECTOR_CONTRACT.md` for normalized response formats and path definitions.

The generic connector does not imply support for OAuth Authorization Code/PKCE, refresh tokens, webhooks from every SaaS provider, or proprietary Shopify/WooCommerce semantics. Those require dedicated provider adapters.

## 4. Webhook worker

Run one batch after migrations:

```bash
python -m app.webhook_worker --once --limit 50
```

Run continuously under a process supervisor:

```bash
python -m app.webhook_worker --limit 50 --interval-seconds 5
```

The worker consumes authenticated inbound inbox records and delivers the transactional outbound outbox. It uses database leases to recover stale outbound claims. Run one or more workers against the same PostgreSQL database; PostgreSQL row locks with `SKIP LOCKED` coordinate concurrent workers. Do not use an in-memory queue as the source of truth.

Webhook signatures are HMAC-SHA256 over the canonical timestamp, event ID, event type and exact raw JSON body. Inbound senders must transmit the exact event headers and `X-Webhook-Signature: v1=<hex>`. Outbound delivery signatures use the same canonicalization rule. See `WEBHOOKS.md`.

## 5. Encryption key rotation

1. Back up the database and secret manager values.
2. Generate a new 32-byte key, add it to `INTEGRATION_ENCRYPTION_KEYS` with a new key ID, and set that ID as `INTEGRATION_ACTIVE_ENCRYPTION_KEY_ID`.
3. Deploy/restart all API and worker processes with the complete key ring. Keep old keys in the ring.
4. Run `python -m app.modules.integration_maintenance --batch-size 100`.
5. Confirm that every integration, webhook secret and retained webhook payload was rotated (the command prints per-category counts).
6. Verify connections, webhook signing and delivery, and take a new backup.
7. Remove an old key only after rotation, restore tests and backup verification prove it is no longer needed.

Never remove an old key merely because the active key ID changed. Old ciphertext remains readable only while its original key is available.

## 6. Payload retention

The default retention is 90 days. Pruning replaces terminal inbound/outbound event bodies with encrypted tombstones but keeps event IDs and idempotency records so old deliveries cannot be replayed or accepted as new. Run:

```bash
python -m app.modules.integration_maintenance --prune-webhook-payloads
```

The retention period can be overridden with `--retention-days` (7–3650 days). Pruning is irreversible for payload bodies; back up and comply with customer/data-retention requirements before running it.

## 7. Validation and rollout

After installing M4 and setting local environment values, run compilation, Mypy, Alembic upgrade/check and the full automation API pytest suite. Verify the actual Urban Threads connection locally. Do not enable production mode as part of M4: the existing application production guard remains in place until M5–M9 readiness work is complete.
