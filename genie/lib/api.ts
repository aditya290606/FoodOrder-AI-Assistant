import type { Cart, Diet, OrderRecord, UserProfile } from "./types";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const TOKEN_STORAGE_KEY = "twiggy_genie_token";

export function getApiBaseUrl(): string {
  return API_BASE;
}

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string): void {
  if (typeof window === "undefined") return;
  window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
}

export function clearStoredToken(): void {
  if (typeof window === "undefined") return;
  window.localStorage.removeItem(TOKEN_STORAGE_KEY);
}

async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null
): Promise<T> {
  const headers = new Headers(options.headers);
  if (!headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  const activeToken = token !== undefined ? token : getStoredToken();
  if (activeToken) {
    headers.set("Authorization", `Bearer ${activeToken}`);
  }
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (typeof errBody?.detail === "string") {
        message = errBody.detail;
      } else if (errBody?.detail?.message) {
        message = `${errBody.detail.code ? `[${errBody.detail.code}] ` : ""}${errBody.detail.message}`;
      }
    } catch {
      // keep default message
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export async function login(email: string, password: string): Promise<string> {
  const body = await apiFetch<{ access_token: string }>(
    "/api/auth/login",
    {
      method: "POST",
      body: JSON.stringify({ email, password }),
    },
    null
  );
  setStoredToken(body.access_token);
  return body.access_token;
}

export async function signup(payload: {
  email: string;
  password: string;
  address: string;
  diet: Diet;
  allergens: string[];
  city: string;
  default_budget: number | null;
}): Promise<string> {
  const body = await apiFetch<{ access_token: string }>(
    "/api/auth/signup",
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    null
  );
  setStoredToken(body.access_token);
  return body.access_token;
}

export function fetchProfile(token?: string | null): Promise<UserProfile> {
  return apiFetch<UserProfile>("/api/me/profile", { method: "GET" }, token);
}

export function updateProfile(
  payload: {
    address?: string;
    diet?: Diet;
    allergens?: string[];
    city?: string;
    default_budget?: number | null;
  },
  token?: string | null
): Promise<UserProfile> {
  return apiFetch<UserProfile>(
    "/api/me/profile",
    {
      method: "PUT",
      body: JSON.stringify(payload),
    },
    token
  );
}

export function fetchCart(token?: string | null): Promise<Cart> {
  return apiFetch<Cart>("/api/cart", { method: "GET" }, token);
}

export function clearCartApi(token?: string | null): Promise<Cart> {
  return apiFetch<Cart>("/api/cart", { method: "DELETE" }, token);
}

/**
 * This is the ONLY frontend call that places an order.
 * It posts the confirmation_id straight to POST /api/agent/confirm,
 * which invokes place_order on the backend directly, bypassing the LLM agent.
 */
export function confirmOrderDirectly(
  confirmationId: string,
  token?: string | null
): Promise<OrderRecord> {
  return apiFetch<OrderRecord>(
    "/api/agent/confirm",
    {
      method: "POST",
      body: JSON.stringify({ confirmation_id: confirmationId }),
    },
    token
  );
}

export interface SSEEvent {
  event: string;
  data: Record<string, unknown>;
}

export function parseSSEBlocks(buffer: string): {
  events: SSEEvent[];
  remainder: string;
} {
  const blocks = buffer.split("\n\n");
  const remainder = blocks.pop() ?? "";
  const events: SSEEvent[] = [];

  for (const block of blocks) {
    if (!block.trim()) continue;
    let eventName = "";
    let dataRaw = "";
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataRaw = line.slice(5).trim();
      }
    }
    if (eventName && dataRaw) {
      try {
        events.push({ event: eventName, data: JSON.parse(dataRaw) });
      } catch {
        // Ignore malformed frame
      }
    }
  }
  return { events, remainder };
}
