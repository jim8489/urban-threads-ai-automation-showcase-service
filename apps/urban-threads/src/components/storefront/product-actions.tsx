"use client";

import { useState } from "react";
import { useCart } from "./cart-context";
import type { StorefrontProduct } from "@/lib/store-api";

export function AddToCartButton({ product, compact = false }: { product: StorefrontProduct; compact?: boolean }) {
  const { addItem } = useCart();
  const [added, setAdded] = useState(false);
  const unavailable = !product.in_stock || product.available_quantity < 1;

  return (
    <button
      className={compact ? "button button-dark button-full" : "button button-dark"}
      type="button"
      disabled={unavailable}
      onClick={() => { addItem(product); setAdded(true); window.setTimeout(() => setAdded(false), 1500); }}
    >
      {unavailable ? "Currently unavailable" : added ? "Added to bag ✓" : "Add to bag"}
    </button>
  );
}
