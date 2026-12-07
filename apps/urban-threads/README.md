This is a [Next.js](https://nextjs.org) project bootstrapped with [`create-next-app`](https://nextjs.org/docs/app/api-reference/cli/create-next-app).

## Getting Started

First, run the development server:

```bash
npm run dev
# or
yarn dev
# or
pnpm dev
# or
bun dev
```

Open [http://localhost:3000](http://localhost:3000) with your browser to see the result.

You can start editing the page by modifying `app/page.tsx`. The page auto-updates as you edit the file.

This project uses [`next/font`](https://nextjs.org/docs/app/building-your-application/optimizing/fonts) to automatically optimize and load [Geist](https://vercel.com/font), a new font family for Vercel.

## Learn More

To learn more about Next.js, take a look at the following resources:

- [Next.js Documentation](https://nextjs.org/docs) - learn about Next.js features and API.
- [Learn Next.js](https://nextjs.org/learn) - an interactive Next.js tutorial.

You can check out [the Next.js GitHub repository](https://github.com/vercel/next.js) - your feedback and contributions are welcome!

## Deploy on Vercel

The easiest way to deploy your Next.js app is to use the [Vercel Platform](https://vercel.com/new?utm_medium=default-template&filter=next.js&utm_source=create-next-app&utm_campaign=create-next-app-readme) from the creators of Next.js.

Check out our [Next.js deployment documentation](https://nextjs.org/docs/app/building-your-application/deploying) for more details.

<!-- M6 ADDENDUM: 907f4b70ca49 -->
## M6 — Storefront and customer experience

M6 adds the public storefront catalogue, product detail, local cart, synthetic checkout, and order tracking with a single-use email verification code.

Run `python manage.py migrate` and `python manage.py seed_demo` in this service before using the storefront. The checkout endpoint calculates prices and reserves inventory inside a database transaction. It records `demo_pending`; it never contacts a payment gateway.

For local email verification, Django uses the console email backend by default. A one-time code is printed in the Django server output. It expires after ten minutes and can be used once.

See `M6_STOREFRONT.md` for frontend configuration and page details. The installer adds this reference file to the storefront app.
