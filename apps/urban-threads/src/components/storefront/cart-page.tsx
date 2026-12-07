"use client";

import Link from "next/link";
import { useCart } from "./cart-context";

const money = (value: number, currency: string) => `${currency} ${value.toLocaleString("en-BD", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export function CartPage() {
  const { items, subtotal, ready, setQuantity, removeItem } = useCart();
  const currency = items[0]?.currency ?? "BDT";

  if (!ready) return <section className="page-wrap"><p className="eyebrow">Your bag</p><h1 className="page-title">Loading your bag…</h1></section>;
  if (!items.length) return (
    <section className="empty-state page-wrap">
      <p className="eyebrow">Your bag</p><h1 className="page-title">A good wardrobe starts here.</h1>
      <p>Your bag is empty. Discover the Urban Threads collection.</p>
      <Link className="button button-dark" href="/shop">Explore the collection</Link>
    </section>
  );

  return (
    <section className="page-wrap">
      <div className="page-heading-row"><div><p className="eyebrow">Your selection</p><h1 className="page-title">Shopping bag</h1></div><span className="muted-copy">{items.length} product lines</span></div>
      <div className="cart-layout">
        <div className="cart-lines">
          {items.map((item) => (
            <article className="cart-line" key={item.product_id}>
              <div className="cart-line-art">{item.image_url ? <img src={item.image_url} alt={item.name} /> : <span>UT</span>}</div>
              <div className="cart-line-info"><p className="eyebrow">{item.slug.replaceAll("-", " ")}</p><Link href={`/shop/${item.slug}`} className="product-name">{item.name}</Link><p className="muted-copy">{money(Number(item.price), item.currency)}</p><button className="text-button" type="button" onClick={() => removeItem(item.product_id)}>Remove</button></div>
              <label className="quantity-control"><span>Qty</span><select aria-label={`Quantity for ${item.name}`} value={item.quantity} onChange={(event) => setQuantity(item.product_id, Number(event.target.value))}>{Array.from({ length: Math.max(1, Math.min(20, item.available_quantity)) }, (_, index) => index + 1).map((quantity) => <option key={quantity} value={quantity}>{quantity}</option>)}</select></label>
              <strong>{money(Number(item.price) * item.quantity, item.currency)}</strong>
            </article>
          ))}
        </div>
        <aside className="summary-card"><p className="eyebrow">Order summary</p><div className="summary-row"><span>Subtotal</span><strong>{money(subtotal, currency)}</strong></div><div className="summary-row"><span>Demo delivery</span><span>Calculated at checkout</span></div><div className="summary-row summary-total"><span>Estimated total</span><strong>{money(subtotal, currency)}+</strong></div><p className="fine-print">Final stock and pricing are checked by the business API at checkout. This demo does not collect payment.</p><Link className="button button-dark button-full" href="/checkout">Continue to checkout</Link></aside>
      </div>
    </section>
  );
}
