"use client";

import React, { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { NavBar } from "@/components/NavBar";
import { fetchProfile, getStoredToken, updateProfile } from "@/lib/api";
import type { Diet } from "@/lib/types";

export default function ProfilePage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [diet, setDiet] = useState<Diet>("veg");
  const [allergensText, setAllergensText] = useState("");
  const [city, setCity] = useState("");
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
        setCity(profile.city);
        setAddress(profile.address);
        setBudget(profile.default_budget ? String(profile.default_budget) : "");
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load profile."))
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
      setSavedMsg("Profile updated.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile.");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <NavBar />
      <main className="mx-auto max-w-lg px-4 py-8">
        <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
          <h1 className="text-lg font-bold text-slate-900">Your Profile</h1>
          {email && <p className="mt-0.5 text-sm text-slate-500">{email}</p>}

          {loading ? (
            <p className="mt-6 text-sm text-slate-500">Loading profile...</p>
          ) : (
            <form onSubmit={handleSave} className="mt-5 space-y-4">
              {error && (
                <div role="alert" className="rounded border border-red-200 bg-red-50 p-2.5 text-sm text-red-700">
                  {error}
                </div>
              )}
              {savedMsg && (
                <div className="rounded border border-emerald-200 bg-emerald-50 p-2.5 text-sm text-emerald-800">
                  {savedMsg}
                </div>
              )}

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label htmlFor="diet" className="block text-sm font-medium text-slate-700">
                    Diet
                  </label>
                  <select
                    id="diet"
                    value={diet}
                    onChange={(e) => setDiet(e.target.value as Diet)}
                    className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                  >
                    <option value="veg">veg</option>
                    <option value="jain">jain</option>
                    <option value="eggetarian">eggetarian</option>
                    <option value="nonveg">nonveg</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="budget" className="block text-sm font-medium text-slate-700">
                    Default budget (₹)
                  </label>
                  <input
                    id="budget"
                    type="number"
                    min={1}
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                    className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="allergens" className="block text-sm font-medium text-slate-700">
                  Allergens (comma-separated)
                </label>
                <input
                  id="allergens"
                  type="text"
                  placeholder="peanut, dairy, gluten"
                  value={allergensText}
                  onChange={(e) => setAllergensText(e.target.value)}
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                />
              </div>

              <div>
                <label htmlFor="city" className="block text-sm font-medium text-slate-700">
                  City
                </label>
                <input
                  id="city"
                  type="text"
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                />
              </div>

              <div>
                <label htmlFor="address" className="block text-sm font-medium text-slate-700">
                  Delivery Address
                </label>
                <input
                  id="address"
                  type="text"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
                />
              </div>

              <button
                type="submit"
                disabled={saving}
                className="w-full rounded-md bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700 disabled:opacity-50"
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
