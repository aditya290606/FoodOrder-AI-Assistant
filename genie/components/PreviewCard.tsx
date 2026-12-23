"use client";

import React, { useState } from "react";
import { formatRupees, type PreviewOrderData } from "@/lib/types";

interface PreviewCardProps {
  preview: PreviewOrderData;
  onConfirm: (confirmationId: string) => Promise<void>;
  onCancel: () => void;
}

/**
 * Renders the order confirmation card after the agent calls `preview_order`.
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
      className="rounded-lg border border-amber-300 bg-amber-50 p-4 shadow-sm"
    >
      <div className="flex items-start justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Confirm Order — {preview.restaurant_name}
          </h3>
          <p className="text-xs text-slate-600">ETA: {preview.eta_minutes} min</p>
        </div>
        <span className="rounded bg-amber-200 px-2 py-0.5 text-xs font-medium text-amber-900">
          Confirmation Required
        </span>
      </div>

      <ul className="mt-3 space-y-1 border-t border-amber-200 pt-2 text-sm text-slate-800">
        {preview.items.map((item) => (
          <li key={item.dish_id} className="flex justify-between">
            <span>
              {item.quantity}× {item.name}
            </span>
            <span className="font-medium">{formatRupees(item.line_total_paise)}</span>
          </li>
        ))}
      </ul>

      <div className="mt-3 space-y-0.5 border-t border-amber-200 pt-2 text-xs text-slate-700">
        <div className="flex justify-between">
          <span>Subtotal</span>
          <span>{formatRupees(preview.subtotal_paise)}</span>
        </div>
        <div className="flex justify-between">
          <span>Tax</span>
          <span>{formatRupees(preview.tax_paise)}</span>
        </div>
        <div className="flex justify-between">
          <span>Delivery</span>
          <span>{formatRupees(preview.delivery_fee_paise)}</span>
        </div>
        <div className="flex justify-between pt-1 text-sm font-semibold text-slate-900">
          <span>Total</span>
          <span>{formatRupees(preview.total_paise)}</span>
        </div>
      </div>

      {preview.warnings && preview.warnings.length > 0 && (
        <div className="mt-2 rounded border border-orange-300 bg-orange-100 px-2.5 py-1.5 text-xs text-orange-900">
          {preview.warnings.join(" ")}
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="mt-2 rounded border border-red-300 bg-red-50 px-2.5 py-1.5 text-xs text-red-700"
        >
          {error}
        </div>
      )}

      <div className="mt-3 flex gap-2">
        <button
          type="button"
          onClick={handleConfirm}
          disabled={submitting}
          className="flex-1 rounded-md bg-emerald-600 px-3 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
        >
          {submitting ? "Placing order..." : "Confirm"}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={submitting}
          className="rounded-md border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          Cancel
        </button>
      </div>
    </div>
  );
}
