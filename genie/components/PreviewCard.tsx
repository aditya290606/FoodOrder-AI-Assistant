"use client";

import React, { useState } from "react";
import { formatRupees, type PreviewOrderData } from "@/lib/types";

interface PreviewCardProps {
  preview: PreviewOrderData;
  onConfirm: (confirmationId: string) => Promise<void>;
  onCancel: () => void;
}

/**
 * Renders the order confirmation card after the agent calls `preview_order`
 * (or after clicking Preview Order in the cart).
 * Clicking Confirm calls POST /api/agent/confirm directly (bypassing the LLM
 * agent); clicking Cancel dismisses the card without making any API call.
 */
export function PreviewCard({ preview, onConfirm, onCancel }: PreviewCardProps) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleConfirm() {
    setSubmitting(true);
    setError(null);
    try {
      await onConfirm(preview.confirmation_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to confirm order.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div
      data-testid="preview-card"
      className="overflow-hidden rounded-2xl border border-amber-300 bg-gradient-to-br from-amber-50 to-orange-50/60 shadow-md"
    >
      <div className="flex items-center justify-between gap-2 border-b border-amber-200/80 bg-white/60 px-4 py-3">
        <div>
          <h3 className="text-sm font-bold text-slate-900">
            {preview.restaurant_name}
          </h3>
          <p className="text-xs font-medium text-slate-600">
            ETA: {preview.eta_minutes} min
          </p>
        </div>
        <span className="rounded-full bg-amber-200/90 px-2.5 py-0.5 text-[11px] font-bold text-amber-900">
          Ready to confirm
        </span>
      </div>

      <div className="p-4">
        <ul className="space-y-1.5 text-sm text-slate-800">
          {preview.items.map((item) => (
            <li key={item.dish_id} className="flex justify-between">
              <span className="font-medium">
                {item.quantity}× {item.name}
              </span>
              <span className="font-semibold">
                {formatRupees(item.line_total_paise)}
              </span>
            </li>
          ))}
        </ul>

        <div className="mt-3 space-y-1 border-t border-amber-200/80 pt-2.5 text-xs text-slate-600">
          <div className="flex justify-between">
            <span>Subtotal</span>
            <span>{formatRupees(preview.subtotal_paise)}</span>
          </div>
          <div className="flex justify-between">
            <span>Tax (5% GST)</span>
            <span>{formatRupees(preview.tax_paise)}</span>
          </div>
          <div className="flex justify-between">
            <span>Delivery</span>
            <span>{formatRupees(preview.delivery_fee_paise)}</span>
          </div>
          <div className="flex justify-between border-t border-amber-200/60 pt-1.5 text-sm font-extrabold text-slate-900">
            <span>Total</span>
            <span>{formatRupees(preview.total_paise)}</span>
          </div>
        </div>

        {preview.warnings && preview.warnings.length > 0 && (
          <div className="mt-2.5 rounded-xl border border-orange-300 bg-orange-100/90 px-3 py-2 text-xs font-medium text-orange-900">
            {preview.warnings.join(" ")}
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="mt-2.5 rounded-xl border border-rose-300 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700"
          >
            {error}
          </div>
        )}

        <div className="mt-3.5 flex gap-2">
          <button
            type="button"
            onClick={handleConfirm}
            disabled={submitting}
            className="flex-1 rounded-xl bg-emerald-600 px-3 py-2 text-sm font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
          >
            {submitting ? "Placing order..." : "Confirm"}
          </button>
          <button
            type="button"
            onClick={onCancel}
            disabled={submitting}
            className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-sm font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
          >
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
