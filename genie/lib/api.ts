import type {
  Cart,
  Diet,
  GroupOrderData,
  MenuCardData,
  OrderPreferencesResponse,
  OrderRecord,
  PreviewOrderData,
  RestaurantCardData,
  UserProfile,
} from "./types";

const API_BASE = (
  process.env.NEXT_PUBLIC_API_BASE_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  "http://127.0.0.1:8000"
).replace(/\/+$/, "");

const TOKEN_STORAGE_KEY = "twiggy_genie_token";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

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
    throw new ApiError(message, res.status);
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

export async function searchRestaurantsApi(
  params: {
    query?: string;
    cuisine?: string;
    city?: string;
    veg_only?: boolean;
    jain_only?: boolean;
    max_price?: number;
    limit?: number;
  },
  token?: string | null
): Promise<{ items: RestaurantCardData[]; total: number }> {
  const qs = new URLSearchParams();
  if (params.query?.trim()) qs.set("query", params.query.trim());
  if (params.cuisine?.trim()) qs.set("cuisine", params.cuisine.trim());
  if (params.city?.trim()) qs.set("city", params.city.trim());
  if (params.veg_only) qs.set("veg_only", "true");
  if (params.jain_only) qs.set("jain_only", "true");
  if (params.max_price && params.max_price > 0) qs.set("max_price", String(params.max_price));
  qs.set("limit", String(params.limit ?? 12));
  return apiFetch<{ items: RestaurantCardData[]; total: number }>(
    `/api/restaurants?${qs.toString()}`,
    { method: "GET" },
    token
  );
}

export async function fetchMenuApi(
  restaurantId: string,
  token?: string | null
): Promise<MenuCardData> {
  const res = await apiFetch<{
    restaurant: RestaurantCardData;
    dishes: MenuCardData["dishes"];
  }>(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu`, { method: "GET" }, token);
  return {
    restaurant_id: res.restaurant.id,
    restaurant_name: res.restaurant.name,
    cuisine: res.restaurant.cuisine,
    city: res.restaurant.city,
    rating: res.restaurant.rating,
    eta_minutes: res.restaurant.eta_minutes,
    dishes: res.dishes,
  };
}

export function addToCartApi(
  dishId: string,
  quantity = 1,
  token?: string | null
): Promise<Cart> {
  return apiFetch<Cart>(
    "/api/cart/items",
    {
      method: "POST",
      body: JSON.stringify({ dish_id: dishId, quantity }),
    },
    token
  );
}

export function updateCartItemApi(
  itemId: string,
  quantity: number,
  token?: string | null
): Promise<Cart> {
  return apiFetch<Cart>(
    `/api/cart/items/${encodeURIComponent(itemId)}`,
    {
      method: "PUT",
      body: JSON.stringify({ quantity }),
    },
    token
  );
}

export function removeCartItemApi(
  itemId: string,
  token?: string | null
): Promise<Cart> {
  return apiFetch<Cart>(
    `/api/cart/items/${encodeURIComponent(itemId)}`,
    { method: "DELETE" },
    token
  );
}

export function previewOrderApi(
  options: { acknowledge_high_value?: boolean } = {},
  token?: string | null
): Promise<PreviewOrderData> {
  return apiFetch<PreviewOrderData>(
    "/api/orders/preview",
    {
      method: "POST",
      body: JSON.stringify({
        acknowledge_high_value: Boolean(options.acknowledge_high_value),
      }),
    },
    token
  );
}

export function fetchOrderPreferencesApi(
  token?: string | null
): Promise<OrderPreferencesResponse> {
  return apiFetch<OrderPreferencesResponse>(
    "/api/orders/preferences",
    { method: "GET" },
    token
  );
}

export function createGroupOrderApi(
  restaurantId: string,
  token?: string | null
): Promise<GroupOrderData> {
  return apiFetch<GroupOrderData>(
    "/api/groups",
    {
      method: "POST",
      body: JSON.stringify({ restaurant_id: restaurantId }),
    },
    token
  );
}

export function fetchGroupOrderApi(
  code: string,
  token?: string | null
): Promise<GroupOrderData> {
  return apiFetch<GroupOrderData>(
    `/api/groups/${encodeURIComponent(code)}`,
    { method: "GET" },
    token
  );
}

export function addGroupItemApi(
  code: string,
  payload: {
    participant_name: string;
    participant_diet: Diet;
    participant_allergens: string[];
    dish_id: string;
    quantity: number;
  }
): Promise<GroupOrderData> {
  return apiFetch<GroupOrderData>(
    `/api/groups/${encodeURIComponent(code)}/items`,
    {
      method: "POST",
      body: JSON.stringify(payload),
    },
    null
  );
}

export function removeGroupItemApi(
  code: string,
  itemId: string
): Promise<GroupOrderData> {
  return apiFetch<GroupOrderData>(
    `/api/groups/${encodeURIComponent(code)}/items/${encodeURIComponent(itemId)}`,
    { method: "DELETE" },
    null
  );
}

export function mergeGroupIntoCartApi(
  code: string,
  token?: string | null
): Promise<Cart> {
  return apiFetch<Cart>(
    `/api/groups/${encodeURIComponent(code)}/merge`,
    { method: "POST" },
    token
  );
}

export function fetchOrdersApi(token?: string | null): Promise<OrderRecord[]> {
  return apiFetch<OrderRecord[]>("/api/orders", { method: "GET" }, token);
}

export function cancelOrderApi(
  orderId: string,
  token?: string | null
): Promise<OrderRecord> {
  return apiFetch<OrderRecord>(
    `/api/orders/${encodeURIComponent(orderId)}/cancel`,
    { method: "POST" },
    token
  );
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
