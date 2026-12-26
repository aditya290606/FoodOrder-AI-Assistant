"use client";

import React from "react";
import type { ToolTraceEntry } from "@/lib/types";

interface ToolTracePanelProps {
  entries: ToolTraceEntry[];
}

const STATUS_STYLES: Record<ToolTraceEntry["status"], string> = {
  running: "bg-blue-100 text-blue-800 border-blue-200",
  done: "bg-emerald-100 text-emerald-800 border-emerald-200",
  error: "bg-rose-100 text-rose-800 border-rose-200",
};

export function ToolTracePanel({ entries }: ToolTracePanelProps) {
  return (
    <section
      aria-label="Tool trace"
      className="flex h-full flex-col rounded-2xl border border-slate-200/80 bg-white p-4 shadow-sm"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-sm font-bold text-slate-900">Tool Trace</h2>
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-semibold text-slate-600">
          {entries.length} call(s)
        </span>
      </div>

      {entries.length === 0 ? (
        <p className="py-6 text-center text-xs text-slate-400">
          No tool calls yet.
        </p>
      ) : (
        <ul className="space-y-2 overflow-y-auto">
          {entries.map((entry) => (
            <li
              key={entry.id}
              data-testid="tool-trace-row"
              className="rounded-xl border border-slate-200/80 bg-slate-50/80 p-2.5 text-xs"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono font-semibold text-slate-900">
                  {entry.name}
                </span>
                <span
                  className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${STATUS_STYLES[entry.status]}`}
                >
                  {entry.status}
                </span>
              </div>
              <pre className="mt-1.5 overflow-x-auto rounded-lg bg-white p-1.5 text-[11px] text-slate-700">
                {JSON.stringify(entry.arguments)}
              </pre>
              {entry.summary && (
                <p className="mt-1.5 text-slate-700">{entry.summary}</p>
              )}
              {entry.latency_ms !== undefined && (
                <p className="mt-1 text-[10px] text-slate-400">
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
