"use client";

import React, { useState } from "react";
import { getFoodImage } from "@/lib/foodImages";
import { formatRupees, type DishCardData } from "@/lib/types";
import { SpiceLevel, VegBadge } from "./VegBadge";

interface DishCardProps {
  dish: DishCardData;
  cuisine?: string;
  onAdd: (dish: DishCardData) => Promise<void>;
}

export function DishCard({ dish, cuisine, onAdd }: DishCardProps) {
  const [adding, setAdding] = useState(false);
  const [addedFlash, setAddedFlash] = useState(false);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const imageSrc = getFoodImage(dish.name, cuisine);

  async function handleAdd() {
    if (!dish.safe_for_user || adding) return;
    setAdding(true);
    setErrMsg(null);
    try {
      await onAdd(dish);
      setAddedFlash(true);
      setTimeout(() => setAddedFlash(false), 1200);
    } catch (err) {
      setErrMsg(err instanceof Error ? err.message : "Could not add dish.");
    } finally {
      setAdding(false);
    }
  }

  return (
    <article
      data-testid="dish-card"
      className={`group flex flex-col overflow-hidden rounded-2xl border bg-white shadow-sm transition-all duration-200 ${
        dish.safe_for_user
          ? "border-slate-200/80 hover:-translate-y-0.5 hover:border-emerald-300 hover:shadow-md"
          : "border-rose-200/70 bg-rose-50/30 opacity-85"
      }`}
    >
      <div className="relative aspect-[16/10] w-full overflow-hidden bg-slate-100">
        <img
          src={imageSrc}
          alt={dish.name}
          className={`h-full w-full object-cover transition-transform duration-300 ${
            dish.safe_for_user ? "group-hover:scale-105" : "grayscale-[35%]"
          }`}
          loading="lazy"
        />
        <span className="absolute right-2 top-2 inline-flex items-center gap-0.5 rounded-full bg-white/95 px-2 py-0.5 text-[11px] font-bold text-slate-900 shadow-sm backdrop-blur">
          <span className="text-amber-500">★</span>
          {Number(dish.rating).toFixed(1)}
        </span>
        {!dish.safe_for_user && (
          <span className="absolute bottom-2 left-2 rounded-full bg-rose-600/95 px-2 py-0.5 text-[10px] font-semibold text-white shadow">
            Unsafe
          </span>
        )}
      </div>

      <div className="flex flex-1 flex-col p-3">
        <div className="flex items-center justify-between gap-2">
          <VegBadge vegType={dish.veg_type} jainFriendly={dish.jain_friendly} />
          <SpiceLevel level={dish.spice_level} />
        </div>

        <h4 className="mt-1.5 line-clamp-2 text-sm font-semibold leading-snug text-slate-900">
          {dish.name}
        </h4>

        {!dish.safe_for_user && dish.unsafe_reasons.length > 0 && (
          <p className="mt-1 line-clamp-2 rounded-md bg-rose-100/80 px-1.5 py-0.5 text-[10px] font-medium text-rose-800">
            {dish.unsafe_reasons[0]}
          </p>
        )}

        {errMsg && (
          <p className="mt-1 text-[10px] font-medium text-rose-600">{errMsg}</p>
        )}

        <div className="mt-auto flex items-center justify-between gap-2 pt-2.5">
          <span className="text-sm font-bold text-slate-900">
            {formatRupees(dish.price_paise)}
          </span>
          <button
            type="button"
            disabled={!dish.safe_for_user || adding}
            onClick={handleAdd}
            className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
              !dish.safe_for_user
                ? "cursor-not-allowed bg-slate-200 text-slate-500"
                : addedFlash
                  ? "bg-emerald-700 text-white"
                  : "bg-emerald-600 text-white shadow-sm hover:bg-emerald-700"
            }`}
          >
            {!dish.safe_for_user
              ? "Blocked"
              : addedFlash
                ? "Added ✓"
                : adding
                  ? "..."
                  : "+ Add"}
          </button>
        </div>
      </div>
    </article>
  );
}
