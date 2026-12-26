"use client";

import React from "react";
import { getFoodImage } from "@/lib/foodImages";
import { formatRupees, type Cart } from "@/lib/types";
import { VegBadge } from "./VegBadge";

interface CartPanelProps {
  cart: Cart | null;
  loading: boolean;
  error: string | null;
  onClear: () => void;
  onUpdateQty?: (itemId: string, quantity: number) => Promise<void>;
  onRemoveItem?: (itemId: string) => Promise<void>;
  onCheckout?: () => Promise<void>;
  checkoutLoading?: boolean;
}

export function CartPanel({
  cart,
  loading,
  error,
  onClear,
  onUpdateQty,
  onRemoveItem,
  onCheckout,
  checkoutLoading = false,
}: CartPanelProps) {
  return (
    <section
      aria-label="Cart"
      className="flex h-full flex-col rounded-2xl border border-slate-200/80 bg-white p-4 shadow-sm"
    >
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-bold text-slate-900">Your Cart</h2>
          {cart && cart.item_count > 0 && (
            <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-bold text-emerald-800">
              {cart.item_count}
            </span>
          )}
        </div>
        {cart && cart.items.length > 0 && (
          <button
            type="button"
            onClick={onClear}
            className="text-xs font-medium text-rose-600 hover:underline"
          >
            Clear
          </button>
        )}
      </div>

      {loading && <p className="text-xs text-slate-500">Loading cart...</p>}

      {error && (
        <p role="alert" className="mb-2 rounded-lg bg-rose-50 p-2 text-xs text-rose-700">
          {error}
        </p>
      )}

      {!loading && !error && (!cart || cart.items.length === 0) && (
        <div className="flex flex-1 flex-col items-center justify-center py-8 text-center">
          <div className="mb-2 flex h-12 w-12 items-center justify-center rounded-2xl bg-slate-100 text-xl">
            🛍️
          </div>
          <p className="text-xs font-semibold text-slate-700">Cart is empty</p>
          <p className="mt-1 text-[11px] text-slate-400">Add a safe dish to start</p>
        </div>
      )}

      {cart && cart.items.length > 0 && (
        <div className="flex flex-1 flex-col">
          {cart.restaurant_name && (
            <p className="mb-3 truncate rounded-lg bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700">
              🍽 {cart.restaurant_name}
            </p>
          )}
          <ul className="space-y-2.5 text-sm">
            {cart.items.map((item) => (
              <li
                key={item.item_id}
                className="flex items-start gap-2.5 border-b border-slate-100 pb-2.5"
              >
                <img
                  src={getFoodImage(item.name)}
                  alt={item.name}
                  className="h-11 w-11 shrink-0 rounded-xl object-cover"
                />
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-1.5">
                    <VegBadge vegType={item.veg_type} compact />
                    <p className="truncate text-xs font-semibold text-slate-900">
                      {item.name}
                    </p>
                  </div>
                  <div className="mt-1.5 flex items-center justify-between gap-2">
                    {onUpdateQty && onRemoveItem ? (
                      <div className="inline-flex items-center rounded-full border border-slate-200 bg-slate-50">
                        <button
                          type="button"
                          aria-label={`Decrease quantity of ${item.name}`}
                          onClick={() =>
                            item.quantity <= 1
                              ? void onRemoveItem(item.item_id)
                              : void onUpdateQty(item.item_id, item.quantity - 1)
                          }
                          className="h-6 w-6 rounded-full text-xs font-bold text-slate-700 hover:bg-slate-200"
                        >
                          −
                        </button>
                        <span className="px-1.5 text-xs font-semibold text-slate-900">
                          {item.quantity}
                        </span>
                        <button
                          type="button"
                          aria-label={`Increase quantity of ${item.name}`}
                          disabled={item.quantity >= 10}
                          onClick={() =>
                            void onUpdateQty(item.item_id, item.quantity + 1)
                          }
                          className="h-6 w-6 rounded-full text-xs font-bold text-slate-700 hover:bg-slate-200 disabled:opacity-40"
                        >
                          +
                        </button>
                      </div>
                    ) : (
                      <span className="text-[11px] text-slate-500">
                        Qty {item.quantity}
                      </span>
                    )}
                    <span className="text-xs font-bold text-slate-900">
                      {formatRupees(item.line_total_paise)}
                    </span>
                  </div>
                </div>
              </li>
            ))}
          </ul>

          <div className="mt-auto space-y-2.5 border-t border-slate-200 pt-3">
            <div className="flex justify-between text-sm font-bold text-slate-900">
              <span>Subtotal</span>
              <span>{formatRupees(cart.subtotal_paise)}</span>
            </div>
            {onCheckout && (
              <button
                type="button"
                disabled={checkoutLoading}
                onClick={() => void onCheckout()}
                className="w-full rounded-xl bg-emerald-600 px-3 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
              >
                {checkoutLoading ? "Preparing preview..." : "Preview Order →"}
              </button>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
