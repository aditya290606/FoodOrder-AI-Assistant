"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { NavBar } from "@/components/NavBar";
import { SpiceLevel, VegBadge } from "@/components/VegBadge";
import {
  addGroupItemApi,
  fetchGroupOrderApi,
  getStoredToken,
  mergeGroupIntoCartApi,
  removeGroupItemApi,
} from "@/lib/api";
import { getFoodImage } from "@/lib/foodImages";
import {
  formatRupees,
  type Diet,
  type GroupDishOption,
  type GroupOrderData,
} from "@/lib/types";

const DIET_OPTIONS: ReadonlyArray<{ value: Diet; label: string; emoji: string }> = [
  { value: "veg", label: "Veg", emoji: "🥬" },
  { value: "jain", label: "Jain", emoji: "🌿" },
  { value: "eggetarian", label: "Egg", emoji: "🥚" },
  { value: "nonveg", label: "Non-veg", emoji: "🍗" },
];

function checkDishSafety(
  dish: GroupDishOption,
  diet: Diet,
  allergens: string[]
): { safe: boolean; reason: string | null } {
  if (diet === "jain" && (dish.veg_type !== "veg" || !dish.jain_friendly)) {
    return { safe: false, reason: "Not Jain-friendly" };
  }
  if (diet === "veg" && dish.veg_type !== "veg") {
    return { safe: false, reason: `Conflicts with veg (${dish.veg_type})` };
  }
  if (diet === "eggetarian" && dish.veg_type === "nonveg") {
    return { safe: false, reason: "Non-veg" };
  }
  const lowered = new Set(allergens.map((a) => a.trim().toLowerCase()).filter(Boolean));
  const hit = dish.allergens.find((a) => lowered.has(a.toLowerCase()));
  if (hit) {
    return { safe: false, reason: `Contains ${hit}` };
  }
  return { safe: true, reason: null };
}

export default function GroupOrderPage() {
  const params = useParams<{ code: string }>();
  const router = useRouter();
  const code = String(params?.code ?? "").toUpperCase();

  const [group, setGroup] = useState<GroupOrderData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const [name, setName] = useState("");
  const [diet, setDiet] = useState<Diet>("veg");
  const [allergensText, setAllergensText] = useState("");
  const [addingId, setAddingId] = useState<string | null>(null);
  const [merging, setMerging] = useState(false);

  const allergensList = useMemo(
    () =>
      allergensText
        .split(",")
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean),
    [allergensText]
  );

  const refresh = useCallback(async () => {
    if (!code) return;
    try {
      const data = await fetchGroupOrderApi(code, getStoredToken());
      setGroup(data);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load group order.");
    } finally {
      setLoading(false);
    }
  }, [code]);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 4000);
    return () => clearInterval(timer);
  }, [refresh]);

  async function handleAdd(dish: GroupDishOption) {
    if (!name.trim()) {
      setError("Enter your name first to add an item.");
      return;
    }
    setAddingId(dish.id);
    setError(null);
    try {
      const updated = await addGroupItemApi(code, {
        participant_name: name.trim(),
        participant_diet: diet,
        participant_allergens: allergensList,
        dish_id: dish.id,
        quantity: 1,
      });
      setGroup(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not add dish.");
    } finally {
      setAddingId(null);
    }
  }

  async function handleRemove(itemId: string) {
    setError(null);
    try {
      const updated = await removeGroupItemApi(code, itemId);
      setGroup(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not remove item.");
    }
  }

  async function handleMerge() {
    const token = getStoredToken();
    if (!token) {
      router.push("/login");
      return;
    }
    setMerging(true);
    setError(null);
    try {
      await mergeGroupIntoCartApi(code, token);
      router.push("/chat");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not merge group order.");
    } finally {
      setMerging(false);
    }
  }

  function handleCopyLink() {
    const url = typeof window !== "undefined" ? window.location.href : "";
    if (!url) return;
    void navigator.clipboard?.writeText(url);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  const isOpen = group?.status === "open";

  return (
    <div className="min-h-screen">
      <NavBar city={group?.city} />
      <main className="mx-auto max-w-6xl space-y-5 px-4 py-6">
        {loading && <p className="text-sm text-slate-500">Loading group room...</p>}

        {error && (
          <div
            role="alert"
            className="rounded-2xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm font-medium text-rose-700"
          >
            {error}
          </div>
        )}

        {group && (
          <>
            {/* Room Header */}
            <div className="flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-slate-200/80 bg-white p-5 shadow-sm">
              <div className="flex items-center gap-4">
                <img
                  src={getFoodImage(group.restaurant_name, group.cuisine)}
                  alt={group.restaurant_name}
                  className="h-16 w-16 rounded-2xl object-cover shadow-sm"
                />
                <div>
                  <div className="flex items-center gap-2">
                    <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 font-mono text-xs font-bold text-emerald-800">
                      {group.code}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-bold uppercase ${
                        isOpen
                          ? "bg-amber-100 text-amber-800"
                          : "bg-slate-200 text-slate-700"
                      }`}
                    >
                      {group.status}
                    </span>
                  </div>
                  <h1 className="mt-1 text-xl font-extrabold text-slate-900">
                    {group.restaurant_name}
                  </h1>
                  <p className="text-xs text-slate-500">
                    {group.cuisine} · {group.city} · ★ {Number(group.rating).toFixed(1)}
                  </p>
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={handleCopyLink}
                  className="rounded-full border border-slate-300 bg-white px-4 py-2 text-xs font-bold text-slate-800 transition hover:bg-slate-50"
                >
                  {copied ? "✓ Link copied" : "Copy share link"}
                </button>
                {group.is_host && isOpen && group.items.length > 0 && (
                  <button
                    type="button"
                    disabled={merging}
                    onClick={() => void handleMerge()}
                    className="rounded-full bg-emerald-600 px-5 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
                  >
                    {merging ? "Merging..." : "Pull into my cart →"}
                  </button>
                )}
              </div>
            </div>

            <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
              {/* Friend Picker + Menu */}
              <div className="space-y-4 lg:col-span-8">
                {isOpen && (
                  <div className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-sm">
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                      <input
                        type="text"
                        value={name}
                        onChange={(e) => setName(e.target.value)}
                        placeholder="Your name (e.g. Priya)"
                        className="rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                      />
                      <input
                        type="text"
                        value={allergensText}
                        onChange={(e) => setAllergensText(e.target.value)}
                        placeholder="Allergens (peanut, dairy)"
                        className="rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none"
                      />
                      <div className="grid grid-cols-4 gap-1">
                        {DIET_OPTIONS.map((opt) => (
                          <button
                            key={opt.value}
                            type="button"
                            onClick={() => setDiet(opt.value)}
                            className={`rounded-lg border py-1 text-xs font-semibold transition ${
                              diet === opt.value
                                ? "border-emerald-500 bg-emerald-50 text-emerald-800"
                                : "border-slate-200 bg-white text-slate-500"
                            }`}
                            title={opt.label}
                          >
                            {opt.emoji}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                )}

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
                  {group.dishes.map((dish) => {
                    const safety = checkDishSafety(dish, diet, allergensList);
                    return (
                      <article
                        key={dish.id}
                        className={`flex flex-col overflow-hidden rounded-2xl border bg-white shadow-sm ${
                          safety.safe
                            ? "border-slate-200/80"
                            : "border-rose-200 bg-rose-50/40 opacity-80"
                        }`}
                      >
                        <div className="relative aspect-[16/10] bg-slate-100">
                          <img
                            src={getFoodImage(dish.name, group.cuisine)}
                            alt={dish.name}
                            className={`h-full w-full object-cover ${safety.safe ? "" : "grayscale-[40%]"}`}
                          />
                          <span className="absolute right-2 top-2 rounded-full bg-white/95 px-2 py-0.5 text-[11px] font-bold text-slate-900 shadow-sm">
                            ★ {Number(dish.rating).toFixed(1)}
                          </span>
                        </div>
                        <div className="flex flex-1 flex-col p-3">
                          <div className="flex items-center justify-between">
                            <VegBadge vegType={dish.veg_type} jainFriendly={dish.jain_friendly} />
                            <SpiceLevel level={dish.spice_level} />
                          </div>
                          <h3 className="mt-1.5 line-clamp-2 text-sm font-semibold text-slate-900">
                            {dish.name}
                          </h3>
                          {!safety.safe && safety.reason && (
                            <p className="mt-1 rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-800">
                              {safety.reason}
                            </p>
                          )}
                          <div className="mt-auto flex items-center justify-between pt-2.5">
                            <span className="text-sm font-bold text-slate-900">
                              {formatRupees(dish.price_paise)}
                            </span>
                            <button
                              type="button"
                              disabled={!isOpen || !safety.safe || addingId === dish.id}
                              onClick={() => void handleAdd(dish)}
                              className="rounded-full bg-emerald-600 px-3 py-1 text-xs font-bold text-white transition hover:bg-emerald-700 disabled:bg-slate-200 disabled:text-slate-500"
                            >
                              {!safety.safe ? "Blocked" : addingId === dish.id ? "..." : "+ Add"}
                            </button>
                          </div>
                        </div>
                      </article>
                    );
                  })}
                </div>
              </div>

              {/* Live Group Bag */}
              <aside className="rounded-3xl border border-slate-200/80 bg-white p-5 shadow-sm lg:col-span-4 lg:self-start">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-bold text-slate-900">Group Bag</h2>
                  <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-semibold text-slate-600">
                    {group.items.length} item(s)
                  </span>
                </div>

                {group.items.length === 0 ? (
                  <p className="py-8 text-center text-xs text-slate-400">
                    Share the link above so friends can add their picks!
                  </p>
                ) : (
                  <ul className="mt-3 space-y-2.5">
                    {group.items.map((item) => (
                      <li
                        key={item.id}
                        className="flex items-start justify-between gap-2 border-b border-slate-100 pb-2 text-xs"
                      >
                        <div>
                          <p className="font-semibold text-slate-900">
                            {item.quantity}× {item.dish_name}
                          </p>
                          <p className="text-[11px] text-slate-500">
                            {item.participant_name} · {item.participant_diet}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-slate-900">
                            {formatRupees(item.line_total_paise)}
                          </span>
                          {isOpen && (
                            <button
                              type="button"
                              onClick={() => void handleRemove(item.id)}
                              className="text-rose-500 hover:text-rose-700"
                              aria-label="Remove item"
                            >
                              ×
                            </button>
                          )}
                        </div>
                      </li>
                    ))}
                  </ul>
                )}

                <div className="mt-4 flex justify-between border-t border-slate-200 pt-3 text-sm font-extrabold text-slate-900">
                  <span>Group Subtotal</span>
                  <span>{formatRupees(group.subtotal_paise)}</span>
                </div>

                <Link
                  href="/chat"
                  className="mt-4 block text-center text-xs font-semibold text-emerald-700 hover:underline"
                >
                  ← Back to Genie Chat
                </Link>
              </aside>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
