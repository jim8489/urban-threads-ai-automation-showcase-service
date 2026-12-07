# M6 Urban Threads Storefront

This Next.js app is the storefront for the fictional Urban Threads demo business. It reads product and availability data from the Django Business API, creates synthetic demo orders through the same API, and installs the independent customer-support widget.

## Configuration

Use `.env.example` as the reference for the public widget configuration and set the widget key after provisioning an installation in the Automation API. These variables are browser-visible; do not put service tokens, database credentials, Django secrets, integration encryption keys or model API keys here.

Create `.env.local` only when it does not already exist:

```bash
if [ ! -f .env.local ]; then
  cp .env.example .env.local
else
  echo ".env.local already exists; merge the four public NEXT_PUBLIC_* values manually."
fi
npm ci
npm run dev -- --hostname 127.0.0.1 --port 3001
```

## Pages

- `/` — editorial homepage and API-backed featured products
- `/shop` — searchable, category-filtered catalogue
- `/shop/{slug}` — product details and available stock
- `/cart` — tab-persisted cart snapshot; the backend revalidates stock and price
- `/checkout` — synthetic order creation with an idempotency key
- `/checkout/success/{orderNumber}` — demo order confirmation
- `/track-order` — email one-time-code verification before private order details

No payment gateway is connected. The Business API records `demo_pending` and reserves synthetic inventory only.
