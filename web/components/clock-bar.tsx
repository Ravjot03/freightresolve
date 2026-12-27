"use client";

import { useState } from "react";

import { api, changed, type Queue, useApi } from "@/lib/api";

/** The simulator bar: the virtual date and how far to move it. */
export function ClockBar() {
  const { data, error } = useApi<Queue>("/api/cases");
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);

  async function advance(days: number) {
    setBusy(true);
    setProblem(null);
    try {
      await api("/api/clock/advance", { days });
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
      changed();
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm" aria-label="Simulator">
      <span>
        Virtual date{" "}
        <strong data-testid="virtual-date">{data ? data.now.slice(0, 10) : "—"}</strong>
      </span>
      {[1, 7, 30].map((days) => (
        <button key={days} type="button" className="btn" disabled={busy} onClick={() => advance(days)}>
          +{days} {days === 1 ? "day" : "days"}
        </button>
      ))}
      {data && <span className="text-slate-500">Models: {data.llm_mode === "fake" ? "offline" : data.llm_mode}</span>}
      <span role="alert" className="text-rose-600">{problem ?? error}</span>
    </div>
  );
}
