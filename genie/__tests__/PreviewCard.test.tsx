import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { PreviewCard } from "@/components/PreviewCard";
import type { PreviewOrderData } from "@/lib/types";

const samplePreview: PreviewOrderData = {
  confirmation_id: "conf-abc-123",
  restaurant_name: "Chaat Hub 1",
  items: [
    { dish_id: "D0001", name: "Mysore Masala Dosa", quantity: 2, line_total_paise: 68600 },
  ],
  subtotal_paise: 68600,
  tax_paise: 3430,
  delivery_fee_paise: 4000,
  total_paise: 76030,
  eta_minutes: 28,
  expires_at: "2026-12-23T11:00:00Z",
  budget_exceeded: false,
  warnings: [],
};

describe("PreviewCard", () => {
  it("renders items, total, and ETA, and Confirm sends the confirmation_id", async () => {
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    const onCancel = vi.fn();

    render(
      <PreviewCard
        preview={samplePreview}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />
    );

    expect(screen.getByText(/Chaat Hub 1/)).toBeInTheDocument();
    expect(screen.getByText(/2× Mysore Masala Dosa/)).toBeInTheDocument();
    expect(screen.getByText("₹760.30")).toBeInTheDocument();
    expect(screen.getByText(/ETA: 28 min/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => {
      expect(onConfirm).toHaveBeenCalledTimes(1);
      expect(onConfirm).toHaveBeenCalledWith("conf-abc-123");
    });
    expect(onCancel).not.toHaveBeenCalled();
  });

  it("Cancel dismisses without calling the confirm API callback", () => {
    const onConfirm = vi.fn().mockResolvedValue(undefined);
    const onCancel = vi.fn();

    render(
      <PreviewCard
        preview={samplePreview}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
