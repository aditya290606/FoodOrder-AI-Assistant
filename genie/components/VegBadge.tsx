import React from "react";

interface VegBadgeProps {
  vegType: "veg" | "egg" | "nonveg";
  jainFriendly?: boolean;
  compact?: boolean;
}

export function VegBadge({ vegType, jainFriendly, compact = false }: VegBadgeProps) {
  const borderColor =
    vegType === "veg"
      ? "border-emerald-600"
      : vegType === "egg"
        ? "border-amber-500"
        : "border-rose-600";
  const dotColor =
    vegType === "veg"
      ? "bg-emerald-600"
      : vegType === "egg"
        ? "bg-amber-500"
        : "bg-rose-600";
  const label = vegType === "veg" ? "Veg" : vegType === "egg" ? "Egg" : "Non-veg";

  return (
    <span className="inline-flex items-center gap-1">
      <span
        title={label}
        aria-label={label}
        className={`inline-flex h-3.5 w-3.5 items-center justify-center rounded-[3px] border ${borderColor} bg-white`}
      >
        <span className={`h-1.5 w-1.5 rounded-full ${dotColor}`} />
      </span>
      {!compact && jainFriendly && (
        <span className="rounded-full bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-emerald-700 ring-1 ring-inset ring-emerald-200">
          Jain
        </span>
      )}
    </span>
  );
}

export function SpiceLevel({ level }: { level: number }) {
  if (!level || level <= 0) return null;
  const clamped = Math.min(3, Math.max(1, Math.ceil(level / 2)));
  return (
    <span
      title={`Spice level ${level}/5`}
      className="inline-flex items-center text-[11px] leading-none text-orange-500"
      aria-label={`Spice level ${level} of 5`}
    >
      {"🌶".repeat(clamped)}
    </span>
  );
}
