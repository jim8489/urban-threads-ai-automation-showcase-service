import { z } from "zod";

const API_BASE_URL = (
  process.env.NEXT_PUBLIC_URBAN_THREADS_API_BASE_URL ?? "http://localhost:8001"
).replace(/\/+$/, "");

export const StorefrontProductSchema = z.object({
  id: z.string().uuid(),
  slug: z.string().min(1),
  sku: z.string(),
  name: z.string(),
  description: z.string(),
  price: z.union([z.string(), z.number()]),
  currency: z.string().length(3),
  image_url: z.string().optional().default(""),
  attributes: z.record(z.string(), z.unknown()).optional().default({}),
  category_name: z.string(),
  category_slug: z.string(),
  available_quantity: z.number().int().nonnegative(),
  in_stock: z.boolean(),
});

export type StorefrontProduct = z.infer<typeof StorefrontProductSchema>;

const ProductPageSchema = z.object({
  count: z.number().int().nonnegative(),
  next: z.string().nullable(),
  previous: z.string().nullable(),
  results: z.array(StorefrontProductSchema),
});

export type ProductPage = z.infer<typeof ProductPageSchema>;

export type DemoOrder = {
  order_number: string;
  status: string;
  payment_status: string;
  currency: string;
  subtotal: string;
  shipping_fee: string;
  total: string;
  shipping_city: string;
  tracking_reference: string;
  items: Array<{ product_name: string; quantity: number; unit_price: string }>;
  created_at: string;
};

export class StoreApiError extends Error {
  constructor(message: string, public readonly status: number) {
    super(message);
    this.name = "StoreApiError";
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: { Accept: "application/json", ...(init?.body ? { "Content-Type": "application/json" } : {}), ...init?.headers },
      cache: "no-store",
    });
  } catch {
    throw new StoreApiError("The Urban Threads store API is unavailable. Start the business API and try again.", 0);
  }

  if (!response.ok) {
    let message = "The store request could not be completed.";
    try {
      const body: unknown = await response.json();
      if (typeof body === "object" && body !== null && "detail" in body && typeof body.detail === "string") {
        message = body.detail;
      } else if (typeof body === "object" && body !== null && "items" in body) {
        message = "One or more cart items are unavailable or have insufficient stock. Review your cart.";
      }
    } catch {
      // Preserve a safe generic message when the upstream body is not JSON.
    }
    throw new StoreApiError(message, response.status);
  }
  return (await response.json()) as T;
}

export async function getProducts(search = "", category = ""): Promise<ProductPage> {
  const query = new URLSearchParams();
  if (search.trim()) query.set("search", search.trim());
  if (category.trim()) query.set("category", category.trim());
  const suffix = query.size ? `?${query.toString()}` : "";
  const data = await requestJson<unknown>(`/api/v1/store/products/${suffix}`);
  return ProductPageSchema.parse(data);
}

export async function getProduct(slug: string): Promise<StorefrontProduct | null> {
  try {
    const data = await requestJson<unknown>(`/api/v1/store/products/${encodeURIComponent(slug)}/`);
    return StorefrontProductSchema.parse(data);
  } catch (error) {
    if (error instanceof StoreApiError && error.status === 404) return null;
    throw error;
  }
}

export async function createDemoOrder(
  payload: {
    email: string;
    first_name: string;
    last_name: string;
    shipping_city: string;
    items: Array<{ product_id: string; quantity: number }>;
  },
  idempotencyKey: string,
): Promise<DemoOrder> {
  return requestJson<DemoOrder>("/api/v1/store/orders/demo/", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  });
}

export async function requestOrderVerification(orderNumber: string, email: string): Promise<{ message: string }> {
  return requestJson("/api/v1/store/orders/verification/request/", {
    method: "POST",
    body: JSON.stringify({ order_number: orderNumber, email }),
  });
}

export async function confirmOrderVerification(
  orderNumber: string,
  email: string,
  code: string,
): Promise<DemoOrder> {
  return requestJson<DemoOrder>("/api/v1/store/orders/verification/confirm/", {
    method: "POST",
    body: JSON.stringify({ order_number: orderNumber, email, code }),
  });
}
