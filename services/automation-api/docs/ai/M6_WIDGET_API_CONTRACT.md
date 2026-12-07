# M6 Chat Widget Integration Contract

M6 replaces the Vite starter screen in `apps/chat-widget` with the embedded customer chat UI. M5 provides the stable widget API. The browser must never receive an Automation API database URL, Django service token, AI provider key or integration credential.

## 1. Provision a widget

An organization owner/admin calls:

```http
POST /api/v1/organizations/{organization_id}/ai/widget-keys
Content-Type: application/json
X-CSRF-Token: <session-bound-csrf-token>

{
  "name": "Urban Threads Storefront",
  "allowed_origins": ["http://localhost:3001", "http://localhost:5173"]
}
```

The response includes `public_key` exactly once. Store it in public storefront configuration. It is an installation identifier, not a backend service credential. Disable the installation and create another key to revoke it or change origins.

## 2. Create an anonymous visitor session

```http
POST /api/v1/widget/{public_key}/sessions
Origin: https://shop.example.com
```

Response:

```json
{
  "conversation_id": "<uuid>",
  "visitor_token": "<one-time opaque token>",
  "welcome_message": "Hi! How can I help you today?",
  "assistant_name": "Urban Threads Assistant"
}
```

Keep `conversation_id` and `visitor_token` in `sessionStorage`, not a shared server secret. Do not put the token in URLs, analytics events or logs.

## 3. Send a message

```http
POST /api/v1/widget/sessions/{conversation_id}/messages
Origin: https://shop.example.com
X-Widget-Session: <visitor_token>
Content-Type: application/json

{
  "client_message_id": "<new uuid for this message>",
  "message": "Can you help me find my order?"
}
```

Use a fresh `client_message_id` for each user submission. A retry must reuse the same ID; this makes the user message idempotent.

The response includes `message_id`, `content`, `citations`, `conversation_status`, `handed_off` and `duplicate`. Citation objects are display metadata; they are never authority to execute client-side operations.

## 4. Restore history

```http
GET /api/v1/widget/sessions/{conversation_id}/messages
Origin: https://shop.example.com
X-Widget-Session: <visitor_token>
```

The API returns the transcript only if the visitor token hash matches. A token is scoped to one conversation and one active installation.

## 5. Browser security

The Automation API resolves widget CORS from the exact origins stored on the installation. Preflight is limited to GET/POST and `Content-Type` / `X-Widget-Session`. The route independently validates Origin, installation activity, visitor token and tenant context.

Do not collect passwords or full payment-card data. Order lookup requires order number and checkout email; server-side exact matching happens before order details are disclosed. A support-ticket request is only queued for owner/admin approval; the storefront must display it as pending review, not as an issued ticket.

## 6. M6 UI requirements

- Render welcome text, user/assistant messages, citation chips and pending state.
- Store conversation ID and visitor token in `sessionStorage`; restore with the history endpoint after same-tab reload.
- Show a handoff indicator when `handed_off` is true.
- Use the configured API base URL; allow the storefront/widget origins during widget provisioning.
- Never store admin authentication cookies or call the organization-management API from the customer storefront.

## 7. Staff reply contract (management console)

An authenticated organization member with write permission can reply to a handed-off conversation through the Automation API:

```http
POST /api/v1/organizations/{organization_id}/ai/conversations/{conversation_id}/messages
Content-Type: application/json
X-CSRF-Token: <session-bound-csrf-token>

{ "message": "A team member is reviewing your request." }
```

The persisted message role is `agent`. It appears in the visitor transcript; it does not re-enable automated responses. A visitor session in `handed_off` state cannot submit further AI messages until the store team resolves the case.

<!-- M6 ADDENDUM: 622a5278ef4c -->
## M6 streaming and host-origin extension

The cross-origin iframe sends its own browser `Origin` and a separate `X-Widget-Host-Origin` header derived from `document.referrer`. Both must match the widget installation's exact `allowed_origins` list. The host origin is not accepted from a query-string parameter.

Primary message route:

```http
POST /api/v1/widget/sessions/{conversation_id}/messages/stream
Origin: https://widget.example.com
X-Widget-Host-Origin: https://shop.example.com
X-Widget-Session: <short-lived visitor token>
Content-Type: application/json
Accept: text/event-stream

{ "client_message_id": "<uuid>", "message": "Can you help me find my order?" }
```

The SSE endpoint emits `start`, `delta`, `replace`, `done`, and `error` events. The final assistant message remains persisted through the existing idempotent M5 message service. A retry after an uncertain disconnect must reuse the same `client_message_id`. The synchronous M5 message route remains available as a compatibility path.

Private order disclosure now uses a one-time verification code sent to the checkout email. First submit the order number and checkout email to request a code; then send the six-digit code in a later chat message. The client receives only the minimum verified order fields, not internal customer or database identifiers.
