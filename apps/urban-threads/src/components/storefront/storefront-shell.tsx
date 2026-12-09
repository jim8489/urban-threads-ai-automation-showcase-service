"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect } from "react";
import { CartProvider, useCart } from "./cart-context";

function StoreHeader() {
  const { itemCount, ready } = useCart();
  return (
    <header className="store-header">
      <div className="store-header-inner">
        <Link className="store-wordmark" href="/" aria-label="Urban Threads home">
          URBAN THREADS<span>®</span>
        </Link>
        <nav className="store-nav" aria-label="Main navigation">
          <Link href="/shop">Shop</Link>
          <Link href="/track-order">Track order</Link>
          <Link href="/business">Business</Link>
        </nav>
        <Link className="cart-link" href="/cart" aria-label={`Shopping bag, ${itemCount} items`}>
          Bag <span className="cart-count">{ready ? itemCount : "—"}</span>
        </Link>
      </div>
    </header>
  );
}

function StoreFooter() {
  return (
    <footer className="store-footer">
      <div><span className="store-wordmark">URBAN THREADS</span><span className="demo-pill">SIMULATED STORE</span></div>
      <p>Fictional retail environment · Synthetic products and orders · No real payments are processed.</p>
      <div className="footer-links"><Link href="/shop">Shop</Link><Link href="/track-order">Order support</Link></div>
    </footer>
  );
}

function WidgetLoader() {
  useEffect(() => {
    const key = process.env.NEXT_PUBLIC_URBAN_THREADS_WIDGET_PUBLIC_KEY?.trim();
    const widgetOrigin = process.env.NEXT_PUBLIC_CHAT_WIDGET_ORIGIN?.replace(/\/+$/, "");
    const apiBase = process.env.NEXT_PUBLIC_AUTOMATION_API_BASE_URL?.replace(/\/+$/, "");
    if (!key || !widgetOrigin || !apiBase || document.querySelector("script[data-urban-threads-widget='true']")) return;

    const script = document.createElement("script");
    script.src = `${widgetOrigin}/widget-loader.js`;
    script.async = true;
    script.dataset.urbanThreadsWidget = "true";
    script.dataset.widgetId = key;
    script.dataset.widgetOrigin = widgetOrigin;
    script.dataset.apiBase = apiBase;
    document.body.appendChild(script);
  }, []);

  return null;
}

function StorefrontShellContent({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const isBusinessWorkspace = pathname.startsWith("/business");

  return (
    <>
      {!isBusinessWorkspace ? <StoreHeader /> : null}
      <main className="store-main">{children}</main>
      {!isBusinessWorkspace ? <StoreFooter /> : null}
      {!isBusinessWorkspace ? <WidgetLoader /> : null}
    </>
  );
}

export function StorefrontShell({ children }: { children: React.ReactNode }) {
  return (
    <CartProvider>
      <Suspense fallback={<main className="store-main">{children}</main>}>
        <StorefrontShellContent>{children}</StorefrontShellContent>
      </Suspense>
    </CartProvider>
  );
}
