"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { NavBar } from "@/components/NavBar";
import {
  ApiError,
  clearStoredToken,
  fetchProfile,
  getStoredToken,
  updateProfile,
} from "@/lib/api";
import { SUPPORTED_CITIES, normalizeCityName, type Diet } from "@/lib/types";

const DIET_OPTIONS: ReadonlyArray<{ value: Diet; label: string; emoji: string }> = [
  { value: "veg", label: "Veg", emoji: "🥬" },
  { value: "jain", label: "Jain", emoji: "🌿" },
  { value: "eggetarian", label: "Egg", emoji: "🥚" },
  { value: "nonveg", label: "Non-veg", emoji: "🍗" },
];

export default function ProfilePage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [diet, setDiet] = useState<Diet>("veg");
  const [allergensText, setAllergensText] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [address, setAddress] = useState("");
  const [budget, setBudget] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      router.replace("/login");
      return;
    }
    fetchProfile(token)
      .then((profile) => {
        setEmail(profile.email);
        setDiet(profile.diet);
        setAllergensText(profile.allergens.join(", "));
        setCity(normalizeCityName(profile.city));
        setAddress(profile.address);
        setBudget(profile.default_budget ? String(profile.default_budget) : "");
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 401) {
          clearStoredToken();
          router.replace("/login");
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load profile.");
      })
      .finally(() => setLoading(false));
  }, [router]);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSavedMsg(null);
    const allergens = allergensText
      .split(",")
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean);
    const parsedBudget = budget.trim() ? Number.parseInt(budget, 10) : null;
    try {
      await updateProfile({
        diet,
        allergens,
        city,
        address,
        default_budget: parsedBudget && parsedBudget > 0 ? parsedBudget : null,
      });
      setSavedMsg("Saved.");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearStoredToken();
        router.replace("/login");
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to save profile.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="min-h-screen">
      <NavBar city={city} diet={diet} />
      <main className="mx-auto max-w-lg px-4 py-8">
        <div className="rounded-3xl border border-slate-200/80 bg-white p-6 shadow-md">
          <h1 className="text-lg font-extrabold text-slate-900">Preferences</h1>
          {email && <p className="mt-0.5 text-xs text-slate-500">{email}</p>}

          {loading ? (
            <p className="mt-6 text-sm text-slate-500">Loading...</p>
          ) : (
            <form onSubmit={handleSave} className="mt-5 space-y-4">
              {error && (
                <div
                  role="alert"
                  className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700"
                >
                  {error}
                </div>
              )}
              {savedMsg && (
                <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">
                  ✓ {savedMsg}
                </div>
              )}

              <div>
                <span className="block text-xs font-semibold text-slate-700">Diet</span>
                <div className="mt-1.5 grid grid-cols-4 gap-2">
                  {DIET_OPTIONS.map((opt) => (
                    <button
                      key={opt.value}
                      type="button"
                      onClick={() => setDiet(opt.value)}
                      className={`flex flex-col items-center gap-0.5 rounded-xl border py-2.5 text-xs font-semibold transition ${
                        diet === opt.value
                          ? "border-emerald-500 bg-emerald-50 text-emerald-800 ring-1 ring-emerald-400"
                          : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                      }`}
                    >
                      <span className="text-lg">{opt.emoji}</span>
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
                    {city && !(SUPPORTED_CITIES as readonly string[]).includes(city) && (
                      <option value={city}>{city}</option>
                    )}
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
                  placeholder="peanut, dairy, gluten"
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
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  className="mt-1 w-full rounded-xl border border-slate-300 px-3 py-2 text-sm focus:border-emerald-500 focus:outline-none focus:ring-2 focus:ring-emerald-100"
                />
              </div>

              <button
                type="submit"
                disabled={saving}
                className="w-full rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
              >
                {saving ? "Saving..." : "Save changes"}
              </button>
            </form>
          )}
        </div>
      </main>
    </div>
  );
}
