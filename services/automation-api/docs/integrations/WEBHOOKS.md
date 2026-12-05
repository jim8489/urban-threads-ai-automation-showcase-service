# Webhook delivery contract

## Inbound events

The platform issues a per-endpoint signing secret once at creation and again
only during explicit rotation. Send JSON to
`POST /api/v1/webhooks/inbound/{endpoint_id}` with these headers:

- `X-Webhook-Event-Id`: stable provider event ID (deduplication key).
- `X-Webhook-Event-Type`: event name such as `order.created`.
- `X-Webhook-Timestamp`: Unix timestamp in seconds.
- `X-Webhook-Signature`: `v1=<hex HMAC-SHA256>`.

The signature is HMAC-SHA256 over canonical JSON metadata containing the timestamp, event ID and event type, followed by a newline and the exact raw request body.
Timestamps outside the configured replay window are rejected. The event ID is
unique per endpoint; retransmission returns an accepted duplicate response.
Payloads are bounded by `WEBHOOK_MAX_PAYLOAD_BYTES`.

## Outbound events

A delivery is first written to the database outbox in the same transaction as
the business event. A worker sends `POST` with `X-Webhook-Id`,
`X-Webhook-Event`, `X-Webhook-Timestamp`, and `X-Webhook-Signature` using the same signature construction over the timestamp, event ID, event type and exact request body. Only 2xx responses
are successful. Transient network errors, 408, 425, 429 and 5xx responses are
retried with capped exponential backoff. Permanent 4xx responses and exhausted
attempts go to `dead_letter` for inspection.

Run one worker batch with:

```bash
python -m app.webhook_worker --once --limit 50
```

Run this command under a process supervisor or scheduled worker service in a
real deployment. Do not rely on FastAPI in-process background tasks for durable
webhook delivery.


## Payload privacy and retention

Inbound and outbound webhook payload bodies are encrypted with AES-256-GCM at
rest. The organization event API decrypts inbox payloads only for owners and
administrators. The same encryption key ring is used for integration secrets
and webhook signing secrets; key rotation must include all webhook payloads.
Run `python -m app.modules.integration_maintenance` after deploying the new
active key and before removing old key material. Keep old keys available until
the rotation command reports zero remaining records under the old key.

Inbound event processing retries known transient payload/configuration failures
with bounded exponential backoff. Events that exhaust the configured attempt
count enter `failed`; an owner/admin can replay a failed event through the
organization API. Disabled inbound endpoints and outbound subscriptions can be
re-enabled without recreating their identifiers.

Payload retention defaults to 90 days. Run
`python -m app.modules.integration_maintenance --prune-webhook-payloads` as a
scheduled maintenance job. Pruning replaces old terminal payload bodies with an encrypted retention
marker but retains event/delivery IDs and status metadata to preserve
deduplication. Expired payloads cannot be manually replayed.

Outbound destinations are restricted by the operator-managed exact hostname
allowlist. Production deployments must also enforce network egress controls
that block cloud metadata endpoints and unapproved private networks; hostname
allowlisting alone is not a substitute for infrastructure-level egress policy
or DNS-rebinding defenses.

The HMAC v1 canonical input covers the timestamp, event ID, event type and
exact raw request body. The event ID/type headers therefore cannot be changed
without invalidating the signature. The signature is transmitted as
`X-Webhook-Signature: v1=<hex digest>`.


Inbound requests use `X-Webhook-Event-Id` and `X-Webhook-Event-Type` for the
signed event identity. Outbound deliveries use `X-Webhook-Id` and
`X-Webhook-Event`. The HMAC canonical input binds the timestamp, event ID,
event type and exact raw JSON body for both directions.
