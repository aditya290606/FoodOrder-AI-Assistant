export type Diet = "veg" | "nonveg" | "jain" | "eggetarian";

export interface UserProfile {
  id: string;
  email: string;
  address: string;
  diet: Diet;
  allergens: string[];
  city: string;
  default_budget: number | null;
}

export interface CartItem {
  item_id: string;
  dish_id: string;
  name: string;
  quantity: number;
  unit_price_paise: number;
  line_total_paise: number;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  allergens: string[];
  prep_minutes: number;
}

export interface Cart {
  id: string;
  user_id: string;
  restaurant_id: string | null;
  restaurant_name: string | null;
  delivery_address: string | null;
  items: CartItem[];
  item_count: number;
  subtotal_paise: number;
  cart_hash: string | null;
}

export interface PreviewOrderItem {
  dish_id: string;
  name: string;
  quantity: number;
  line_total_paise: number;
}

export interface PreviewOrderData {
  confirmation_id: string;
  restaurant_name: string;
  items: PreviewOrderItem[];
  subtotal_paise: number;
  tax_paise: number;
  delivery_fee_paise: number;
  total_paise: number;
  eta_minutes: number;
  expires_at: string;
  budget_exceeded: boolean;
  warnings: string[];
}

export interface OrderRecord {
  id: string;
  restaurant_id: string;
  status: string;
  total_paise: number;
  eta_minutes: number;
}

export type ToolTraceStatus = "running" | "done" | "error";

export interface ToolTraceEntry {
  id: string;
  name: string;
  arguments: Record<string, unknown>;
  status: ToolTraceStatus;
  summary?: string;
  timestamp: string;
  latency_ms?: number;
}

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
}

export function formatRupees(paise: number): string {
  return `₹${(paise / 100).toFixed(2)}`;
}
