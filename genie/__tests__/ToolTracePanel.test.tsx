import React from "react";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ToolTracePanel } from "@/components/ToolTracePanel";
import type { ToolTraceEntry } from "@/lib/types";

describe("ToolTracePanel", () => {
  it("renders empty state when there are no tool calls", () => {
    render(<ToolTracePanel entries={[]} />);
    expect(screen.getByText(/No tool calls yet/i)).toBeInTheDocument();
  });

  it("renders a sample event sequence with name, arguments, status, and summary", () => {
    const entries: ToolTraceEntry[] = [
      {
        id: "1",
        name: "search_restaurants",
        arguments: { city: "Bengaluru", veg_only: true },
        status: "done",
        summary: "Found 12 open restaurant(s).",
        timestamp: "2026-12-23T10:00:00Z",
        latency_ms: 42.3,
      },
      {
        id: "2",
        name: "add_to_cart",
        arguments: { dish_id: "D0001", quantity: 1 },
        status: "running",
        timestamp: "2026-12-23T10:00:01Z",
      },
      {
        id: "3",
        name: "place_order",
        arguments: { confirmation_id: "bad-id" },
        status: "error",
        summary: "Blocked: explicit user confirmation required.",
        timestamp: "2026-12-23T10:00:02Z",
        latency_ms: 1.5,
      },
    ];

    render(<ToolTracePanel entries={entries} />);

    const rows = screen.getAllByTestId("tool-trace-row");
    expect(rows).toHaveLength(3);
    expect(screen.getByText("search_restaurants")).toBeInTheDocument();
    expect(screen.getByText("add_to_cart")).toBeInTheDocument();
    expect(screen.getByText("place_order")).toBeInTheDocument();
    expect(screen.getByText("done")).toBeInTheDocument();
    expect(screen.getByText("running")).toBeInTheDocument();
    expect(screen.getByText("error")).toBeInTheDocument();
    expect(screen.getByText(/Bengaluru/)).toBeInTheDocument();
    expect(screen.getByText(/Found 12 open restaurant/)).toBeInTheDocument();
    expect(screen.getByText(/42.3 ms/)).toBeInTheDocument();
  });
});
