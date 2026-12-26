"use client";

import React from "react";
import { getFoodImage } from "@/lib/foodImages";
import type { RestaurantCardData } from "@/lib/types";

interface RestaurantCardProps {
  restaurant: RestaurantCardData;
  onViewMenu: (restaurant: RestaurantCardData) => void;
  loading?: boolean;
}

export function RestaurantCard({
  restaurant,
  onViewMenu,
  loading = false,
}: RestaurantCardProps) {
  const imageSrc = getFoodImage(restaurant.name, restaurant.cuisine);

  return (
    <article
      data-testid="restaurant-card"
      className="group flex flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-sm transition-all duration-200 hover:-translate-y-0.5 hover:border-emerald-300 hover:shadow-lg"
    >
      <div className="relative aspect-[16/10] w-full overflow-hidden bg-slate-100">
        <img
          src={imageSrc}
          alt={`${restaurant.name} — ${restaurant.cuisine}`}
          className="h-full w-full object-cover transition-transform duration-300 group-hover:scale-105"
          loading="lazy"
        />
        <div className="absolute inset-0 bg-gradient-to-t from-black/60 via-black/10 to-transparent" />

        <span className="absolute left-2.5 top-2.5 rounded-full bg-white/95 px-2 py-0.5 text-[11px] font-semibold text-slate-800 shadow-sm backdrop-blur">
          {restaurant.cuisine}
        </span>

        <span className="absolute bottom-2.5 left-2.5 inline-flex items-center gap-1 rounded-full bg-emerald-600 px-2 py-0.5 text-xs font-bold text-white shadow">
          <span>★</span>
          <span>{Number(restaurant.rating).toFixed(1)}</span>
        </span>

        <span className="absolute bottom-2.5 right-2.5 rounded-full bg-black/75 px-2 py-0.5 text-[11px] font-medium text-white backdrop-blur">
          {restaurant.eta_minutes} min
        </span>
      </div>

      <div className="flex flex-1 flex-col p-3">
        <h3 className="truncate text-sm font-bold text-slate-900">
          {restaurant.name}
        </h3>
        <div className="mt-1 flex items-center justify-between text-xs text-slate-500">
          <span>From ₹{restaurant.min_dish_price}</span>
          {typeof restaurant.distance_km === "number" && (
            <span>{restaurant.distance_km.toFixed(1)} km</span>
          )}
        </div>
        <button
          type="button"
          disabled={loading}
          onClick={() => onViewMenu(restaurant)}
          className="mt-3 w-full rounded-xl bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-emerald-600 disabled:opacity-50"
        >
          {loading ? "Loading..." : "View menu"}
        </button>
      </div>
    </article>
  );
}
