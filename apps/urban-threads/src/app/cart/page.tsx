import type { Metadata } from "next";
import { CartPage } from "@/components/storefront/cart-page";
export const metadata: Metadata = { title: "Shopping bag" };
export default function Page() { return <CartPage />; }
