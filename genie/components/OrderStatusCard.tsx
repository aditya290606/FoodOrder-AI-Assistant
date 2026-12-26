"use client";

import React from "react";
import { formatRupees } from "@/lib/types";

export interface LiveOrderStatus {
  order_id: string;
  restaurant_id: string;
  status: string;
  eta_minutes: number;
  total_paise?: number;
  timestamp?: string;
}

const LIFECYCLE_STEPS = [
  { key: "placed", label: "Placed" },
  { key: "accepted", label: "Accepted" },
  { key: "preparing", label: "Preparing" },
  { key: "out_for_delivery", label: "On the way" },
  { key: "delivered", label: "Delivered" },
] as const;

interface OrderStatusCardProps {
  order: LiveOrderStatus;
}

export function OrderStatusCard({ order }: OrderStatusCardProps) {
  const normalized = order.status.toLowerCase();
  const isCancelled = normalized === "cancelled";
  const currentIdx = LIFECYCLE_STEPS.findIndex((s) => s.key === normalized);

  return (
    <div
      data-testid="order-status-card"
      className="rounded-2xl border border-emerald-200 bg-gradient-to-r from-emerald-50 to-teal-50/70 p-4 shadow-sm"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-bold text-slate-900">
            Live Order Status
          </h3>
          <p className="text-xs text-slate-600">
            Order {order.order_id.slice(0, 8)} · {order.restaurant_id} · ETA{" "}
            {order.eta_minutes} min
            {order.total_paise !== undefined
              ? ` · ${formatRupees(order.total_paise)}`
              : ""}
          </p>
        </div>
        <span
          className={`rounded-full px-2.5 py-0.5 text-[11px] font-bold uppercase ${
            isCancelled
              ? "bg-rose-100 text-rose-800"
              : "bg-emerald-600 text-white shadow-sm"
          }`}
        >
          {order.status.replaceAll("_", " ")}
        </span>
      </div>

      {!isCancelled && (
        <ol className="mt-3 flex items-center justify-between gap-1.5 text-[11px]">
          {LIFECYCLE_STEPS.map((step, idx) => {
            const done = currentIdx >= idx;
            return (
              <li
                key={step.key}
                className={`flex-1 rounded-full px-1.5 py-1 text-center font-semibold transition ${
                  done
                    ? "bg-emerald-600 text-white shadow-sm"
                    : "border border-emerald-200 bg-white/80 text-slate-400"
                }`}
              >
                {step.label}
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
