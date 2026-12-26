import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DishCard } from "@/components/DishCard";
import { RestaurantCard } from "@/components/RestaurantCard";
import type { DishCardData, RestaurantCardData } from "@/lib/types";

const sampleRestaurant: RestaurantCardData = {
  id: "R001",
  name: "Dosa Junction 7",
  city: "Bengaluru",
  cuisine: "South Indian",
  rating: 4.6,
  eta_minutes: 24,
  min_dish_price: 120,
  distance_km: 2.5,
};

const safeDish: DishCardData = {
  id: "D0001",
  restaurant_id: "R001",
  name: "Mysore Masala Dosa",
  veg_type: "veg",
  jain_friendly: false,
  spice_level: 4,
  allergens: [],
  price: 272,
  price_paise: 27200,
  prep_minutes: 15,
  rating: 4.7,
  safe_for_user: true,
  unsafe_reasons: [],
};

const unsafeDish: DishCardData = {
  ...safeDish,
  id: "D0002",
  name: "Peanut Chutney Dosa",
  allergens: ["peanut"],
  safe_for_user: false,
  unsafe_reasons: ["contains allergen: peanut"],
};

describe("RestaurantCard", () => {
  it("renders photo, rating, ETA, price, and triggers View menu", () => {
    const onViewMenu = vi.fn();
    render(<RestaurantCard restaurant={sampleRestaurant} onViewMenu={onViewMenu} />);

    expect(screen.getByText("Dosa Junction 7")).toBeInTheDocument();
    expect(screen.getByText("4.6")).toBeInTheDocument();
    expect(screen.getByText("24 min")).toBeInTheDocument();
    expect(screen.getByText("From ₹120")).toBeInTheDocument();
    const img = screen.getByRole("img");
    expect(img.getAttribute("src")).toContain("/images/");

    fireEvent.click(screen.getByRole("button", { name: "View menu" }));
    expect(onViewMenu).toHaveBeenCalledWith(sampleRestaurant);
  });
});

describe("DishCard", () => {
  it("renders safe dish with price and rating and calls onAdd", async () => {
    const onAdd = vi.fn().mockResolvedValue(undefined);
    render(<DishCard dish={safeDish} cuisine="South Indian" onAdd={onAdd} />);

    expect(screen.getByText("Mysore Masala Dosa")).toBeInTheDocument();
    expect(screen.getByText("₹272.00")).toBeInTheDocument();
    expect(screen.getByText("4.7")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "+ Add" }));
    await waitFor(() => expect(onAdd).toHaveBeenCalledWith(safeDish));
  });

  it("blocks unsafe dish and shows allergen reason", () => {
    const onAdd = vi.fn().mockResolvedValue(undefined);
    render(<DishCard dish={unsafeDish} cuisine="South Indian" onAdd={onAdd} />);

    expect(screen.getByText("Unsafe")).toBeInTheDocument();
    expect(screen.getByText("contains allergen: peanut")).toBeInTheDocument();
    const btn = screen.getByRole("button", { name: "Blocked" });
    expect(btn).toBeDisabled();
    fireEvent.click(btn);
    expect(onAdd).not.toHaveBeenCalled();
  });
});
