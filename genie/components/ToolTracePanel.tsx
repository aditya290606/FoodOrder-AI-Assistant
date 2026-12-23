"use client";

import React from "react";
import type { ToolTraceEntry } from "@/lib/types";

interface ToolTracePanelProps {
  entries: ToolTraceEntry[];
}

const STATUS_STYLES: Record<ToolTraceEntry["status"], string> = {
  running: "bg-blue-100 text-blue-800 border-blue-200",
  done: "bg-emerald-100 text-emerald-800 border-emerald-200",
  error: "bg-red-100 text-red-800 border-red-200",
};

export function ToolTracePanel({ entries }: ToolTracePanelProps) {
  return (
    <section
      aria-label="Tool trace"
      className="flex h-full flex-col rounded-lg border border-slate-200 bg-white p-4"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-semibold text-slate-900">Tool Trace</h2>
        <span className="text-xs text-slate-500">{entries.length} call(s)</span>
      </div>

      {entries.length === 0 ? (
        <p className="text-sm text-slate-500">
          No tool calls yet. Send a message to watch the agent call Twiggy MCP tools.
        </p>
      ) : (
        <ul className="space-y-2 overflow-y-auto">
          {entries.map((entry) => (
            <li
              key={entry.id}
              data-testid="tool-trace-row"
              className="rounded-md border border-slate-200 bg-slate-50 p-2.5 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono font-semibold text-slate-900">
                  {entry.name}
                </span>
                <span
                  className={`rounded border px-1.5 py-0.5 font-medium ${STATUS_STYLES[entry.status]}`}
                >
                  {entry.status}
                </span>
              </div>
              <pre className="mt-1.5 overflow-x-auto rounded bg-white p-1.5 text-[11px] text-slate-700">
                {JSON.stringify(entry.arguments)}
              </pre>
              {entry.summary && (
                <p className="mt-1.5 text-slate-700">{entry.summary}</p>
              )}
              {entry.latency_ms !== undefined && (
                <p className="mt-1 text-[10px] text-slate-500">
                  {entry.latency_ms.toFixed(1)} ms
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
