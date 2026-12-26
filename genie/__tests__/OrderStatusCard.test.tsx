import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { OrderStatusCard } from "@/components/OrderStatusCard";

describe("OrderStatusCard", () => {
  it("renders live lifecycle progress for an active order and hides cancel once preparing", () => {
    const onCancel = vi.fn().mockResolvedValue(undefined);
    render(
      <OrderStatusCard
        order={{
          order_id: "ord-12345678-abcd",
          restaurant_id: "R001",
          status: "preparing",
          eta_minutes: 24,
          total_paise: 76030,
        }}
        onCancel={onCancel}
      />
    );

    expect(screen.getByText(/Live Order Status/i)).toBeInTheDocument();
    expect(screen.getByText(/ord-1234/)).toBeInTheDocument();
    expect(screen.getByText(/ETA 24 min/)).toBeInTheDocument();
    expect(screen.getByText("preparing")).toBeInTheDocument();
    expect(screen.getByText("Delivered")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel order" })).not.toBeInTheDocument();
  });

  it("shows Cancel order button while placed and invokes onCancel", async () => {
    const onCancel = vi.fn().mockResolvedValue(undefined);
    render(
      <OrderStatusCard
        order={{
          order_id: "ord-placed-42",
          restaurant_id: "R001",
          status: "placed",
          eta_minutes: 20,
        }}
        onCancel={onCancel}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "Cancel order" }));
    await waitFor(() => expect(onCancel).toHaveBeenCalledWith("ord-placed-42"));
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
