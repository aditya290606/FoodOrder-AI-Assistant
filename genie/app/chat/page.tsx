"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { CartPanel } from "@/components/CartPanel";
import { DishCard } from "@/components/DishCard";
import { NavBar } from "@/components/NavBar";
import { OrderStatusCard, type LiveOrderStatus } from "@/components/OrderStatusCard";
import { PreviewCard } from "@/components/PreviewCard";
import { RestaurantCard } from "@/components/RestaurantCard";
import { ToolTracePanel } from "@/components/ToolTracePanel";
import {
  ApiError,
  addToCartApi,
  cancelOrderApi,
  clearCartApi,
  clearStoredToken,
  confirmOrderDirectly,
  createGroupOrderApi,
  fetchCart,
  fetchMenuApi,
  fetchOrderPreferencesApi,
  fetchProfile,
  getApiBaseUrl,
  getStoredToken,
  parseSSEBlocks,
  previewOrderApi,
  removeCartItemApi,
  searchRestaurantsApi,
  updateCartItemApi,
} from "@/lib/api";
import { CATEGORY_CHIPS, HERO_IMAGE } from "@/lib/foodImages";
import type {
  Cart,
  ChatTurn,
  DishCardData,
  MenuCardData,
  PreviewOrderData,
  RestaurantCardData,
  RestaurantPreferenceGroup,
  ToolTraceEntry,
  UserProfile,
} from "@/lib/types";

function shouldRefreshCart(toolName: string, summary: string): boolean {
  const lower = `${toolName} ${summary}`.toLowerCase();
  return (
    toolName === "add_to_cart" ||
    toolName === "view_cart" ||
    toolName === "place_order" ||
    toolName === "preview_order" ||
    lower.includes("cart")
  );
}

const PROMPT_SUGGESTIONS = [
  "Crispy dosa under ₹300",
  "Do spicy dosa bhejo, ₹300 ke andar",
  "Spicy paneer dishes",
  "High-rated Chinese",
];

function getTimeOfDaySuggestion(): {
  label: string;
  query: string;
  cuisine?: string;
} {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 11) {
    return { label: "Breakfast · Dosa & Idli", query: "dosa" };
  }
  if (hour >= 11 && hour < 16) {
    return { label: "Lunch · Biryani & Thali", query: "", cuisine: "Biryani" };
  }
  if (hour >= 16 && hour < 19) {
    return { label: "Snacks · Street Food", query: "", cuisine: "Street Food" };
  }
  return { label: "Dinner · Paneer & Chinese", query: "paneer" };
}

type SpeechRecInstance = {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((e: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
};

export default function ChatPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);

  const [messages, setMessages] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);

  // Instant visual discovery state
  const [activeCategory, setActiveCategory] = useState<string | null>(null);
  const [quickSearch, setQuickSearch] = useState("");
  const [browsing, setBrowsing] = useState(false);
  const [menuLoadingId, setMenuLoadingId] = useState<string | null>(null);

  // Right sidebar tabs (Cart | Tool Trace)
  const [sideTab, setSideTab] = useState<"cart" | "trace">("cart");
  const [trace, setTrace] = useState<ToolTraceEntry[]>([]);
  const [cart, setCart] = useState<Cart | null>(null);
  const [cartLoading, setCartLoading] = useState(true);
  const [cartError, setCartError] = useState<string | null>(null);
  const [checkoutLoading, setCheckoutLoading] = useState(false);

  const [preview, setPreview] = useState<PreviewOrderData | null>(null);
  const [liveOrder, setLiveOrder] = useState<LiveOrderStatus | null>(null);
  const [orderNotice, setOrderNotice] = useState<string | null>(null);
  const [groupLink, setGroupLink] = useState<{ code: string; url: string } | null>(null);
  const [creatingGroup, setCreatingGroup] = useState<string | null>(null);
  const [usuals, setUsuals] = useState<RestaurantPreferenceGroup[]>([]);
  const [listening, setListening] = useState(false);
  const [voiceOutput, setVoiceOutput] = useState(false);
  const [speechSupported, setSpeechSupported] = useState(false);
  const recognitionRef = useRef<SpeechRecInstance | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const timeSuggestion = getTimeOfDaySuggestion();

  const handleAuthRedirect = useCallback(() => {
    clearStoredToken();
    router.replace("/login");
  }, [router]);

  const refreshCart = useCallback(
    async (authToken: string) => {
      setCartLoading(true);
      setCartError(null);
      try {
        const updated = await fetchCart(authToken);
        setCart(updated);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          handleAuthRedirect();
          return;
        }
        setCartError(err instanceof Error ? err.message : "Failed to load cart.");
      } finally {
        setCartLoading(false);
      }
    },
    [handleAuthRedirect]
  );

  useEffect(() => {
    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRecInstance;
      webkitSpeechRecognition?: new () => SpeechRecInstance;
    };
    setSpeechSupported(Boolean(win.SpeechRecognition || win.webkitSpeechRecognition));
  }, []);

  const refreshUsuals = useCallback(async (authToken: string) => {
    try {
      const prefs = await fetchOrderPreferencesApi(authToken);
      setUsuals(prefs.groups);
    } catch {
      // Optional enhancement; ignore errors silently
    }
  }, []);

  useEffect(() => {
    const stored = getStoredToken();
    if (!stored) {
      router.replace("/login");
      return;
    }
    setToken(stored);
    void refreshCart(stored);
    void refreshUsuals(stored);
    fetchProfile(stored)
      .then((p) => setProfile(p))
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          handleAuthRedirect();
        }
      });
  }, [router, refreshCart, refreshUsuals, handleAuthRedirect]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, preview, liveOrder]);

  // Subscribe to per-user SSE order status stream
  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();

    async function listenOrderStream() {
      try {
        const res = await fetch(`${getApiBaseUrl()}/api/orders/stream`, {
          method: "GET",
          headers: { Authorization: `Bearer ${token}` },
          signal: controller.signal,
        });
        if (!res.ok || !res.body) return;
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          const { events, remainder } = parseSSEBlocks(buffer);
          buffer = remainder;
          for (const evt of events) {
            if (evt.event === "order_status") {
              setLiveOrder({
                order_id: String(evt.data.order_id ?? ""),
                restaurant_id: String(evt.data.restaurant_id ?? ""),
                status: String(evt.data.status ?? "placed"),
                eta_minutes: Number(evt.data.eta_minutes ?? 0),
                total_paise:
                  typeof evt.data.total_paise === "number"
                    ? evt.data.total_paise
                    : undefined,
                timestamp:
                  typeof evt.data.timestamp === "string"
                    ? evt.data.timestamp
                    : undefined,
              });
            }
          }
        }
      } catch {
        // Ignore abort on unmount
      }
    }

    void listenOrderStream();
    return () => controller.abort();
  }, [token]);

  async function runQuickBrowse(opts: {
    label: string;
    query?: string;
    cuisine?: string;
  }) {
    if (!token || browsing) return;
    setChatError(null);
    setOrderNotice(null);
    setActiveCategory(opts.label);
    setBrowsing(true);
    try {
      const res = await searchRestaurantsApi(
        { query: opts.query, cuisine: opts.cuisine, limit: 8 },
        token
      );
      const cityLabel = profile?.city ?? "your city";
      setMessages((prev) => [
        ...prev,
        {
          id: `b-${Date.now()}`,
          role: "assistant",
          content:
            res.items.length > 0
              ? `Top ${opts.label.toLowerCase()} spots in ${cityLabel}`
              : `No open ${opts.label.toLowerCase()} spots found in ${cityLabel}.`,
          restaurants: res.items,
        },
      ]);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleAuthRedirect();
        return;
      }
      setChatError(err instanceof Error ? err.message : "Could not load spots.");
    } finally {
      setBrowsing(false);
    }
  }

  async function handleViewMenu(rest: RestaurantCardData) {
    if (!token) return;
    setMenuLoadingId(rest.id);
    setChatError(null);
    try {
      const menu = await fetchMenuApi(rest.id, token);
      setMessages((prev) => [
        ...prev,
        {
          id: `m-${Date.now()}`,
          role: "assistant",
          content: `${menu.restaurant_name} · ★ ${Number(menu.rating).toFixed(1)} · ${menu.eta_minutes} min`,
          menu,
        },
      ]);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleAuthRedirect();
        return;
      }
      setChatError(err instanceof Error ? err.message : "Could not load menu.");
    } finally {
      setMenuLoadingId(null);
    }
  }

  async function handleAddDish(dish: DishCardData) {
    if (!token) return;
    setCartError(null);
    try {
      const updated = await addToCartApi(dish.id, 1, token);
      setCart(updated);
      setSideTab("cart");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        handleAuthRedirect();
        return;
      }
      const msg = err instanceof Error ? err.message : "Could not add dish.";
      setCartError(msg);
      throw err;
    }
  }

  async function handleUpdateQty(itemId: string, quantity: number) {
    if (!token) return;
    setCartError(null);
    try {
      const updated = await updateCartItemApi(itemId, quantity, token);
      setCart(updated);
    } catch (err) {
      setCartError(err instanceof Error ? err.message : "Could not update item.");
    }
  }

  async function handleRemoveItem(itemId: string) {
    if (!token) return;
    setCartError(null);
    try {
      const updated = await removeCartItemApi(itemId, token);
      setCart(updated);
    } catch (err) {
      setCartError(err instanceof Error ? err.message : "Could not remove item.");
    }
  }

  async function handleCheckoutFromCart() {
    if (!token || checkoutLoading) return;
    setCheckoutLoading(true);
    setCartError(null);
    try {
      const previewData = await previewOrderApi({}, token);
      setPreview(previewData);
    } catch (err) {
      setCartError(
        err instanceof Error ? err.message : "Could not create preview."
      );
    } finally {
      setCheckoutLoading(false);
    }
  }

  async function sendChatMessage(text: string) {
    const trimmed = text.trim();
    if (!trimmed || !token || sending) return;

    setInput("");
    setChatError(null);
    setOrderNotice(null);
    setSending(true);

    const userTurn: ChatTurn = {
      id: `u-${Date.now()}`,
      role: "user",
      content: trimmed,
    };
    const assistantId = `a-${Date.now()}`;
    const historyPayload = messages
      .filter((m) => m.content.trim())
      .slice(-10)
      .map((m) => ({
        role: m.role,
        content: m.content,
      }));

    setMessages((prev) => [
      ...prev,
      userTurn,
      { id: assistantId, role: "assistant", content: "" },
    ]);

    try {
      const res = await fetch(`${getApiBaseUrl()}/api/agent/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({
          message: trimmed,
          history: historyPayload,
        }),
      });

      if (res.status === 401) {
        handleAuthRedirect();
        return;
      }
      if (!res.ok || !res.body) {
        throw new Error(`Chat request failed (${res.status})`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      let fullAssistantReply = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const { events, remainder } = parseSSEBlocks(buffer);
        buffer = remainder;

        for (const evt of events) {
          if (evt.event === "text") {
            const chunk = String(evt.data.token ?? "");
            if (chunk) {
              fullAssistantReply += chunk;
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId ? { ...m, content: m.content + chunk } : m
                )
              );
            }
          } else if (evt.event === "tool_call") {
            const rawStatus = String(evt.data.status ?? "started");
            const uiStatus: ToolTraceEntry["status"] =
              rawStatus === "started"
                ? "running"
                : rawStatus === "completed"
                  ? "done"
                  : "error";
            const name = String(evt.data.name ?? "tool");
            const args = (evt.data.arguments ?? {}) as Record<string, unknown>;
            const timestamp = String(evt.data.timestamp ?? new Date().toISOString());
            const latency =
              typeof evt.data.latency_ms === "number"
                ? evt.data.latency_ms
                : undefined;

            setTrace((prev) => {
              if (uiStatus !== "running") {
                const idx = [...prev]
                  .reverse()
                  .findIndex((r) => r.name === name && r.status === "running");
                if (idx !== -1) {
                  const target = prev.length - 1 - idx;
                  const next = [...prev];
                  next[target] = {
                    ...next[target],
                    status: uiStatus,
                    latency_ms: latency ?? next[target].latency_ms,
                    timestamp,
                  };
                  return next;
                }
              }
              return [
                ...prev,
                {
                  id: `${name}-${timestamp}-${prev.length}`,
                  name,
                  arguments: args,
                  status: uiStatus,
                  timestamp,
                  latency_ms: latency,
                },
              ];
            });
          } else if (evt.event === "tool_result") {
            const name = String(evt.data.name ?? "tool");
            const ok = Boolean(evt.data.ok);
            const summary = String(evt.data.summary ?? "");
            const latency =
              typeof evt.data.latency_ms === "number"
                ? evt.data.latency_ms
                : undefined;

            setTrace((prev) => {
              const idx = [...prev].reverse().findIndex((r) => r.name === name);
              if (idx === -1) return prev;
              const target = prev.length - 1 - idx;
              const next = [...prev];
              next[target] = {
                ...next[target],
                status: ok ? "done" : "error",
                summary,
                latency_ms: latency ?? next[target].latency_ms,
              };
              return next;
            });

            if (name === "search_restaurants" && ok && Array.isArray(evt.data.restaurants)) {
              const rests = evt.data.restaurants as RestaurantCardData[];
              if (rests.length > 0) {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantId ? { ...m, restaurants: rests } : m
                  )
                );
              }
            }

            if (name === "get_menu" && ok && evt.data.menu) {
              const menuData = evt.data.menu as MenuCardData;
              setMessages((prev) =>
                prev.map((m) =>
                  m.id === assistantId ? { ...m, menu: menuData } : m
                )
              );
            }

            if (name === "preview_order" && ok && evt.data.preview) {
              setPreview(evt.data.preview as PreviewOrderData);
            }

            if (shouldRefreshCart(name, summary)) {
              void refreshCart(token);
            }
          }
        }
      }
      if (
        voiceOutput &&
        fullAssistantReply.trim() &&
        typeof window !== "undefined" &&
        "speechSynthesis" in window
      ) {
        try {
          window.speechSynthesis.cancel();
          const utterance = new SpeechSynthesisUtterance(fullAssistantReply.slice(0, 320));
          utterance.lang = "en-IN";
          window.speechSynthesis.speak(utterance);
        } catch {
          // Ignore speech synthesis errors
        }
      }
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Failed to chat with Genie.");
    } finally {
      setSending(false);
    }
  }

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    await sendChatMessage(input);
  }

  async function handleQuickSearchSubmit(e: React.FormEvent) {
    e.preventDefault();
    const q = quickSearch.trim();
    if (!q) return;
    setQuickSearch("");
    await runQuickBrowse({ label: q, query: q });
  }

  function handleToggleVoiceInput() {
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      setListening(false);
      return;
    }
    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRecInstance;
      webkitSpeechRecognition?: new () => SpeechRecInstance;
    };
    const SpeechRec = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!SpeechRec) return;

    const rec = new SpeechRec();
    rec.lang = "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    rec.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript?.trim() ?? "";
      if (transcript) {
        setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
      }
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    recognitionRef.current = rec;
    setListening(true);
    rec.start();
  }

  // Confirm bypasses the LLM agent and calls POST /api/agent/confirm directly.
  async function handleConfirmOrder(confirmationId: string) {
    if (!token) return;
    const order = await confirmOrderDirectly(confirmationId, token);
    setPreview(null);
    setLiveOrder({
      order_id: order.id,
      restaurant_id: order.restaurant_id,
      status: order.status,
      eta_minutes: order.eta_minutes,
      total_paise: order.total_paise,
    });
    setOrderNotice(
      `Order ${order.id.slice(0, 8)} placed · ETA ${order.eta_minutes} min`
    );
    await refreshCart(token);
    await refreshUsuals(token);
  }

  async function handleCancelLiveOrder(orderId: string) {
    if (!token) return;
    const cancelled = await cancelOrderApi(orderId, token);
    setLiveOrder({
      order_id: cancelled.id,
      restaurant_id: cancelled.restaurant_id,
      status: cancelled.status,
      eta_minutes: cancelled.eta_minutes,
      total_paise: cancelled.total_paise,
    });
    setOrderNotice(`Order ${cancelled.id.slice(0, 8)} cancelled.`);
  }

  function handleCancelPreview() {
    setPreview(null);
  }

  async function handleStartGroupOrder(restaurantId: string) {
    if (!token || creatingGroup) return;
    setCreatingGroup(restaurantId);
    setChatError(null);
    try {
      const grp = await createGroupOrderApi(restaurantId, token);
      const origin = typeof window !== "undefined" ? window.location.origin : "";
      const url = `${origin}/group/${grp.code}`;
      setGroupLink({ code: grp.code, url });
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Could not create group order.");
    } finally {
      setCreatingGroup(null);
    }
  }

  async function handleClearCart() {
    if (!token) return;
    try {
      const emptied = await clearCartApi(token);
      setCart(emptied);
      setPreview(null);
    } catch (err) {
      setCartError(err instanceof Error ? err.message : "Failed to clear cart.");
    }
  }

  return (
    <div className="flex min-h-screen flex-col">
      <NavBar city={profile?.city} diet={profile?.diet} />

      <main className="mx-auto grid w-full max-w-7xl flex-1 grid-cols-1 gap-5 px-4 py-4 lg:grid-cols-12">
        {/* Main Discovery + Assistant Column */}
        <section
          aria-label="Chat"
          className="flex min-h-[calc(100vh-5.5rem)] flex-col gap-4 lg:col-span-8"
        >
          {/* Compact Hero Banner + Instant Dish Search */}
          <div className="relative overflow-hidden rounded-3xl shadow-md">
            <img
              src={HERO_IMAGE}
              alt="Fresh Indian feast"
              className="absolute inset-0 h-full w-full object-cover"
            />
            <div className="absolute inset-0 bg-gradient-to-r from-slate-950/90 via-slate-900/75 to-slate-900/40" />
            <div className="relative flex flex-col gap-3 p-5 sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h1 className="text-xl font-extrabold tracking-tight text-white sm:text-2xl">
                    Craving something fresh?
                  </h1>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      void runQuickBrowse({
                        label: timeSuggestion.label,
                        query: timeSuggestion.query || undefined,
                        cuisine: timeSuggestion.cuisine,
                      })
                    }
                    className="rounded-full bg-amber-400/90 px-3 py-1 text-xs font-bold text-slate-950 shadow transition hover:bg-amber-300"
                  >
                    ✨ {timeSuggestion.label}
                  </button>
                  {profile?.default_budget && (
                    <span className="rounded-full bg-white/15 px-3 py-1 text-xs font-semibold text-white backdrop-blur">
                      Budget ₹{profile.default_budget}
                    </span>
                  )}
                </div>
              </div>

              <form onSubmit={handleQuickSearchSubmit} className="flex max-w-xl gap-2">
                <input
                  type="text"
                  value={quickSearch}
                  onChange={(e) => setQuickSearch(e.target.value)}
                  placeholder="Search dishes or spots (dosa, paneer, fried rice...)"
                  className="flex-1 rounded-full bg-white/95 px-4 py-2 text-sm text-slate-900 shadow placeholder:text-slate-400 focus:outline-none focus:ring-2 focus:ring-emerald-400"
                />
                <button
                  type="submit"
                  disabled={browsing || !quickSearch.trim()}
                  className="rounded-full bg-emerald-500 px-4 py-2 text-sm font-bold text-white shadow transition hover:bg-emerald-400 disabled:opacity-50"
                >
                  {browsing ? "..." : "Browse"}
                </button>
              </form>
            </div>
          </div>

          {/* Visual Category Strip */}
          <div className="no-scrollbar flex gap-2.5 overflow-x-auto pb-1">
            {CATEGORY_CHIPS.map((chip) => {
              const isActive = activeCategory === chip.label;
              return (
                <button
                  key={chip.label}
                  type="button"
                  onClick={() =>
                    void runQuickBrowse({
                      label: chip.label,
                      query: chip.query || undefined,
                      cuisine: chip.cuisine,
                    })
                  }
                  className={`flex shrink-0 items-center gap-2 rounded-full border py-1 pl-1 pr-3 text-xs font-semibold shadow-sm transition ${
                    isActive
                      ? "border-emerald-500 bg-emerald-600 text-white"
                      : "border-slate-200 bg-white text-slate-800 hover:border-emerald-300 hover:bg-emerald-50"
                  }`}
                >
                  <img
                    src={chip.image}
                    alt={chip.label}
                    className="h-7 w-7 rounded-full object-cover"
                  />
                  <span>{chip.label}</span>
                </button>
              );
            })}
          </div>

          {/* G2 Preference Memory: Order Again */}
          {usuals.length > 0 && (
            <div className="no-scrollbar flex items-center gap-2 overflow-x-auto pb-0.5">
              <span className="shrink-0 text-[11px] font-bold uppercase tracking-wide text-slate-400">
                Order again
              </span>
              {usuals.map((g) => (
                <button
                  key={g.restaurant_id}
                  type="button"
                  onClick={() =>
                    void handleViewMenu({
                      id: g.restaurant_id,
                      name: g.restaurant_name,
                      city: profile?.city ?? "",
                      cuisine: g.cuisine,
                      rating: 0,
                      eta_minutes: 0,
                      min_dish_price: 0,
                    })
                  }
                  className="shrink-0 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-800 transition hover:bg-emerald-100"
                >
                  ↻ {g.restaurant_name} ({g.order_count}×)
                </button>
              ))}
            </div>
          )}

          {/* Feed: Visual Cards + Chat Messages */}
          <div className="flex flex-1 flex-col gap-4 rounded-3xl border border-slate-200/80 bg-white p-4 shadow-sm sm:p-5">
            <div className="flex-1 space-y-4 overflow-y-auto pr-1">
              {messages.length === 0 && !preview && !liveOrder && (
                <div className="flex flex-col items-center justify-center py-10 text-center">
                  <p className="text-sm font-semibold text-slate-700">
                    Tap a craving above or ask Genie
                  </p>
                  <div className="mt-3 flex flex-wrap justify-center gap-2">
                    {PROMPT_SUGGESTIONS.map((s) => (
                      <button
                        key={s}
                        type="button"
                        onClick={() => void sendChatMessage(s)}
                        className="rounded-full border border-emerald-200 bg-emerald-50/70 px-3 py-1.5 text-xs font-semibold text-emerald-800 transition hover:bg-emerald-100"
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {messages.map((msg) => (
                <div key={msg.id} className="space-y-3">
                  {(msg.content || (sending && msg.role === "assistant")) && (
                    <div
                      className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm shadow-sm ${
                        msg.role === "user"
                          ? "ml-auto bg-gradient-to-br from-emerald-600 to-teal-600 text-white"
                          : "bg-slate-100 text-slate-900"
                      }`}
                    >
                      <p className="whitespace-pre-wrap leading-relaxed">
                        {msg.content || "Thinking..."}
                      </p>
                    </div>
                  )}

                  {msg.restaurants && msg.restaurants.length > 0 && (
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                      {msg.restaurants.map((rest) => (
                        <RestaurantCard
                          key={rest.id}
                          restaurant={rest}
                          loading={menuLoadingId === rest.id}
                          onViewMenu={handleViewMenu}
                        />
                      ))}
                    </div>
                  )}

                  {msg.menu && (
                    <div className="space-y-2.5 rounded-2xl border border-slate-200/80 bg-slate-50/70 p-3.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <h3 className="text-sm font-bold text-slate-900">
                            {msg.menu.restaurant_name}
                          </h3>
                          <p className="text-xs text-slate-500">
                            {msg.menu.cuisine} · {msg.menu.eta_minutes} min
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            disabled={creatingGroup === msg.menu.restaurant_id}
                            onClick={() => void handleStartGroupOrder(msg.menu!.restaurant_id)}
                            className="rounded-full border border-emerald-200 bg-white px-2.5 py-1 text-[11px] font-semibold text-emerald-700 transition hover:bg-emerald-50 disabled:opacity-50"
                          >
                            {creatingGroup === msg.menu.restaurant_id ? "..." : "👥 Group Order"}
                          </button>
                          <span className="rounded-full bg-emerald-600 px-2.5 py-0.5 text-xs font-bold text-white">
                            ★ {Number(msg.menu.rating).toFixed(1)}
                          </span>
                        </div>
                      </div>
                      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                        {msg.menu.dishes.map((dish) => (
                          <DishCard
                            key={dish.id}
                            dish={dish}
                            cuisine={msg.menu?.cuisine}
                            onAdd={handleAddDish}
                          />
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              ))}

              {groupLink && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-xs text-indigo-900">
                  <span>
                    👥 Group room <strong>{groupLink.code}</strong> ready — share with friends to add items!
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void navigator.clipboard?.writeText(groupLink.url)}
                      className="rounded-full border border-indigo-300 bg-white px-3 py-1 font-semibold text-indigo-800 hover:bg-indigo-100"
                    >
                      Copy link
                    </button>
                    <a
                      href={`/group/${groupLink.code}`}
                      className="rounded-full bg-indigo-600 px-3 py-1 font-semibold text-white hover:bg-indigo-700"
                    >
                      Open room →
                    </a>
                  </div>
                </div>
              )}

              {preview && (
                <PreviewCard
                  preview={preview}
                  onConfirm={handleConfirmOrder}
                  onCancel={handleCancelPreview}
                />
              )}

              {liveOrder && (
                <OrderStatusCard
                  order={liveOrder}
                  onCancel={handleCancelLiveOrder}
                />
              )}

              {orderNotice && (
                <div className="rounded-2xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-900">
                  ✓ {orderNotice}
                </div>
              )}

              {chatError && (
                <div
                  role="alert"
                  className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700"
                >
                  {chatError}
                </div>
              )}
              <div ref={endRef} />
            </div>

            {/* Bottom Chat Composer + Voice Ordering */}
            <form
              onSubmit={handleSend}
              className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 p-1.5 pl-4 focus-within:border-emerald-400 focus-within:bg-white focus-within:ring-2 focus-within:ring-emerald-100"
            >
              <input
                type="text"
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder={
                  listening
                    ? "Listening... speak in English or Hinglish"
                    : "Ask Genie — e.g. 'Order 1 spicy masala dosa'"
                }
                disabled={sending}
                className="flex-1 bg-transparent text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none disabled:opacity-60"
              />
              {speechSupported && (
                <button
                  type="button"
                  onClick={handleToggleVoiceInput}
                  title={listening ? "Stop listening" : "Voice input (English / Hinglish)"}
                  aria-label="Voice input"
                  className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm transition ${
                    listening
                      ? "animate-pulse bg-rose-600 text-white shadow"
                      : "bg-white text-slate-600 ring-1 ring-slate-200 hover:bg-emerald-50 hover:text-emerald-700"
                  }`}
                >
                  🎤
                </button>
              )}
              <button
                type="button"
                onClick={() => setVoiceOutput((v) => !v)}
                title={voiceOutput ? "Mute spoken replies" : "Read replies aloud"}
                aria-label="Toggle spoken replies"
                className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm transition ${
                  voiceOutput
                    ? "bg-emerald-100 text-emerald-700 ring-1 ring-emerald-300"
                    : "bg-white text-slate-400 ring-1 ring-slate-200 hover:text-slate-700"
                }`}
              >
                {voiceOutput ? "🔊" : "🔇"}
              </button>
              <button
                type="submit"
                disabled={sending || !input.trim()}
                className="rounded-full bg-emerald-600 px-5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
              >
                {sending ? "Sending..." : "Send"}
              </button>
            </form>
          </div>
        </section>

        {/* Sleek Tabbed Right Sidebar: Cart | Tool Trace */}
        <aside className="flex flex-col gap-3 lg:sticky lg:top-16 lg:col-span-4 lg:h-[calc(100vh-5rem)]">
          <div className="grid grid-cols-2 gap-1 rounded-2xl border border-slate-200/80 bg-white p-1 shadow-sm">
            <button
              type="button"
              onClick={() => setSideTab("cart")}
              className={`rounded-xl py-2 text-xs font-bold transition ${
                sideTab === "cart"
                  ? "bg-slate-900 text-white shadow-sm"
                  : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              Cart {cart && cart.item_count > 0 ? `(${cart.item_count})` : ""}
            </button>
            <button
              type="button"
              onClick={() => setSideTab("trace")}
              className={`rounded-xl py-2 text-xs font-bold transition ${
                sideTab === "trace"
                  ? "bg-slate-900 text-white shadow-sm"
                  : "text-slate-600 hover:bg-slate-100"
              }`}
            >
              Tool Trace {trace.length > 0 ? `(${trace.length})` : ""}
            </button>
          </div>

          <div className="min-h-[340px] flex-1 overflow-y-auto">
            {sideTab === "cart" ? (
              <CartPanel
                cart={cart}
                loading={cartLoading}
                error={cartError}
                onClear={handleClearCart}
                onUpdateQty={handleUpdateQty}
                onRemoveItem={handleRemoveItem}
                onCheckout={handleCheckoutFromCart}
                checkoutLoading={checkoutLoading}
              />
            ) : (
              <ToolTracePanel entries={trace} />
            )}
          </div>
        </aside>
      </main>
    </div>
  );
}
