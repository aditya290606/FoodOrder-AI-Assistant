import React from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { OrderStatusCard } from "@/components/OrderStatusCard";

describe("OrderStatusCard", () => {
  it("renders live lifecycle progress for an active order", () => {
    render(
      <OrderStatusCard
        order={{
          order_id: "ord-12345678-abcd",
          restaurant_id: "R001",
          status: "preparing",
          eta_minutes: 24,
          total_paise: 76030,
        }}
      />
    );

    expect(screen.getByText(/Live Order Status/i)).toBeInTheDocument();
    expect(screen.getByText(/ord-1234/)).toBeInTheDocument();
    expect(screen.getByText(/ETA 24 min/)).toBeInTheDocument();
    expect(screen.getByText("preparing")).toBeInTheDocument();
    expect(screen.getByText("Delivered")).toBeInTheDocument();
  });

  it("renders cancelled badge when order is cancelled", () => {
    render(
      <OrderStatusCard
        order={{
          order_id: "ord-cancel-99",
          restaurant_id: "R001",
          status: "cancelled",
          eta_minutes: 24,
        }}
      />
    );

    expect(screen.getByText("cancelled")).toBeInTheDocument();
    expect(screen.queryByText("Delivered")).not.toBeInTheDocument();
  });
});
