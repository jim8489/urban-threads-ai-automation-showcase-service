# M6 implementation manifest

M6 builds the first customer-facing Urban Threads vertical slice on the existing M5 tenant/AI/connector foundation.

## Included

- Django public product listing and detail APIs.
- Atomic, idempotent demo checkout with server-calculated totals and stock reservations.
- One-time email verification for private order disclosure; codes are hashed, time-limited, single-use and attempt-limited.
- A Next.js storefront with homepage, catalogue, product details, cart, demo checkout, confirmation and order tracking.
- A standalone React/Vite customer widget, loader script and cross-origin iframe.
- Authenticated visitor-session requests, exact widget/host origin validation, SSE response streaming and the synchronous M5 fallback.
- Connector methods for one-time-code order verification.
- Django and Automation API tests, migration and operator documentation.

## Deliberate boundaries

- No real payment gateway, courier integration or live customer data.
- No database credentials, Django service token, AI provider secret or platform session cookie in browser code.
- Storefront public APIs do not expose internal order/customer database IDs.
- The merchant workspace, CRM/ERP expansion, sales automation, document intelligence, workflow engine, agents and operational console are later milestones.

## Installation behavior

The installer applies to the existing M5 working tree on `main`. It refuses incompatible M5 files, unexpected starter files or conflicting new paths before writing any changes. It does not overwrite `.env`, `.env.local`, `.env.backup`, dependency lockfiles or existing user data. It does not run migrations, tests, Docker commands, Git commits or pushes.
