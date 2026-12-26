"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { NavBar } from "@/components/NavBar";
import { VegBadge } from "@/components/VegBadge";
import {
  ApiError,
  addToCartApi,
  cancelOrderApi,
  clearCartApi,
  clearStoredToken,
  fetchOrdersApi,
  fetchProfile,
  getApiBaseUrl,
  getStoredToken,
  parseSSEBlocks,
} from "@/lib/api";
import { getFoodImage } from "@/lib/foodImages";
import { formatRupees, type OrderRecord, type UserProfile } from "@/lib/types";

type OrderFilter = "all" | "active" | "delivered" | "cancelled";

const ACTIVE_STATUSES = new Set([
  "placed",
  "accepted",
  "preparing",
  "out_for_delivery",
]);

const STATUS_BADGE: Record<string, string> = {
  placed: "bg-blue-100 text-blue-800",
  accepted: "bg-indigo-100 text-indigo-800",
  preparing: "bg-amber-100 text-amber-800",
  out_for_delivery: "bg-teal-100 text-teal-800",
  delivered: "bg-emerald-100 text-emerald-800",
  cancelled: "bg-rose-100 text-rose-800",
};

function formatDate(iso?: string): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString("en-IN", {
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return iso;
  }
}

export default function OrdersPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [orders, setOrders] = useState<OrderRecord[]>([]);
  const [filter, setFilter] = useState<OrderFilter>("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [cancellingId, setCancellingId] = useState<string | null>(null);
  const [reorderingId, setReorderingId] = useState<string | null>(null);

  const handleAuthRedirect = useCallback(() => {
    clearStoredToken();
    router.replace("/login");
  }, [router]);

  const loadOrders = useCallback(
    async (authToken: string) => {
      try {
        const list = await fetchOrdersApi(authToken);
        setOrders(list);
        setError(null);
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          handleAuthRedirect();
          return;
        }
        setError(err instanceof Error ? err.message : "Could not load orders.");
      } finally {
        setLoading(false);
      }
    },
    [handleAuthRedirect]
  );

  useEffect(() => {
    const stored = getStoredToken();
    if (!stored) {
      router.replace("/login");
      return;
    }
    setToken(stored);
    void loadOrders(stored);
    fetchProfile(stored)
      .then((p) => setProfile(p))
      .catch(() => undefined);
  }, [router, loadOrders]);

  // Live SSE updates keep active orders fresh automatically.
  useEffect(() => {
    if (!token) return;
    const controller = new AbortController();

    async function listenStream() {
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
          if (events.some((e) => e.event === "order_status")) {
            void loadOrders(token!);
          }
        }
      } catch {
        // Ignore abort on unmount
      }
    }

    void listenStream();
    return () => controller.abort();
  }, [token, loadOrders]);

  const stats = useMemo(() => {
    const active = orders.filter((o) => ACTIVE_STATUSES.has(o.status.toLowerCase())).length;
    const delivered = orders.filter((o) => o.status.toLowerCase() === "delivered").length;
    const spentPaise = orders
      .filter((o) => o.status.toLowerCase() !== "cancelled")
      .reduce((acc, o) => acc + o.total_paise, 0);
    return { total: orders.length, active, delivered, spentPaise };
  }, [orders]);

  const filtered = useMemo(() => {
    return orders.filter((o) => {
      const st = o.status.toLowerCase();
      if (filter === "active") return ACTIVE_STATUSES.has(st);
      if (filter === "delivered") return st === "delivered";
      if (filter === "cancelled") return st === "cancelled";
      return true;
    });
  }, [orders, filter]);

  async function handleCancel(orderId: string) {
    if (!token) return;
    setCancellingId(orderId);
    setError(null);
    setNotice(null);
    try {
      const updated = await cancelOrderApi(orderId, token);
      setOrders((prev) => prev.map((o) => (o.id === orderId ? updated : o)));
      setNotice(`Order ${orderId.slice(0, 8)} cancelled.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not cancel order.");
    } finally {
      setCancellingId(null);
    }
  }

  async function handleReorder(order: OrderRecord) {
    if (!token || !order.items_snapshot || order.items_snapshot.length === 0) return;
    setReorderingId(order.id);
    setError(null);
    setNotice(null);
    try {
      await clearCartApi(token);
      for (const item of order.items_snapshot) {
        await addToCartApi(item.dish_id, Math.min(10, Math.max(1, item.quantity)), token);
      }
      router.push("/chat");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Could not reorder all items (diet, allergen, or restaurant rules may apply)."
      );
    } finally {
      setReorderingId(null);
    }
  }

  return (
    <div className="min-h-screen">
      <NavBar city={profile?.city} diet={profile?.diet} />

      <main className="mx-auto max-w-5xl space-y-5 px-4 py-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-extrabold text-slate-900">Your Orders</h1>
            <p className="text-xs text-slate-500">
              Live tracking, order history, cancellation & one-click reorder
            </p>
          </div>
          <Link
            href="/chat"
            className="rounded-full bg-emerald-600 px-4 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700"
          >
            + New Order
          </Link>
        </div>

        {/* Summary KPI Strip */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            { label: "Total Orders", value: String(stats.total) },
            { label: "Active Now", value: String(stats.active) },
            { label: "Delivered", value: String(stats.delivered) },
            { label: "Total Spent", value: formatRupees(stats.spentPaise) },
          ].map((kpi) => (
            <div
              key={kpi.label}
              className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-sm"
            >
              <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                {kpi.label}
              </p>
              <p className="mt-1 text-xl font-extrabold text-slate-900">
                {kpi.value}
              </p>
            </div>
          ))}
        </div>

        {/* Filter Tabs */}
        <div className="flex gap-2">
          {(["all", "active", "delivered", "cancelled"] as OrderFilter[]).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setFilter(tab)}
              className={`rounded-full px-4 py-1.5 text-xs font-bold capitalize transition ${
                filter === tab
                  ? "bg-slate-900 text-white shadow-sm"
                  : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
              }`}
            >
              {tab}
            </button>
          ))}
        </div>

        {notice && (
          <div className="rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-xs font-semibold text-emerald-800">
            ✓ {notice}
          </div>
        )}
        {error && (
          <div
            role="alert"
            className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-700"
          >
            {error}
          </div>
        )}

        {loading && <p className="text-sm text-slate-500">Loading orders...</p>}

        {!loading && filtered.length === 0 && (
          <div className="rounded-3xl border border-slate-200/80 bg-white py-14 text-center shadow-sm">
            <p className="text-3xl">🍽️</p>
            <p className="mt-2 text-sm font-semibold text-slate-700">
              No {filter === "all" ? "" : `${filter} `}orders yet
            </p>
            <Link
              href="/chat"
              className="mt-3 inline-block rounded-full bg-emerald-600 px-5 py-2 text-xs font-bold text-white hover:bg-emerald-700"
            >
              Browse & order
            </Link>
          </div>
        )}

        <div className="space-y-4">
          {filtered.map((order) => {
            const status = order.status.toLowerCase();
            const canCancel = status === "placed" || status === "accepted";
            const items = order.items_snapshot ?? [];
            const firstItemName = items[0]?.name ?? order.restaurant_id;
            const isExpanded = expandedId === order.id;

            return (
              <article
                key={order.id}
                className="overflow-hidden rounded-3xl border border-slate-200/80 bg-white p-5 shadow-sm"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-center gap-3.5">
                    <img
                      src={getFoodImage(firstItemName)}
                      alt={firstItemName}
                      className="h-14 w-14 rounded-2xl object-cover shadow-sm"
                    />
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-mono text-xs font-bold text-slate-800">
                          #{order.id.slice(0, 8)}
                        </span>
                        <span
                          className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold uppercase ${
                            STATUS_BADGE[status] ?? "bg-slate-100 text-slate-700"
                          }`}
                        >
                          {status.replaceAll("_", " ")}
                        </span>
                      </div>
                      <p className="mt-0.5 text-xs text-slate-500">
                        {order.restaurant_id} · ETA {order.eta_minutes} min
                        {order.created_at ? ` · ${formatDate(order.created_at)}` : ""}
                      </p>
                    </div>
                  </div>
                  <div className="text-right">
                    <p className="text-base font-extrabold text-slate-900">
                      {formatRupees(order.total_paise)}
                    </p>
                    <p className="text-[11px] text-slate-400">
                      {items.reduce((s, i) => s + i.quantity, 0)} item(s)
                    </p>
                  </div>
                </div>

                {items.length > 0 && (
                  <ul className="mt-3 space-y-1.5 border-t border-slate-100 pt-3 text-xs text-slate-700">
                    {items.map((item) => (
                      <li key={`${order.id}-${item.dish_id}`} className="flex items-center justify-between">
                        <span className="flex items-center gap-1.5">
                          {item.veg_type && <VegBadge vegType={item.veg_type} compact />}
                          <span className="font-medium">
                            {item.quantity}× {item.name}
                          </span>
                        </span>
                        <span className="font-semibold text-slate-900">
                          {formatRupees(item.line_total_paise)}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}

                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                  <button
                    type="button"
                    onClick={() => setExpandedId(isExpanded ? null : order.id)}
                    className="text-xs font-semibold text-slate-600 hover:text-slate-900"
                  >
                    {isExpanded ? "Hide timeline ▲" : "Show timeline ▼"}
                  </button>

                  <div className="flex flex-wrap items-center gap-2">
                    {canCancel && (
                      <button
                        type="button"
                        disabled={cancellingId === order.id}
                        onClick={() => void handleCancel(order.id)}
                        className="rounded-full border border-rose-300 bg-white px-3.5 py-1.5 text-xs font-bold text-rose-700 transition hover:bg-rose-50 disabled:opacity-50"
                      >
                        {cancellingId === order.id ? "Cancelling..." : "Cancel order"}
                      </button>
                    )}
                    {items.length > 0 && (
                      <button
                        type="button"
                        disabled={reorderingId === order.id}
                        onClick={() => void handleReorder(order)}
                        className="rounded-full bg-emerald-600 px-4 py-1.5 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
                      >
                        {reorderingId === order.id ? "Adding..." : "↻ Reorder"}
                      </button>
                    )}
                  </div>
                </div>

                {isExpanded && order.events && order.events.length > 0 && (
                  <ol className="mt-3 space-y-1.5 rounded-2xl bg-slate-50 p-3 text-xs">
                    {order.events.map((ev) => (
                      <li key={ev.id} className="flex items-center justify-between gap-2">
                        <span className="font-mono font-semibold text-slate-800">
                          • {ev.event_type}
                        </span>
                        <span className="text-[11px] text-slate-500">
                          {formatDate(ev.created_at)}
                        </span>
                      </li>
                    ))}
                  </ol>
                )}
              </article>
            );
          })}
        </div>
      </main>
    </div>
  );
}
