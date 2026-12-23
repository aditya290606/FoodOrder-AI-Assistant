"use client";

import React from "react";
import { formatRupees, type Cart } from "@/lib/types";

interface CartPanelProps {
  cart: Cart | null;
  loading: boolean;
  error: string | null;
  onClear: () => void;
}

export function CartPanel({ cart, loading, error, onClear }: CartPanelProps) {
  return (
    <section
      aria-label="Cart"
      className="flex h-full flex-col rounded-lg border border-slate-200 bg-white p-4"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-slate-900">Cart</h2>
        {cart && cart.items.length > 0 && (
          <button
            type="button"
            onClick={onClear}
            className="text-xs font-medium text-red-600 hover:underline"
          >
            Clear
          </button>
        )}
      </div>

      {loading && <p className="text-sm text-slate-500">Loading cart...</p>}

      {error && (
        <p role="alert" className="rounded bg-red-50 p-2 text-xs text-red-700">
          {error}
        </p>
      )}

      {!loading && !error && (!cart || cart.items.length === 0) && (
        <p className="text-sm text-slate-500">
          Your cart is empty. Ask Genie to search restaurants and add safe dishes.
        </p>
      )}

      {cart && cart.items.length > 0 && (
        <div className="flex flex-1 flex-col">
          {cart.restaurant_name && (
            <p className="mb-2 text-xs font-medium text-slate-600">
              {cart.restaurant_name} ({cart.restaurant_id})
            </p>
          )}
          <ul className="space-y-2 text-sm">
            {cart.items.map((item) => (
              <li
                key={item.item_id}
                className="flex items-start justify-between gap-2 border-b border-slate-100 pb-2"
              >
                <div>
                  <p className="font-medium text-slate-900">{item.name}</p>
                  <p className="text-xs text-slate-500">
                    Qty {item.quantity} · {item.veg_type}
                    {item.jain_friendly ? " · jain" : ""}
                  </p>
                </div>
                <span className="font-medium text-slate-900">
                  {formatRupees(item.line_total_paise)}
                </span>
              </li>
            ))}
          </ul>
          <div className="mt-auto border-t border-slate-200 pt-3">
            <div className="flex justify-between text-sm font-semibold text-slate-900">
              <span>Subtotal ({cart.item_count} item{cart.item_count === 1 ? "" : "s"})</span>
              <span>{formatRupees(cart.subtotal_paise)}</span>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
