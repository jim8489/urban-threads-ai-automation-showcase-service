import type { Metadata } from "next";
import "./globals.css";
import "./storefront.css";
import "./business/business.css";
import { StorefrontShell } from "@/components/storefront/storefront-shell";

export const metadata: Metadata = {
  title: { default: "Urban Threads — Everyday, considered.", template: "%s · Urban Threads" },
  description: "A fictional fashion storefront used to demonstrate the Urban Threads AI automation platform.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col"><StorefrontShell>{children}</StorefrontShell></body>
    </html>
  );
}
