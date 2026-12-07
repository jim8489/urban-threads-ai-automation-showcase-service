"use client";

import { useState } from "react";
import { confirmOrderVerification, requestOrderVerification, StoreApiError, type DemoOrder } from "@/lib/store-api";

export function OrderTracker() {
  const [orderNumber, setOrderNumber] = useState("");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [stage, setStage] = useState<"details" | "code" | "done">("details");
  const [order, setOrder] = useState<DemoOrder | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  async function requestCode(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setMessage("");
    try {
      const result = await requestOrderVerification(orderNumber, email);
      setMessage(result.message);
      setStage("code");
    } catch (error) {
      setMessage(error instanceof StoreApiError ? error.message : "Unable to request a verification code.");
    } finally { setBusy(false); }
  }

  async function verifyCode(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault(); setBusy(true); setMessage("");
    try {
      const result = await confirmOrderVerification(orderNumber, email, code);
      setOrder(result); setStage("done");
    } catch (error) {
      setMessage(error instanceof StoreApiError ? error.message : "The verification code could not be confirmed.");
    } finally { setBusy(false); }
  }

  return (
    <div className="tracker-card">
      {stage === "details" && <form onSubmit={requestCode} className="tracker-form"><p className="eyebrow">Secure order access</p><label>Order number<input required minLength={5} maxLength={32} value={orderNumber} onChange={(e) => setOrderNumber(e.target.value.toUpperCase())} placeholder="UT-260206-ABC123" /></label><label>Checkout email<input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" /></label><p className="fine-print">We send a one-time code to the checkout email when the details match. The code expires after 10 minutes.</p><button className="button button-dark button-full" disabled={busy}>{busy ? "Sending code…" : "Send verification code"}</button></form>}
      {stage === "code" && <form onSubmit={verifyCode} className="tracker-form"><p className="eyebrow">Email verification</p><h2>Check your inbox.</h2><p className="muted-copy">Enter the six-digit code sent to the checkout email address. For local development, check the Django console output.</p><label>Verification code<input required inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} placeholder="000000" /></label><button className="button button-dark button-full" disabled={busy}>{busy ? "Verifying…" : "Verify and view order"}</button><button type="button" className="text-button" onClick={() => { setStage("details"); setCode(""); }}>Use different details</button></form>}
      {stage === "done" && order && <div className="tracker-result"><p className="eyebrow">Verified order</p><h2>{order.order_number}</h2><div className="order-status"><span>{order.status.replaceAll("_", " ")}</span><span>{order.payment_status.replaceAll("_", " ")}</span></div><div className="summary-row"><span>Total</span><strong>{order.currency} {Number(order.total).toLocaleString("en-BD", { minimumFractionDigits: 2 })}</strong></div><div className="summary-row"><span>Delivery city</span><strong>{order.shipping_city}</strong></div>{order.tracking_reference && <div className="summary-row"><span>Demo tracking</span><strong>{order.tracking_reference}</strong></div>}<ul className="tracked-items">{order.items.map((item, index) => <li key={`${item.product_name}-${index}`}>{item.product_name} × {item.quantity}</li>)}</ul><p className="fine-print">This is a simulated order. Its status and tracking information belong to the Urban Threads demo environment.</p><button className="button button-outline button-full" onClick={() => { setStage("details"); setOrder(null); setCode(""); }} type="button">Look up another order</button></div>}
      {message && <p className={stage === "done" ? "form-success" : "form-error"} role="status">{message}</p>}
    </div>
  );
}
