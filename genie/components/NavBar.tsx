"use client";

import React from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { clearStoredToken } from "@/lib/api";

interface NavBarProps {
  city?: string;
  diet?: string;
}

export function NavBar({ city, diet }: NavBarProps) {
  const router = useRouter();
  const pathname = usePathname();

  function handleLogout() {
    clearStoredToken();
    router.push("/login");
  }

  return (
    <header className="sticky top-0 z-30 border-b border-slate-200/70 bg-white/85 backdrop-blur-md">
      <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-2.5">
        <div className="flex items-center gap-3">
          <Link href="/chat" className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-500 to-teal-600 text-sm font-black text-white shadow-sm">
              T
            </span>
            <span className="text-base font-extrabold tracking-tight text-slate-900">
              Twiggy <span className="text-emerald-600">Genie</span>
            </span>
          </Link>

          {city && (
            <Link
              href="/profile"
              className="hidden items-center gap-1 rounded-full bg-slate-100 px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-emerald-50 hover:text-emerald-700 sm:inline-flex"
            >
              <span>📍</span>
              <span>{city}</span>
            </Link>
          )}
          {diet && (
            <span className="hidden rounded-full bg-emerald-50 px-2.5 py-1 text-xs font-semibold capitalize text-emerald-700 ring-1 ring-inset ring-emerald-200 sm:inline-flex">
              {diet}
            </span>
          )}
        </div>

        <nav className="flex items-center gap-1.5 text-sm font-medium">
          <Link
            href="/chat"
            className={`rounded-full px-3 py-1.5 text-xs font-semibold transition ${
              pathname === "/chat"
                ? "bg-emerald-600 text-white shadow-sm"
                : "text-slate-700 hover:bg-slate-100"
            }`}
          >
            Order
          </Link>
          <Link
            href="/orders"
            className={`rounded-full px-3 py-1.5 text-xs font-semibold transition ${
              pathname === "/orders"
                ? "bg-emerald-600 text-white shadow-sm"
                : "text-slate-700 hover:bg-slate-100"
            }`}
          >
            Orders
          </Link>
          <Link
            href="/profile"
            className={`rounded-full px-3 py-1.5 text-xs font-semibold transition ${
              pathname === "/profile"
                ? "bg-emerald-600 text-white shadow-sm"
                : "text-slate-700 hover:bg-slate-100"
            }`}
          >
            Profile
          </Link>
          <button
            type="button"
            onClick={handleLogout}
            className="rounded-full border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-600 transition hover:border-slate-300 hover:bg-slate-100"
          >
            Sign out
          </button>
        </nav>
      </div>
    </header>
  );
}
