import type { Metadata } from "next";
import Link from "next/link";
import { CheckoutForm } from "@/components/storefront/checkout-form";
export const metadata: Metadata = { title: "Demo checkout" };
export default function CheckoutPage() {
  return <section className="page-wrap"><Link href="/cart" className="back-link">← Back to bag</Link><p className="eyebrow">Almost there</p><h1 className="page-title">Demo checkout</h1><p className="muted-copy checkout-intro">Create a synthetic Urban Threads order. No payment information is requested.</p><CheckoutForm /></section>;
}
