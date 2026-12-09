const API_BASE = (
  process.env.NEXT_PUBLIC_URBAN_THREADS_API_BASE_URL ?? "http://localhost:8001"
).replace(/\/+$/, "");

let csrfToken = "";

export class MerchantApiError extends Error {
  constructor(message: string, public readonly status: number) {
    super(message);
    this.name = "MerchantApiError";
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response;

  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      credentials: "include",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(init.method && init.method !== "GET" ? { "X-CSRFToken": csrfToken } : {}),
        ...init.headers,
      },
    });
  } catch {
    throw new MerchantApiError(
      "Business API is unavailable. Start the Urban Threads API and retry.",
      0,
    );
  }

  if (!response.ok) {
    let message = "Merchant request failed.";
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string" && body.detail.trim()) {
        message = body.detail;
      }
    } catch {
      // Keep the safe generic message if the response is not JSON.
    }
    throw new MerchantApiError(message, response.status);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export type MerchantDashboard = Record<string, number>;

export type MerchantResource =
  | "products"
  | "orders"
  | "customers"
  | "leads"
  | "suppliers"
  | "purchase-orders"
  | "invoices"
  | "shipments"
  | "categories";

export const merchantApi = {
  async csrf(): Promise<void> {
    const result = await request<{ csrf_token: string }>("/api/v1/merchant/auth/csrf/");
    csrfToken = result.csrf_token;
  },

  me: () =>
    request<{ authenticated: boolean; email: string; name: string }>(
      "/api/v1/merchant/auth/me/",
    ),

  async login(email: string, password: string) {
    await merchantApi.csrf();
    const result = await request<{ authenticated: boolean; email: string }>(
      "/api/v1/merchant/auth/login/",
      { method: "POST", body: JSON.stringify({ email, password }) },
    );
    // Django rotates the CSRF secret when it creates the authenticated session.
    await merchantApi.csrf();
    return result;
  },

  async logout(): Promise<void> {
    try {
      await request<void>("/api/v1/merchant/auth/logout/", {
        method: "POST",
        body: "{}",
      });
    } finally {
      csrfToken = "";
    }
  },

  dashboard: () => request<MerchantDashboard>("/api/v1/merchant/dashboard/"),

  list: (resource: MerchantResource) =>
    request<Array<Record<string, unknown>>>(`/api/v1/merchant/${resource}/`),

  create: (resource: MerchantResource, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/api/v1/merchant/${resource}/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  update: (resource: MerchantResource, id: string, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/api/v1/merchant/${resource}/${id}/`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),

  remove: (resource: MerchantResource, id: string) =>
    request<void>(`/api/v1/merchant/${resource}/${id}/`, { method: "DELETE" }),

  adjustStock: (id: string, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/api/v1/merchant/products/${id}/stock/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  receive: (id: string, lines: Array<{ line_id: string; quantity: number }>) =>
    request<Record<string, unknown>>(`/api/v1/merchant/purchase-orders/${id}/receive/`, {
      method: "POST",
      body: JSON.stringify({ lines }),
    }),

  addShipmentEvent: (id: string, payload: Record<string, unknown>) =>
    request<Record<string, unknown>>(`/api/v1/merchant/shipments/${id}/events/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
