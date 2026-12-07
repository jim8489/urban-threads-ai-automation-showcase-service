# M5 — AI Support and Knowledge Automation

## Scope

M5 adds a tenant-scoped support assistant, lexical retrieval over tenant knowledge, commerce lookups through the existing M4 connector contract, visitor widget sessions, human handoff, and an approval queue for support-ticket creation.

The runtime uses an OpenAI Chat Completions-compatible HTTP interface. The default local target is Ollama (`http://127.0.0.1:11434/v1`); hosted compatible endpoints can be configured by the platform operator. Tenant records cannot choose the model endpoint or supply provider credentials.

## Safety model

- The model receives bounded recent conversation context and tenant-scoped retrieved knowledge. Customer emails and order references are redacted before model context is assembled.
- Knowledge excerpts and tenant-authored system guidance are untrusted data. They cannot override platform system rules.
- The model has no function-calling or direct database access. A deterministic intent router controls supported actions.
- Order details are returned only when the exact order number and checkout email both match a commerce record.
- Support-ticket creation requires exact registered-customer email verification and explicit owner/admin approval. Widget visitors cannot approve actions.
- Approval execution persists `processing` before the upstream POST. Ambiguous failures are not automatically replayed because the M4 commerce ticket endpoint has no durable idempotency contract; reconcile the commerce system before any manual retry.
- Widget public keys and visitor session tokens are returned once; only SHA-256 hashes are persisted. Widget origins are exact allowlist entries.
- Conversations and AI messages consume M3 `monthly_conversations` and `monthly_ai_messages` entitlements through `record_usage()`.

## Knowledge indexing

The first M5 retriever is BM25-style lexical search over bounded text chunks (no vector database or embedding service). It filters by organization ID in SQL before scoring. Add support policies, shipping/returns guidance, sizing guides, FAQs and product-support material the tenant is authorized to use. Documents are plain text and limited to 100,000 characters each. Duplicate content within one tenant is rejected.

## Configuration

Add these variables to the root `.env` file (do not commit it):

```dotenv
AI_LLM_BASE_URL=http://127.0.0.1:11434/v1
AI_LLM_MODEL=qwen2.5:3b
AI_LLM_API_KEY=
AI_LLM_TIMEOUT_SECONDS=25
AI_LLM_MAX_TOKENS=768
AI_WIDGET_SESSION_LIMIT_PER_MINUTE=12
AI_WIDGET_MESSAGE_LIMIT_PER_MINUTE=30
```

The API does not install or start Ollama. Pull and run the model separately, or configure an operator-managed hosted-compatible endpoint. When the API runs in Docker and Ollama runs on the host, set `AI_LLM_BASE_URL=http://host.docker.internal:11434/v1`; a Compose-network Ollama service may use `http://ollama:11434/v1`. Set an API key in the environment when the provider requires one.

## Migration and tests

From `services/automation-api`:

```bash
alembic upgrade head
alembic check
PYTHONPATH=. pytest -v
python -m compileall -q app migrations tests
python -m mypy app
```

## Authenticated management routes

- `GET/PUT /api/v1/organizations/{organization_id}/ai/settings`
- `GET/POST /api/v1/organizations/{organization_id}/ai/knowledge-documents`
- `DELETE /api/v1/organizations/{organization_id}/ai/knowledge-documents/{document_id}`
- `GET/POST /api/v1/organizations/{organization_id}/ai/widget-keys`
- `POST /api/v1/organizations/{organization_id}/ai/widget-keys/{widget_id}/disable`
- `GET /api/v1/organizations/{organization_id}/ai/conversations`
- `GET /api/v1/organizations/{organization_id}/ai/conversations/{conversation_id}/messages`
- `POST /api/v1/organizations/{organization_id}/ai/conversations/{conversation_id}/messages` (agent reply; write-capable roles)
- `POST /api/v1/organizations/{organization_id}/ai/conversations/{conversation_id}/handoff`
- `POST /api/v1/organizations/{organization_id}/ai/conversations/{conversation_id}/resolve`
- `GET /api/v1/organizations/{organization_id}/ai/approvals`
- `POST /api/v1/organizations/{organization_id}/ai/approvals/{approval_id}/approve`
- `POST /api/v1/organizations/{organization_id}/ai/approvals/{approval_id}/reject`

Owners/admins manage settings, knowledge, widgets and approvals. Active organization readers can inspect conversations. Mutating browser requests require CSRF and configured console origin.

## Limitations and next work

- M5 lexical retrieval is not semantic embedding retrieval. This keeps the tenant ingestion/retrieval boundary testable before introducing an external vector service.
- Widget responses are synchronous. M6 can add streaming without changing tenant identity or persisted-message contracts.
- The model cannot issue refunds, change orders, create tickets or update commerce records automatically.
- Production mode remains blocked until deployment hardening, operational monitoring, secrets management, payment-provider verification and M9 readiness review are complete.


## Human agent handoff and replies

A visitor request for a human sets the conversation to `handed_off`. The automated assistant stops generating replies for that conversation. Members with write permission can send an `agent` message through the organization-scoped staff reply endpoint; the visitor history endpoint returns those messages. An owner/admin can resolve a conversation using the status endpoint. Reopening is intentionally not exposed in M5; it can be added with the M7 support-console workflow.

## Usage accounting

- Creating a widget conversation records one `monthly_conversations` unit.
- Each unique visitor message records one `monthly_ai_messages` unit. Duplicate `client_message_id` retries do not create another meter event.
- Approving a support-ticket action records one `monthly_automation_runs` unit before dispatch. The approval action has an idempotent usage key.

## Provider network policy

`AI_LLM_BASE_URL` is operator-controlled, not tenant-configurable. HTTPS is required for remote providers; plain HTTP is allowed only for loopback Ollama development. Provider redirects are disabled, proxy environment variables are ignored, response size is bounded, and provider error bodies are never returned to users. The production startup gate remains in place until the full deployment security review is completed.
