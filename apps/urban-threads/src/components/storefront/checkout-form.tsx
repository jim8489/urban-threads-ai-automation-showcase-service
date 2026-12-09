"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { z } from "zod";
import { createDemoOrder, StoreApiError } from "@/lib/store-api";
import { useCart } from "./cart-context";

const CheckoutSchema = z.object({
  firstName: z.string().trim().min(1).max(80),
  lastName: z.string().trim().max(80),
  email: z.string().trim().email().max(254),
  city: z.string().trim().min(2).max(100),
});

export function CheckoutForm() {
  const router = useRouter();
  const { items, subtotal, ready, clearCart } = useCart();
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [email, setEmail] = useState("");
  const [city, setCity] = useState("");
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const currency = items[0]?.currency ?? "BDT";
  const estimated = useMemo(
    () => subtotal + (subtotal < 2500 ? 80 : 0),
    [subtotal],
  );

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const parsed = CheckoutSchema.safeParse({
      firstName,
      lastName,
      email,
      city,
    });
    if (!parsed.success) {
      setError("Enter a valid name, email address and delivery city.");
      return;
    }
    if (!items.length) {
      setError("Your bag is empty.");
      return;
    }
    setSubmitting(true);
    try {
      const payload = {
        email: parsed.data.email,
        first_name: parsed.data.firstName,
        last_name: parsed.data.lastName,
        shipping_city: parsed.data.city,
        items: items.map((item) => ({
          product_id: item.product_id,
          quantity: item.quantity,
        })),
      };
      const fingerprintBuffer = await crypto.subtle.digest(
        "SHA-256",
        new TextEncoder().encode(JSON.stringify(payload)),
      );
      const fingerprint = Array.from(
        new Uint8Array(fingerprintBuffer),
        (byte) => byte.toString(16).padStart(2, "0"),
      ).join("");
      const storageKey = "urban-threads-checkout-idempotency:v1";
      let saved: { fingerprint?: string; key?: string } | null = null;
      try {
        const raw = window.sessionStorage.getItem(storageKey);
        saved = raw
          ? (JSON.parse(raw) as { fingerprint?: string; key?: string })
          : null;
      } catch {
        window.sessionStorage.removeItem(storageKey);
      }
      const idempotencyKey =
        saved?.fingerprint === fingerprint &&
        typeof saved.key === "string" &&
        /^[0-9a-f-]{36}$/i.test(saved.key)
          ? saved.key
          : crypto.randomUUID();
      // Keep only a digest of the payload (not customer PII) with the retry key.
      window.sessionStorage.setItem(
        storageKey,
        JSON.stringify({ fingerprint, key: idempotencyKey }),
      );
      const order = await createDemoOrder(payload, idempotencyKey);
      window.sessionStorage.removeItem(storageKey);
      clearCart();
      router.push(
        `/checkout/success/${encodeURIComponent(order.order_number)}`,
      );
    } catch (cause) {
      setError(
        cause instanceof StoreApiError
          ? cause.message
          : "Checkout could not be completed. Please try again.",
      );
    } finally {
      setSubmitting(false);
    }
  }

  if (!ready) return <p className="muted-copy">Loading checkout…</p>;
  if (!items.length)
    return (
      <div className="empty-state">
        <h2>Your bag is empty.</h2>
        <Link className="button button-dark" href="/shop">
          Return to shop
        </Link>
      </div>
    );

  return (
    <div className="checkout-layout">
      <form className="checkout-form" onSubmit={handleSubmit}>
        <p className="eyebrow">Delivery details</p>
        <div className="form-grid">
          <label>
            First name
            <input
              autoComplete="given-name"
              required
              maxLength={80}
              value={firstName}
              onChange={(e) => setFirstName(e.target.value)}
            />
          </label>
          <label>
            Last name
            <input
              autoComplete="family-name"
              maxLength={80}
              value={lastName}
              onChange={(e) => setLastName(e.target.value)}
            />
          </label>
          <label className="form-span">
            Email address
            <input
              type="email"
              autoComplete="email"
              required
              maxLength={254}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <label className="form-span">
            Delivery city
            <input
              autoComplete="address-level2"
              required
              minLength={2}
              maxLength={100}
              value={city}
              onChange={(e) => setCity(e.target.value)}
            />
          </label>
        </div>
        <div className="demo-notice">
          <strong>Demo checkout</strong>
          <p>
            This creates a synthetic order and reserves demo stock. No card
            details are collected and no real payment is processed.
          </p>
        </div>
        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <button
          className="button button-dark button-full"
          type="submit"
          disabled={submitting}
        >
          {submitting ? "Creating demo order…" : "Place demo order"}
        </button>
      </form>
      <aside className="summary-card">
        <p className="eyebrow">Your order</p>
        {items.map((item) => (
          <div className="summary-row" key={item.product_id}>
            <span>
              {item.name} × {item.quantity}
            </span>
            <strong>
              {currency}{" "}
              {(Number(item.price) * item.quantity).toLocaleString("en-BD")}
            </strong>
          </div>
        ))}
        <div className="summary-row">
          <span>Estimated delivery</span>
          <span>{subtotal < 2500 ? `${currency} 80` : "Free"}</span>
        </div>
        <div className="summary-row summary-total">
          <span>Estimated total</span>
          <strong>
            {currency}{" "}
            {estimated.toLocaleString("en-BD", { minimumFractionDigits: 2 })}
          </strong>
        </div>
        <p className="fine-print">
          The API recalculates prices and stock during order creation. Your
          order is marked as a simulated demo transaction.
        </p>
      </aside>
    </div>
  );
}
