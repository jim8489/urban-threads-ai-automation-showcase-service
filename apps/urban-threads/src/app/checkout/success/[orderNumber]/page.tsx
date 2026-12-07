
import { Suspense } from "react";
import Link from "next/link";

type Props = {
  params: Promise<{ orderNumber: string }>;
};

async function CheckoutSuccessContent({ params }: Props) {
  const { orderNumber } = await params;

  return (
    <section className="empty-state page-wrap success-page">
      <div className="success-mark">✓</div>

      <p className="eyebrow">Demo order created</p>

      <h1 className="page-title">Thank you.</h1>

      <p>Your simulated order has been created successfully.</p>

      <div className="order-number-card">
        <span>Order reference</span>
        <strong>{orderNumber}</strong>
      </div>

      <p className="fine-print">
        No real payment was taken. The order and stock reservation
        are stored in the Urban Threads demo database.
      </p>

      <div className="hero-actions">
        <Link className="button button-dark" href="/track-order">
          Track this order
        </Link>

        <Link className="button button-outline" href="/shop">
          Continue shopping
        </Link>
      </div>
    </section>
  );
}

function CheckoutSuccessFallback() {
  return (
    <section
      className="empty-state page-wrap success-page"
      aria-busy="true"
    >
      <div className="success-mark">…</div>

      <p className="eyebrow">Urban Threads</p>

      <h1 className="page-title">Preparing confirmation.</h1>

      <p>Loading your demo order confirmation...</p>

      <div className="hero-actions">
        <Link className="button button-outline" href="/shop">
          Continue shopping
        </Link>
      </div>
    </section>
  );
}

export default function CheckoutSuccessPage({ params }: Props) {
  return (
    <Suspense fallback={<CheckoutSuccessFallback />}>
      <CheckoutSuccessContent params={params} />
    </Suspense>
  );
}
