"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { signup } from "@/lib/api";
import { HERO_IMAGE } from "@/lib/foodImages";
import { SUPPORTED_CITIES, type Diet } from "@/lib/types";

const DIET_OPTIONS: ReadonlyArray<{ value: Diet; label: string; emoji: string }> = [
  { value: "veg", label: "Veg", emoji: "🥬" },
  { value: "jain", label: "Jain", emoji: "🌿" },
  { value: "eggetarian", label: "Egg", emoji: "🥚" },
  { value: "nonveg", label: "Non-veg", emoji: "🍗" },
];

export default function SignupPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [address, setAddress] = useState("");
  const [diet, setDiet] = useState<Diet>("veg");
  const [allergensText, setAllergensText] = useState("");
  const [budget, setBudget] = useState("400");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    const allergens = allergensText
      .split(",")
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean);
    const parsedBudget = budget.trim() ? Number.parseInt(budget, 10) : null;
    try {
      await signup({
        email,
        password,
        city,
        address,
        diet,
        allergens,
        default_budget: parsedBudget && parsedBudget > 0 ? parsedBudget : null,
      });
      router.push("/chat");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Signup failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="grid min-h-screen grid-cols-1 lg:grid-cols-2">
      {/* Visual Hero Panel */}
      <div className="relative hidden overflow-hidden lg:block">
        <img
          src={HERO_IMAGE}
          alt="Fresh Indian cuisine"
          className="h-full w-full object-cover"
        />
        <div className="absolute inset-0 bg-gradient-to-t from-slate-950/90 via-slate-950/30 to-slate-950/40" />
        <div className="absolute inset-x-10 bottom-12 text-white">
          <span className="inline-flex items-center gap-2 rounded-full bg-white/15 px-3 py-1 text-xs font-semibold backdrop-blur">
            ⚡ Live Delivery Tracking
          </span>
          <h2 className="mt-4 text-4xl font-extrabold leading-tight">
            Personalized, safe ordering in seconds.
          </h2>
        </div>
      </div>

      {/* Signup Form */}
      <div className="flex items-center justify-center px-6 py-8">
        <div className="w-full max-w-md rounded-3xl border border-slate-200/80 bg-white p-7 shadow-lg">
          <div className="flex items-center gap-2.5">
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-500 to-teal-600 text-base font-black text-white shadow">
              T
            </span>
            <span className="text-lg font-extrabold tracking-tight text-slate-900">
              Twiggy <span className="text-emerald-600">Genie</span>
            </span>
          </div>

          <h1 className="mt-4 text-xl font-bold text-slate-900">Create your account</h1>

          {error && (
            <div
              role="alert"
              className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700"
            >
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="mt-4 space-y-3">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="email" className="block text-xs font-semibold text-slate-700">
                  Email
                </label>
                <input
                  id="email"
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                />
              </div>
              <div>
                <label htmlFor="password" className="block text-xs font-semibold text-slate-700">
                  Password
                </label>
                <input
                  id="password"
                  type="password"
                  required
                  minLength={8}
                  placeholder="Min 8 chars"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                />
              </div>
            </div>

            <div>
              <span className="block text-xs font-semibold text-slate-700">Diet</span>
              <div className="mt-1.5 grid grid-cols-4 gap-2">
                {DIET_OPTIONS.map((opt) => (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setDiet(opt.value)}
                    className={`flex flex-col items-center gap-0.5 rounded-xl border py-2 text-xs font-semibold transition ${
                      diet === opt.value
                        ? "border-emerald-500 bg-emerald-50 text-emerald-800 ring-1 ring-emerald-400"
                        : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    <span className="text-base">{opt.emoji}</span>
                    <span>{opt.label}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label htmlFor="city" className="block text-xs font-semibold text-slate-700">
                  City
                </label>
                <select
                  id="city"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                >
                  {SUPPORTED_CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label htmlFor="budget" className="block text-xs font-semibold text-slate-700">
                  Budget (₹)
                </label>
                <input
                  id="budget"
                  type="number"
                  min={1}
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                />
              </div>
            </div>

            <div>
              <label htmlFor="allergens" className="block text-xs font-semibold text-slate-700">
                Allergens
              </label>
              <input
                id="allergens"
                type="text"
                placeholder="peanut, dairy, shellfish"
                value={allergensText}
                onChange={(e) => setAllergensText(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
              />
            </div>

            <div>
              <label htmlFor="address" className="block text-xs font-semibold text-slate-700">
                Delivery Address
              </label>
              <input
                id="address"
                type="text"
                placeholder="Street, area, landmark"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
              />
            </div>

            <button
              type="submit"
              disabled={loading}
              className="mt-1 w-full rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
            >
              {loading ? "Creating account..." : "Get started"}
            </button>
          </form>

          <p className="mt-4 text-center text-xs text-slate-500">
            Already have an account?{" "}
            <Link href="/login" className="font-bold text-emerald-700 hover:underline">
              Sign in
            </Link>
          </p>
        </div>
      </div>
    </main>
  );
}
