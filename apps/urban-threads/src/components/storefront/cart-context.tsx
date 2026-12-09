"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";
import type { StorefrontProduct } from "@/lib/store-api";

export type CartLine = {
  product_id: string;
  slug: string;
  name: string;
  price: string;
  currency: string;
  image_url: string;
  available_quantity: number;
  quantity: number;
};

type CartContextValue = {
  items: CartLine[];
  itemCount: number;
  subtotal: number;
  ready: boolean;
  addItem: (product: StorefrontProduct) => void;
  setQuantity: (productId: string, quantity: number) => void;
  removeItem: (productId: string) => void;
  clearCart: () => void;
};

const STORAGE_KEY = "urban-threads-demo-cart:v1";
const CartContext = createContext<CartContextValue | null>(null);

function readCart(): CartLine[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is CartLine => {
        if (typeof item !== "object" || item === null) return false;
        const candidate = item as Partial<CartLine>;
        return (
          typeof candidate.product_id === "string" &&
          typeof candidate.slug === "string" &&
          typeof candidate.name === "string" &&
          typeof candidate.price === "string" &&
          typeof candidate.currency === "string" &&
          typeof candidate.image_url === "string" &&
          typeof candidate.available_quantity === "number" &&
          Number.isInteger(candidate.available_quantity) &&
          candidate.available_quantity >= 0 &&
          typeof candidate.quantity === "number" &&
          Number.isInteger(candidate.quantity) &&
          candidate.quantity > 0 &&
          candidate.quantity <= 20 &&
          candidate.quantity <= candidate.available_quantity
        );
      })
      .slice(0, 30);
  } catch {
    return [];
  }
}

export function CartProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<CartLine[]>([]);
  const [ready, setReady] = useState(false);

  // Intentional client-side hydration: localStorage is unavailable during SSR.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- avoids server/client cart hydration mismatch.
    setItems(readCart());
    setReady(true);
  }, []);

  useEffect(() => {
    if (ready) window.localStorage.setItem(STORAGE_KEY, JSON.stringify(items));
  }, [items, ready]);

  const addItem = useCallback((product: StorefrontProduct) => {
    setItems((current) => {
      const existing = current.find((line) => line.product_id === product.id);
      if (existing) {
        if (product.available_quantity < 1) {
          return current.filter((line) => line.product_id !== product.id);
        }
        return current.map((line) =>
          line.product_id === product.id
            ? {
                ...line,
                available_quantity: product.available_quantity,
                quantity: Math.min(
                  line.quantity + 1,
                  Math.min(20, product.available_quantity),
                ),
              }
            : line,
        );
      }
      if (product.available_quantity < 1) return current;
      return [
        ...current,
        {
          product_id: product.id,
          slug: product.slug,
          name: product.name,
          price: String(product.price),
          currency: product.currency,
          image_url: product.image_url ?? "",
          available_quantity: product.available_quantity,
          quantity: 1,
        },
      ];
    });
  }, []);

  const setQuantity = useCallback((productId: string, quantity: number) => {
    setItems((current) =>
      current.flatMap((line) => {
        if (line.product_id !== productId) return [line];
        if (quantity <= 0 || line.available_quantity < 1) return [];
        return [
          {
            ...line,
            quantity: Math.max(
              1,
              Math.min(20, line.available_quantity, Math.floor(quantity)),
            ),
          },
        ];
      }),
    );
  }, []);

  const removeItem = useCallback((productId: string) => {
    setItems((current) =>
      current.filter((line) => line.product_id !== productId),
    );
  }, []);

  const clearCart = useCallback(() => setItems([]), []);

  const value = useMemo<CartContextValue>(
    () => ({
      items,
      itemCount: items.reduce((sum, item) => sum + item.quantity, 0),
      subtotal: items.reduce(
        (sum, item) => sum + Number(item.price) * item.quantity,
        0,
      ),
      ready,
      addItem,
      setQuantity,
      removeItem,
      clearCart,
    }),
    [items, ready, addItem, setQuantity, removeItem, clearCart],
  );

  return <CartContext.Provider value={value}>{children}</CartContext.Provider>;
}

export function useCart(): CartContextValue {
  const value = useContext(CartContext);
  if (!value) throw new Error("useCart must be used inside CartProvider.");
  return value;
}
