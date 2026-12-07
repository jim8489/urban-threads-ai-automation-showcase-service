import type { Metadata } from "next";
import { OrderTracker } from "@/components/storefront/order-tracker";
export const metadata: Metadata = { title: "Track an order" };
export default function TrackOrderPage() {
  return <section className="page-wrap track-page"><p className="eyebrow">Order support</p><h1 className="page-title">Where is your order?</h1><p className="muted-copy track-intro">Verify with the email used at checkout. We will send a one-time code before showing order details.</p><OrderTracker /></section>;
}
