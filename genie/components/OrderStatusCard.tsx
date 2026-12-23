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
      className="rounded-lg border border-emerald-200 bg-emerald-50 p-4 shadow-sm"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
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
          className={`rounded px-2 py-0.5 text-xs font-semibold uppercase ${
            isCancelled
              ? "bg-red-100 text-red-800"
              : "bg-emerald-200 text-emerald-900"
          }`}
        >
          {order.status.replaceAll("_", " ")}
        </span>
      </div>

      {!isCancelled && (
        <ol className="mt-3 flex items-center justify-between gap-1 text-[11px]">
          {LIFECYCLE_STEPS.map((step, idx) => {
            const done = currentIdx >= idx;
            return (
              <li
                key={step.key}
                className={`flex-1 rounded px-1.5 py-1 text-center font-medium ${
                  done
                    ? "bg-emerald-600 text-white"
                    : "bg-white text-slate-500 border border-emerald-100"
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
