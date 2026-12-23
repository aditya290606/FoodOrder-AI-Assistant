"use client";

import React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { clearStoredToken } from "@/lib/api";

export function NavBar() {
  const router = useRouter();

  function handleLogout() {
    clearStoredToken();
    router.push("/login");
  }

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-7xl items-center justify-between px-4 py-3">
        <Link href="/chat" className="text-base font-bold text-emerald-700">
          Twiggy Genie
        </Link>
        <nav className="flex items-center gap-4 text-sm font-medium text-slate-700">
          <Link href="/chat" className="hover:text-emerald-700">
            Chat
          </Link>
          <Link href="/profile" className="hover:text-emerald-700">
            Profile
          </Link>
          <button
            type="button"
            onClick={handleLogout}
            className="rounded border border-slate-300 px-2.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
          >
            Sign out
          </button>
        </nav>
      </div>
    </header>
  );
}
