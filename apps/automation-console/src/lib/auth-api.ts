
export type AuthUser = {
    id: string;
    email: string;
    display_name: string;
    is_active: boolean;
    email_verified_at: string | null;
  };
  
  export type OrganizationMembership = {
    id: string;
    role: string;
    status: string;
    organization: {
      id: string;
      name: string;
      slug: string;
    };
  };
  
  export type AuthResponse = {
    user: AuthUser;
    memberships: OrganizationMembership[];
    csrf_token: string;
  };
  
  export type MeResponse = {
    user: AuthUser;
    memberships: OrganizationMembership[];
  };
  
  export type CsrfResponse = {
    csrf_token: string;
  };
  
  export type ApiMessage = {
    message: string;
  };
  
  export class ApiError extends Error {
    status: number;
  
    constructor(message: string, status: number) {
      super(message);
      this.name = "ApiError";
      this.status = status;
    }
  }
  
  const API_BASE_URL = (
    process.env.NEXT_PUBLIC_AUTOMATION_API_BASE_URL ??
    "http://localhost:8000"
  ).replace(/\/+$/, "");
  
  export async function apiRequest<T>(
    path: string,
    init: RequestInit = {},
  ): Promise<T> {
    const normalizedPath = path.startsWith("/")
      ? path
      : `/${path}`;
  
    const headers = new Headers(init.headers);
  
    if (init.body && !headers.has("Content-Type")) {
      headers.set("Content-Type", "application/json");
    }
  
    let response: Response;
  
    try {
      response = await fetch(
        `${API_BASE_URL}/api/v1${normalizedPath}`,
        {
          ...init,
          headers,
          credentials: "include",
          cache: "no-store",
        },
      );
    } catch {
      throw new ApiError(
        "Unable to reach the Automation API. Check that the backend is running.",
        0,
      );
    }
  
    if (response.status === 204) {
      return undefined as T;
    }
  
    const responseBody: unknown = await response
      .json()
      .catch(() => null);
  
    if (!response.ok) {
      let message = "The request could not be completed.";
  
      if (
        typeof responseBody === "object" &&
        responseBody !== null &&
        "detail" in responseBody
      ) {
        const detail = (
          responseBody as { detail?: unknown }
        ).detail;
  
        if (typeof detail === "string") {
          message = detail;
        }
      }
  
      throw new ApiError(message, response.status);
    }
  
    return responseBody as T;
  }
  