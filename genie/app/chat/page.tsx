"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { CartPanel } from "@/components/CartPanel";
import { NavBar } from "@/components/NavBar";
import { OrderStatusCard, type LiveOrderStatus } from "@/components/OrderStatusCard";
import { PreviewCard } from "@/components/PreviewCard";
import { ToolTracePanel } from "@/components/ToolTracePanel";
import {
  clearCartApi,
  confirmOrderDirectly,
  fetchCart,
  getApiBaseUrl,
  getStoredToken,
  parseSSEBlocks,
} from "@/lib/api";
import type {
  Cart,
  ChatTurn,
  PreviewOrderData,
  ToolTraceEntry,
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

export default function ChatPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);

  const [trace, setTrace] = useState<ToolTraceEntry[]>([]);
  const [cart, setCart] = useState<Cart | null>(null);
  const [cartLoading, setCartLoading] = useState(true);
  const [cartError, setCartError] = useState<string | null>(null);

  const [preview, setPreview] = useState<PreviewOrderData | null>(null);
  const [liveOrder, setLiveOrder] = useState<LiveOrderStatus | null>(null);
  const [orderNotice, setOrderNotice] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  const refreshCart = useCallback(async (authToken: string) => {
    setCartLoading(true);
    setCartError(null);
    try {
      const updated = await fetchCart(authToken);
      setCart(updated);
    } catch (err) {
      setCartError(err instanceof Error ? err.message : "Failed to load cart.");
    } finally {
      setCartLoading(false);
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
  }, [router, refreshCart]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, preview, liveOrder]);

  // Subscribe to the per-user SSE order status stream using Authorization Bearer header.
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
        // Ignore abort on unmount / transient stream close
      }
    }

    void listenOrderStream();
    return () => controller.abort();
  }, [token]);

  async function handleSend(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = input.trim();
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
    const historyPayload = messages.map((m) => ({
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

      if (!res.ok || !res.body) {
        throw new Error(`Chat request failed (${res.status})`);
      }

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
          if (evt.event === "text") {
            const chunk = String(evt.data.token ?? "");
            if (chunk) {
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
              const idx = [...prev]
                .reverse()
                .findIndex((r) => r.name === name);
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

            if (name === "preview_order" && ok && evt.data.preview) {
              setPreview(evt.data.preview as PreviewOrderData);
            }

            if (shouldRefreshCart(name, summary)) {
              void refreshCart(token);
            }
          }
        }
      }
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Failed to chat with Genie.");
    } finally {
      setSending(false);
    }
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
      `Order ${order.id} placed (status: ${order.status}, ETA: ${order.eta_minutes} min).`
    );
    await refreshCart(token);
  }

  function handleCancelPreview() {
    setPreview(null);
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
    <div className="flex min-h-screen flex-col bg-slate-50">
      <NavBar />
      <main className="mx-auto grid w-full max-w-7xl flex-1 grid-cols-1 gap-4 p-4 lg:grid-cols-12">
        {/* 1. Chat Panel */}
        <section
          aria-label="Chat"
          className="flex min-h-[540px] flex-col rounded-lg border border-slate-200 bg-white p-4 lg:col-span-6"
        >
          <h1 className="mb-3 text-sm font-semibold text-slate-900">
            Genie Assistant
          </h1>

          <div className="flex-1 space-y-3 overflow-y-auto pr-1">
            {messages.length === 0 && (
              <p className="text-sm text-slate-500">
                Try: &ldquo;Find spicy veg food under ₹300 in Bengaluru&rdquo;
              </p>
            )}

            {messages.map((msg) => (
              <div
                key={msg.id}
                className={`rounded-lg px-3 py-2 text-sm ${
                  msg.role === "user"
                    ? "ml-10 bg-emerald-600 text-white"
                    : "mr-10 bg-slate-100 text-slate-900"
                }`}
              >
                <p className="whitespace-pre-wrap">
                  {msg.content || (sending && msg.role === "assistant" ? "Thinking..." : "")}
                </p>
              </div>
            ))}

            {preview && (
              <PreviewCard
                preview={preview}
                onConfirm={handleConfirmOrder}
                onCancel={handleCancelPreview}
              />
            )}

            {liveOrder && <OrderStatusCard order={liveOrder} />}

            {orderNotice && (
              <div className="rounded-md border border-emerald-300 bg-emerald-50 p-3 text-sm font-medium text-emerald-900">
                {orderNotice}
              </div>
            )}

            {chatError && (
              <div role="alert" className="rounded-md border border-red-200 bg-red-50 p-2.5 text-sm text-red-700">
                {chatError}
              </div>
            )}
            <div ref={endRef} />
          </div>

          <form onSubmit={handleSend} className="mt-3 flex gap-2 border-t border-slate-200 pt-3">
            <input
              type="text"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask Genie what you'd like to eat..."
              disabled={sending}
              className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none disabled:bg-slate-100"
            />
            <button
              type="submit"
              disabled={sending || !input.trim()}
              className="rounded-md bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
            >
              {sending ? "Sending..." : "Send"}
            </button>
          </form>
        </section>

        {/* 2. Tool Trace Panel */}
        <div className="min-h-[300px] lg:col-span-3">
          <ToolTracePanel entries={trace} />
        </div>

        {/* 3. Cart Panel */}
        <div className="min-h-[300px] lg:col-span-3">
          <CartPanel
            cart={cart}
            loading={cartLoading}
            error={cartError}
            onClear={handleClearCart}
          />
        </div>
      </main>
    </div>
  );
}
