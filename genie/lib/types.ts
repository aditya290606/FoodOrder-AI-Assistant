export type Diet = "veg" | "nonveg" | "jain" | "eggetarian";

export const SUPPORTED_CITIES = [
  "Bengaluru",
  "Chennai",
  "Delhi",
  "Hyderabad",
  "Mumbai",
  "Pune",
] as const;

const CITY_ALIASES: Record<string, string> = {
  bengaluru: "Bengaluru",
  bangalore: "Bengaluru",
  banglore: "Bengaluru",
  bengalooru: "Bengaluru",
  bengluru: "Bengaluru",
  blr: "Bengaluru",
  chennai: "Chennai",
  madras: "Chennai",
  maa: "Chennai",
  delhi: "Delhi",
  "new delhi": "Delhi",
  ncr: "Delhi",
  del: "Delhi",
  hyderabad: "Hyderabad",
  hyd: "Hyderabad",
  secunderabad: "Hyderabad",
  mumbai: "Mumbai",
  bombay: "Mumbai",
  bom: "Mumbai",
  pune: "Pune",
  poona: "Pune",
  pnq: "Pune",
};

export function normalizeCityName(city: string): string {
  const cleaned = city.trim().replace(/\s+/g, " ");
  if (!cleaned) return "Bengaluru";
  return CITY_ALIASES[cleaned.toLowerCase()] ?? cleaned;
}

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

export interface OrderEventRecord {
  id: string;
  order_id: string;
  event_type: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface OrderSnapshotItem {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price_paise: number;
  line_total_paise: number;
  veg_type?: "veg" | "egg" | "nonveg";
  jain_friendly?: boolean;
}

export interface OrderRecord {
  id: string;
  restaurant_id: string;
  status: string;
  delivery_address?: string;
  subtotal_paise?: number;
  tax_paise?: number;
  delivery_fee_paise?: number;
  total_paise: number;
  eta_minutes: number;
  items_snapshot?: OrderSnapshotItem[];
  created_at?: string;
  updated_at?: string;
  events?: OrderEventRecord[];
}

export interface PreferenceDishSummary {
  dish_id: string;
  name: string;
  quantity: number;
  times_ordered: number;
}

export interface RestaurantPreferenceGroup {
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  order_count: number;
  last_ordered_at: string;
  last_total_paise: number;
  items: PreferenceDishSummary[];
}

export interface OrderPreferencesResponse {
  total_orders_considered: number;
  groups: RestaurantPreferenceGroup[];
}

export interface GroupDishOption {
  id: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  price_paise: number;
  rating: number;
}

export interface GroupOrderItemRead {
  id: string;
  participant_name: string;
  participant_diet: Diet;
  dish_id: string;
  dish_name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  quantity: number;
  unit_price_paise: number;
  line_total_paise: number;
}

export interface GroupOrderData {
  code: string;
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  city: string;
  rating: number;
  status: string;
  created_at: string;
  items: GroupOrderItemRead[];
  subtotal_paise: number;
  is_host: boolean;
  dishes: GroupDishOption[];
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

export interface RestaurantCardData {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  rating: number;
  eta_minutes: number;
  min_dish_price: number;
  distance_km?: number;
  price_band?: number;
}

export interface DishCardData {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: "veg" | "egg" | "nonveg";
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  price_paise: number;
  prep_minutes: number;
  rating: number;
  safe_for_user: boolean;
  unsafe_reasons: string[];
}

export interface MenuCardData {
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  city: string;
  rating: number;
  eta_minutes: number;
  dishes: DishCardData[];
}

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  restaurants?: RestaurantCardData[];
  menu?: MenuCardData;
}

export function formatRupees(paise: number): string {
  return `₹${(paise / 100).toFixed(2)}`;
}
